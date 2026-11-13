"""Render actual Insights widgets from invented metadata and temporary history."""

import os
os.environ['QT_QPA_PLATFORM'] = 'offscreen'
from pathlib import Path
import sys
import argparse
import tempfile
import json
from threading import Event
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / '.venv' / 'Lib' / 'site-packages'))
sys.path.insert(0, str(ROOT / 'tests'))
from PySide6.QtGui import QFontDatabase
from PySide6.QtCore import QEvent
from PySide6.QtWidgets import QApplication
from PySide6.QtTest import QTest
from test_insights import snapshot, GIB
from core.history import ScanHistoryStore
from core.insights import DuplicateEvidence, CleanupEvidence, generate_insights
from core.duplicates import DuplicateAnalysis, DuplicateGroup
from core.recommendations import CleanupRecommendations, FileReviewOpportunity
from ui.main_window import MainWindow


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=Path(__file__).parent)
    output = parser.parse_args().output
    output.mkdir(parents=True, exist_ok=True)
    app = QApplication([])
    app.setStyle('Fusion')
    for name in ('segoeui.ttf', 'segoeuib.ttf', 'seguisb.ttf', 'seguisym.ttf'):
        QFontDatabase.addApplicationFont(str(Path(os.environ.get('WINDIR', 'C:/Windows')) / 'Fonts' / name))
    if 'Segoe UI' not in QFontDatabase.families():
        raise RuntimeError('Installed Segoe UI unavailable for accurate offscreen rendering.')
    notes = []
    def events():
        for _ in range(8): app.processEvents()
    def wait(predicate):
        for _ in range(3000):
            app.processEvents()
            if predicate(): return
            QTest.qWait(2)
        raise RuntimeError('Synthetic rendering operation timed out')
    with tempfile.TemporaryDirectory(prefix='spacewise-insights-render-') as temporary:
        database = str(Path(temporary) / 'history.sqlite3')
        with patch('ui.main_window.discover_local_drives', return_value=()), patch('ui.main_window.default_history_path', return_value=database):
            window = MainWindow()
        window._history_loaded = True
        page = window.insights
        window.nav_buttons[4].click()
        window.show(); events()
        def capture(name, size=(1180, 760), comparison=False):
            window.resize(*size); events()
            if comparison:
                page.comparison_toggle.setChecked(comparison is True)
                page.page_scroll.ensureWidgetVisible(page.comparison_table if comparison is True else page.comparison_metrics, 0, 0)
            else:
                page.page_scroll.verticalScrollBar().setValue(0)
            events()
            window.grab().save(str(output / (name + '.png')))
            notes.append({'name': name, 'logical_size': [window.width(), window.height()],
                          'device_pixel_ratio': window.devicePixelRatioF(),
                          'page_horizontal_overflow': page.page_scroll.horizontalScrollBar().maximum(),
                          'insight_cards': page.cards_layout.count()})
        capture('01-empty')
        entries = (('Virtual Machines/work.vhdx', 40*GIB), ('Virtual Machines/linux.vmdk', 20*GIB),
                   ('Videos/project.mp4', 12*GIB), ('Archive/project-copy.mp4', 12*GIB),
                   ('Downloads/backup.zip', 8*GIB), ('Downloads/setup.msi', 2*GIB), ('Documents/report.pdf', 10*1024**2))
        scan = snapshot(entries, root='C:/SpaceWise Synthetic Fixture')
        before = snapshot(tuple((name, size//2) for name, size in entries), root=scan.root_path, date='2026-11-01T12:00:00+00:00')
        ScanHistoryStore(database).save_scan(before)
        group = DuplicateGroup(12*GIB, 'a'*64, (scan.files[2].path, scan.files[3].path), 2)
        duplicate = DuplicateEvidence(scan, DuplicateAnalysis((group,), (), 2, 2, 3.2))
        installer = FileReviewOpportunity(scan.files[5], 180)
        cleanup = CleanupEvidence(scan, CleanupRecommendations((), (installer,), (), 1, (), False, installer_candidates=(installer,)))
        entered, release = Event(), Event()
        def controlled(scan, **kwargs):
            entered.set()
            release.wait(3)
            return generate_insights(scan, **kwargs)
        with patch('ui.insights_worker.generate_insights', side_effect=controlled):
            page.set_context(scan, duplicate, cleanup, database)
            wait(entered.is_set)
            capture('02-loading')
            release.set()
            wait(lambda: not page.is_running() and page.bundle is not None)
        capture('03-results')
        first_card = page.cards_layout.itemAt(0).widget()
        first_card.findChild(__import__('PySide6.QtWidgets', fromlist=['QPushButton']).QPushButton, 'evidenceToggle').click()
        capture('10-evidence-expanded')
        first_card.findChild(__import__('PySide6.QtWidgets', fromlist=['QPushButton']).QPushButton, 'evidenceToggle').click()
        entered.clear(); release.clear()
        with patch('ui.insights_worker.generate_insights', side_effect=controlled):
            page.refresh()
            wait(entered.is_set)
            capture('11-refresh-keeps-results')
            release.set()
            wait(lambda: not page.is_running())
        capture('04-results-minimum', (900, 620))
        capture('14-comparison-summary',comparison='summary')
        capture('15-comparison-summary-minimum',(900,620),comparison='summary')
        capture('05-comparison', comparison=True)
        capture('06-comparison-minimum', (900, 620), comparison=True)
        page.set_context(scan, database_path=database, historical=True)
        wait(lambda: not page.is_running() and page.bundle is not None)
        capture('07-saved-missing-analysis')
        with patch('ui.insights_worker.generate_insights', side_effect=ValueError('controlled invalid metadata')):
            page.refresh()
            wait(lambda: not page.is_running())
            capture('08-error-with-previous-results')
        page.set_context(snapshot(), database_path=database)
        wait(lambda: not page.is_running() and page.bundle is not None)
        capture('09-empty-completed')
        partial = __import__('dataclasses').replace(scan,inaccessible_items=1)
        page.set_context(partial,database_path=database)
        wait(lambda:not page.is_running() and page.bundle is not None)
        capture('16-partial',(900,620))
        unusual = snapshot((('video.mp4',800),('document.pdf',190),('code.py',5),('other.bin',5)))
        page.set_context(unusual,database_path=database)
        wait(lambda:not page.is_running() and page.bundle is not None)
        capture('17-grouped-small-categories')
        smaller = snapshot(tuple((name,size//4) for name,size in entries),root=scan.root_path,date='2026-11-12T12:00:00+00:00')
        page.set_context(smaller,database_path=database)
        wait(lambda:not page.is_running() and page.bundle is not None)
        capture('18-comparison-reduction',comparison='summary')
        window.close(); window.deleteLater()
        app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    (output / 'render-notes.json').write_text(json.dumps(notes, indent=2), encoding='utf-8')
    print(f'Rendered {len(notes)} synthetic snapshots; no scans or hashes started.')


if __name__ == '__main__':
    main()
