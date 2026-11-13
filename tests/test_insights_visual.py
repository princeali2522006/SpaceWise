"""Visuals use existing summaries, honest denominators and stable Qt widgets."""
from dataclasses import replace
import unittest
from unittest.mock import patch
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QPushButton, QPlainTextEdit

import test_insights_ui as fixtures
from test_insights import snapshot, GIB
from core.scanner import CategorySummary
from core.insights import Insight, generate_insights
from core.history import ScanHistoryStore
from ui.dashboard_page import DonutChart, PALETTE
from ui.design import CATEGORY_COLORS
from ui.insights_visuals import category_slices, insight_fraction, ProportionStrip, percentage


class CategoryVisualTests(unittest.TestCase):
    def test_known_colors_and_exact_category_proportions(self):
        scan=snapshot((('a.mp4',800),('b.pdf',190),('c.py',5),('d.bin',5)))
        slices,note=category_slices(scan)
        self.assertEqual({item.key:item.size for item in slices},{'Videos':800,'Documents':190,'Other':10})
        self.assertEqual(sum(item.size for item in slices),1000)
        self.assertAlmostEqual(sum(item.fraction for item in slices),1)
        self.assertEqual(slices[-1].members,(('Code',5),('Other',5)))
        self.assertEqual(slices[0].fraction,.8)
        self.assertIs(PALETTE,CATEGORY_COLORS)

    def test_tiny_bytes_are_grouped_without_inflation(self):
        scan=snapshot((('large.mp4',1000000),('tiny.pdf',1)))
        slices,_=category_slices(scan)
        self.assertEqual(slices[-1].size,1)
        self.assertEqual(slices[-1].fraction,1/1000001)
        self.assertEqual(percentage(slices[-1].fraction),'<0.1%')

    def test_empty_and_zero_byte_paths_have_no_false_percentages(self):
        for scan in (snapshot(),snapshot((('a.bin',0),))):
            slices,note=category_slices(scan)
            self.assertEqual(slices,())
            self.assertEqual(note,'No logical bytes to break down.')

    def test_invalid_totals_and_negative_sizes_are_explicitly_unavailable(self):
        scan=snapshot((('a.mp4',100),))
        for summaries in ((CategorySummary('Videos',99,1,()),),(CategorySummary('Videos',-1,1,()),),()):
            slices,note=category_slices(replace(scan,categories=summaries))
            self.assertEqual(slices,())
            self.assertIn('unavailable',note)

    def test_partial_and_unclassified_summaries_stay_accurate(self):
        scan=replace(snapshot((('a.bin',100),)),categories=(CategorySummary('<unusual>',100,1,()),),inaccessible_items=1)
        slices,note=category_slices(scan)
        self.assertEqual(slices[0].key,'Other')
        self.assertEqual(slices[0].members,(('<unusual>',100),))
        self.assertEqual(slices[0].fraction,1)
        self.assertIn('Observed paths only',note)

    def test_no_share_for_savings_unknown_or_invalid_denominators(self):
        scan=snapshot((('a.bin',100),))
        item=Insight('id','concentration','title','explanation',(),(),60,'Measured','Medium','Explorer')
        self.assertEqual(insight_fraction(item,scan),.6)
        self.assertIsNone(insight_fraction(replace(item,kind='duplicates'),scan))
        self.assertIsNone(insight_fraction(item,snapshot()))
        self.assertIsNone(insight_fraction(replace(item,impact_bytes=101),scan))
        self.assertIsNone(insight_fraction(replace(item,impact_bytes=-1),scan))


