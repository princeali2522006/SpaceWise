"""Press-time navigation and progressive disclosure on synthetic snapshots."""
import unittest
from unittest.mock import patch

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QPushButton, QPlainTextEdit, QLabel
from PySide6.QtTest import QTest

import test_insights_ui as fixtures
from test_insights import snapshot, earlier, GIB
from core.duplicates import DuplicateAnalysis, DuplicateGroup, DuplicateProgress
from core.insights import DuplicateEvidence, CleanupEvidence
from core.recommendations import CleanupRecommendations, FileReviewOpportunity
from core.history import ScanHistoryStore


class FinalSprint5UXTests(unittest.TestCase):
    setUpClass = classmethod(fixtures.InsightsUITests.setUpClass.__func__)
    setUp = fixtures.InsightsUITests.setUp
    tearDown = fixtures.InsightsUITests.tearDown
    wait = fixtures.InsightsUITests.wait
    show_scan = fixtures.InsightsUITests.show_scan

    def rich_scan(self):
        scan = snapshot((('VM/work.vhdx',40*GIB),('VM/linux.vmdk',20*GIB),
                         ('Videos/a.mp4',12*GIB),('Archive/copy.mp4',12*GIB),
                         ('Downloads/backup.zip',8*GIB),('Downloads/setup.msi',2*GIB)))
        group = DuplicateGroup(12*GIB,'a'*64,(scan.files[2].path,scan.files[3].path),2)
        duplicate = DuplicateEvidence(scan,DuplicateAnalysis((group,),(),2,2))
        installer = FileReviewOpportunity(scan.files[5],180)
        cleanup = CleanupEvidence(scan,CleanupRecommendations((),(installer,),(),1,(),False,installer_candidates=(installer,)))
        self.page.set_context(scan,duplicate,cleanup,self.database)
        self.window.explorer.set_result(scan)
        self.window.nav_buttons[4].click();self.window.show()
        self.wait(lambda:not self.page.is_running() and self.page.bundle is not None)
        return scan

    def test_page_and_active_button_change_on_press_at_both_sizes(self):
        self.window.show();self.window.activateWindow();self.app.processEvents()
        for size in ((1180,760),(900,620)):
            self.window.resize(*size);self.app.processEvents()
            for index in (1,2,3,4,5,6,0):
                button=self.window.nav_buttons[index]
                QTest.mousePress(button,Qt.MouseButton.LeftButton)
                self.assertEqual(self.window.stack.currentIndex(),index)
                self.assertTrue(button.isChecked())
                self.assertTrue(button.hasFocus())
                self.assertEqual(sum(item.isChecked() for item in self.window.nav_buttons),1)
                QTest.mouseRelease(button,Qt.MouseButton.LeftButton)
                self.assertEqual(self.window.stack.currentIndex(),index)
                self.assertTrue(button.isChecked())

    def test_rapid_navigation_preserves_existing_page_objects(self):
        self.window.show();self.app.processEvents()
        pages=tuple(self.window.pages)
        for _ in range(4):
            for index in (4,0,3,1,2,6,5):
                self.window.nav_buttons[index].click()
                self.assertIs(self.window.stack.currentWidget(),pages[index])
                self.assertTrue(self.window.nav_buttons[index].isChecked())
        self.assertEqual(tuple(self.window.pages),pages)
        self.assertFalse(self.page.is_running())

    def test_keyboard_focus_space_and_shortcuts_activate_real_page(self):
        self.window.show();self.window.activateWindow();self.app.processEvents()
        button=self.window.nav_buttons[2];button.setFocus()
        self.assertEqual(self.window.stack.currentIndex(),0)  # Focus alone does not navigate.
        QTest.keyPress(button,Qt.Key.Key_Space)
        self.assertEqual(self.window.stack.currentIndex(),2)
        self.assertTrue(button.isChecked())
        QTest.keyRelease(button,Qt.Key.Key_Space)
        QTest.keyClick(button,Qt.Key.Key_5,Qt.KeyboardModifier.AltModifier)
        self.app.processEvents()
        self.assertEqual(self.window.stack.currentIndex(),4)
        self.assertTrue(self.window.nav_buttons[4].hasFocus())
        self.assertIn('QPushButton#navButton:focus',self.window.styleSheet())

    def test_programmatic_stack_switch_keeps_selection_in_sync(self):
        self.window.show();self.app.processEvents()
        for index in (3,1,4,0):
            self.window.stack.setCurrentIndex(index)
            self.assertTrue(self.window.nav_buttons[index].isChecked())
            self.assertEqual(sum(item.isChecked() for item in self.window.nav_buttons),1)

    def test_navigation_during_duplicate_progress_never_waits_for_release(self):
        self.window.duplicates.set_analyzing();self.window.show()
        for index in range(1000):self.window._duplicates_progress(DuplicateProgress(index,1000,index/10))
        for index in (4,0,3,2,1):
            button=self.window.nav_buttons[index]
            QTest.mousePress(button,Qt.MouseButton.LeftButton)
            self.assertEqual(self.window.stack.currentIndex(),index)
            self.assertTrue(button.isChecked())
            QTest.mouseRelease(button,Qt.MouseButton.LeftButton)

    def test_summary_cards_use_scan_bytes_counts_and_verified_savings(self):
        scan=self.rich_scan()
        self.assertEqual(self.page.metric_values['size'].text(),'94.0 GB')
        self.assertEqual(self.page.metric_values['files'].text(),'6')
        self.assertEqual(self.page.metric_values['savings'].text(),'12.0 GB')
        self.assertEqual(scan.scanned_size,94*GIB)
        findings={item.kind:item for item in self.page.bundle.report.insights}
        self.assertEqual(findings['archives'].logical_bytes,8*GIB)
        self.assertEqual(findings['older-installers'].logical_bytes,2*GIB)
        self.assertEqual(findings['duplicate-folders'].logical_bytes,24*GIB)
        self.assertIsNone(findings['duplicate-folders'].impact_bytes)  # No extra savings claim.
        self.assertFalse(self.page.scan_details.isVisible())
        self.page.scan_details_toggle.click()
        self.assertTrue(self.page.scan_details.isVisible())
        self.assertIn('logical',self.page.coverage_label.text().lower())

    def test_missing_evidence_never_becomes_zero_savings(self):
        self.show_scan(snapshot((('a.bin',GIB),)))
        self.assertEqual(self.page.metric_values['savings'].text(),'Unavailable')
        self.page.scan_details_toggle.click()
        self.assertIn('unavailable',self.page.duplicate_status.text())

    def test_collapsed_cards_hide_paths_actions_and_full_explanations(self):
        self.rich_scan()
        self.assertTrue(self.page.cards.findChildren(QPlainTextEdit))
        self.assertTrue(all(not widget.isVisible() for widget in self.page.cards.findChildren(QPlainTextEdit)))
        self.assertTrue(all(not button.isVisible() for button in self.page.cards.findChildren(QPushButton) if button.text().startswith('Review in ')))
        self.assertLessEqual(sum(self.page.cards_layout.itemAt(i).widget().isVisible() for i in range(self.page.cards_layout.count())),5)
        self.page.more_findings_button.click()
        self.assertEqual(sum(self.page.cards_layout.itemAt(i).widget().isVisible() for i in range(self.page.cards_layout.count())),self.page.cards_layout.count())
        card=self.page.cards_layout.itemAt(0).widget()
        measurement=card.findChild(QLabel,'insightMeasurement')
        self.assertEqual(measurement.text(),'12.0 GB')
        self.assertTrue(measurement.isVisible());self.assertGreater(measurement.width(),0)
        toggle=card.findChild(QPushButton,'evidenceToggle');toggle.click()
        editor=card.findChild(QPlainTextEdit)
        self.assertTrue(editor.isVisible());self.assertTrue(editor.isReadOnly())
        self.assertIn('C:/fixture/Videos/a.mp4',editor.toPlainText())
        self.assertTrue(any(label.pixmap() is not None and not label.pixmap().isNull() for label in card.findChildren(QLabel)))
        toggle.click();self.assertFalse(editor.isVisible())

    def test_expanded_review_actions_preserve_all_destinations(self):
        self.rich_scan();self.page.more_findings_button.click()
        seen=set()
        for index in range(self.page.cards_layout.count()):
            self.window.nav_buttons[4].click()
            card=self.page.cards_layout.itemAt(index).widget()
            card.findChild(QPushButton,'evidenceToggle').click()
            action=next(button for button in card.findChildren(QPushButton) if button.text().startswith('Review in '))
            destination=action.text().removeprefix('Review in ')
            self.assertTrue(action.isVisible());action.click();seen.add(destination)
            self.assertEqual(self.window.nav_buttons[self.window.stack.currentIndex()].text(),destination)
        self.assertEqual(seen,{'Explorer','Duplicates','Cleanup'})

    def test_comparison_summary_and_expanded_table_preserve_exact_results(self):
        old=snapshot((('a.bin',GIB),),date='2026-11-09T12:00:00+00:00')
        ScanHistoryStore(self.database).save_scan(old)
        self.show_scan(snapshot((('a.bin',GIB),('video.mp4',2*GIB))))
        comparison=self.page.bundle.report.comparison
        self.assertTrue(comparison.compatible)
        self.assertEqual(self.page.change_values['size'].text(),'+2.0 GB')
        self.assertEqual(self.page.change_values['files'].text(),'+1')
        self.assertIn('Videos +2.0 GB',self.page.category_changes.text())
        self.assertFalse(self.page.comparison_table.isVisible())
        self.page.comparison_toggle.click();self.assertTrue(self.page.comparison_table.isVisible())
        self.assertIn('200.0%',self.page.comparison_table.item(0,3).text())
        self.assertEqual(comparison.bytes_change.delta,2*GIB)
        self.assertEqual(comparison.previous_date,old.completed_at)
        table=self.page.comparison_table
        self.page.comparison_toggle.click();self.page.comparison_toggle.click()
        self.assertIs(self.page.comparison_table,table)

    def test_disclosure_scrolling_and_navigation_do_not_generate_insights(self):
        self.rich_scan();bundle=self.page.bundle
        with patch('ui.insights_worker.generate_insights',side_effect=AssertionError('Unexpected generation')):
            for _ in range(3):
                self.page.scan_details_toggle.click();self.page.comparison_toggle.click()
                self.page.more_findings_button.click()
                self.page.cards_layout.itemAt(0).widget().findChild(QPushButton,'evidenceToggle').click()
                self.page.page_scroll.verticalScrollBar().setValue(120)
                self.window.nav_buttons[0].click();self.window.nav_buttons[4].click()
                self.app.processEvents()
            QTest.qWait(100)
        self.assertIs(self.page.bundle,bundle);self.assertFalse(self.page.is_running())

    def test_long_scan_context_elides_with_complete_literal_access(self):
        root='C:/'+('unbroken-name-'*40)+'<literal>'
        self.show_scan(snapshot((('a.bin',GIB),),root=root))
        self.window.resize(900,620);self.app.processEvents()
        self.assertIn(root,self.page.context_label.full_text)
        self.assertIn('Nov 10, 2026',self.page.context_label.text())
        self.assertIn('\u2026',self.page.context_label.text())
        self.assertEqual(self.page.context_label.accessibleName(),self.page.context_label.full_text)
        self.assertIn('&lt;literal&gt;',self.page.context_label.toolTip())
        self.assertEqual(self.page.page_scroll.horizontalScrollBar().maximum(),0)
