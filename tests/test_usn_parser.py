"""Synthetic wire-format tests: no Windows API calls or filesystem fixtures."""

import struct
import unittest

from core.experimental.usn_parser import (
    UsnParseError,
    UnsupportedUsnVersionError,
    parse_enumeration_buffer,
    parse_usn_record,
)


def make_record(version=2, name="notes.txt", *, filename_offset=None, minor=0,
                file_id=None, parent_id=None, attributes=0x420):
    """Build independently with published field offsets, not parser constants."""
    fixed_size = 60 if version == 2 else 76
    width = 8 if version == 2 else 16
    encoded = name.encode("utf-16-le")
    offset = fixed_size if filename_offset is None else filename_offset
    length = (offset + len(encoded) + 7) & ~7
    output = bytearray(length)
    struct.pack_into("<IHH", output, 0, length, version, minor)
    output[8:8 + width] = file_id if file_id is not None else bytes(range(width))
    output[8 + width:8 + 2 * width] = parent_id if parent_id is not None else b"\xff" * width
    struct.pack_into("<qqIIIIHH", output, 8 + 2 * width,
                     -7, 132_000_000_000_000_000, 0x80000100, 2, 42,
                     attributes, len(encoded), offset)
    output[offset:offset + len(encoded)] = encoded
    return bytes(output)


def changed(record, offset, format, value):
    output = bytearray(record)
    struct.pack_into(format, output, offset, value)
    return bytes(output)


