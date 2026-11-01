"""End-to-end fixture parity, explicit failures, and benchmark boundaries."""

from dataclasses import replace
import io
import os
from pathlib import Path
import struct
import threading
import unittest
from unittest.mock import patch

from benchmarks.experimental_comparison import (
    _ReplayAdapter, benchmark_case, compare_results, generated_case, process_case, run_comparison,
)
from core.experimental.metadata import IdentityMismatchError, MetadataCancelled, MetadataError
from core.experimental.reconciliation import ReconciliationError
from core.experimental.usn_parser import UsnParseError
from core.scanner import ScanCancelledError, _is_reparse_stat, scan_folder, scan_folders


@unittest.skipUnless(os.name == "nt", "Native Windows fixture comparisons.")
class ExperimentalComparisonTests(unittest.TestCase):
    def test_complete_parity_across_v2_v3_and_all_layouts(self):
        for width in (8, 16):
            for structure in ("shallow", "deep", "wide"):
                with self.subTest(width=width, structure=structure), generated_case(12, structure, width) as case:
                    result = run_comparison(case)
                    self.assertEqual(len(result.experimental.files), 13)
                    self.assertEqual(result.experimental.logical_size, sum(range(12)) + 1)
                    self.assertEqual(result.experimental.hard_link_paths, 1)
                    self.assertEqual(result.reference.scan_roots, (str(case.root),))
                    self.assertEqual(result.reference.scanner_backend, "Standard scan")
                    self.assertEqual(result.reference.inaccessible_items, 0)
                    self.assertEqual(result.reference.skipped_files, 0)
                    self.assertEqual(result.reference.skipped_directories, 0)
                    self.assertEqual(case.adapter.access._handles, set())
                    directories = {Path(entry.path).relative_to(case.root).as_posix()
                                   for entry in result.experimental.entries if entry.metadata.is_directory}
                    self.assertIn("empty", directories)
                    self.assertIn("empty/nested", directories)

    def test_corrupted_reference_fields_are_rejected(self):
        with generated_case(6) as case:
            result = run_comparison(case)
            for reference in (replace(result.reference, scanned_size=999),
                              replace(result.reference, categories=()),
                              replace(result.reference, files=result.reference.files[:-1]),
                              replace(result.reference, subfolders=()),
                              replace(result.reference, hard_link_paths=999),
                              replace(result.reference, scan_roots=()),
                              replace(result.reference, skipped_directories=1)):
                with self.subTest(reference=reference), self.assertRaises(ReconciliationError):
                    compare_results(case, result.experimental, reference)

    def test_inaccessible_ancestor_aborts_experiment_reference_reports_partial(self):
        with generated_case(6) as case:
            blocked = case.root / next(path for path in case.oracle.directories if path.startswith("folder-"))
            original_open = case.adapter.access.open_metadata

            def denied(path):
                if Path(path) == blocked:
                    raise PermissionError("controlled inaccessible ancestor")
                return original_open(path)

            with patch.object(case.adapter.access, "open_metadata", side_effect=denied):
                with self.assertRaises(PermissionError):
                    run_comparison(case)
            self.assertEqual(case.adapter.access._handles, set())
            original_scandir = os.scandir

            def scandir(path):
                if os.fspath(path).endswith(blocked.name):
                    raise PermissionError("controlled inaccessible ancestor")
                return original_scandir(path)

            with patch("core.scanner.os.scandir", side_effect=scandir):
                reference = scan_folder(case.root)
            self.assertEqual(reference.inaccessible_directories, 1)
            self.assertEqual(reference.inaccessible_items, 1)
            self.assertFalse(any(Path(file.path).parent == blocked for file in reference.files))

    def test_file_disappears_after_discovery(self):
        with generated_case(6) as case:
            target = case.root / next(path for path, (size, _) in case.oracle.files.items() if size == 2)

            def mutation(stage):
                if stage == "after_parse":
                    target.unlink()  # Generated fixture only.

            with self.assertRaises(FileNotFoundError):
                run_comparison(case, hook=mutation)
            self.assertEqual(case.adapter.access._handles, set())

    def test_directory_renamed_before_metadata(self):
        with generated_case(6) as case:
            directory = case.root / "folder-000"

            def mutation(stage):
                if stage == "after_parse":
                    directory.rename(case.root / "renamed-directory")

            with self.assertRaises(FileNotFoundError):
                run_comparison(case, hook=mutation)
            self.assertEqual(case.adapter.access._handles, set())

    def test_file_identity_replaced_between_stages(self):
        with generated_case(6) as case:
            target = case.root / next(path for path, (size, _) in case.oracle.files.items() if size == 2)

            def mutation(stage):
                if stage == "after_parse":
                    replacement = case.root / "replacement.tmp"
                    replacement.write_bytes(b"xx")
                    os.replace(replacement, target)

            with self.assertRaises(IdentityMismatchError):
                run_comparison(case, hook=mutation)
            self.assertEqual(case.adapter.access._handles, set())

    def test_hard_links_added_or_removed_between_stages(self):
        for operation in ("add", "remove"):
            for stage in ("after_parse", "after_metadata"):
                with self.subTest(operation=operation, stage=stage), generated_case(6) as case:
                    def mutation(current):
                        if current == stage:
                            if operation == "add":
                                os.link(case.root / "hard-copy.txt", case.root / "added-link.bin")
                            else:
                                (case.root / "hard-copy.txt").unlink()

                    with self.assertRaises((ReconciliationError, FileNotFoundError)):
                        run_comparison(case, hook=mutation)
                    self.assertEqual(case.adapter.access._handles, set())

    def test_reparse_substitution_rejected_and_reference_exclusion_counted(self):
        with generated_case(6) as case:
            blocked = case.root / "folder-000"
            blocked_id = blocked.stat().st_ino
            original_query = case.adapter.access.query

            def reparse(handle, width):
                metadata = original_query(handle, width)
                if int.from_bytes(metadata.identity.file_id, "little") == blocked_id:
                    return replace(metadata, file_attributes=0x410, reparse_tag=0xa0000003)
                return metadata

            with patch.object(case.adapter.access, "query", side_effect=reparse):
                with self.assertRaisesRegex(MetadataError, "Reparse"):
                    run_comparison(case)
            with patch("core.scanner._is_reparse_stat", side_effect=lambda info:
                       info.st_ino == blocked_id or _is_reparse_stat(info)):
                reference = scan_folder(case.root)
            self.assertEqual(reference.skipped_directories, 1)
            self.assertFalse(any(Path(file.path).parent == blocked for file in reference.files))
            self.assertEqual(case.adapter.access._handles, set())

    def test_missing_root_rejected_reference_nonstrict_counters_preserved(self):
        with generated_case(6) as case:
            case.root.rename(case.root.with_name("moved-fixture"))
            with self.assertRaises(OSError):
                run_comparison(case)
            with self.assertRaises(OSError):
                scan_folder(case.root)
            result = scan_folders((case.root,), scan_scope="Scan My Files", strict_roots=False)
            self.assertEqual(result.scan_roots, ())
            self.assertEqual(result.requested_roots, (str(case.root),))
            self.assertEqual(result.files, ())
            self.assertEqual(result.inaccessible_directories, 1)
            self.assertEqual(result.inaccessible_items, 1)

    def test_reparse_root_rejected_in_both_paths(self):
        with generated_case(6) as case:
            root_id = case.root.stat().st_ino
            original_query = case.adapter.access.query

            def reparse(handle, width):
                metadata = original_query(handle, width)
                if int.from_bytes(metadata.identity.file_id, "little") == root_id:
                    return replace(metadata, file_attributes=0x410, reparse_tag=0xa0000003)
                return metadata

            with patch.object(case.adapter.access, "query", side_effect=reparse):
                with self.assertRaises(MetadataError):
                    process_case(case)
            with patch("core.scanner._is_reparse_stat", side_effect=lambda info:
                       info.st_ino == root_id or _is_reparse_stat(info)):
                with self.assertRaises(OSError):
                    scan_folder(case.root)
                reference = scan_folders((case.root,), scan_scope="Scan My Files", strict_roots=False)
            self.assertEqual(reference.skipped_directories, 1)
            self.assertEqual(reference.scan_roots, ())
            self.assertEqual(case.adapter.access._handles, set())

    def test_incomplete_duplicate_conflicting_and_malformed_pages(self):
        with generated_case(6) as case:
            first_length = struct.unpack_from("<I", case.buffer, 8)[0]
            first = case.buffer[8:8 + first_length]
            conflicting = bytearray(case.buffer)
            conflicting[16:24] = b"\xff" * 8  # First record's identity, preserving structure.
            for buffer in (case.buffer[:8], case.buffer + first, bytes(conflicting), case.buffer[:-1]):
                with self.subTest(length=len(buffer)), self.assertRaises((ReconciliationError, UsnParseError)):
                    run_comparison(replace(case, buffer=buffer))
                self.assertEqual(case.adapter.access._handles, set())

    def test_cancellation_at_all_stage_boundaries(self):
        for stage in ("before_parse", "after_parse", "after_metadata", "after_reconcile", "before_compare"):
            with self.subTest(stage=stage), generated_case(6) as case:
                event = threading.Event()

                def cancel(current):
                    if current == stage:
                        event.set()

                with self.assertRaises(MetadataCancelled):
                    run_comparison(case, cancel_event=event, hook=cancel)
                self.assertEqual(case.adapter.access._handles, set())

    def test_cancellation_during_parser_call_observed_on_return(self):
        from benchmarks import experimental_comparison as module
        with generated_case(6) as case:
            event = threading.Event()
            original = module.parse_enumeration_buffer

            def parse(data):
                result = original(data)
                event.set()
                return result

            with patch.object(module, "parse_enumeration_buffer", side_effect=parse):
                with self.assertRaises(MetadataCancelled):
                    run_comparison(case, cancel_event=event)
            self.assertEqual(case.adapter.access._handles, set())

    def test_cancellation_during_native_query_closes_handle(self):
        with generated_case(6) as case:
            event = threading.Event()
            query = case.adapter.access.query

            def cancel(*args):
                result = query(*args)
                event.set()
                return result

            with patch.object(case.adapter.access, "query", side_effect=cancel):
                with self.assertRaises(MetadataCancelled):
                    run_comparison(case, cancel_event=event)
            self.assertEqual(case.adapter.access._handles, set())

    def test_cancellation_during_reconciliation_replay(self):
        with generated_case(6) as case:
            event = threading.Event()
            original = _ReplayAdapter.enrich

            def cancel(adapter, *args, **kwargs):
                result = original(adapter, *args, **kwargs)
                event.set()
                return result

            with patch.object(_ReplayAdapter, "enrich", new=cancel):
                with self.assertRaises(MetadataCancelled):
                    run_comparison(case, cancel_event=event)
            self.assertEqual(case.adapter.access._handles, set())

    def test_reference_cancellation_remains_explicit(self):
        from benchmarks import experimental_comparison as module
        with generated_case(6) as case:
            event = threading.Event()

            def recursive(root, **kwargs):
                return scan_folder(root, progress_callback=lambda _: event.set(), **kwargs)

            with patch.object(module, "scan_folder", side_effect=recursive):
                with self.assertRaises(ScanCancelledError):
                    run_comparison(case, cancel_event=event)
            self.assertEqual(case.adapter.access._handles, set())

    def test_mutations_after_capture_cannot_pass_final_comparison(self):
        for operation in ("delete", "rename", "replace"):
            with self.subTest(operation=operation), generated_case(6) as case:
                target = case.root / next(path for path, (size, _) in case.oracle.files.items() if size == 2)

                def mutation(stage):
                    if stage == "before_compare":
                        if operation == "delete":
                            target.unlink()
                        elif operation == "rename":
                            target.parent.rename(case.root / "renamed-after-capture")
                        else:
                            replacement = case.root / "replacement.tmp"
                            replacement.write_bytes(b"xx")
                            os.replace(replacement, target)

                with self.assertRaises((OSError, IdentityMismatchError, ReconciliationError)):
                    run_comparison(case, hook=mutation)
                self.assertEqual(case.adapter.access._handles, set())

    def test_timings_repeat_and_reconciliation_has_no_native_queries(self):
        with generated_case(6) as case:
            access = case.adapter.access
            query_count = []
            original = access.query

            def query(*args):
                query_count.append(args)
                return original(*args)

            at_metadata = []

            def boundary(stage):
                if stage == "after_metadata":
                    at_metadata.append(len(query_count))
                if stage == "after_reconcile":
                    self.assertEqual(len(query_count), at_metadata[-1])

            with patch.object(access, "query", side_effect=query):
                run = run_comparison(case, hook=boundary)
            self.assertEqual(len(query_count), len(case.expected))
            self.assertGreaterEqual(run.seconds["experimental_total"], sum(
                run.seconds[key] for key in ("synthetic_parse", "native_fixture_metadata", "reconcile_captured_metadata")))
            values = benchmark_case(case, 2)
            self.assertEqual(set(values), {"synthetic_parse", "native_fixture_metadata", "reconcile_captured_metadata",
                                           "experimental_total", "recursive_scan"})
            self.assertTrue(all(len(samples) == 2 and min(samples) >= 0 for samples in values.values()))

    def test_invalid_benchmark_arguments_and_arbitrary_root_refused(self):
        from benchmarks.experimental_comparison import main
        for args in (("--root", "C:\\"), ("--repetitions", "0"), ("--counts", "1")):
            with self.subTest(args=args), patch("sys.argv", ["benchmark", *args]):
                with patch("sys.stderr", new=io.StringIO()), self.assertRaises(SystemExit) as error:
                    main()
                self.assertEqual(error.exception.code, 2)


if __name__ == "__main__":
    unittest.main()
