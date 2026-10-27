"""Synthetic reconciliation oracles and a bounded native fixture comparison."""

from dataclasses import replace
import os
from pathlib import Path
import struct
import tempfile
import threading
import unittest
from unittest.mock import patch

from core.experimental.metadata import (
    FileIdentity, FixtureMetadataAdapter, FixturePaths, IdentityMismatchError,
    MetadataCancelled, MetadataError, MetadataSnapshot,
)
from core.experimental.reconciliation import ExpectedEntry, ReconciliationError, reconcile_fixture
from core.experimental.usn_parser import parse_usn_record


VOLUME = (1 << 60) | 123


def identity(number, width=8):
    return FileIdentity(VOLUME, number.to_bytes(width, "little"))


def snapshot(number, *, directory=False, size=0, links=1, width=8):
    return MetadataSnapshot(identity(number, width), size, 4096 if size else 0,
                            links, 0x10 if directory else 0x20, 0, directory, False)


def record(number, parent, name, *, directory=False, width=8):
    # Published binary layout; parse synthetic bytes rather than bypassing the parser.
    fixed = 60 if width == 8 else 76
    encoded = name.encode("utf-16-le")
    length = (fixed + len(encoded) + 7) & ~7
    raw = bytearray(length)
    struct.pack_into("<IHH", raw, 0, length, 2 if width == 8 else 3, 0)
    raw[8:8 + width] = number.to_bytes(width, "little")
    raw[8 + width:8 + width * 2] = parent.to_bytes(width, "little")
    struct.pack_into("<qqIIIIHH", raw, 8 + 2 * width, 1, 0, 0, 0, 0,
                     0x10 if directory else 0x20, len(encoded), fixed)
    raw[fixed:fixed + len(encoded)] = encoded
    return parse_usn_record(bytes(raw))


class MapAccess:
    def __init__(self, metadata):
        self.metadata = metadata
        self.opened = []
        self.closed = []

    def open_metadata(self, path):
        self.opened.append(path)
        if path not in self.metadata:
            raise FileNotFoundError(path)
        if isinstance(self.metadata[path], Exception):
            raise self.metadata[path]
        return path

    def query(self, handle, identifier_bytes):
        return self.metadata[handle]

    def close(self, handle):
        self.closed.append(handle)


class ReconciliationTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="spacewise-reconcile-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.manifest = [ExpectedEntry("", snapshot(1, directory=True)),
                         ExpectedEntry("docs", snapshot(2, directory=True)),
                         ExpectedEntry("empty", snapshot(4, directory=True)),
                         ExpectedEntry("docs/a.txt", snapshot(3, size=4, links=2)),
                         ExpectedEntry("docs/b.bin", snapshot(3, size=4, links=2)),
                         ExpectedEntry("clip.mp4", snapshot(5, size=3))]
        self.records = [record(3, 2, "a.txt"), record(5, 1, "clip.mp4"),
                        record(2, 1, "docs", directory=True), record(3, 2, "b.bin"),
                        record(4, 1, "empty", directory=True)]
        paths = [self.root.joinpath(*entry.relative_path.split("/")) for entry in self.manifest]
        self.access = MapAccess({str(path): entry.metadata for path, entry in zip(paths, self.manifest)})
        self.adapter = FixtureMetadataAdapter(FixturePaths(self.root, paths), self.access)

    def run_fixture(self, **options):
        return reconcile_fixture(options.pop("records", self.records), root=options.pop("root", self.root),
                                 expected=options.pop("expected", self.manifest),
                                 adapter=self.adapter, **options)

    def test_shared_identity_paths_sizes_categories_and_empty_subfolders(self):
        result = self.run_fixture()
        self.assertEqual(len(result.files), 3)
        self.assertEqual(result.logical_size, 11)
        self.assertEqual(result.hard_link_paths, 1)
        self.assertEqual({item.name: (item.size, item.file_count) for item in result.categories},
                         {"Documents": (4, 1), "Other": (4, 1), "Videos": (3, 1)})
        self.assertEqual([(item.name, item.size, item.file_count) for item in result.subfolders],
                         [("docs", 8, 2), ("empty", 0, 0)])
        self.assertEqual(result.subfolder_count, 2)
        self.assertEqual(len(result.entries), 6)
        self.assertEqual(self.access.opened, self.access.closed)
        self.assertIn("not volume completeness", result.coverage_basis)

    def test_root_only_fixture(self):
        result = self.run_fixture(records=[], expected=self.manifest[:1])
        self.assertEqual(result.files, ())
        self.assertEqual(result.logical_size, 0)
        self.assertEqual(result.subfolders, ())

    def test_unicode_and_case_insensitive_comparisons(self):
        manifest = [self.manifest[0], ExpectedEntry("資料🚀.txt", snapshot(8, size=2))]
        path = self.root / "資料🚀.txt"
        access = MapAccess({str(self.root): manifest[0].metadata, str(path): manifest[1].metadata})
        adapter = FixtureMetadataAdapter(FixturePaths(self.root, (self.root, path)), access)
        result = reconcile_fixture([record(8, 1, "資料🚀.TXT")], root=self.root,
                                   expected=manifest, adapter=adapter)
        self.assertEqual(result.files[0].name, "資料🚀.txt")
        self.assertEqual(result.files[0].category, "Documents")

    def test_v3_full_identifiers_and_volume_bits(self):
        root_id = (1 << 100) | 1
        file_id = (1 << 110) | 2
        root_meta = snapshot(root_id, directory=True, width=16)
        file_meta = snapshot(file_id, size=1, width=16)
        path = self.root / "v3.txt"
        access = MapAccess({str(self.root): root_meta, str(path): file_meta})
        adapter = FixtureMetadataAdapter(FixturePaths(self.root, (self.root, path)), access)
        result = reconcile_fixture([record(file_id, root_id, "v3.txt", width=16)], root=self.root,
                                   expected=[ExpectedEntry("", root_meta), ExpectedEntry("v3.txt", file_meta)],
                                   adapter=adapter)
        self.assertEqual(result.entries[1].metadata.identity, identity(file_id, 16))

    def test_missing_hard_link_record_rejected_even_when_link_count_is_known(self):
        with self.assertRaisesRegex(ReconciliationError, "Incomplete"):
            self.run_fixture(records=[entry for entry in self.records if entry.filename != "b.bin"])
        self.assertEqual(self.access.opened, [])

    def test_link_count_alone_does_not_establish_coverage(self):
        manifest = [entry for entry in self.manifest if entry.relative_path != "docs/b.bin"]
        records = [entry for entry in self.records if entry.filename != "b.bin"]
        with self.assertRaisesRegex(ReconciliationError, "hard-link coverage"):
            self.run_fixture(records=records, expected=manifest)

    def test_known_outside_link_is_reported_without_inventing_or_opening_names(self):
        manifest = [entry for entry in self.manifest if entry.relative_path != "docs/b.bin"]
        records = [entry for entry in self.records if entry.filename != "b.bin"]
        result = self.run_fixture(records=records, expected=manifest, outside_link_counts={identity(3): 1})
        self.assertEqual(result.logical_size, 7)
        self.assertEqual(result.hard_link_paths, 0)
        self.assertEqual(result.outside_scope_links, ((identity(3), 1),))
        self.assertFalse(any(path.endswith("b.bin") for path in self.access.opened))

    def test_outside_record_cannot_be_attached_to_an_unknown_parent(self):
        with self.assertRaisesRegex(ReconciliationError, "Missing parent"):
            self.run_fixture(records=self.records + [record(3, 99, "outside.txt")])
        self.assertEqual(self.access.opened, [])

    def test_inconsistent_link_counts_and_sizes_across_one_identity(self):
        for field, value in (("link_count", 3), ("logical_size", 7)):
            with self.subTest(field=field):
                manifest = list(self.manifest)
                manifest[4] = replace(manifest[4], metadata=replace(manifest[4].metadata, **{field: value}))
                path = str(self.root / "docs" / "b.bin")
                self.access.metadata[path] = manifest[4].metadata
                with self.assertRaisesRegex(ReconciliationError, "Inconsistent metadata"):
                    self.run_fixture(expected=manifest)

    def test_invalid_outside_link_declarations(self):
        for declaration in ({identity(99): 1}, {identity(3): -1}, {identity(3): True}, {identity(3): 1}):
            with self.subTest(declaration=declaration), self.assertRaises(ReconciliationError):
                self.run_fixture(outside_link_counts=declaration)

    def test_duplicate_and_conflicting_records(self):
        for extra in (self.records[0], record(99, 2, "a.txt"), record(3, 2, "A.TXT"),
                      record(2, 4, "docs", directory=True)):
            with self.subTest(extra=extra), self.assertRaises(ReconciliationError):
                self.run_fixture(records=self.records + [extra])

    def test_conflicting_parent_identifiers(self):
        records = [replace(entry, parent_file_id=identity(4).file_id) if entry.filename == "a.txt" else entry
                   for entry in self.records]
        with self.assertRaisesRegex(ReconciliationError, "path reconstruction"):
            self.run_fixture(records=records)

    def test_missing_parent_and_file_as_parent(self):
        for parent in (99, 5):
            records = [replace(entry, parent_file_id=identity(parent).file_id) if entry.filename == "a.txt" else entry
                       for entry in self.records]
            with self.subTest(parent=parent), self.assertRaisesRegex(ReconciliationError, "Missing parent"):
                self.run_fixture(records=records)

    def test_parent_cycles(self):
        for records in ([record(2, 2, "docs", directory=True)],
                        [record(2, 4, "docs", directory=True), record(4, 2, "empty", directory=True)]):
            with self.subTest(records=records), self.assertRaisesRegex(ReconciliationError, "cycle"):
                self.run_fixture(records=records)

    def test_scope_escape_invalid_names_and_reserved_aliases(self):
        for name in ("..", "../outside", "\\outside", "C:escape", "bad/child", "x.", "x ", "NUL", "", "x\x00"):
            with self.subTest(name=name), self.assertRaises(ReconciliationError):
                self.run_fixture(records=[replace(self.records[0], filename=name)])
        with self.assertRaisesRegex(ReconciliationError, "scope"):
            self.run_fixture(root=self.root.parent)
        with self.assertRaises(ReconciliationError):
            self.run_fixture(expected=[self.manifest[0], ExpectedEntry("../outside", snapshot(9))])

    def test_case_colliding_manifest_is_rejected(self):
        with self.assertRaisesRegex(ReconciliationError, "case-colliding"):
            self.run_fixture(expected=self.manifest + [ExpectedEntry("DOCS/A.TXT", self.manifest[3].metadata)])

    def test_renamed_or_deleted_entries_conflict_with_oracle(self):
        renamed = [replace(entry, filename="renamed") if entry.filename == "docs" else entry
                   for entry in self.records]
        for records in (renamed, self.records[1:]):
            with self.subTest(records=records), self.assertRaises(ReconciliationError):
                self.run_fixture(records=records)

    def test_disappearance_or_directory_rename_before_enrichment(self):
        for path in (self.root / "docs" / "a.txt", self.root / "docs"):
            with self.subTest(path=path):
                original = self.access.metadata.pop(str(path))
                with self.assertRaises(FileNotFoundError):
                    self.run_fixture()
                self.access.metadata[str(path)] = original
        self.assertEqual(len(self.access.closed), len(self.access.opened) - 2)

    def test_identity_change_after_discovery(self):
        path = str(self.root / "docs" / "a.txt")
        self.access.metadata[path] = replace(self.access.metadata[path], identity=identity(99))
        with self.assertRaises(IdentityMismatchError):
            self.run_fixture()
        self.assertEqual(self.access.opened, self.access.closed)

    def test_inaccessible_ancestor_stops_before_children(self):
        self.access.metadata[str(self.root / "docs")] = PermissionError("denied")
        with self.assertRaises(PermissionError):
            self.run_fixture()
        self.assertFalse(any(path.endswith("a.txt") for path in self.access.opened))

    def test_excluded_inaccessible_or_reparse_manifest_ancestor(self):
        for changed in (replace(self.manifest[1], excluded=True), replace(self.manifest[1], accessible=False),
                        replace(self.manifest[1], metadata=replace(self.manifest[1].metadata, file_attributes=0x410))):
            with self.subTest(changed=changed), self.assertRaises((ReconciliationError, MetadataError)):
                self.run_fixture(expected=[self.manifest[0], changed, *self.manifest[2:]])
        self.assertEqual(self.access.opened, [])

    def test_reparse_record_or_changed_live_ancestor(self):
        with self.assertRaisesRegex(ReconciliationError, "Reparse"):
            self.run_fixture(records=[replace(entry, file_attributes=0x410) if entry.filename == "docs" else entry
                                      for entry in self.records])
        path = str(self.root / "docs")
        self.access.metadata[path] = replace(self.access.metadata[path], file_attributes=0x410)
        with self.assertRaisesRegex(MetadataError, "Reparse"):
            self.run_fixture()
        self.assertFalse(any(path.endswith("a.txt") for path in self.access.opened))
        self.assertEqual(self.access.opened, self.access.closed)

    def test_malformed_or_changed_metadata(self):
        path = str(self.root / "docs" / "a.txt")
        for response in (None, replace(self.manifest[3].metadata, link_count=0),
                         replace(self.manifest[3].metadata, logical_size=9)):
            self.access.metadata[path] = response
            with self.subTest(response=response), self.assertRaises((MetadataError, ReconciliationError)):
                self.run_fixture()

    def test_root_or_parent_expectations_must_be_directories(self):
        for manifest in (self.manifest[1:], [replace(self.manifest[0], metadata=snapshot(1)), *self.manifest[1:]],
                         [self.manifest[0], replace(self.manifest[1], metadata=snapshot(2)), *self.manifest[2:]]):
            with self.subTest(manifest=manifest), self.assertRaises(ReconciliationError):
                self.run_fixture(expected=manifest)

    def test_mixed_volume_or_record_width_is_rejected(self):
        manifest = list(self.manifest)
        manifest[3] = replace(manifest[3], metadata=replace(manifest[3].metadata, identity=FileIdentity(999, identity(3).file_id)))
        with self.assertRaisesRegex(ReconciliationError, "Mixed volume"):
            self.run_fixture(expected=manifest)
        with self.assertRaisesRegex(ReconciliationError, "Malformed record"):
            self.run_fixture(records=[record(3, 2, "a.txt", width=16), *self.records[1:]])

    def test_unallowlisted_reconstructed_path_is_not_opened(self):
        paths = [self.root / entry.relative_path for entry in self.manifest
                 if entry.relative_path != "docs/a.txt"]
        self.adapter = FixtureMetadataAdapter(FixturePaths(self.root, paths), self.access)
        with self.assertRaisesRegex(MetadataError, "allowlisted"):
            self.run_fixture()
        self.assertNotIn(str(self.root / "docs" / "a.txt"), self.access.opened)

    def test_root_identity_cannot_be_reused_as_child(self):
        with self.assertRaisesRegex(ReconciliationError, "Root identity"):
            self.run_fixture(records=self.records + [record(1, 2, "alias")])

    def test_adapter_cannot_return_another_path(self):
        from core.experimental.metadata import EnrichedPath
        with patch.object(self.adapter, "enrich",
                          return_value=EnrichedPath(str(self.root.parent), self.manifest[0].metadata)):
            with self.assertRaisesRegex(ReconciliationError, "different path"):
                self.run_fixture()

    def test_empty_files_have_zero_logical_bytes(self):
        expected = [self.manifest[0], ExpectedEntry("empty.txt", snapshot(8))]
        path = self.root / "empty.txt"
        access = MapAccess({str(self.root): expected[0].metadata, str(path): expected[1].metadata})
        adapter = FixtureMetadataAdapter(FixturePaths(self.root, (self.root, path)), access)
        result = reconcile_fixture([record(8, 1, "empty.txt")], root=self.root, expected=expected, adapter=adapter)
        self.assertEqual(result.logical_size, 0)
        self.assertEqual(result.categories[0].file_count, 1)

    def test_cancellation_before_and_during_graph_or_enrichment(self):
        event = threading.Event()
        event.set()
        with self.assertRaises(MetadataCancelled):
            self.run_fixture(cancel_event=event)
        event.clear()

        def cancelling_records():
            yield self.records[0]
            event.set()
            yield self.records[1]

        with self.assertRaises(MetadataCancelled):
            self.run_fixture(records=cancelling_records(), cancel_event=event)
        self.assertEqual(self.access.opened, [])
        event.clear()
        query = self.access.query

        def cancel_after_query(*args):
            result = query(*args)
            event.set()
            return result

        with patch.object(self.access, "query", side_effect=cancel_after_query):
            with self.assertRaises(MetadataCancelled):
                self.run_fixture(cancel_event=event)
        self.assertEqual(self.access.opened, self.access.closed)


