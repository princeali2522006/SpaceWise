# Task 4B: fixture-only metadata enrichment

`metadata.py` defines an injectable `MetadataAccess` protocol, explicit `FixturePaths`
allowlist, and `FixtureMetadataAdapter`. `windows_metadata.py` supplies opt-in native
read-only queries. Neither module is imported by production scanner selection, UI,
History, or database code. There is no volume enumeration or raw-volume access.

## Scope and ownership

The caller supplies an isolated fixture root, exact allowlisted paths, and a trusted
provider. Relative input paths are interpreted relative to the working directory;
prefer absolute paths. No path is derived from an untrusted USN filename. Unlisted
paths, parent traversal, alternate-stream syntax, and volume roots are rejected.
The native provider additionally requires a subdirectory of the OS temporary root,
rejects network/device namespaces, checks that ancestors are plain non-reparse
directories, and refuses handles it did not open itself.

These checks are fixture safeguards, **not a hostile-filesystem sandbox**. The caller
must own the fixture and prevent concurrent ancestor replacement. An attacker can
race a pathname-based ancestor check; production-safe traversal would need a separate
design. Merely putting a path under the temporary directory does not prove ownership.
The injected provider is trusted to obey scope and cleanup contracts.

Each successful open transfers ownership to the adapter. A `finally` block closes
the handle exactly once after success, query failure, metadata validation failure,
identity mismatch, or cancellation. Failed opens must retain no handles. Native
handles are tracked until `CloseHandle` succeeds. A failed close raises explicitly
and prevents success; release cannot be guaranteed if the OS or an injected provider
itself fails to close a handle. Native provider instances are intended for serial,
single-worker use, not concurrent sharing.

## Query and identity contracts

The native implementation uses:

- `CreateFileW`: `FILE_READ_ATTRIBUTES`, `OPEN_EXISTING`, sharing read/write/delete,
  `FILE_FLAG_OPEN_REPARSE_POINT`, and `FILE_FLAG_BACKUP_SEMANTICS` for directory handles.
  The last flag does not enable backup privileges. No privilege adjustment occurs.
- `GetFileType`: only disk-backed file/directory handles are accepted.
- `GetFileInformationByHandleEx`: `FileStandardInfo`, `FileAttributeTagInfo`, and
  `FileIdInfo`. Unsupported queries propagate an explicit OS error.
- `GetFileInformationByHandle`: an exact 64-bit file reference for V2 identity checks.
  V3 uses the full opaque 128-bit identifier from `FileIdInfo`.
- `CloseHandle`: all adapter-owned handles, including error paths.

The volume serial always comes from `FileIdInfo` and retains all 64 bits, even for
an 8-byte V2 file reference. The legacy API's 32-bit serial is checked for consistency
with the low 32 bits, never substituted for the full volume identity. Callers must
obtain an expected volume identity independently of the USN record, which contains
no volume serial. Identifier widths are exact; V2 and V3 are not silently converted.
Parent identifiers and path-to-parent relationships are not verified in this increment.

`enrich(path, expected_identity, cancel_event=...)` returns an `EnrichedPath` containing
the original accepted path and `MetadataSnapshot`. Identity is checked through the
opened handle, not through a filename comparison. The native V2/V3 tests use independent
Python `stat` discovery on their generated fixtures. Mock tests cover failure cases.

Logical size is `EndOfFile`; allocated size is separate and may be smaller for sparse
or compressed files. Directory metadata is retained without inventing file totals.
The adapter does not aggregate sizes, categories, savings, or `ScanResult` counters.
Different paths with the same volume/file identity remain separate results. Link
count is retained but does not enumerate every hard-link name or establish which
links are within a future scan scope.

## Rejection, cancellation, and accuracy limits

Incomplete/invalid snapshots, missing identities, zero link counts, negative sizes,
inconsistent directory flags, delete-pending objects, and reparse points are rejected
with `MetadataError`. Attribute or tag evidence of a reparse point is sufficient;
the final reparse object is opened without following it and yields no enriched result.
Ancestor reparse checks happen before the native open. Access-denied, disappearance,
sharing violations, and unsupported native classes propagate their OS exceptions.
`IdentityMismatchError` distinguishes changed/replaced objects from incomplete metadata.

Cancellation raises `MetadataCancelled`: checks occur before open, after open, after
query, and after cleanup. No partial result is returned. Synchronous native calls
cannot be interrupted while blocked; the next check observes cancellation. No
background worker, automatic retry, recursive fallback, or production activation is
introduced here.

This is live metadata, not a snapshot. Separate metadata queries can observe changes
to size, links, or attributes on the same object. An opened handle can outlive a path
rename/replacement; identity validation describes the opened object, not proof that
the pathname still names it at return. Access to metadata is not equivalent to the
recursive scanner's directory-listing accessibility. Real ACL-denied and reparse
failures are tested deterministically with mocks; no ACL changes or elevation are used.
Native integration tests exercise only generated, isolated fixtures. Actual sparse
and compressed allocation behavior is not configured; mocked tests permit allocation
smaller than logical size. `FileIdInfo` availability is required and tested on this
Windows environment; older/incompatible systems fail explicitly without substitution.

## References and tests

- [CreateFileW](https://learn.microsoft.com/en-us/windows/win32/api/fileapi/nf-fileapi-createfilew)
- [FILE_STANDARD_INFO](https://learn.microsoft.com/en-us/windows/win32/api/winbase/ns-winbase-file_standard_info)
- [FILE_ID_INFO](https://learn.microsoft.com/en-us/windows/win32/api/winbase/ns-winbase-file_id_info)
- [FILE_ATTRIBUTE_TAG_INFO](https://learn.microsoft.com/en-us/windows/win32/api/winbase/ns-winbase-file_attribute_tag_info)

Run `python -m unittest discover -s tests -p test_metadata_adapter.py -v`. Native
integration cases skip on non-Windows; hard-link creation skips if unavailable.
No new dependency is required.

Recommended next increment: separately approved fixture-only record/path reconciliation
and hard-link accounting tests, including parent identity, mutations, and access-boundary
semantics. Keep raw-volume/USN enumeration and production selection out of that work.
