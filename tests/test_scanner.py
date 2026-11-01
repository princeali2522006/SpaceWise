import itertools
import os
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from core.scanner import (
    DriveUsage,
    ScanCancelledError,
    ScanProgress,
    _is_reparse_stat,
    scan_folder,
    scan_folders,
)


class ScanFolderTests(unittest.TestCase):
    def test_invalid_root_coverage_and_final_progress(self) -> None:
        for scenario in ("missing", "inaccessible", "reparse", "mixed"):
            with self.subTest(scenario=scenario), tempfile.TemporaryDirectory() as temporary:
                base = Path(temporary)
                missing = base / "missing"
                blocked = base / "blocked"
                linked = base / "linked"
                valid = base / "valid"
                for folder in (blocked, linked, valid):
                    folder.mkdir()
                (valid / "notes.txt").write_bytes(b"visible")
                (linked / "excluded.txt").write_bytes(b"excluded")
                linked_identity = linked.stat().st_ino
                original_lstat = os.lstat

                def lstat(path, *args, **kwargs):
                    if os.path.basename(os.fspath(path)) == "blocked":
                        raise PermissionError("access denied")
                    return original_lstat(path, *args, **kwargs)

                roots = {
                    "missing": (missing, missing / "also-missing"),
                    "inaccessible": (blocked,),
                    "reparse": (linked,),
                    "mixed": (missing, blocked, linked, valid),
                }[scenario]
                messages: list[ScanProgress] = []
                with (
                    patch("core.scanner.os.lstat", side_effect=lstat),
                    patch(
                        "core.scanner._is_reparse_stat",
                        side_effect=lambda metadata: (
                            metadata.st_ino == linked_identity or _is_reparse_stat(metadata)
                        ),
                    ),
                ):
                    result = scan_folders(
                        roots,
                        scan_scope="Scan My Files",
                        strict_roots=False,
                        progress_callback=messages.append,
                    )

                mixed = scenario == "mixed"
                expected_inaccessible = {"missing": 2, "inaccessible": 1, "reparse": 0, "mixed": 2}[scenario]
                self.assertEqual(result.inaccessible_items, expected_inaccessible)
                self.assertEqual(result.inaccessible_directories, expected_inaccessible)
                self.assertEqual(result.skipped_directories, int(scenario in ("reparse", "mixed")))
                self.assertEqual(result.skipped_files, 0)
                self.assertEqual(result.hard_link_paths, 0)
                self.assertEqual(result.scan_roots, (str(valid),) if mixed else ())
                self.assertEqual(result.requested_roots, tuple(map(str, roots)))
                self.assertEqual(result.total_size, 7 if mixed else 0)
                self.assertEqual([file.path for file in result.files], [str(valid / "notes.txt")] if mixed else [])
                self.assertEqual(result.subfolders, ())
                self.assertEqual(result.subfolder_count, 0)
                if mixed:
                    self.assertEqual([(item.name, item.size, item.file_count) for item in result.categories], [("Documents", 7, 1)])
                    self.assertEqual(result.largest_files, result.files)
                else:
                    self.assertEqual(result.categories, ())
                    self.assertEqual(result.largest_files, ())
                self.assertGreaterEqual(len(messages), 2)
                self.assertEqual(messages[0].files_scanned, 0)
                self.assertEqual(messages[-1].files_scanned, int(mixed))
                self.assertEqual(messages[-1].current_directory, str(valid) if mixed else "")
                self.assertEqual(messages[-1].backend_label, result.scanner_backend)
                self.assertGreaterEqual(messages[-1].elapsed_seconds, messages[0].elapsed_seconds)

    def test_strict_invalid_roots_still_raise(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            with self.assertRaisesRegex(OSError, "Cannot access the selected folder"):
                scan_folder(root / "missing")
            with patch("core.scanner.os.lstat", side_effect=PermissionError("access denied")):
                with self.assertRaisesRegex(OSError, "Cannot access the selected folder"):
                    scan_folder(root)
            with patch("core.scanner._is_reparse_stat", return_value=True):
                with self.assertRaisesRegex(OSError, "link or junction"):
                    scan_folder(root)
            regular_file = root / "file.txt"
            regular_file.write_bytes(b"sample")
            with self.assertRaises(NotADirectoryError):
                scan_folder(regular_file)

    def test_totals_categories_and_immediate_subfolders(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            (root / "zeta" / "nested").mkdir(parents=True)
            (root / "alpha").mkdir()
            (root / "empty").mkdir()
            (root / "root.txt").write_bytes(b"")
            (root / "zeta" / "video.mp4").write_bytes(b"v" * 10)
            (root / "zeta" / "nested" / "clip.mkv").write_bytes(b"c" * 20)
            (root / "alpha" / "notes.txt").write_bytes(b"n" * 2)

            result = scan_folder(root)

            self.assertEqual(result.total_size, 32)
            self.assertEqual(len(result.files), 4)
            self.assertEqual(
                {item.name: (item.size, item.file_count) for item in result.categories},
                {"Documents": (2, 2), "Videos": (30, 2)},
            )
            self.assertEqual(
                [(folder.name, folder.size, folder.file_count) for folder in result.subfolders],
                [("zeta", 30, 2), ("alpha", 2, 1), ("empty", 0, 0)],
            )
            self.assertEqual(
                [(file.name, file.size) for file in result.largest_files],
                [("clip.mkv", 20), ("video.mp4", 10), ("notes.txt", 2), ("root.txt", 0)],
            )
            videos = next(item for item in result.categories if item.name == "Videos")
            self.assertEqual(
                [(file.name, file.size) for file in videos.largest_files],
                [("clip.mkv", 20), ("video.mp4", 10)],
            )

    def test_only_largest_ten_immediate_subfolders_are_retained(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            for index in range(12):
                folder = root / f"folder-{index:02}"
                folder.mkdir()
                (folder / "value.bin").write_bytes(b"x" * index)

            result = scan_folder(root)

        self.assertEqual(result.subfolder_count, 12)
        self.assertEqual(len(result.subfolders), 10)
        self.assertEqual([folder.name for folder in result.subfolders[:3]], [
            "folder-11",
            "folder-10",
            "folder-09",
        ])

    def test_empty_folder_has_zero_totals_and_no_categories(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            result = scan_folder(temporary_directory)

        self.assertEqual(result.total_size, 0)
        self.assertEqual(result.categories, ())
        self.assertEqual(result.subfolders, ())
        self.assertEqual(result.largest_files, ())

    def test_hidden_and_nested_files_are_counted_but_empty_folders_add_no_files(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            (root / "nested" / "deeper").mkdir(parents=True)
            (root / "empty").mkdir()
            (root / ".hidden").write_bytes(b"h")
            (root / "nested" / "deeper" / "value.txt").write_bytes(b"nested")

            result = scan_folder(root)

        self.assertEqual(len(result.files), 2)
        self.assertEqual(result.total_size, 7)
        self.assertEqual(
            {folder.name: folder.file_count for folder in result.subfolders},
            {"nested": 1, "empty": 0},
        )

    def test_directory_symlinks_are_not_counted_or_traversed(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory) / "root"
            target = Path(temporary_directory) / "target"
            root.mkdir()
            target.mkdir()
            (target / "outside.txt").write_bytes(b"outside")
            link = root / "linked"
            try:
                link.symlink_to(target, target_is_directory=True)
            except (OSError, NotImplementedError) as error:
                self.skipTest(f"Directory symlink creation unavailable: {error}")

            result = scan_folder(root)

        self.assertEqual(result.files, ())
        self.assertEqual(result.subfolders, ())

    def test_file_symlink_is_not_counted_or_followed(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory) / "root"
            target = Path(temporary_directory) / "outside.txt"
            root.mkdir()
            target.write_bytes(b"outside")
            link = root / "linked.txt"
            try:
                link.symlink_to(target)
            except (OSError, NotImplementedError) as error:
                self.skipTest(f"File symlink creation unavailable: {error}")

            result = scan_folder(root)

        self.assertEqual(result.files, ())
        self.assertEqual(result.total_size, 0)
        self.assertEqual(result.skipped_files, 1)

    def test_reparse_files_and_directories_are_not_counted_or_followed(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            linked_file = root / "linked-file.bin"
            linked_file.write_bytes(b"target")
            linked_directory = root / "linked-directory"
            linked_directory.mkdir()
            (linked_directory / "hidden.bin").write_bytes(b"hidden")
            linked_identities = {linked_file.stat().st_ino, linked_directory.stat().st_ino}
            with patch(
                "core.scanner._is_reparse_stat",
                side_effect=lambda file_stat: (
                    file_stat.st_ino in linked_identities
                    or _is_reparse_stat(file_stat)
                ),
            ):
                result = scan_folder(root)

        self.assertEqual(result.files, ())
        self.assertEqual(result.total_size, 0)
        self.assertEqual(result.skipped_files, 1)
        self.assertEqual(result.skipped_directories, 1)

    def test_overlapping_roots_are_scanned_once_and_progress_is_reported(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            child = root / "Documents"
            child.mkdir()
            (child / "report.txt").write_bytes(b"report")
            messages: list[ScanProgress] = []

            result = scan_folders(
                (root, child),
                scan_scope="Scan My Files",
                progress_callback=messages.append,
            )

        self.assertEqual(result.scan_scope, "Scan My Files")
        self.assertEqual(len(result.scan_roots), 2)
        self.assertEqual(len(result.files), 1)
        self.assertEqual(result.total_size, 6)
        self.assertTrue(messages)
        self.assertEqual(messages[-1].files_scanned, len(result.files))
        self.assertGreaterEqual(messages[-1].elapsed_seconds, 0)
        self.assertFalse(any(hasattr(message, "path") for message in messages))
        self.assertTrue(messages[-1].current_directory.startswith(str(root)))

    def test_progress_updates_are_throttled_and_include_current_directory(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            (root / "first").mkdir()
            (root / "second").mkdir()
            for index in range(300):
                (root / ("first" if index % 2 else "second") / f"{index}.bin").write_bytes(b"x")
            messages: list[ScanProgress] = []
            clock = itertools.count()

            with patch("core.scanner.time.monotonic", side_effect=lambda: next(clock) / 100):
                result = scan_folder(root, progress_callback=messages.append)

        self.assertEqual(messages[-1].files_scanned, 300)
        self.assertTrue(messages[-1].current_directory)
        self.assertLess(len(messages), 20)
        self.assertEqual(len(result.files), 300)

    def test_subfolder_accounting_preserves_overlapping_root_order(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            child = root / "Documents"
            nested = child / "nested"
            nested.mkdir(parents=True)
            (root / "root.bin").write_bytes(b"r")
            (child / "direct.txt").write_bytes(b"dd")
            (nested / "deep.txt").write_bytes(b"nnn")
            for roots, expected in (
                ((root, child), {"Documents": (5, 2)}),
                ((child, root), {"nested": (3, 1), "Documents": (0, 0)}),
            ):
                with self.subTest(roots=roots):
                    result = scan_folders(roots, scan_scope="Scan My Files")
                    self.assertEqual(len(result.files), 3)
                    self.assertEqual(result.total_size, 6)
                    self.assertEqual(result.scan_roots, tuple(map(str, roots)))
                    self.assertEqual({folder.name: (folder.size, folder.file_count)
                                      for folder in result.subfolders}, expected)

    def test_disjoint_roots_keep_same_named_subfolder_totals_separate(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            roots = tuple(Path(temporary) / name for name in ("first", "second"))
            for size, root in enumerate(roots, 1):
                nested = root / "shared" / "deeper"
                nested.mkdir(parents=True)
                (nested / "notes.txt").write_bytes(b"x" * size)
                (root / "root.bin").write_bytes(b"rrr")
            result = scan_folders(roots, scan_scope="Scan My Files")
            self.assertEqual(len(result.files), 4)
            self.assertEqual(result.total_size, 9)
            self.assertEqual({folder.path: (folder.size, folder.file_count)
                              for folder in result.subfolders}, {
                                  os.path.normcase(str(root / "shared")): (size, 1)
                                  for size, root in enumerate(roots, 1)
                              })

    def test_hard_link_paths_are_counted_logically_and_reported_separately(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            original = root / "original.bin"
            linked = root / "linked.bin"
            original.write_bytes(b"same content")
            try:
                os.link(original, linked)
            except OSError as error:
                self.skipTest(f"Hard-link creation unavailable: {error}")

            result = scan_folder(root)

        self.assertEqual(len(result.files), 2)
        self.assertEqual(result.total_size, 2 * len(b"same content"))
        self.assertEqual(result.hard_link_paths, 1)

    def test_scan_does_not_change_scanned_file_contents_or_metadata(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            source = root / "read-only-check.txt"
            source.write_bytes(b"unchanged")
            contents_before = source.read_bytes()
            metadata_before = source.stat()

            result = scan_folder(root)

            metadata_after = source.stat()
            contents_after = source.read_bytes()

        self.assertEqual(result.total_size, len(contents_before))
        self.assertEqual(contents_after, contents_before)
        self.assertEqual(metadata_after.st_mtime_ns, metadata_before.st_mtime_ns)
        self.assertEqual(metadata_after.st_size, metadata_before.st_size)

    def test_access_denied_directory_is_reported_and_other_files_are_counted(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            (root / "visible.txt").write_bytes(b"visible")
            blocked = root / "blocked"
            blocked.mkdir()
            (blocked / "hidden.txt").write_bytes(b"hidden")
            original_scandir = os.scandir

            def scandir(path):
                if os.path.basename(os.fspath(path)).casefold() == "blocked":
                    raise PermissionError("access denied")
                return original_scandir(path)

            with patch("core.scanner.os.scandir", side_effect=scandir):
                result = scan_folder(root)

        self.assertEqual([file.name for file in result.files], ["visible.txt"])
        self.assertEqual(result.inaccessible_directories, 1)
        self.assertEqual(result.inaccessible_items, 1)

    def test_drive_metadata_is_separate_from_scanned_file_size(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            (root / "small.bin").write_bytes(b"123")
            usage = DriveUsage(total=1000, used=700, free=300)

            result = scan_folders(
                (root,),
                scan_scope="Drive scan: Test",
                drive_usage=usage,
                stay_on_volume=True,
            )

        self.assertEqual(result.total_size, 3)
        self.assertEqual(result.drive_usage, usage)
        self.assertEqual(result.display_scope, "Drive scan: Test")

    def test_cancelled_scan_raises_without_returning_partial_results(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            cancel_event = threading.Event()
            cancel_event.set()

            with self.assertRaises(ScanCancelledError):
                scan_folder(temporary_directory, cancel_event=cancel_event)

    def test_progress_callback_cancellation_is_cooperative(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            cancel_event = threading.Event()

            def cancel_after_initial_update(_progress: ScanProgress) -> None:
                cancel_event.set()

            with self.assertRaises(ScanCancelledError):
                scan_folder(
                    temporary_directory,
                    progress_callback=cancel_after_initial_update,
                    cancel_event=cancel_event,
                )

    def test_missing_user_folder_is_reported_as_incomplete_without_losing_accessible_roots(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            (root / "visible.txt").write_text("visible", encoding="utf-8")
            missing = root / "not-created"

            result = scan_folders(
                (root, missing),
                scan_scope="Scan My Files",
                strict_roots=False,
            )

        self.assertEqual(len(result.files), 1)
        self.assertEqual(result.inaccessible_directories, 1)
        self.assertEqual(result.inaccessible_items, 1)


if __name__ == "__main__":
    unittest.main()
