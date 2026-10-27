from dataclasses import replace
import io
from pathlib import Path
import tempfile
import tracemalloc
import unittest
from unittest.mock import patch

from benchmarks.scan_benchmark import (
    STRUCTURES, _make_fixture, _reject_volume_root, _scan, main, measure, validate_result,
)
from core.scanner import scan_folder


class ScanBenchmarkTests(unittest.TestCase):
    def test_fixture_manifest_matches_disk_and_scanner_for_all_structures(self):
        for structure in STRUCTURES:
            with self.subTest(structure=structure), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                expected = _make_fixture(root, 30, structure)
                files = {path.relative_to(root).as_posix(): path.stat().st_size
                         for path in root.rglob("*") if path.is_file()}
                directories = {path.relative_to(root).as_posix()
                               for path in root.rglob("*") if path.is_dir()}
                self.assertEqual(files, {path: size for path, (size, _) in expected.files.items()})
                self.assertEqual(directories, expected.directories)
                self.assertEqual(len(files), 30)
                self.assertEqual(sum(files.values()), sum(range(30)))
                self.assertEqual({Path(path).suffix for path in files},
                                 {".txt", ".mp4", ".jpg", ".py", ".zip", ".bin"})
                self.assertFalse(any((root / "empty").rglob("*.*")))
                if structure == "deep":
                    self.assertEqual(max(len(Path(path).parts) for path in directories), 24)
                if structure == "wide":
                    self.assertEqual(len(directories), 32)
                validate_result(root, expected, scan_folder(root))

    def test_empty_fixture(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            expected = _make_fixture(root, 0)
            self.assertEqual(expected.files, {})
            self.assertEqual(expected.directories, {"empty", "empty/nested"})
            validate_result(root, expected, scan_folder(root))

    def test_validation_rejects_corrupted_results(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            expected = _make_fixture(root, 30)
            result = scan_folder(root)
            mutations = {
                "missing": replace(result, files=result.files[1:]),
                "duplicate": replace(result, files=result.files + result.files[:1]),
                "size": replace(result, files=(replace(result.files[0], size=999), *result.files[1:])),
                "category": replace(result, files=(replace(result.files[0], category="wrong"), *result.files[1:])),
                "total": replace(result, scanned_size=result.total_size + 1),
                "categories": replace(result, categories=()),
                "largest": replace(result, largest_files=()),
                "category_largest": replace(result, categories=(replace(result.categories[0], largest_files=()), *result.categories[1:])),
                "subfolders": replace(result, subfolders=()),
                "directory_count": replace(result, subfolder_count=999),
                "coverage": replace(result, inaccessible_items=1),
            }
            for name, mutated in mutations.items():
                with self.subTest(name=name), self.assertRaisesRegex(ValueError, "Correctness mismatch"):
                    validate_result(root, expected, mutated)

    def test_measurement_repetitions_separate_tracing_from_timing(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            expected = _make_fixture(root, 6)
            result = scan_folder(root)
            tracing = []

            def scan(*args, **kwargs):
                tracing.append(tracemalloc.is_tracing())
                return result

            with patch("benchmarks.scan_benchmark.RecursiveScanner.scan", side_effect=scan):
                measurements = measure(root, 3, expected)
            self.assertEqual(tracing, [False] * 4 + [True] * 3)
            self.assertEqual(len(measurements.seconds), 3)
            self.assertEqual(len(measurements.python_peak_bytes), 3)
            self.assertFalse(tracemalloc.is_tracing())

    def test_tracing_stops_if_scan_fails(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            result = scan_folder(root)
            with patch("benchmarks.scan_benchmark.RecursiveScanner.scan",
                       side_effect=[result, result, OSError("scan failed")]):
                with self.assertRaisesRegex(OSError, "scan failed"):
                    measure(root, 1)
            self.assertFalse(tracemalloc.is_tracing())

    def test_changed_results_are_rejected_without_manifest(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            result = scan_folder(root)
            with patch("benchmarks.scan_benchmark.RecursiveScanner.scan",
                       side_effect=[result, replace(result, inaccessible_items=1)]):
                with self.assertRaisesRegex(ValueError, "changed between runs"):
                    measure(root, 1)

    def test_invalid_arguments_and_volume_root(self):
        with self.assertRaises(ValueError):
            _reject_volume_root(Path(Path.cwd().anchor))
        for arguments in (("--repetitions", "0"), ("--counts", "-1"),
                          ("--structures", "unknown")):
            with self.subTest(arguments=arguments), patch("sys.argv", ["benchmark", *arguments]):
                with patch("sys.stderr", new=io.StringIO()), self.assertRaises(SystemExit) as error:
                    main()
                self.assertEqual(error.exception.code, 2)
        with self.assertRaises(ValueError):
            measure(Path("."), 0)

    def test_readable_output_and_real_measurements(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            expected = _make_fixture(root, 6)
            output = io.StringIO()
            with patch("sys.stdout", output):
                _scan("small", root, 2, expected)
            for text in ("backend=Standard scan", "manifest verified", "median/min/max",
                         "Python_traced_peak_MiB", "files=6", "logical_bytes=15",
                         "inaccessible_items=0", "fixture_directories_excluding_root=6"):
                self.assertIn(text, output.getvalue())


if __name__ == "__main__":
    unittest.main()
