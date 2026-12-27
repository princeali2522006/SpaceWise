"""Virtual planning integration, retained navigation state and worker lifecycle."""
from dataclasses import replace
from pathlib import Path
import unittest
from threading import Event
from unittest.mock import patch
from PySide6.QtCore import Qt, QEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QPushButton
import test_insights_ui as fixtures
from test_organization import loose
from ui.components import MessageBox
from core.organization_store import OrganizationStore


class OrganizationUITests(unittest.TestCase):
    setUpClass = classmethod(fixtures.InsightsUITests.setUpClass.__func__)
    wait = fixtures.InsightsUITests.wait

    def setUp(self):
        fixtures.InsightsUITests.setUp(self)
        self.page = self.window.organize

    def tearDown(self):
        self.page.cancel(); self.window.insights.cancel()
        self.wait(lambda: not self.page.is_running() and not self.window.insights.is_running())
        self.window.close(); self.wait(lambda: not self.window.history_workers)
        self.window.deleteLater(); self.app.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    def ready(self, count=3):
        scan = loose(count=count)
        self.window.scan_result = scan; self.window.explorer.set_result(scan); self.window._sync_insights()
        self.window._navigate_insight('Organize', ''); self.window.show()
        self.wait(lambda: not self.page.is_running())
        self.page.generate(); self.wait(lambda: not self.page.is_running())
        self.assertIsNotNone(self.page.plan)
        return scan

    def test_navigation_and_empty_state(self):
        self.window._navigate_insight('Organize', ''); self.window.show()
        self.wait(lambda: not self.page.is_running())
        self.assertFalse(self.page.generate_button.isEnabled())
        self.assertEqual(self.window.stack.currentIndex(), 5)
        self.assertTrue(self.window.nav_buttons[5].isChecked())
        from ui.components import PlainLabel
        self.assertTrue(any('Planning only' in label.text() for label in self.page.findChildren(PlainLabel)))
        self.assertFalse(self.page.save_button.isEnabled())

    def test_check_select_edit_exclude_restore_and_preview(self):
        self.ready()
        index = self.page.proxy.index(0, 0)
        identifier = self.page.current_entry().entry_id
        self.assertTrue(self.page.proxy.setData(index, Qt.CheckState.Checked, Qt.ItemDataRole.CheckStateRole))
        entry = next(e for e in self.page.plan.entries if e.entry_id == identifier)
        self.assertTrue(entry.selected); self.assertEqual(entry.status, 'Needs review')
        self.page.destination.setText('C:/fixture/Review/new-photo.jpg'); self.page.apply_button.click()
        self.assertEqual(self.page.current_entry().destination, 'C:\\fixture\\Review\\new-photo.jpg')
        self.assertEqual(self.page.after.toPlainText(), self.page.current_entry().destination)
        previous = self.page.current_entry().destination
        self.page.destination.setText('../unsafe.jpg'); self.page.apply_button.click()
        self.assertEqual(self.page.current_entry().destination, previous)
        self.assertIn('full local', self.page.status.text())
        self.page._bulk({'selected': False, 'rejected': True})
        self.assertEqual(self.page.current_entry().status, 'Excluded')
        self.page._bulk({'selected': False, 'rejected': False})
        self.assertEqual(self.page.current_entry().status, 'Suggested')
        self.page.details_button.click(); self.assertTrue(self.page.details.isVisible())
        self.assertIn('identity', self.page.details.toPlainText())
        self.page.details_button.click(); self.assertFalse(self.page.details.isVisible())

    def test_save_reopen_export_and_saved_metadata_actions(self):
        self.ready(); self.page._bulk({'selected': True})
        self.page.name.setText('My plan'); self.page.save()
        self.wait(lambda: not self.page.is_running())
        self.assertFalse(self.page.dirty)
        self.page.refresh_saved(); self.wait(lambda: not self.page.is_running())
        self.assertEqual(self.page.saved.count(), 1)
        self.page.open_saved(); self.wait(lambda: not self.page.is_running())
        self.assertIsNone(self.page.plan_scan)
        self.assertTrue(all(e.validation == 'stale' for e in self.page.plan.entries))
        self.assertTrue(all(not b.isEnabled() for b in self.page.review_controls))
        with patch('ui.organize_page.QInputDialog.getText', return_value=('New name', True)):
            self.page.rename_saved(); self.wait(lambda: not self.page.is_running())
        self.assertEqual(self.page.name.text(), 'New name')
        with patch('ui.organize_page.QInputDialog.getText', return_value=('Copy name', True)):
            self.page.duplicate_saved(); self.wait(lambda: not self.page.is_running())
        self.page.refresh_saved(); self.wait(lambda: not self.page.is_running())
        self.assertEqual(self.page.saved.count(), 2)
        target = str(Path(self.temp.name)/'plan.csv')
        with patch('ui.organize_page.QFileDialog.getSaveFileName', return_value=(target, 'CSV')):
            self.page.export(); self.wait(lambda: not self.page.is_running())
        self.assertTrue(Path(target).exists())
        with patch('ui.organize_page.MessageBox.question', return_value=MessageBox.StandardButton.No): self.page.delete_saved()
        self.assertEqual(len(OrganizationStore(self.database).list_plans()), 2)
        with patch('ui.organize_page.MessageBox.question', return_value=MessageBox.StandardButton.Yes):
            self.page.delete_saved(); self.wait(lambda: not self.page.is_running())
        self.assertEqual(len(OrganizationStore(self.database).list_plans()), 1)

    def test_navigation_scrolling_and_resize_do_not_regenerate(self):
        scan = self.ready(count=1000)
        plan = self.page.plan
        with patch('ui.organization_worker.analyze_organization', side_effect=AssertionError('Unexpected regeneration')):
            for width in (900, 1180, 1450, 900):
                self.window.resize(width, 720)
                for index in (0, 2, 4, 5, 1, 5): self.window.nav_buttons[index].click()
                self.page.page_scroll.verticalScrollBar().setValue(100)
                self.app.processEvents()
            self.assertIs(self.page.plan, plan)
            self.assertIs(self.window.scan_result, scan)
            self.assertIsNone(self.page.worker)
        self.assertEqual(self.page.model.rowCount(), 1000)
        self.assertLess(len(self.page.findChildren(QPushButton)), 40)

    def test_explorer_insights_review_links_and_scan_identity(self):
        scan = self.ready()
        self.window._navigate_insight('Explorer', '')
        self.window.explorer.table.setCurrentIndex(self.window.explorer.proxy_model.index(0, 0))
        self.window.explorer.organize_button.click()
        self.assertIs(self.window.stack.currentWidget(), self.page)
        self.assertIs(self.window.scan_result, scan)
        self.assertEqual(self.page.current_entry().source, self.window.explorer._selected_file().path)
        for button, target in zip(self.page.review_controls, ('Explorer', 'Duplicates', 'Cleanup')):
            button.click(); self.assertEqual(self.window.stack.currentWidget(), getattr(self.window, target.lower()))
            self.window._navigate_insight('Organize', '')
        self.window.insights.organize_button.click()
        self.assertIs(self.window.stack.currentWidget(), self.page)
        self.assertIs(self.window.scan_result, scan)

    def test_new_scan_does_not_discard_plan_or_enable_wrong_scan_review(self):
        original = self.ready(); plan = self.page.plan
        self.window.scan_result = replace(original, completed_at='2026-11-14T12:00:00+00:00')
        self.window._sync_insights()
        self.assertIs(self.page.plan, plan)
        self.assertTrue(all(not b.isEnabled() for b in self.page.review_controls))
        with patch('ui.organize_page.MessageBox.question', return_value=MessageBox.StandardButton.No): self.page.generate()
        self.assertIs(self.page.plan, plan)

    def test_sorting_runs_in_worker_and_preserves_selected_entry(self):
        self.ready(count=100)
        selected = self.page.current_entry().entry_id
        self.page._sort(0); self.wait(lambda: not self.page.is_running())
        names = [e.source.lower() for e in self.page.plan.entries]
        self.assertEqual(names, sorted(names))
        self.assertEqual(self.page.current_entry().entry_id, selected)
        self.page._sort(0); self.wait(lambda: not self.page.is_running())
        self.assertEqual([e.source.lower() for e in self.page.plan.entries], sorted(names, reverse=True))

    def test_cancellation_keeps_existing_plan_and_close_drains_worker(self):
        self.ready()
        original = self.page.plan
        from core.organization import OrganizationCancelled
        def cancellable(*args, cancel_event=None, **kwargs):
            cancel_event.wait(2)
            raise OrganizationCancelled('Cancelled without partial result')
        with patch('ui.organization_worker.validate_plan', side_effect=cancellable):
            self.page._bulk({'selected': True}); original = self.page.plan
            self.page.validate(); self.assertTrue(self.page.is_running())
            self.assertFalse(self.page.save_button.isEnabled())
            self.window.close()
            self.wait(lambda: not self.page.is_running())
        self.assertIs(self.page.plan, original)
        self.assertIn('Cancelled', self.page.status.text())

    def test_explorer_request_on_first_visit_and_cached_generation(self):
        scan = loose()
        self.window.scan_result = scan; self.window._sync_insights()
        self.window.show()
        self.window._inspect_organization(scan.files[1].path)
        self.wait(lambda: self.page.plan is not None and not self.page.is_running())
        self.assertEqual(self.page.current_entry().source, scan.files[1].path)
        self.page.dirty = False
        with patch('ui.organization_worker.analyze_organization', side_effect=AssertionError('Cached suggestions must be reused')):
            self.page.generate(); self.app.processEvents()
            self.assertFalse(self.page.is_running())
        self.assertIn('cached', self.page.status.text())

    def test_close_during_initial_plan_list_does_not_start_deferred_generation(self):
        release = Event()
        def slow_list():
            release.wait(2)
            return ()
        scan = loose(); self.window.scan_result = scan; self.window._sync_insights()
        with patch('ui.organization_worker.OrganizationStore.list_plans', side_effect=slow_list):
            self.window.show(); self.window._inspect_organization(scan.files[0].path)
            self.assertIsNotNone(self.page.pending_path)
            self.window.close(); release.set()
            self.wait(lambda: not self.page.is_running())
        self.assertIsNone(self.page.pending_path)
        self.assertIsNone(self.page.plan)
        self.app.processEvents()
        self.assertFalse(self.page.is_running())
