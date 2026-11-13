"""Refresh identity, scroll stability, Qt delivery and bounded progress traffic."""
import unittest
from threading import Event
from unittest.mock import patch

from PySide6.QtCore import Qt, QThread
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QPushButton

import test_insights_ui as fixtures
from test_insights import snapshot, GIB, earlier
from core.duplicates import DuplicateAnalysis, DuplicateGroup, DuplicateProgress, DuplicateAnalysisCancelled
from core.insights import DuplicateEvidence, generate_insights, InsightsCancelled
from core.history import ScanHistoryStore, ScanHistoryStats
from ui.insights_worker import InsightBundle
from ui.worker import DuplicateWorker
from ui.duplicates_page import DuplicateResultsModel


# Reuse fixture helpers without inheriting/re-running their test cases.
class ResponsivenessTests(unittest.TestCase):
    setUpClass = classmethod(fixtures.InsightsUITests.setUpClass.__func__)
    setUp = fixtures.InsightsUITests.setUp
    tearDown = fixtures.InsightsUITests.tearDown
    wait = fixtures.InsightsUITests.wait
    show_scan = fixtures.InsightsUITests.show_scan

    def test_scroll_wheel_visibility_and_repeated_navigation_never_regenerate(self):
        scan = snapshot((('Videos/a.mp4', 4*GIB), ('Videos/b.mp4', GIB)))
        self.show_scan(scan)
        bundle = self.page.bundle
        with patch('ui.insights_worker.generate_insights', side_effect=AssertionError('unexpected generation')), patch('ui.insights_worker.comparison_history', side_effect=AssertionError('unexpected SQL')):
            for index in range(30):
                self.page.page_scroll.verticalScrollBar().setValue(index*20)
                self.window.nav_buttons[0].click(); self.window.nav_buttons[4].click()
                self.app.processEvents()
            QTest.qWait(100)
        self.assertIs(self.page.bundle, bundle)
        self.assertFalse(self.page.is_running())
        self.assertIs(self.window.stack.currentWidget(), self.page)
        self.assertTrue(self.window.nav_buttons[4].isChecked())

    def test_equivalent_evidence_wrappers_do_not_invalidate_identity_cache(self):
        scan = snapshot((('a.bin', GIB), ('b.bin', GIB)))
        group = DuplicateGroup(GIB, 'a'*64, tuple(f.path for f in scan.files), 2)
        analysis = DuplicateAnalysis((group,), (), 2, 2)
        self.page.set_context(scan, DuplicateEvidence(scan, analysis))
        self.window.nav_buttons[4].click(); self.window.show()
        self.wait(lambda: not self.page.is_running() and self.page.bundle is not None)
        previous = self.page.bundle
        for _ in range(20):
            self.page.set_context(scan, DuplicateEvidence(scan, analysis))
        self.app.processEvents(); QTest.qWait(100)
        self.assertIs(self.page.bundle, previous)
        self.assertFalse(self.page.is_running())

    def test_refresh_burst_is_one_job_and_preserves_cards_and_scroll_position(self):
        self.show_scan(snapshot((('Videos/a.mp4', 4*GIB), ('a.zip', GIB))))
        self.window.resize(900, 620); self.app.processEvents()
        bar = self.page.page_scroll.verticalScrollBar()
        bar.setValue(min(120, bar.maximum()))
        position = bar.value()
        first_card = self.page.cards_layout.itemAt(0).widget()
        from ui import insights_worker
        original = insights_worker.generate_insights
        calls=[]
        def generate(*args, **kwargs):
            calls.append(1); return original(*args, **kwargs)
        with patch.object(insights_worker, 'generate_insights', side_effect=generate):
            for _ in range(30): self.page.refresh()
            self.assertIs(self.page.cards_layout.itemAt(0).widget(), first_card)
            self.wait(lambda: not self.page.is_running())
        self.app.processEvents()
        self.assertEqual(len(calls), 1)
        self.assertEqual(bar.value(), position)
        self.assertIs(self.page.cards_layout.itemAt(0).widget(), first_card)

    def test_refresh_during_equivalent_active_job_joins_without_restarts(self):
        entered, release = Event(), Event()
        calls=[]
        def generate(scan, **kwargs):
            calls.append(1); entered.set(); release.wait(2)
            return generate_insights(scan, **kwargs)
        with patch('ui.insights_worker.generate_insights', side_effect=generate):
            self.page.set_context(snapshot((('a.bin', GIB),)))
            self.window.nav_buttons[4].click(); self.window.show()
            self.wait(entered.is_set)
            worker = self.page.worker
            for _ in range(30): self.page.refresh()
            self.assertIs(self.page.worker, worker)
            self.assertFalse(worker.cancel_event.is_set())
            release.set(); self.wait(lambda: not self.page.is_running())
        self.assertEqual(calls, [1])

    def test_unchanged_history_notification_does_not_refresh_or_reload(self):
        self.show_scan(snapshot())
        bundle = self.page.bundle
        self.window._history_completed('list', ((), ScanHistoryStats(0, 0)))
        self.app.processEvents(); QTest.qWait(100)
        self.assertIs(self.page.bundle, bundle)
        self.assertFalse(self.page.is_running())

    def test_changed_analysis_reuses_history_but_history_change_invalidates_it(self):
        scan = snapshot((('a.bin', GIB),))
        self.show_scan(scan)
        with patch('ui.insights_worker.comparison_history', side_effect=AssertionError('redundant SQL')):
            self.page.set_context(scan, DuplicateEvidence(scan, DuplicateAnalysis((), (), 0, 0)), database_path=self.database)
            self.wait(lambda: not self.page.is_running())
            self.assertIn('Completed analysis', self.page.bundle.report.duplicate_status)
        calls=[]
        def history(*args, **kwargs):
            calls.append(1); return None, (), None, 'Updated history'
        with patch('ui.insights_worker.comparison_history', side_effect=history):
            self.page.history_changed()
            self.wait(lambda: not self.page.is_running())
        self.assertEqual(calls, [1])
        self.assertEqual(self.page.bundle.history_status, 'Updated history')

    def test_snapshot_change_clears_old_findings_and_prevents_stale_delivery(self):
        scan = snapshot((('old.bin', GIB),))
        self.show_scan(scan)
        generation, old = self.page._generation, self.page.bundle
        self.page.set_context(snapshot((('new.bin', 2*GIB),)))
        self.assertIsNone(self.page.bundle)
        self.page._completed(generation, old)
        self.assertIsNone(self.page.bundle)
        self.wait(lambda: not self.page.is_running())
        self.assertIn('2.0 GB', self.page.summary_label.text())

    def test_background_generation_and_widget_delivery_have_correct_affinity(self):
        generation_threads, widget_threads = [], []
        original_card = self.page._make_card
        def generate(scan, **kwargs):
            generation_threads.append(QThread.currentThread()); return generate_insights(scan, **kwargs)
        def card(*args):
            widget_threads.append(QThread.currentThread()); return original_card(*args)
        with patch('ui.insights_worker.generate_insights', side_effect=generate), patch.object(self.page, '_make_card', side_effect=card):
            self.show_scan(snapshot((('a.bin', GIB),)))
        self.assertTrue(generation_threads)
        self.assertTrue(widget_threads)
        self.assertTrue(all(thread != self.page.thread() for thread in generation_threads))
        self.assertTrue(all(thread == self.page.thread() for thread in widget_threads))

    def test_cancel_before_launch_and_refresh_cancel_preserve_completed_data(self):
        self.show_scan(snapshot((('a.bin', GIB),)))
        previous = self.page.bundle
        self.page.refresh(); self.page.cancel()
        self.app.processEvents(); QTest.qWait(100)
        self.assertFalse(self.page.is_running())
        self.assertIs(self.page.bundle, previous)
        self.assertIn('Cancelled', self.page.state_label.text())

    def test_large_duplicate_results_reuse_model_and_do_not_format_sort_tooltips(self):
        groups=tuple(DuplicateGroup(i+1, f'{i:064x}', (f'C:/fixture/a/{i}.bin', f'C:/fixture/b/{i}.bin'), 2) for i in range(6895))
        analysis=DuplicateAnalysis(groups, (), 13790, 13790)
        page=self.window.duplicates
        with patch('ui.duplicates_page.format_size', wraps=__import__('ui.duplicates_page', fromlist=['format_size']).format_size) as formatter:
            page.set_result(analysis)
            calls=formatter.call_count
            for index in range(100):
                page.results_model.data(page.results_model.index(index, 3), Qt.ItemDataRole.UserRole)
            self.assertEqual(formatter.call_count, calls)
        resets=[]; page.results_model.modelReset.connect(lambda: resets.append(1))
        page.groups_table.selectRow(10)
        selected=page.detail_title.text()
        page.set_result(analysis)
        self.assertEqual(resets, [])
        self.assertEqual(page.detail_title.text(), selected)
        self.assertEqual(page.results_model.rowCount(), 6895)

    def test_navigation_stays_available_during_duplicate_progress_burst(self):
        page=self.window.duplicates
        page.set_analyzing()
        self.window.show()
        for count in range(1000):
            self.window._duplicates_progress(DuplicateProgress(count, 1000, count/10))
        for index in (4, 2, 1, 0, 3, 4):
            self.window.nav_buttons[index].click(); self.app.processEvents()
            self.assertEqual(self.window.stack.currentIndex(), index)
            self.assertTrue(self.window.nav_buttons[index].isChecked())
        self.assertTrue(page._progress_refresh.isActive() or page._pending_progress is None)

    def test_evidence_paths_expand_and_visible_timestamps_are_readable(self):
        scan=snapshot((('<literal>&.zip', GIB),))
        self.show_scan(scan)
        self.assertIn('Nov 10, 2026', self.page.context_label.text())
        card=self.page.cards_layout.itemAt(0).widget()
        toggle=card.findChild(QPushButton,'evidenceToggle')
        self.assertFalse(toggle.isChecked())
        toggle.click(); self.assertTrue(toggle.isChecked())
        self.assertEqual(scan.completed_at, '2026-11-10T12:00:00+00:00')

    def test_queued_sort_restore_never_overrides_a_newer_user_selection(self):
        page=self.window.duplicates
        groups=tuple(DuplicateGroup(size, digest*64, (f'C:/fixture/{name}', f'C:/copy/{name}'), 2)
                     for size,digest,name in ((10,'a','first.bin'),(20,'b','second.bin')))
        page.set_result(DuplicateAnalysis(groups, (), 4, 4))
        page.groups_table.selectRow(1)
        page.groups_table.sortByColumn(3, Qt.SortOrder.DescendingOrder)
        page.groups_table.selectRow(1)  # Now explicitly choose the smaller first.bin.
        self.app.processEvents(); QTest.qWait(10)
        self.assertIn('first.bin', page.detail_title.text())

    def test_duplicate_permutation_sort_preserves_all_keys_and_bidirectional_mapping(self):
        from core.duplicates import UnverifiedFile
        page=self.window.duplicates
        groups=tuple(DuplicateGroup(size, digest*64, (f'C:/fixture/{name}', f'C:/copy/{name}'), copies)
                     for size,digest,name,copies in ((10,'a','z.bin',2),(20,'b','a.bin',2),(5,'c','m.bin',2)))
        page.set_result(DuplicateAnalysis(groups, (UnverifiedFile('C:/fixture/x.bin','changed'),), 7, 6))
        keys=((0,'z.bin',2,10,10),(0,'a.bin',2,20,20),(0,'m.bin',2,5,5),(1,'x.bin',0,-1,-1))
        for column in range(5):
            for order in (Qt.SortOrder.AscendingOrder,Qt.SortOrder.DescendingOrder):
                page.groups_table.sortByColumn(column, order); self.app.processEvents()
                expected=sorted(range(4), key=lambda row:keys[row][column],reverse=order==Qt.SortOrder.DescendingOrder)
                actual=[page.results_proxy.mapToSource(page.results_proxy.index(row, column)).row() for row in range(4)]
                self.assertEqual(actual,expected)
                for row in range(4):
                    index=page.results_model.index(row,column)
                    self.assertEqual(page.results_proxy.mapToSource(page.results_proxy.mapFromSource(index)),index)