class UsnParserTests(unittest.TestCase):
    def test_v2_and_v3_preserve_all_fields_and_opaque_identifiers(self):
        for version, width in ((2, 8), (3, 16)):
            with self.subTest(version=version):
                raw = make_record(version)
                result = parse_usn_record(raw)
                self.assertEqual(result.major_version, version)
                self.assertEqual(result.minor_version, 0)
                self.assertEqual(result.record_length, len(raw))
                self.assertEqual(result.file_id, bytes(range(width)))
                self.assertEqual(result.parent_file_id, b"\xff" * width)
                self.assertEqual(result.usn, -7)
                self.assertEqual(result.timestamp, 132_000_000_000_000_000)
                self.assertEqual(result.reason, 0x80000100)
                self.assertEqual(result.source_info, 2)
                self.assertEqual(result.security_id, 42)
                self.assertEqual(result.file_attributes, 0x420)
                self.assertEqual(result.filename, "notes.txt")
                self.assertFalse(hasattr(result, "size"))

    def test_unicode_names_and_surrogate_pairs(self):
        for version in (2, 3):
            for name in ("資料.txt", "résumé.txt", "🚀.bin", "e\u0301.txt"):
                with self.subTest(version=version, name=name):
                    self.assertEqual(parse_usn_record(make_record(version, name)).filename, name)

    def test_filename_offset_is_used_and_padding_is_not_decoded(self):
        for version, offset in ((2, 66), (3, 82)):
            with self.subTest(version=version):
                raw = bytearray(make_record(version, "ab", filename_offset=offset))
                raw[offset + 4:] = b"\xff" * (len(raw) - offset - 4)
                self.assertEqual(parse_usn_record(bytes(raw)).filename, "ab")

    def test_filename_is_length_delimited_without_terminator(self):
        self.assertEqual(parse_usn_record(make_record(2, "ab")).filename, "ab")

    def test_maximum_identifier_bits_are_preserved(self):
        for version, width in ((2, 8), (3, 16)):
            with self.subTest(version=version):
                record = parse_usn_record(make_record(version, file_id=b"\xff" * width))
                self.assertEqual(record.file_id, b"\xff" * width)

    def test_mixed_enumeration_buffer_and_unsigned_cursor(self):
        cursor = (1 << 64) - 1
        raw = struct.pack("<Q", cursor) + make_record(2, "one") + make_record(3, "two")
        result = parse_enumeration_buffer(raw)
        self.assertEqual(result.next_file_reference_number, cursor)
        self.assertEqual([record.filename for record in result.records], ["one", "two"])

    def test_header_only_is_valid_but_does_not_infer_end_of_enumeration(self):
        for cursor in (0, 1, 1 << 63):
            with self.subTest(cursor=cursor):
                result = parse_enumeration_buffer(struct.pack("<Q", cursor))
                self.assertEqual(result.next_file_reference_number, cursor)
                self.assertEqual(result.records, ())

    def test_bytes_returned_excludes_unused_allocation(self):
        valid = struct.pack("<Q", 123) + make_record()
        self.assertEqual(parse_enumeration_buffer(valid + b"garbage", bytes_returned=len(valid)),
                         parse_enumeration_buffer(valid))

    def test_invalid_bytes_returned(self):
        for count in (-1, 9, True, 1.5):
            with self.subTest(count=count), self.assertRaises((TypeError, ValueError)):
                parse_enumeration_buffer(b"\x00" * 8, bytes_returned=count)

    def test_bytes_returned_is_the_boundary_even_with_complete_backing_data(self):
        raw = struct.pack("<Q", 1) + make_record(3)
        for count in range(9, len(raw)):
            with self.subTest(count=count), self.assertRaises(UsnParseError):
                parse_enumeration_buffer(raw, bytes_returned=count)

    def test_repeated_identifiers_and_unknown_attributes_are_preserved(self):
        record = make_record(attributes=0xffffffff)
        page = parse_enumeration_buffer(struct.pack("<Q", 0) + record + record)
        self.assertEqual(len(page.records), 2)
        self.assertEqual(page.records[0], page.records[1])
        self.assertEqual(page.records[0].file_attributes, 0xffffffff)

    def test_long_filename_and_each_alignment_padding_length(self):
        for version in (2, 3):
            for count in (1, 2, 3, 4, 255):
                with self.subTest(version=version, count=count):
                    name = "n" * count
                    self.assertEqual(parse_usn_record(make_record(version, name)).filename, name)

    def test_truncated_enumeration_header(self):
        for size in range(8):
            with self.subTest(size=size), self.assertRaises(UsnParseError):
                parse_enumeration_buffer(b"\x00" * size)

    def test_every_truncation_of_single_record_is_rejected(self):
        for version in (2, 3):
            raw = make_record(version)
            for size in range(len(raw)):
                with self.subTest(version=version, size=size), self.assertRaises(UsnParseError):
                    parse_usn_record(raw[:size])

    def test_invalid_record_lengths(self):
        for version in (2, 3):
            raw = make_record(version)
            for length in (0, 8, 56, len(raw) - 1, len(raw) + 8, 0xffffffff):
                with self.subTest(version=version, length=length), self.assertRaises(UsnParseError):
                    parse_usn_record(changed(raw, 0, "<I", length))

    def test_unsupported_versions_are_explicit(self):
        for major, minor in ((0, 0), (1, 0), (4, 0), (65535, 0), (2, 1), (3, 1)):
            raw = changed(make_record(), 4, "<H", major)
            raw = changed(raw, 6, "<H", minor)
            with self.subTest(major=major, minor=minor), self.assertRaises(UnsupportedUsnVersionError):
                parse_usn_record(raw)

    def test_invalid_filename_offsets_and_lengths(self):
        for version, fixed in ((2, 60), (3, 76)):
            raw = make_record(version)
            for offset in (0, fixed - 2, fixed + 1, len(raw), 65534):
                with self.subTest(version=version, offset=offset), self.assertRaises(UsnParseError):
                    parse_usn_record(changed(raw, fixed - 2, "<H", offset))
            for length in (0, 1, 3, 65534):
                with self.subTest(version=version, length=length), self.assertRaises(UsnParseError):
                    parse_usn_record(changed(raw, fixed - 4, "<H", length))

    def test_invalid_utf16_and_embedded_nul_are_rejected(self):
        for version, fixed in ((2, 60), (3, 76)):
            for encoded in (b"\x00\xd8", b"\x00\xdc", b"\x00\xd8a\x00", b"\x00\x00"):
                raw = bytearray(make_record(version, "ab"))
                struct.pack_into("<H", raw, fixed - 4, len(encoded))
                raw[fixed:fixed + len(encoded)] = encoded
                with self.subTest(version=version, encoded=encoded), self.assertRaises(UsnParseError):
                    parse_usn_record(bytes(raw))

    def test_trailing_data_is_not_silently_ignored(self):
        for suffix in (b"x", b"\x00" * 8, make_record(3)):
            with self.subTest(suffix_length=len(suffix)), self.assertRaises(UsnParseError):
                parse_usn_record(make_record() + suffix)
        for suffix in (b"x", b"\x00" * 8):
            with self.subTest(suffix_length=len(suffix)), self.assertRaises(UsnParseError):
                parse_enumeration_buffer(struct.pack("<Q", 1) + make_record() + suffix)

    def test_bad_second_record_has_buffer_offset_and_no_partial_return(self):
        first = make_record()
        raw = struct.pack("<Q", 5) + first + changed(make_record(3), 0, "<I", 0)
        with self.assertRaises(UsnParseError) as error:
            parse_enumeration_buffer(raw)
        self.assertEqual(error.exception.offset, 8 + len(first))
        self.assertIn("offset", str(error.exception))

    def test_filename_cannot_spill_into_next_record(self):
        raw = changed(make_record(), 56, "<H", 100)
        with self.assertRaises(UsnParseError):
            parse_enumeration_buffer(struct.pack("<Q", 1) + raw + make_record())

    def test_non_bytes_inputs_are_rejected(self):
        for value in (None, "text", 8, bytearray(8), memoryview(b"12345678")):
            for parser in (parse_usn_record, parse_enumeration_buffer):
                with self.subTest(value=type(value).__name__, parser=parser.__name__), self.assertRaises(TypeError):
                    parser(value)


if __name__ == "__main__":
    unittest.main()