@unittest.skipUnless(os.name == "nt", "Windows fixture integration.")
class NativeReconciliationTests(unittest.TestCase):
    def test_bounded_hard_link_fixture_matches_recursive_accounting(self):
        from core.experimental.windows_metadata import WindowsFixtureAccess
        from core.scanner import scan_folder

        with tempfile.TemporaryDirectory(prefix="spacewise-reconcile-native-") as temporary:
            root = Path(temporary)
            (root / "docs").mkdir()
            (root / "empty").mkdir()
            first, second = root / "docs" / "one.txt", root / "docs" / "two.bin"
            first.write_bytes(b"fixture")
            try:
                os.link(first, second)
            except OSError as error:
                self.skipTest(f"Hard links unavailable: {error}")
            relative_paths = ("", "docs", "empty", "docs/one.txt", "docs/two.bin")
            paths = [root / relative for relative in relative_paths]
            scope = FixturePaths(root, paths)
            access = WindowsFixtureAccess(scope)
            expectations = []
            for relative, path in zip(relative_paths, paths):
                observed = path.stat()
                handle = access.open_metadata(str(path))
                try:
                    info = access.query(handle, 8)
                finally:
                    access.close(handle)
                # Names, identity, logical file size and link counts come from stat;
                # allocation/tag details are captured from the fixture provider.
                info = replace(info, identity=FileIdentity(observed.st_dev, observed.st_ino.to_bytes(8, "little")),
                               logical_size=observed.st_size, link_count=observed.st_nlink)
                expectations.append(ExpectedEntry(relative, info))
            by_path = {entry.relative_path: entry for entry in expectations}
            records = []
            for relative in relative_paths[1:]:
                parent, _, name = relative.rpartition("/")
                info = by_path[relative].metadata
                records.append(record(int.from_bytes(info.identity.file_id, "little"),
                                      int.from_bytes(by_path[parent].metadata.identity.file_id, "little"), name,
                                      directory=info.is_directory))
            result = reconcile_fixture(records, root=root, expected=expectations,
                                       adapter=FixtureMetadataAdapter(scope, access))
            standard = scan_folder(root)
            self.assertEqual(set(result.files), set(standard.files))
            self.assertEqual(result.logical_size, standard.total_size)
            self.assertEqual(result.hard_link_paths, standard.hard_link_paths)
            self.assertEqual(result.categories, standard.categories)
            self.assertEqual(result.subfolders, standard.subfolders)
            self.assertEqual(result.largest_files, standard.largest_files)
            self.assertEqual(access._handles, set())


if __name__ == "__main__":
    unittest.main()