class DuplicateSignalTests(unittest.TestCase):
    def test_worker_coalesces_bursts_before_qt_queue_without_changing_result(self):
        worker=DuplicateWorker(())
        values=[]; completed=[]
        worker.progress.connect(values.append); worker.completed.connect(completed.append)
        result=DuplicateAnalysis((), (), 10000, 0)
        def analyze(*args, **kwargs):
            for index in range(10000): kwargs['progress_callback'](DuplicateProgress(index, 10000, 1))
            return result
        with patch('ui.worker.analyze_duplicates', side_effect=analyze), patch('ui.worker.monotonic', return_value=1):
            worker.run()
        self.assertEqual(len(values), 2)
        self.assertEqual(values[-1].files_checked, 9999)
        self.assertEqual(completed, [result])

    def test_progress_throttle_does_not_suppress_cancellation(self):
        worker=DuplicateWorker(())
        completed=[]; cancelled=[]
        worker.completed.connect(completed.append); worker.cancelled.connect(cancelled.append)
        def analyze(*args, **kwargs):
            kwargs['progress_callback'](DuplicateProgress(1, 100, 1))
            worker.cancel()
            self.assertTrue(kwargs['cancel_event'].is_set())
            raise DuplicateAnalysisCancelled('Controlled cancel')
        with patch('ui.worker.analyze_duplicates', side_effect=analyze): worker.run()
        self.assertEqual(completed, [])
        self.assertEqual(cancelled, ['Controlled cancel'])
