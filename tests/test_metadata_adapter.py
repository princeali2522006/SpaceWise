"""Fixture-only enrichment tests; native calls never use volume handles."""

from dataclasses import replace
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

from core.experimental.metadata import (
    EnrichedPath, FileIdentity, FixtureMetadataAdapter, FixturePaths,
    IdentityMismatchError, MetadataCancelled, MetadataError, MetadataSnapshot,
)
from core.experimental.windows_metadata import WindowsFixtureAccess


IDENTITY = FileIdentity(123, b"\x01" + b"\x00" * 7)
SNAPSHOT = MetadataSnapshot(IDENTITY, 12, 4096, 1, 0x20, 0, False, False)


class FakeAccess:
    def __init__(self, snapshot=SNAPSHOT):
        self.snapshot = snapshot
        self.opened = []
        self.closed = []
        self.queried = []

    def open_metadata(self, path):
        handle = object()
        self.opened.append((path, handle))
        return handle

    def query(self, handle, identifier_bytes):
        self.queried.append((handle, identifier_bytes))
        return self.snapshot

    def close(self, handle):
        self.closed.append(handle)


class MetadataAdapterTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.first = self.root / "one.txt"
        self.second = self.root / "two.bin"
        self.paths = FixturePaths(self.root, (self.first, self.second))
        self.access = FakeAccess()
        self.adapter = FixtureMetadataAdapter(self.paths, self.access)

    def assert_closed_once(self):
        self.assertEqual(self.access.closed, [self.access.opened[0][1]])

    def test_ordinary_file_preserves_logical_and_allocated_sizes(self):
        result = self.adapter.enrich(self.first, IDENTITY)
        self.assertEqual(result, EnrichedPath(str(self.first), SNAPSHOT))
        self.assertEqual(self.access.queried[0][1], 8)
        self.assert_closed_once()

    def test_empty_file(self):
        self.access.snapshot = replace(SNAPSHOT, logical_size=0, allocated_size=0)
        self.assertEqual(self.adapter.enrich(self.first, IDENTITY).metadata.logical_size, 0)
        self.assert_closed_once()

    def test_sparse_or_compressed_allocation_can_be_less_than_logical_size(self):
        self.access.snapshot = replace(SNAPSHOT, logical_size=10000, allocated_size=0)
        self.assertEqual(self.adapter.enrich(self.first, IDENTITY).metadata.allocated_size, 0)

    def test_directory_status_is_preserved_without_adding_file_totals(self):
        self.access.snapshot = replace(SNAPSHOT, is_directory=True, file_attributes=0x10)
        self.assertTrue(self.adapter.enrich(self.first, IDENTITY).metadata.is_directory)
        self.assert_closed_once()

    def test_different_names_same_identity_remain_separate_paths(self):
        self.access.snapshot = replace(SNAPSHOT, link_count=2)
        first = self.adapter.enrich(self.first, IDENTITY)
        second = self.adapter.enrich(self.second, IDENTITY)
        self.assertNotEqual(first.path, second.path)
        self.assertEqual(first.metadata.identity, second.metadata.identity)
        self.assertEqual(first.metadata.link_count, 2)
        self.assertEqual(len(self.access.closed), 2)

    def test_v3_identifiers_are_preserved_without_truncation(self):
        identity = FileIdentity(2**60, bytes(range(16)))
        self.access.snapshot = replace(SNAPSHOT, identity=identity)
        self.assertEqual(self.adapter.enrich(self.first, identity).metadata.identity, identity)
        self.assertEqual(self.access.queried[0][1], 16)

    def test_v2_identity_preserves_high_volume_bits(self):
        identity = FileIdentity((1 << 60) | 123, IDENTITY.file_id)
        self.access.snapshot = replace(SNAPSHOT, identity=identity)
        self.assertEqual(self.adapter.enrich(self.first, identity).metadata.identity, identity)
        self.assertEqual(self.access.queried[0][1], 8)
        with self.assertRaises(IdentityMismatchError):
            self.adapter.enrich(self.first, IDENTITY)
        self.assertEqual(len(self.access.closed), 2)

    def test_file_or_directory_reparse_points_are_rejected_and_closed(self):
        for attributes, tag, directory in ((0x400, 0, False), (0x410, 0xa0000003, True),
                                            (0x20, 0xa000000c, False)):
            with self.subTest(attributes=attributes):
                self.access.closed.clear()
                self.access.snapshot = replace(SNAPSHOT, file_attributes=attributes,
                                               reparse_tag=tag, is_directory=directory)
                with self.assertRaisesRegex(MetadataError, "Reparse"):
                    self.adapter.enrich(self.first, IDENTITY)
                self.assertEqual(self.access.closed, [self.access.opened[-1][1]])

    def test_open_access_denied_or_disappeared_has_no_owned_handle(self):
        for error in (PermissionError("denied"), FileNotFoundError("gone")):
            with self.subTest(error=type(error).__name__):
                with patch.object(self.access, "open_metadata", side_effect=error):
                    with self.assertRaises(type(error)):
                        self.adapter.enrich(self.first, IDENTITY)
                self.assertEqual(self.access.closed, [])

    def test_query_exception_closes_handle(self):
        for error in (PermissionError("denied"), FileNotFoundError("gone"),
                      OSError("unsupported class"), RuntimeError("unexpected")):
            with self.subTest(error=type(error).__name__):
                self.access.closed.clear()
                with patch.object(self.access, "query", side_effect=error):
                    with self.assertRaises(type(error)):
                        self.adapter.enrich(self.first, IDENTITY)
                self.assertEqual(self.access.closed, [self.access.opened[-1][1]])

    def test_identity_volume_and_width_mismatches_close_handle(self):
        for identity in (FileIdentity(124, IDENTITY.file_id), FileIdentity(123, b"x" * 8),
                         FileIdentity(123, b"x" * 16)):
            with self.subTest(identity=identity):
                self.access.closed.clear()
                self.access.snapshot = replace(SNAPSHOT, identity=identity)
                with self.assertRaises(IdentityMismatchError):
                    self.adapter.enrich(self.first, IDENTITY)
                self.assertEqual(self.access.closed, [self.access.opened[-1][1]])

    def test_unsupported_or_incomplete_responses_close_handle(self):
        responses = (None, {}, replace(SNAPSHOT, logical_size=-1),
                     replace(SNAPSHOT, allocated_size=None), replace(SNAPSHOT, link_count=0),
                     replace(SNAPSHOT, link_count=True), replace(SNAPSHOT, file_attributes=-1),
                     replace(SNAPSHOT, reparse_tag=None), replace(SNAPSHOT, is_directory=None),
                     replace(SNAPSHOT, delete_pending=True), replace(SNAPSHOT, delete_pending=None),
                     replace(SNAPSHOT, is_directory=True), replace(SNAPSHOT, identity=None))
        for response in responses:
            with self.subTest(response=response):
                self.access.closed.clear()
                self.access.snapshot = response
                with self.assertRaises(MetadataError):
                    self.adapter.enrich(self.first, IDENTITY)
                self.assertEqual(self.access.closed, [self.access.opened[-1][1]])

    def test_bad_expected_identity_rejected_before_open(self):
        for identity in (None, FileIdentity(123, b""), FileIdentity(123, b"\x00" * 8),
                         FileIdentity(-1, b"x" * 8), FileIdentity(2**64, b"x" * 8)):
            with self.subTest(identity=identity), self.assertRaises(MetadataError):
                self.adapter.enrich(self.first, identity)
        self.assertEqual(self.access.opened, [])

    def test_cancellation_before_open(self):
        event = threading.Event()
        event.set()
        with self.assertRaises(MetadataCancelled):
            self.adapter.enrich(self.first, IDENTITY, cancel_event=event)
        self.assertEqual(self.access.opened, [])

    def test_cancellation_after_open_and_query_and_close(self):
        for stage in ("open_metadata", "query", "close"):
            with self.subTest(stage=stage):
                event = threading.Event()
                original = getattr(self.access, stage)

                def cancelling(*args):
                    result = original(*args)
                    event.set()
                    return result

                self.access.closed.clear()
                with patch.object(self.access, stage, side_effect=cancelling):
                    with self.assertRaises(MetadataCancelled):
                        self.adapter.enrich(self.first, IDENTITY, cancel_event=event)
                self.assertEqual(self.access.closed, [self.access.opened[-1][1]])

    def test_close_failure_is_not_reported_as_success(self):
        with patch.object(self.access, "close", side_effect=OSError("close failed")) as close:
            with self.assertRaisesRegex(OSError, "close failed"):
                self.adapter.enrich(self.first, IDENTITY)
            close.assert_called_once()

    def test_unlisted_outside_traversal_and_stream_paths_are_rejected(self):
        for path in (self.root / "unlisted", self.root.parent / "outside", self.root / ".." / "one.txt",
                     self.root / "one.txt:stream"):
            with self.subTest(path=path), self.assertRaises(MetadataError):
                self.adapter.enrich(path, IDENTITY)
        self.assertEqual(self.access.opened, [])
        with self.assertRaises(MetadataError):
            FixturePaths(Path(self.root.anchor), (self.first,))
        with self.assertRaises(MetadataError):
            FixturePaths(self.root, ())


