"""Final correction contracts: real controls, truthful selection, scrolling, updates."""

import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from PySide6.QtCore import Qt, QEvent, QPoint, QPointF
from PySide6.QtGui import QWheelEvent, QImage, QPainter
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QScrollArea, QHeaderView

from core.scanner import ScanResult, ScannedFile, CategorySummary
from core.duplicates import DuplicateAnalysis, DuplicateGroup, DuplicateProgress, UnverifiedFile
from core.recommendations import CleanupRecommendations, FileReviewOpportunity
from ui.main_window import MainWindow
from ui.components import SelectionCombo
from ui.design import CATEGORY_COLORS, STYLESHEET, ROW_HEIGHT
from ui.size_input import parse_minimum_size, format_minimum_number


def result(files=()):
    return ScanResult("C:/fixture", tuple(files), (), (), 0, (), sum(file.size for file in files),
                      1, 0, 0, 0, "Selected folder", ("C:/fixture",))


class FinalCorrectionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="spacewise-final-ui-")
        self.addCleanup(self.temporary.cleanup)
        with patch("ui.main_window.discover_local_drives", return_value=()), patch(
            "ui.main_window.default_history_path", return_value=str(Path(self.temporary.name) / "unused.sqlite3")
        ):
            self.window = MainWindow()
        self.window._history_loaded = True

    def tearDown(self):
        self.window.close()
        self.window.deleteLater()
        self.app.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    def events(self):
        for _ in range(6):
            self.app.processEvents()

    def wait_filter(self):
        page = self.window.explorer
        for _ in range(1000):
            self.app.processEvents()
            if page._filter_future is None:
                return
            QTest.qWait(1)
        self.fail("Filter did not finish")

    def test_category_markers_match_chart_and_math_is_unchanged(self):
        from dataclasses import replace
        files = tuple(ScannedFile(name, "C:/fixture/" + name, size, category) for name, size, category in (
            ("movie.mp4", 100000, "Videos"), ("note.txt", 1, "Documents"), ("image.png", 3, "Images")))
        scan = replace(result(files), categories=tuple(CategorySummary(f.category, f.size, 1, (f,)) for f in files),
                       largest_files=files)
        page = self.window.dashboard
        page.set_result(scan)
        self.assertEqual(page.chart.values, {file.category: file.size for file in files})
        self.assertEqual(len(set(CATEGORY_COLORS.values())), len(CATEGORY_COLORS))
        for category, button in page.category_buttons.items():
            image = button.icon().pixmap(12, 12).toImage()
            self.assertEqual(image.pixelColor(6, 6).name().lower(), CATEGORY_COLORS[category].lower())
            self.assertIn(category, button.toolTip())

    def test_largest_table_is_top_aligned_without_matching_category_height(self):
        from dataclasses import replace
        file = ScannedFile("one.txt", "C:/fixture/one.txt", 10, "Documents")
        page = self.window.dashboard
        page.set_result(replace(result((file,)), largest_files=(file,), categories=(CategorySummary("Documents", 10, 1, (file,)),)))
        self.window.show(); self.events()
        hint = page.largest_hint
        self.assertLessEqual(page.largest_table.y() - (hint.y() + hint.height()), 12)
        self.assertLessEqual(page.largest_card.height() - (page.largest_table.y() + page.largest_table.height()), 24)

    def test_equivalent_combos_have_visible_arrow_and_open_by_mouse_and_keyboard(self):
        self.window.stack.setCurrentWidget(self.window.explorer)
        self.window.show(); self.events()
        combo = self.window.explorer.file_scope_combo
        self.assertIsInstance(combo, SelectionCombo)
        for candidate in (self.window.explorer.filter_combo, self.window.cleanup.category_filter,
                          self.window.history.sort_combo, self.window.dashboard.drive_combo):
            self.assertIsInstance(candidate, SelectionCombo)
        image = combo.grab().toImage()
        x, y = image.width() - 14, image.height() // 2
        dark = [image.pixelColor(a, b).lightness() for a in range(x-4, x+5) for b in range(y-3, y+4)]
        self.assertLess(min(dark), 180)
        QTest.mouseClick(combo, Qt.MouseButton.LeftButton, pos=QPoint(combo.width()-14, combo.height()//2))
        self.events(); self.assertTrue(combo.view().isVisible())
        QTest.keyClick(combo.view(), Qt.Key.Key_Escape)
        combo.setFocus()
        QTest.keyClick(combo, Qt.Key.Key_Down, Qt.KeyboardModifier.AltModifier)
        self.events(); self.assertTrue(combo.view().isVisible())
        QTest.keyClick(combo.view(), Qt.Key.Key_Down)
        QTest.keyClick(combo.view(), Qt.Key.Key_Return)
        self.events(); self.assertEqual(combo.currentText(), "Personal files")

    def test_numeric_size_units_preserve_threshold_and_clear_reset(self):
        page = self.window.explorer
        files = tuple(ScannedFile(str(i), f"C:/fixture/{i}", size, "Other")
                      for i, size in enumerate((512, 1024**2, 2*1024**2, 1536*1024**2, 2*1024**3)))
        page.set_result(result(files))
        page.size_input.setText("1"); page._commit_size(); self.wait_filter()
        self.assertEqual(page.file_model.rowCount(), 4)
        page.size_unit.setCurrentText("GB"); self.wait_filter()
        self.assertEqual(page.minimum_size, 1024**2)
        self.assertEqual(page.size_input.text(), "0.0009765625")
        page.size_input.setText("1.5"); page._commit_size(); self.wait_filter()
        self.assertEqual(page.minimum_size, 1536*1024**2)
        self.assertEqual(page.file_model.rowCount(), 2)
        page.size_input.clear(); self.wait_filter()
        self.assertEqual(page.minimum_size, 0)
        self.assertEqual(page.file_model.rowCount(), 5)
        page.reset_filters(); self.wait_filter()
        self.assertEqual(page.size_unit.currentText(), "MB")
        self.assertEqual(page.size_input.placeholderText(), "Any size")

    def test_numeric_boundaries_and_exact_unit_roundtrip(self):
        for value in (1024**2, 1024**2 + 1, 1536*1024**2, 100000*1024**3):
            for unit in ("MB", "GB"):
                self.assertEqual(parse_minimum_size(format_minimum_number(value, unit), unit), value)
        for text, unit in (("-1", "MB"), ("0.5", "MB"), ("100001", "GB"), ("nan", "MB"), ("1e5", "GB"), ("1 && calc", "GB")):
            with self.subTest(text=text), self.assertRaises(ValueError):
                parse_minimum_size(text, unit)
        self.assertEqual(parse_minimum_size("0", "GB"), 0)

    def test_verified_groups_hide_repeated_status_and_sort_keeps_selected_identity(self):
        page = self.window.duplicates
        groups = tuple(DuplicateGroup(size, digest*64, (f"C:/fixture/{name}", f"C:/fixture/copy-{name}"), 2)
                       for name, size, digest in (("first.bin", 10, "a"), ("second.bin", 20, "b")))
        page.set_result(DuplicateAnalysis(groups, (), 4, 4, 627))
        self.assertTrue(page.groups_table.isColumnHidden(0))
        self.assertEqual(page.results_model.index(0, 2).data(), "2 copies")
        self.assertIn("SHA-256", page.result_state_label.text())
        self.assertEqual(page.groups_table.horizontalHeader().sectionResizeMode(1), QHeaderView.ResizeMode.Stretch)
        page.groups_table.selectRow(1)
        page.groups_table.sortByColumn(3, Qt.SortOrder.DescendingOrder); self.events()
        self.assertIn("second.bin", page.detail_title.text())
        self.assertIn("Group 2 of 2", page.detail_title.text())
        self.assertEqual({page.paths_model.path_at(row) for row in range(2)}, set(groups[1].paths))
        self.assertTrue(page.copy_path_button.isEnabled())
        self.assertTrue(page.paths_table.isColumnHidden(3))

    def test_unverified_exceptions_keep_status_and_reason_visible(self):
        page = self.window.duplicates
        item = UnverifiedFile("C:/fixture/changed.bin", "Changed during validation")
        page.set_result(DuplicateAnalysis((), (item,), 1, 0, 1))
        self.assertFalse(page.groups_table.isColumnHidden(0))
        self.assertIn("Not verified", page.detail_title.text())
        self.assertIn(item.reason, page.detail_summary.text())
        self.assertFalse(page.paths_table.isColumnHidden(3))

    def test_coalesced_progress_uses_latest_and_never_replaces_completed_state(self):
        page = self.window.duplicates
        page.set_analyzing()
        for index in range(200):
            page.queue_progress(DuplicateProgress(index, 200, index*.5, stage="verifying SHA-256"))
        self.assertEqual(page._pending_progress.files_checked, 199)
        QTest.qWait(140); self.events()
        self.assertIn("Processed: 199", page.progress_details.text())
        page.queue_progress(DuplicateProgress(200, 200, 100))
        page.set_result(DuplicateAnalysis((), (), 200, 0, 100))
        completion = page.result_state_label.text()
        QTest.qWait(140); self.events()
        self.assertEqual(page.result_state_label.text(), completion)
        self.assertFalse(page._progress_refresh.isActive())
        self.assertIsNone(page._pending_progress)
        page.set_analyzing(); page.queue_progress(DuplicateProgress(1, 200, 1)); page.set_cancelled("Cancelled")
        QTest.qWait(140); self.events()
        self.assertIn("cancelled", page.result_state_label.text())
        self.assertIsNone(page._pending_progress)

    def test_cleanup_has_one_page_scroll_and_forwards_wheel_at_table_edge(self):
        page = self.window.cleanup
        files = tuple(ScannedFile(f"large-{i}.bin", f"C:/fixture/{i}.bin", 2*1024**3, "Other") for i in range(30))
        page.set_scan_result(result(files))
        page.set_result(CleanupRecommendations((), (), tuple(FileReviewOpportunity(file, 100) for file in files), 30, (), False))
        self.window.stack.setCurrentWidget(page); self.window.resize(900, 620); self.window.show(); self.events()
        self.assertEqual(len(page.findChildren(QScrollArea)), 1)
        self.assertGreaterEqual(page.recommendation_table.viewport().height(), ROW_HEIGHT*6)
        page.details_toggle.setChecked(True); self.events()
        self.assertFalse(page.detail_panel.isHidden())
        self.assertTrue(page.detail_paths.isReadOnly())
        outer = page.page_scroll.verticalScrollBar()
        outer.setValue(0)
        inner = page.recommendation_table.verticalScrollBar()
        inner.setValue(inner.maximum())
        wheel = QWheelEvent(QPointF(10,10), QPointF(10,10), QPoint(), QPoint(0,-120), Qt.MouseButton.NoButton,
                            Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False)
        QApplication.sendEvent(page.recommendation_table.viewport(), wheel)
        self.assertGreater(outer.value(), 0)

    def test_profile_instrumentation_restores_originals_on_error(self):
        from benchmarks.duplicate_checkpoint import instrumentation
        from core import duplicates
        original = (duplicates._sample_stream, duplicates._hash_stream, duplicates._HashCache.get, duplicates._HashCache.store)
        with self.assertRaises(RuntimeError):
            with instrumentation():
                raise RuntimeError("controlled diagnostic interruption")
        self.assertEqual(original, (duplicates._sample_stream, duplicates._hash_stream, duplicates._HashCache.get, duplicates._HashCache.store))

    def test_cleanup_resize_roundtrip_keeps_headings_and_scrolls_on_overflow(self):
        page = self.window.cleanup
        file = ScannedFile("large.bin", "C:/fixture/large.bin", 2*1024**3, "Other")
        page.set_scan_result(result((file,)))
        page.set_result(CleanupRecommendations((), (), (FileReviewOpportunity(file, 100),), 1, (), False))
        self.window.stack.setCurrentWidget(page)
        self.window.show()
        table = page.recommendation_table
        wide = None
        for width in (1180, 900, 1500, 900, 1500):
            self.window.resize(width, 760 if width > 900 else 620)
            self.events()
            header = table.horizontalHeader()
            widths = [table.columnWidth(i) for i in range(5)]
            for column in range(5):
                title = table.model().headerData(column, Qt.Orientation.Horizontal)
                self.assertGreaterEqual(widths[column], header.fontMetrics().horizontalAdvance(title) + 36)
                self.assertEqual(table.model().headerData(column, Qt.Orientation.Horizontal, Qt.ItemDataRole.ToolTipRole), title)
            if width == 900:
                self.assertGreater(table.horizontalScrollBar().maximum(), 0)
            if width == 1500:
                self.assertEqual(table.horizontalScrollBar().maximum(), 0)
                if wide is not None:
                    self.assertEqual(widths, wide)
                wide = widths

    def test_shared_header_unused_space_and_corner_ignore_dark_native_palette(self):
        from PySide6.QtGui import QPalette, QColor
        from PySide6.QtWidgets import QTableWidget
        from ui.components import configure_table
        original = self.app.palette()
        dark = QPalette(original)
        for role in (QPalette.ColorRole.Window, QPalette.ColorRole.Base, QPalette.ColorRole.Button):
            dark.setColor(role, QColor("#000000"))
        self.app.setPalette(dark)
        self.addCleanup(self.app.setPalette, original)
        table = QTableWidget(20, 2)
        self.addCleanup(table.close)
        table.setStyleSheet(STYLESHEET)
        configure_table(table)
        table.resize(640, 240)
        table.setHorizontalHeaderLabels(("Name", "Size"))
        table.setColumnWidth(0, 100); table.setColumnWidth(1, 100)
        table.show(); self.events()
        header = table.horizontalHeader()
        self.assertLess(header.length(), header.viewport().width())
        shot = header.viewport().grab().toImage()
        self.assertEqual(shot.pixelColor(shot.width() - 8, shot.height() // 2).name(), "#ffffff")
        # Exercise the actual scroll-corner surface too, rather than covering it.
        table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOn)
        self.events()
        shot = table.grab().toImage()
        self.assertGreater(shot.pixelColor(shot.width() - 5, shot.height() - 5).lightness(), 200)

    def test_cleanup_long_paths_stay_within_page_and_preserve_selection(self):
        page = self.window.cleanup
        path = "C:/fixture/" + "long-directory/" * 80 + "<literal>.bin"
        file = ScannedFile("<literal>.bin", path, 2*1024**3, "Other")
        page.set_scan_result(result((file,)))
        page.set_result(CleanupRecommendations((), (), (FileReviewOpportunity(file, 100),), 1, (), False))
        self.window.stack.setCurrentWidget(page)
        self.window.resize(900, 620); self.window.show()
        page.details_toggle.setChecked(True); self.events()
        self.assertTrue(page.detail_paths.isReadOnly())
        self.assertEqual(page.detail_paths.toPlainText(), path)
        self.assertGreater(page.detail_paths.horizontalScrollBar().maximum(), 0)
        self.assertEqual(page.page_scroll.horizontalScrollBar().maximum(), 0)
        page.recommendation_table.sortByColumn(2, Qt.SortOrder.DescendingOrder)
        self.events()
        self.assertEqual(page._selected_path(), path)
        self.assertEqual(page.detail_title.textFormat(), Qt.TextFormat.PlainText)


if __name__ == "__main__":
    unittest.main()
