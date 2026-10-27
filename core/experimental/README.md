# Experimental offline USN parser

`usn_parser.py` accepts immutable Python `bytes` only. It imports no Windows APIs,
opens no handles, and performs no filesystem operations. It is not imported by the
production scanner, backend factory, UI, or History code. Importing the experimental
package does not enable a backend.

## Interfaces

```python
from core.experimental.usn_parser import parse_enumeration_buffer, parse_usn_record

record = parse_usn_record(record_bytes)  # Exactly one record, no trailing data.
page = parse_enumeration_buffer(response_bytes, bytes_returned=returned_count)
cursor = page.next_file_reference_number
records = page.records
```

`bytes_returned` is optional when the supplied bytes already contain exactly the
returned response. When supplied, it bounds all parsing; unused allocation is ignored.
A short response is rejected even if the backing allocation contains additional bytes.

The enumeration header is an unsigned little-endian 64-bit continuation file-reference
number. Preserve it unchanged for a future `MFT_ENUM_DATA.StartFileReferenceNumber`.
It is not the signed `StartUsn` used by `FSCTL_READ_USN_JOURNAL`. This parser neither
calls an API nor implements a page loop. A header-only response is accepted, but
does not establish end-of-enumeration. Future callers must handle API success/error
status and detect non-advancing cursors to avoid loops. The parser cannot determine
which operation produced arbitrary bytes; journal-read responses are not its contract.

## Supported layouts and checks

- Little-endian V2 **2.0** and V3 **3.0**, with fixed fields occupying 60 and 76 bytes.
- Eight-byte record boundaries and record lengths divisible by eight.
- Complete fixed/common headers, positive bounded record lengths, and no trailing junk.
- Filename offsets relative to the start of each record, outside its fixed fields,
  aligned to two-byte WCHAR boundaries. Non-default valid offsets are supported.
- Positive even filename byte lengths, wholly contained within their own records.
- Strict UTF-16LE decoding, including valid surrogate pairs; embedded NUL is rejected.
  Names are length-delimited and need no NUL terminator. Gaps and alignment padding
  are not interpreted or required to contain zero bytes.

Alignment checks describe offsets in the byte stream. Python byte objects do not
expose a Windows API buffer-alignment guarantee, and the parser needs none.

Results preserve file/parent identifiers as opaque 8-byte V2 or 16-byte V3 values,
without truncating, sign conversion, or imposing GUID interpretation. USNs and raw
timestamps use signed LARGE_INTEGER representation. Reason, source, security ID,
and attribute bitfields are preserved, including unknown bits. A security ID is
not an ACL or an access decision. Records are not deduplicated or sorted.

Malformed data raises `UsnParseError`, a `ValueError` subclass carrying the offending
record's byte `offset`. Unsupported versions raise `UnsupportedUsnVersionError`, a
subclass of that error. Wrong argument types raise `TypeError`; invalid returned-byte
counts raise `ValueError`. Page parsing is all-or-nothing: no partial record list or
cursor is returned after an error. There is no skip-and-continue mode.

## Explicit limitations

- V4 range records, unknown major versions, and nonzero minor versions are unsupported.
  Rejecting future minor versions is a conservative experimental policy, not a claim
  that Microsoft forbids forward-compatible minor layouts.
- Strict Unicode decoding rejects unpaired surrogate code units. NTFS can contain
  names outside this accepted Unicode subset; a future scanner must report unsupported
  input/fall back, never silently omit such names or substitute replacement characters.
- Structural validity does not prove a record was produced by Windows, is current,
  refers to a live object, or has a valid parent relationship. No volume-specific
  maximum component length, pathname legality, normalization, or scope is inferred.
- Records supply neither logical file sizes nor every hard-link path, directory
  accessibility, full ACLs, volume identity, or a point-in-time snapshot. They cannot
  produce accurate `ScanResult` totals by themselves. Attribute flags alone do not
  establish safe ancestor traversal or reparse exclusions under concurrent changes.
- Parsing retains the complete page as Python result objects. This increment has no
  streaming API, resource quota, cancellation protocol, or live-enumeration support.
  A future caller must use bounded pages and handle cancellation between pages.

Task 4B should start with a separately approved, fixture-only metadata adapter and
mocked API tests. Preserve identifier width, query logical sizes and current identity,
reject reparse paths/ancestors, verify access semantics and hard links, and clean up
every handle. Do not add live volume enumeration or production selection as part of
metadata enrichment.

## References and verification

- [Microsoft USN_RECORD_V2](https://learn.microsoft.com/en-us/windows/win32/api/winioctl/ns-winioctl-usn_record_v2)
- [Microsoft USN_RECORD_V3](https://learn.microsoft.com/en-us/windows/win32/api/winioctl/ns-winioctl-usn_record_v3)
- [Microsoft enumeration operation](https://learn.microsoft.com/en-us/windows/win32/api/winioctl/ni-winioctl-fsctl_enum_usn_data)
- [Walking record buffers](https://learn.microsoft.com/en-us/windows/win32/fileio/walking-a-buffer-of-change-journal-records)

Run `python -m unittest discover -s tests -p test_usn_parser.py -v` from the repository
root. Tests build synthetic buffers using published offsets independently of parser
layout definitions. No parser tests create files or access live volumes.
