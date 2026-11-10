"""UI contracts, bounded synthetic layouts, and adversarial metadata checks."""

import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import tempfile
import time
from concurrent.futures import Future
from pathlib import Path
from threading import Event
import unittest
from unittest.mock import patch

from PySide6.QtCore import Qt, QEvent
from PySide6.QtGui import QHelpEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox, QStyleOptionViewItem, QTableView, QPushButton

from core.scanner import ScanResult, ScannedFile
from core.duplicates import DuplicateAnalysis, DuplicateGroup, DuplicateProgress, UnverifiedFile
from core.recommendations import CleanupRecommendations, FileReviewOpportunity
from core.history import ScanHistorySummary, ScanHistoryStats
from ui.components import PlainLabel, MessageBox, SafeItemDelegate, safe_tooltip
from ui.design import COLORS, STYLESHEET
from ui.explorer_page import ExplorerPage, _filter_file_rows
from ui.main_window import MainWindow
from ui.size_input import parse_large_threshold, format_large_threshold


def result_for(files):
    return ScanResult(root_path="C:/controlled-fixture", files=tuple(files), categories=(),
                      subfolders=(), subfolder_count=0, largest_files=(),
                      scanned_size=sum(file.size for file in files), elapsed_seconds=1,
                      inaccessible_items=0, inaccessible_directories=0, skipped_directories=0,
                      scan_scope="Selected folder", scan_roots=("C:/controlled-fixture",),
                      requested_roots=("C:/controlled-fixture",))


class RedesignTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="spacewise-ui-test-")
        self.addCleanup(self.temporary.cleanup)
        self.widgets = []

    def tearDown(self):
        for widget in self.widgets:
            widget.close()
            widget.deleteLater()
        self.app.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    def window(self):
        with patch("ui.main_window.discover_local_drives", return_value=()), patch(
            "ui.main_window.default_history_path", return_value=str(Path(self.temporary.name) / "unused.sqlite3")
        ):
            window = MainWindow()
        self.widgets.append(window)
        window._history_loaded = True
        return window

    def explorer(self):
        page = ExplorerPage()
        self.widgets.append(page)
        return page

    def wait_filter(self, page):
        deadline = time.monotonic() + 5
        while page._filter_future is not None:
            self.app.processEvents()
            if time.monotonic() > deadline:
                self.fail("Filter did not complete")
            time.sleep(.001)

    def test_shared_tokens_and_keyboard_navigation(self):
        window = self.window()
        self.assertEqual(window.styleSheet(), STYLESHEET)
        self.assertEqual(window.nav_buttons[0].text(), "Overview")
        for color in ("#F7F8FA", "#181B21", "#4865D9", "#EAF0FF"):
            self.assertIn(color, STYLESHEET)
        window.show()
        self.app.processEvents()
        QTest.keyClick(window, Qt.Key.Key_2, Qt.KeyboardModifier.AltModifier)
        self.app.processEvents()
        self.assertEqual(window.stack.currentIndex(), 1)
        self.assertTrue(window.nav_buttons[1].isChecked())
        self.assertEqual(len(window.pages), 6)  # Retain the existing Settings destination.
        for button in window.nav_buttons:
            self.assertFalse(button.icon().isNull())
            self.assertTrue(button.accessibleName())

    def test_untrusted_labels_and_tooltips_are_literal(self):
        attack = '<img src="https://example.invalid/pixel"> & <b>metadata</b>'
        label = PlainLabel(attack)
        self.widgets.append(label)
        self.assertEqual(label.text(), attack)
        self.assertEqual(label.textFormat(), Qt.TextFormat.PlainText)
        label.setToolTip(attack)
        self.assertNotIn('<img src=', label.toolTip())
        self.assertIn('&lt;img', label.toolTip())
        self.assertFalse(label.openExternalLinks())
        self.assertEqual(safe_tooltip("ordinary path"), "ordinary path")

    def test_dialogs_do_not_interpret_metadata_as_markup(self):
        seen = []
        def execute(box):
            seen.append((box.text(), box.textFormat(), box.defaultButton().text()))
            return QMessageBox.StandardButton.No
        with patch.object(QMessageBox, "exec", new=execute):
            MessageBox.question(None, "Remove saved scan", "<b>untrusted</b>")
            MessageBox.warning(None, "Unavailable", '<img src="file:///secret">')
        self.assertEqual(seen[0][1], Qt.TextFormat.PlainText)
        self.assertIn("No", seen[0][2])
        self.assertEqual(seen[1][1], Qt.TextFormat.PlainText)

    def test_table_tooltip_delegate_escapes_untrusted_model_text(self):
        page = self.explorer()
        file = ScannedFile('<img src="x">.txt', "C:/fixture/<b>name</b>.txt", 1, "Documents")
        page.set_result(result_for((file,)))
        self.wait_filter(page)
        index = page.table.model().index(0, 0)
        event = QHelpEvent(QEvent.Type.ToolTip, page.table.rect().center(), page.table.mapToGlobal(page.table.rect().center()))
        self.assertIsInstance(page.table.itemDelegate(), SafeItemDelegate)
        with patch("ui.components.QToolTip.showText") as show:
            page.table.itemDelegate().helpEvent(event, page.table, QStyleOptionViewItem(), index)
        rendered = show.call_args.args[1]
        self.assertNotIn('<img src=', rendered)
        self.assertIn('&lt;img', rendered)

    def test_size_filter_combines_with_existing_filename_category_filters(self):
        page = self.explorer()
        files = (ScannedFile("report.txt", "C:/fixture/report.txt", 1024**2, "Documents"),
                 ScannedFile("report-copy.txt", "C:/fixture/report-copy.txt", 2 * 1024**3, "Documents"),
                 ScannedFile("report.mp4", "C:/fixture/report.mp4", 3 * 1024**3, "Videos"))
        # Categories are normally supplied by ScanResult; populate explicitly for this fixture.
        page.set_result(result_for(files))
        page.filter_combo.addItems(("Documents", "Videos"))
        page.filter_combo.setCurrentText("Documents")
        page.search_input.setText("report")
        page.size_unit.setCurrentText("GB")
        page.size_input.setText("1.5")
        page._commit_size()
        self.wait_filter(page)
        self.assertEqual(page.file_model.rowCount(), 1)
        self.assertEqual(page.file_model.file_at(0).name, "report-copy.txt")
        self.assertIn("Filters:", page.filter_status.text())
        page._handle_search_return()
        self.assertIn("1 matching file", page.search_feedback_label.text())
        page.reset_filters()
        self.wait_filter(page)
        self.assertEqual(page.file_model.rowCount(), 3)
        self.assertEqual(page.minimum_size, 0)
        self.assertEqual(page.size_input.text(), "")

    def test_threshold_validation_preserves_last_valid_value(self):
        page = self.explorer()
        for text in ("0 MB", "-1 GB", "nan GB", "1e9 GB", "<b>1</b> GB", "1 GB && calc.exe", "100001 GB"):
            page.size_input.setText(text)
            page._commit_size()
            self.assertEqual(page.minimum_size, 0)
            self.assertEqual(page.size_input.text(), "")
        self.assertEqual(parse_large_threshold("1024 MB"), 1024**3)
        self.assertEqual(format_large_threshold(1024**3), "1 GB")
        with self.assertRaises(ValueError):
            parse_large_threshold("9" * 10000 + " GB")
        page.size_input.setText("1")
        page._commit_size()
        self.assertEqual(page.minimum_size, 1024**2)
        page.size_input.clear()
        page._commit_size()
        self.assertEqual(page.minimum_size, 0)

    def test_enter_while_filter_pending_reports_count_on_completion(self):
        page = self.explorer()
        future = Future()
        with patch("ui.explorer_page._FILTER_EXECUTOR.submit", return_value=future):
            page.set_result(result_for((ScannedFile("report.txt", "C:/fixture/report.txt", 1, "Documents"),)))
            page.search_input.setText("report")
            # A distinct current future prevents a cancelled superseded task from standing in for this one.
            future = Future()
            page._filter_future = future
            page._filter_future_generation = page._filter_generation
            page._handle_search_return()
            self.assertIn("Updating", page.search_feedback_label.text())
            future.set_result((0,))
            page._poll_filter()
        self.assertIn("1 matching file", page.search_feedback_label.text())

    def test_clearing_result_invalidates_pending_filter(self):
        page = self.explorer()
        future = Future()
        with patch("ui.explorer_page._FILTER_EXECUTOR.submit", return_value=future):
            page.set_result(result_for((ScannedFile("a", "C:/fixture/a", 1, "Other"),)))
            page.set_result(None)
        self.assertTrue(future.cancelled())
        self.assertEqual(page.file_model.rowCount(), 0)
        self.assertIsNone(page._filter_future)

    def test_filter_worker_remains_cancellable_and_folder_filter_is_explicit(self):
        files = (ScannedFile("one", "C:/fixture/one", 2 * 1024**2, "Other"),
                 ScannedFile("two", "C:/fixture/child/two", 2 * 1024**2, "Other"))
        event = Event(); event.set()
        self.assertIsNone(_filter_file_rows(files, (), "", "", False, 0, False, event, 1024**2))
        page = self.explorer(); page.set_result(result_for(files))
        page._filter_to_folder(files[0].path)
        self.wait_filter(page)
        self.assertEqual(page.file_model.rowCount(), 1)
        self.assertIn("folder:", page.filter_status.text())

    def test_file_reveal_uses_fixed_program_and_argument_array(self):
        page = self.explorer()
        file = ScannedFile("literal & name.txt", r"C:\fixture\literal & $(calc) name.txt", 1, "Other")
        import stat
        info = type("Info", (), {"st_mode": stat.S_IFREG})()
        with patch("ui.explorer_page.os.stat", return_value=info), patch(
            "ui.explorer_page.QProcess.startDetached", return_value=(True, 1)
        ) as start:
            page.show_in_windows_explorer(file)
        start.assert_called_once_with("explorer.exe", ["/select,", file.path])

    def test_cleanup_results_and_empty_details_at_minimum_size(self):
        window = self.window()
        window.stack.setCurrentWidget(window.cleanup)
        window.resize(900, 620); window.show(); self.app.processEvents()
        self.assertTrue(window.cleanup.detail_panel.isHidden())
        file = ScannedFile("large.bin", "C:/fixture/large.bin", 2 * 1024**3, "Other")
        window.cleanup.set_scan_result(result_for((file,)))
        window.cleanup.set_result(CleanupRecommendations((), (), (FileReviewOpportunity(file, 100),), 1, (), False))
        self.app.processEvents()
        self.assertGreaterEqual(window.cleanup.recommendation_table.viewport().height(), 96)
        self.assertTrue(window.cleanup.detail_panel.isHidden())
        window.cleanup.details_toggle.click(); self.app.processEvents()
        self.assertFalse(window.cleanup.detail_panel.isHidden())
        self.assertTrue(window.cleanup.copy_path_button.isEnabled())
        window.cleanup.set_scan_result(None)
        self.assertTrue(window.cleanup.detail_panel.isHidden())
        self.assertFalse(window.cleanup.details_toggle.isEnabled())

    def test_duplicate_progress_does_not_show_stale_selection(self):
        window = self.window()
        group = DuplicateGroup(4, "a"*64, ("C:/fixture/a", "C:/fixture/b"), 2)
        window.duplicates.set_result(DuplicateAnalysis((group,), (), 2, 2, 4))
        window.duplicates.set_analyzing()
        window.duplicates.set_progress(DuplicateProgress(1, 2, 9.2, stage="verifying SHA-256"))
        self.assertTrue(window.duplicates.splitter.isHidden())
        self.assertNotIn("Selected:", window.duplicates.detail_title.text())
        self.assertIn("9.2 s", window.duplicates.progress_details.text())
        self.assertTrue(window.duplicates.activity_panel.elapsed_label.isHidden())
        window.duplicates.set_cancelled("Controlled cancellation")
        self.assertTrue(window.duplicates.diagnostics_toggle.isChecked())

    def test_large_explorer_stays_model_backed(self):
        page = self.explorer()
        files = tuple(ScannedFile(f"file-{i}.bin", f"C:/fixture/{i}.bin", i, "Other") for i in range(50000))
        page.set_result(result_for(files)); self.wait_filter(page)
        self.assertEqual(page.table.model().rowCount(), 50000)
        self.assertIsNone(page.table.indexWidget(page.table.model().index(0, 0)))
        self.assertLess(len(page.findChildren(QPushButton)), 15)

    def test_destroying_resized_cleanup_cancels_deferred_geometry_callback(self):
        from ui.cleanup_page import CleanupPage
        import sys
        page = CleanupPage()
        page.resize(900, 620)
        page.show()
        page.deleteLater()
        errors = []
        with patch.object(sys, "excepthook", side_effect=lambda *args: errors.append(args)):
            self.app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
            self.app.processEvents()
        self.assertEqual(errors, [])

    def test_cleanup_signal_preserves_multi_gigabyte_threshold(self):
        from ui.cleanup_page import CleanupPage
        page = CleanupPage()
        self.widgets.append(page)
        received = []
        page.analyze_requested.connect(lambda age, size: received.append((age, size)))
        page._set_large_threshold(100000 * 1024**3)
        page._request_analysis()
        self.assertEqual(received, [(90, 100000 * 1024**3)])

    def test_overview_cards_reflow_after_viewport_resize(self):
        window = self.window()
        window.dashboard.set_result(result_for(()))
        window.resize(1180, 760); window.show()
        for _ in range(5):
            self.app.processEvents()
        grid = window.dashboard.results_area.layout()
        self.assertEqual(grid.getItemPosition(grid.indexOf(window.dashboard.largest_card))[:2], (0, 1))
        window.resize(900, 620)
        for _ in range(5):
            self.app.processEvents()
        self.assertEqual(grid.getItemPosition(grid.indexOf(window.dashboard.largest_card))[:2], (1, 0))


if __name__ == "__main__":
    unittest.main()