class InsightsVisualUITests(unittest.TestCase):
    setUpClass=classmethod(fixtures.InsightsUITests.setUpClass.__func__)
    setUp=fixtures.InsightsUITests.setUp
    tearDown=fixtures.InsightsUITests.tearDown
    wait=fixtures.InsightsUITests.wait
    show_scan=fixtures.InsightsUITests.show_scan

    def test_donut_reuses_overview_chart_and_legend_colors(self):
        self.show_scan(snapshot((('a.mp4',800),('b.pdf',190),('c.py',5),('d.bin',5))))
        breakdown=self.page.breakdown
        self.assertIsInstance(breakdown.chart,DonutChart)
        self.assertEqual(breakdown.chart.values,{'Videos':800,'Documents':190,'Other':10})
        for item,widgets in zip(breakdown.slices,breakdown.legend_rows):
            self.assertEqual(widgets[0].pixmap().toImage().pixelColor(6,6).name(),CATEGORY_COLORS[item.key].lower())
            self.assertEqual(widgets[2].text(),__import__('ui.formatting',fromlist=['format_size']).format_size(item.size))
        self.assertEqual(self.window.dashboard.chart.values,{})

    def test_scroll_refresh_and_navigation_do_not_rebuild_category_data(self):
        self.show_scan(snapshot((('a.mp4',4*GIB),('b.zip',GIB))))
        chart=self.page.breakdown.chart
        builds=self.page.breakdown.build_count
        with patch('ui.insights_worker.generate_insights',side_effect=AssertionError('Unnecessary calculation')):
            for index in range(20):
                self.page.page_scroll.verticalScrollBar().setValue(index*10)
                self.window.nav_buttons[0].click();self.window.nav_buttons[4].click()
                self.app.processEvents()
            QTest.qWait(100)
        self.assertEqual(self.page.breakdown.build_count,builds)
        self.assertIs(self.page.breakdown.chart,chart)
        self.page.refresh();self.wait(lambda:not self.page.is_running())
        self.assertEqual(self.page.breakdown.build_count,builds)

    def test_empty_partial_and_missing_duplicate_results(self):
        self.show_scan(snapshot())
        self.assertEqual(self.page.breakdown.chart.values,{'Other':0})
        self.assertIn('No logical bytes',self.page.breakdown.note.text())
        self.assertEqual(self.page.metric_values['savings'].text(),'Unavailable')
        partial=replace(snapshot((('a.mp4',GIB),)),inaccessible_items=1)
        self.page.set_context(partial,database_path=self.database)
        self.wait(lambda:not self.page.is_running())
        self.assertEqual(sum(self.page.breakdown.chart.values.values()),GIB)
        self.assertIn('Observed paths only',self.page.breakdown.note.text())
        self.assertIn('excluded',self.page.data_status_label.text())

    def test_folder_title_and_static_strip_use_exact_share(self):
        self.show_scan(snapshot((('dominant/a.mp4',7*GIB),('elsewhere/b.bin',3*GIB))))
        card=next(self.page.cards_layout.itemAt(i).widget() for i in range(self.page.cards_layout.count())
                  if str(self.page.cards_layout.itemAt(i).widget().property('insightId')).startswith('folder:'))
        strip=card.findChild(ProportionStrip)
        self.assertEqual(strip.fraction,.7)
        from PySide6.QtWidgets import QLabel
        self.assertTrue(any('One folder uses 70.0%' in label.text() for label in card.findChildren(QLabel)))
        card.findChild(QPushButton,'evidenceToggle').click()
        self.assertTrue(card.findChild(QPlainTextEdit).isReadOnly())

    def test_direction_icons_and_comparison_values_remain_exact(self):
        old=snapshot((('a.mp4',2*GIB),('b.bin',GIB)),date='2026-11-09T12:00:00+00:00')
        ScanHistoryStore(self.database).save_scan(old)
        self.show_scan(snapshot((('a.mp4',3*GIB),)))
        comparison=self.page.bundle.report.comparison
        self.assertEqual(comparison.bytes_change.delta,0)
        self.assertEqual(comparison.files_change.delta,-1)
        self.assertEqual(self.page.change_icons['size'].accessibleName(),'No change')
        self.assertEqual(self.page.change_icons['files'].accessibleName(),'Decrease')
        self.assertEqual(self.page.change_values['files'].text(),'-1')
        directions={name.full_text:arrow.accessibleName() for row,arrow,dot,name,delta in self.page.category_change_rows if row.isVisible()}
        self.assertEqual(directions,{'Other':'Decrease','Videos':'Increase'})
        self.assertFalse(self.page.comparison_table.isVisible())
        self.page.comparison_toggle.click();self.assertTrue(self.page.comparison_table.isVisible())

    def test_small_layout_and_expansion_preserve_bounded_visuals(self):
        self.show_scan(snapshot((('media/a.mp4',4*GIB),('b.zip',GIB))))
        bundle=self.page.bundle
        for width in (1180,900,1500,900):
            self.window.resize(width,620 if width==900 else 760)
            self.app.processEvents()
            self.assertEqual(self.page.page_scroll.horizontalScrollBar().maximum(),0)
            self.assertLessEqual(self.page.breakdown.chart.width(),154)
            toggle=self.page.cards_layout.itemAt(0).widget().findChild(QPushButton,'evidenceToggle')
            toggle.click();toggle.click();self.app.processEvents()
        self.assertIs(self.page.bundle,bundle)
        self.assertFalse(self.page.is_running())
