"""Insights background lifecycle, safe rendering and navigation on synthetic data."""

import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from pathlib import Path
import tempfile
from threading import Event
import unittest
from unittest.mock import patch

from PySide6.QtCore import Qt, QEvent, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QPushButton, QLabel, QPlainTextEdit

from core.insights import generate_insights, DuplicateEvidence, InsightsCancelled
from core.history import ScanHistoryStore
from core.duplicates import DuplicateAnalysis, DuplicateGroup
from ui.main_window import MainWindow, HISTORY_PAGE_INDEX
from ui.insights_worker import InsightBundle
from test_insights import snapshot, earlier, GIB


class InsightsUITests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='spacewise-insights-ui-')
        self.addCleanup(self.temp.cleanup)
        self.database = str(Path(self.temp.name) / 'history.sqlite3')
        with patch('ui.main_window.discover_local_drives', return_value=()), patch('ui.main_window.default_history_path', return_value=self.database):
            self.window = MainWindow()
        self.window._history_loaded = True
        self.page = self.window.insights

    def tearDown(self):
        self.page.cancel()
        self.window.organize.cancel()
        self.wait(lambda: not self.page.is_running() and not self.window.organize.is_running())
        self.window.close()
        self.wait(lambda: not self.window.history_workers)
        self.window.deleteLater()
        self.app.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    def wait(self, predicate):
        for _ in range(2000):
            self.app.processEvents()
            if predicate():
                return
            QTest.qWait(2)
        self.fail('Background operation did not finish')

    def show_scan(self, scan):
        self.window.scan_result = scan
        self.window._sync_insights()
        self.window._navigate_insight('Insights', '')
        self.window.show()
        self.wait(lambda: self.page.bundle is not None and not self.page.is_running())

    def test_navigation_order_empty_state_and_no_scan_or_database_side_effect(self):
        self.window.nav_buttons[4].click()
        self.window.show(); self.app.processEvents()
        self.assertIs(self.window.stack.currentWidget(), self.page)
        self.assertIn('No scan data', self.page.state_label.text())
        self.assertIsNone(self.window.scan_worker)
        self.assertFalse(Path(self.database).exists())
        self.assertEqual(HISTORY_PAGE_INDEX, 6)
        self.assertEqual([button.text() for button in self.window.nav_buttons],
                         ['Overview', 'Explorer', 'Duplicates', 'Cleanup', 'Insights', 'Organize', 'History', 'Settings'])

    def test_completed_scan_generates_once_and_navigation_does_not_recompute(self):
        scan = snapshot((('movie.mp4', 3*GIB), ('archive.zip', GIB)))
        self.show_scan(scan)
        bundle = self.page.bundle
        self.assertIn('4.0 GB', self.page.summary_label.text())
        self.assertLessEqual(self.page.cards_layout.count(), 10)
        self.window.nav_buttons[0].click(); self.window.nav_buttons[4].click()
        self.app.processEvents()
        self.assertIs(self.page.bundle, bundle)
        self.assertIsNone(self.page.worker)

    def test_category_and_destination_actions_use_real_navigation(self):
        scan = snapshot((('movie.mp4', 3*GIB),))
        self.window.explorer.set_result(scan)
        self.show_scan(scan)
        self.window._navigate_insight('Explorer', 'Videos')
        self.assertIs(self.window.stack.currentWidget(), self.window.explorer)
        self.assertEqual(self.window.explorer.filter_combo.currentText(), 'Videos')
        for destination, page in (('Duplicates', self.window.duplicates), ('Cleanup', self.window.cleanup), ('History', self.window.history)):
            self.window._navigate_insight(destination, '')
            self.assertIs(self.window.stack.currentWidget(), page)
        self.window._navigate_insight('Insights', '')
        button = next(button for button in self.page.cards.findChildren(QPushButton) if button.text() == 'Review in Explorer')
        button.click()
        self.assertIs(self.window.stack.currentWidget(), self.window.explorer)

    def test_readonly_literal_metadata_and_resize_roundtrips(self):
        scan = snapshot((('folder/' + 'x'*180 + '<script>&.zip', 3*GIB),), root='C:/' + 'r'*240)
        self.show_scan(scan)
        for width in (1180, 900, 1500, 900):
            self.window.resize(width, 620 if width == 900 else 760)
            for _ in range(5): self.app.processEvents()
            self.assertEqual(self.page.page_scroll.horizontalScrollBar().maximum(), 0)
        for label in self.page.findChildren(QLabel):
            self.assertEqual(label.textFormat(), Qt.TextFormat.PlainText)
        paths = self.page.cards.findChildren(QPlainTextEdit)
        self.assertTrue(paths)
        self.assertTrue(all(editor.isReadOnly() for editor in paths))
        self.assertTrue(any('<script>&.zip' in editor.toPlainText() for editor in paths))

    def test_history_comparison_selector_and_zero_baseline_are_explained(self):
        store = ScanHistoryStore(self.database)
        old = snapshot(date='2026-11-08T12:00:00+00:00')
        first = store.save_scan(old)
        store.save_scan(snapshot((('a.bin', GIB),), date='2026-11-09T12:00:00+00:00'))
        self.show_scan(snapshot((('a.bin', 2*GIB),)))
        self.assertTrue(self.page.bundle.report.comparison.compatible)
        self.assertEqual(self.page.history_selector.count(), 3)
        self.page.history_selector.setCurrentIndex(self.page.history_selector.findData(first.scan_id))
        self.wait(lambda: not self.page.is_running() and self.page.bundle is not None)
        self.assertEqual(self.page.bundle.previous_id, first.scan_id)
        self.assertIn('zero baseline', self.page.comparison_table.item(0, 3).text())
        self.assertIn('Nov 08, 2026', self.page.comparison_label.text())
        self.assertEqual(self.page.bundle.report.comparison.previous_date, '2026-11-08T12:00:00+00:00')
        self.assertIn('C:/fixture', self.page.comparison_label.text())

    def test_stale_generation_and_cancelled_progress_cannot_replace_new_context(self):
        scan = snapshot((('a.bin', GIB),))
        old_generation = self.page._generation
        self.page.set_context(scan)
        old = InsightBundle(generate_insights(scan), (), None, '')
        self.page._completed(old_generation, old)
        self.assertIsNone(self.page.bundle)

    def test_worker_keeps_event_loop_alive_and_cancels_without_partial_report(self):
        entered = Event()
        def slow(scan, **kwargs):
            entered.set()
            event = kwargs['cancel_event']
            event.wait(2)
            if event.is_set():
                raise InsightsCancelled('Cancelled controlled work')
            return generate_insights(scan)
        beats = []
        timer = QTimer(); timer.setInterval(5); timer.timeout.connect(lambda: beats.append(1))
        with patch('ui.insights_worker.generate_insights', side_effect=slow):
            self.page.set_context(snapshot((('a.bin', GIB),)), database_path=self.database)
            self.window.stack.setCurrentWidget(self.page); self.window.show()
            timer.start()
            self.wait(entered.is_set)
            QTest.qWait(40)
            self.assertGreater(len(beats), 1)
            self.page.cancel()
            self.wait(lambda: not self.page.is_running())
            self.assertIsNone(self.page.bundle)
            self.assertIn('Cancelled', self.page.state_label.text())
        timer.stop()

    def test_worker_error_is_explicit_and_retry_recovers(self):
        with patch('ui.insights_worker.generate_insights', side_effect=ValueError('invalid <metadata>')):
            self.page.set_context(snapshot((('a.bin', GIB),)))
            self.window.stack.setCurrentWidget(self.page); self.window.show()
            self.wait(lambda: not self.page.is_running())
            self.assertIn('failed', self.page.state_label.text())
            self.assertIsNone(self.page.bundle)
        self.page.refresh()
        self.wait(lambda: not self.page.is_running() and self.page.bundle is not None)

    def test_main_window_invalidates_duplicate_evidence_and_historical_ages(self):
        scan = snapshot((('a.bin', GIB), ('b.bin', GIB)))
        self.window.scan_result = scan
        self.window.duplicates.set_scan_result(scan)
        group = DuplicateGroup(GIB, 'a'*64, tuple(f.path for f in scan.files), 2)
        self.window._duplicates_completed(DuplicateAnalysis((group,), (), 2, 2))
        self.assertIs(self.page._context[1].scan, scan)
        self.window._insight_duplicate_cancelled('Cancelled')
        self.assertEqual(self.page._context[1].state, 'cancelled')
        self.window._is_historical_snapshot = True
        self.window._sync_insights()
        self.assertIsNone(self.page._context[1])
        self.assertIsNone(self.page._context[2])

    def test_close_cancels_background_thread_before_window_destruction(self):
        entered = Event()
        def slow(scan, **kwargs):
            entered.set()
            kwargs['cancel_event'].wait(2)
            raise InsightsCancelled('Closed')
        with patch('ui.insights_worker.generate_insights', side_effect=slow):
            self.page.set_context(snapshot())
            self.window.stack.setCurrentWidget(self.page); self.window.show()
            self.wait(entered.is_set)
            self.window.close()
            self.wait(lambda: not self.page.is_running())
            self.app.processEvents()
            self.assertFalse(self.window.isVisible())

    def test_replaced_context_cancels_old_work_and_only_displays_new_snapshot(self):
        entered = Event()
        first = snapshot((('old.bin', GIB),))
        second = snapshot((('new.bin', 2*GIB),))
        def controlled(scan, **kwargs):
            if scan is first:
                entered.set()
                kwargs['cancel_event'].wait(2)
                raise InsightsCancelled('Old context cancelled')
            return generate_insights(scan, **kwargs)
        with patch('ui.insights_worker.generate_insights', side_effect=controlled):
            self.page.set_context(first)
            self.window.nav_buttons[4].click(); self.window.show()
            self.wait(entered.is_set)
            self.page.set_context(second)
            self.wait(lambda: not self.page.is_running() and self.page.bundle is not None)
            self.assertIn('2.0 GB', self.page.summary_label.text())
            self.assertNotIn('old.bin', str(self.page.bundle.report))

    def test_refresh_failure_preserves_previous_report_with_explicit_failure(self):
        self.show_scan(snapshot((('a.bin', GIB),)))
        previous = self.page.bundle
        first_card = self.page.cards_layout.itemAt(0).widget()
        with patch('ui.insights_worker.generate_insights', side_effect=ValueError('controlled failure')):
            self.page.refresh()
            self.wait(lambda: not self.page.is_running())
            self.assertIs(self.page.bundle, previous)
            self.assertIs(self.page.cards_layout.itemAt(0).widget(), first_card)
            self.assertIn('failed', self.page.state_label.text())
            self.assertIn('Previous completed findings', self.page.state_label.text())

    def test_open_previous_uses_existing_history_load_without_rescanning(self):
        scan = snapshot((('a.bin', GIB),))
        store = ScanHistoryStore(self.database)
        store.save_scan(earlier(scan))
        self.window._history_loaded = False
        self.show_scan(scan)
        self.assertTrue(self.page.open_previous_button.isEnabled())
        self.page.open_previous_button.click()
        self.wait(lambda: self.window._is_historical_snapshot and not self.window.history_workers)
        self.assertEqual(self.window.scan_result.completed_at, earlier(scan).completed_at)
        self.assertIsNone(self.window.scan_worker)
        self.assertIsNone(self.page._context[1])

    def test_real_large_inventory_generation_allows_event_loop_heartbeats(self):
        scan = snapshot(tuple((f'folder-{i%20}/{i}.bin', (i%1024+1)*1024**2) for i in range(20000)))
        beats = []
        timer = QTimer(); timer.setInterval(1); timer.timeout.connect(lambda: beats.append(1))
        timer.start()
        self.show_scan(scan)
        timer.stop()
        self.assertGreater(len(beats), 0)
        self.assertLessEqual(self.page.cards_layout.count(), 10)
        self.assertIsNone(self.window.scan_worker)