@unittest.skipUnless(os.name == "nt", "Windows metadata integration tests.")
class WindowsFixtureMetadataTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="spacewise-metadata-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)

    def adapter(self, paths):
        scope = FixturePaths(self.root, paths)
        access = WindowsFixtureAccess(scope)
        return FixtureMetadataAdapter(scope, access), access

    @staticmethod
    def identity(path):
        metadata = os.stat(path, follow_symlinks=False)
        return FileIdentity(metadata.st_dev, metadata.st_ino.to_bytes(8, "little"))

    def test_files_empty_files_and_directories_with_native_handle_cleanup(self):
        ordinary = self.root / "file.txt"
        empty = self.root / "empty.bin"
        directory = self.root / "directory"
        ordinary.write_bytes(b"fixture")
        empty.touch()
        directory.mkdir()
        adapter, access = self.adapter((ordinary, empty, directory))
        for path, size, is_directory in ((ordinary, 7, False), (empty, 0, False), (directory, None, True)):
            with self.subTest(path=path):
                before = path.stat()
                result = adapter.enrich(path, self.identity(path))
                if size is not None:
                    self.assertEqual(result.metadata.logical_size, size)
                self.assertEqual(result.metadata.is_directory, is_directory)
                self.assertEqual(result.metadata.link_count, before.st_nlink)
                self.assertEqual(path.stat().st_mtime_ns, before.st_mtime_ns)
                self.assertEqual(access._handles, set())
        self.assertEqual(ordinary.read_bytes(), b"fixture")

    def test_native_hard_links_preserve_both_paths(self):
        first, second = self.root / "first.txt", self.root / "second.bin"
        first.write_bytes(b"linked")
        try:
            os.link(first, second)
        except OSError as error:
            self.skipTest(f"Hard links unavailable: {error}")
        adapter, access = self.adapter((first, second))
        one = adapter.enrich(first, self.identity(first))
        two = adapter.enrich(second, self.identity(first))
        self.assertNotEqual(one.path, two.path)
        self.assertEqual(one.metadata.identity, two.metadata.identity)
        self.assertEqual(one.metadata.link_count, 2)
        self.assertEqual(access._handles, set())

    def test_native_v3_identity_matches_fixture_stat_without_truncation(self):
        path = self.root / "v3.txt"
        path.write_bytes(b"fixture")
        metadata = path.stat()
        expected = FileIdentity(metadata.st_dev, metadata.st_ino.to_bytes(16, "little"))
        adapter, access = self.adapter((path,))
        self.assertEqual(adapter.enrich(path, expected).metadata.identity, expected)
        self.assertEqual(access._handles, set())

    def test_native_open_uses_only_read_attributes_and_nonfollowing_flags(self):
        path = self.root / "file.txt"
        path.touch()
        adapter, access = self.adapter((path,))
        original = access._kernel.CreateFileW
        with patch.object(access._kernel, "CreateFileW", wraps=original) as create:
            adapter.enrich(path, self.identity(path))
        arguments = create.call_args.args
        self.assertEqual(arguments[1], 0x80)  # FILE_READ_ATTRIBUTES, no write/content-read access.
        self.assertEqual(arguments[2], 7)  # Share read/write/delete.
        self.assertEqual(arguments[4], 3)  # OPEN_EXISTING.
        self.assertEqual(arguments[5], 0x02200000)  # BACKUP_SEMANTICS | OPEN_REPARSE_POINT.
        self.assertEqual(access._handles, set())

    def test_native_unsupported_information_class_closes_real_handle(self):
        path = self.root / "file.txt"
        path.touch()
        adapter, access = self.adapter((path,))
        import ctypes

        def unsupported(*args):
            ctypes.set_last_error(50)  # ERROR_NOT_SUPPORTED
            return 0

        with patch.object(access._kernel, "GetFileInformationByHandleEx", side_effect=unsupported):
            with self.assertRaises(OSError) as error:
                adapter.enrich(path, self.identity(path))
        self.assertEqual(error.exception.winerror, 50)
        self.assertEqual(access._handles, set())

    def test_native_missing_and_identity_mismatch_cleanup(self):
        path = self.root / "file.bin"
        path.write_bytes(b"fixture")
        expected = self.identity(path)
        adapter, access = self.adapter((path,))
        with self.assertRaises(IdentityMismatchError):
            adapter.enrich(path, FileIdentity(expected.volume_serial, b"\xff" * 8))
        self.assertEqual(access._handles, set())
        path.unlink()  # Only this test-owned fixture.
        with self.assertRaises(FileNotFoundError):
            adapter.enrich(path, expected)
        self.assertEqual(access._handles, set())

    def test_native_query_failure_and_cancellation_cleanup(self):
        path = self.root / "file.bin"
        path.touch()
        adapter, access = self.adapter((path,))
        with patch.object(access, "query", side_effect=OSError("query failed")):
            with self.assertRaises(OSError):
                adapter.enrich(path, self.identity(path))
        self.assertEqual(access._handles, set())
        event = threading.Event()
        original = access.open_metadata

        def open_and_cancel(filename):
            handle = original(filename)
            event.set()
            return handle

        with patch.object(access, "open_metadata", side_effect=open_and_cancel):
            with self.assertRaises(MetadataCancelled):
                adapter.enrich(path, self.identity(path), cancel_event=event)
        self.assertEqual(access._handles, set())

    def test_native_reparse_ancestor_is_rejected_without_opening(self):
        path = self.root / "file.bin"
        adapter, access = self.adapter((path,))
        real_lstat = os.lstat

        def reparse_root(name):
            metadata = real_lstat(name)
            if Path(name) == self.root:
                from types import SimpleNamespace
                return SimpleNamespace(st_mode=metadata.st_mode, st_file_attributes=0x410)
            return metadata

        with patch("core.experimental.metadata.os.lstat", side_effect=reparse_root):
            with self.assertRaisesRegex(MetadataError, "ancestors"):
                adapter.enrich(path, IDENTITY)
        self.assertEqual(access._handles, set())

    def test_native_provider_rejects_unowned_handles_and_nonfixture_root(self):
        path = self.root / "file.bin"
        _, access = self.adapter((path,))
        for operation in (lambda: access.query(123, 8), lambda: access.close(123),
                          lambda: access.open_metadata(str(self.root / "unlisted"))):
            with self.assertRaises(MetadataError):
                operation()
        outside = Path.cwd()
        with self.assertRaisesRegex(MetadataError, "temporary"):
            WindowsFixtureAccess(FixturePaths(outside, (outside / "README.md",)))


if __name__ == "__main__":
    unittest.main()
