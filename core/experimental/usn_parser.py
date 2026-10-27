"""Offline parsing of FSCTL_ENUM_USN_DATA bytes, with no filesystem or Windows calls.

Only USN_RECORD_V2 version 2.0 and USN_RECORD_V3 version 3.0 are supported.
This is not a scanner and cannot establish sizes, all paths, or access rights.
"""

from dataclasses import dataclass
import struct


_COMMON = struct.Struct("<IHH")
_CURSOR = struct.Struct("<Q")
_V2 = struct.Struct("<IHH8s8sqqIIIIHH")  # Filename starts at byte 60.
_V3 = struct.Struct("<IHH16s16sqqIIIIHH")  # Filename starts at byte 76.


class UsnParseError(ValueError):
    """Malformed input; offset is the offending record's byte offset in the input."""

    def __init__(self, message: str, *, offset: int) -> None:
        self.offset = offset
        super().__init__(f"USN parse error at byte offset {offset}: {message}")


class UnsupportedUsnVersionError(UsnParseError):
    """The record's major/minor version is outside the implemented formats."""


@dataclass(frozen=True)
class UsnRecord:
    record_length: int
    major_version: int
    minor_version: int
    file_id: bytes
    parent_file_id: bytes
    usn: int
    timestamp: int  # Raw LARGE_INTEGER, not a file modification time.
    reason: int
    source_info: int
    security_id: int
    file_attributes: int
    filename: str


@dataclass(frozen=True)
class UsnEnumerationPage:
    next_file_reference_number: int  # Unsigned cursor, not a journal-read USN.
    records: tuple[UsnRecord, ...]


def _require_bytes(data: bytes) -> None:
    # Immutable input avoids mutation between boundary checks and decoding.
    if not isinstance(data, bytes):
        raise TypeError("USN input must be immutable bytes.")


def _parse_record(data: bytes, offset: int, end: int) -> UsnRecord:
    def reject(message: str) -> None:
        raise UsnParseError(message, offset=offset)

    if offset % 8:
        reject("record start is not 8-byte aligned")
    if end - offset < _COMMON.size:
        reject("truncated common record header")
    length, major, minor = _COMMON.unpack_from(data, offset)
    if length < _COMMON.size or length % 8:
        reject("record length must be at least 8 and a multiple of 8 bytes")
    if length > end - offset:
        reject("record extends beyond the returned buffer")
    if (major, minor) not in ((2, 0), (3, 0)):
        raise UnsupportedUsnVersionError(f"unsupported record version {major}.{minor}", offset=offset)
    layout = _V2 if major == 2 else _V3
    if length < layout.size:
        reject("record is shorter than its fixed fields")
    (_, _, _, file_id, parent_id, usn, timestamp, reason, source_info,
     security_id, attributes, name_length, name_offset) = layout.unpack_from(data, offset)
    if name_offset < layout.size or name_offset % 2:
        reject("filename offset overlaps fixed fields or is not WCHAR aligned")
    if name_length == 0 or name_length % 2:
        reject("filename length must be a positive even byte count")
    if name_offset > length or name_length > length - name_offset:
        reject("filename extends beyond its record")
    start = offset + name_offset
    try:
        filename = data[start:start + name_length].decode("utf-16-le", errors="strict")
    except UnicodeDecodeError as error:
        raise UsnParseError("filename contains invalid UTF-16LE", offset=offset) from error
    if "\x00" in filename:
        reject("filename contains an embedded NUL")
    return UsnRecord(length, major, minor, file_id, parent_id, usn, timestamp,
                     reason, source_info, security_id, attributes, filename)


def parse_usn_record(data: bytes) -> UsnRecord:
    """Parse exactly one aligned record; trailing bytes or records are errors."""
    _require_bytes(data)
    record = _parse_record(data, 0, len(data))
    if record.record_length != len(data):
        raise UsnParseError("unexpected data after the record", offset=record.record_length)
    return record


def parse_enumeration_buffer(data: bytes, *, bytes_returned: int | None = None) -> UsnEnumerationPage:
    """Parse one enumeration response: unsigned 8-byte cursor, then V2/V3 records.

    Pass exactly the returned bytes, or specify bytes_returned to exclude unused
    allocation. A header-only page is valid but does not prove enumeration ended:
    the caller must interpret API status and validate cursor progress separately.
    Invalid input raises; no partial records or continuation cursor are returned.
    """
    _require_bytes(data)
    if bytes_returned is None:
        end = len(data)
    else:
        if type(bytes_returned) is not int:
            raise TypeError("bytes_returned must be an integer.")
        if not 0 <= bytes_returned <= len(data):
            raise ValueError("bytes_returned must be within the supplied allocation.")
        end = bytes_returned
    if end < _CURSOR.size:
        raise UsnParseError("truncated enumeration cursor", offset=0)
    cursor = _CURSOR.unpack_from(data)[0]
    offset = _CURSOR.size
    records = []
    while offset < end:
        record = _parse_record(data, offset, end)
        records.append(record)
        offset += record.record_length
    return UsnEnumerationPage(cursor, tuple(records))
