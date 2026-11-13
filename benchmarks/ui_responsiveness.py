"""Repeated offscreen UI dispatch/paint timings on synthetic metadata only."""
import os
os.environ['QT_QPA_PLATFORM'] = 'offscreen'
import sys
from pathlib import Path
import argparse
import json
import time
import statistics
import ast
import subprocess
from dataclasses import replace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / '.venv/Lib/site-packages'))
sys.path.insert(0, str(ROOT / 'tests'))
from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QFontDatabase
from PySide6.QtTest import QTest
from PySide6.QtCore import Qt
from core.duplicates import DuplicateAnalysis, DuplicateGroup
from core.insights import generate_insights
from ui.insights_worker import InsightBundle
from ui.main_window import MainWindow
from test_insights import snapshot, GIB


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--baseline-duplicates', action='store_true', help='Use unchanged duplicate page/model from local 0af88c9 for a controlled comparison.')
    args = parser.parse_args()
    app = QApplication([]); app.setStyle('Fusion')
    if args.baseline_duplicates:
        from ui import duplicates_page, main_window
        source = subprocess.run(['git','show','0af88c9:ui/duplicates_page.py'], capture_output=True, check=True, text=True, encoding='utf-8').stdout
        tree = ast.parse(source)
        nodes = [node for node in tree.body if isinstance(node, ast.ClassDef) and node.name in ('DuplicateResultsModel','DuplicatesPage')]
        namespace = duplicates_page.__dict__.copy()
        from PySide6.QtCore import QSortFilterProxyModel
        namespace['QSortFilterProxyModel'] = QSortFilterProxyModel
        exec(compile(ast.Module(body=nodes, type_ignores=[]), '<local-baseline-0af88c9>', 'exec'), namespace)
        main_window.DuplicatesPage = namespace['DuplicatesPage']
    for name in ('segoeui.ttf', 'segoeuib.ttf', 'seguisb.ttf'):
        QFontDatabase.addApplicationFont(str(Path(os.environ.get('WINDIR', 'C:/Windows'))/'Fonts'/name))
    with patch('ui.main_window.discover_local_drives', return_value=()), patch('ui.main_window.default_history_path', return_value=''):
        window = MainWindow()
    window._history_loaded = True
    window.show(); app.processEvents()
    page = window.insights
    scan = snapshot((('Videos/a.mp4', 4*GIB), ('Videos/b.mp4', 2*GIB), ('archive.zip', GIB)))
    bundle = InsightBundle(generate_insights(scan), (), None, 'No synthetic history')
    def events():
        for _ in range(4): app.processEvents()
    def measure(fn):
        values=[]
        for _ in range(3):
            start=time.perf_counter(); fn(); events(); values.append((time.perf_counter()-start)*1000)
        return {'median':statistics.median(values),'minimum':min(values),'maximum':max(values)}
    groups=tuple(DuplicateGroup(i+100, f'{i:064x}', (f'C:/synthetic/a/{i}.bin',f'C:/synthetic/b/{i}.bin'),2) for i in range(6895))
    analysis=DuplicateAnalysis(groups,(),13790,13790,627)
    window.nav_buttons[2].click(); events()
    duplicates=measure(lambda:window.duplicates.set_result(analysis))
    fresh_results = iter(tuple(replace(analysis, groups=tuple(list(groups))) for _ in range(3)))
    fresh_duplicates=measure(lambda:window.duplicates.set_result(next(fresh_results)))
    window.duplicates.set_result(analysis)
    reuse_duplicates=measure(lambda:window.duplicates.set_result(analysis))
    sort_orders=iter((Qt.SortOrder.DescendingOrder,Qt.SortOrder.AscendingOrder,Qt.SortOrder.DescendingOrder))
    duplicate_sort=measure(lambda:window.duplicates.groups_table.sortByColumn(3,next(sort_orders)))
    navigation=measure(lambda:[window.nav_buttons[index].click() for index in (0,2,3,2,0)])
    window.nav_buttons[4].click(); events()
    def render():
        page._clear_report(); page._completed(page._generation,bundle)
    rendering=measure(render)
    reuse_rendering=measure(lambda:page._completed(page._generation,bundle))
    from ui import insights_worker
    history_calls=[]
    def history(*args,**kwargs):
        history_calls.append(1); return None,(),None,'Synthetic history unavailable'
    def wait():
        for _ in range(3000):
            app.processEvents()
            pending=getattr(page,'_refresh_timer',None)
            if not page.is_running() and not (pending is not None and pending.isActive()): return
            QTest.qWait(2)
        raise RuntimeError('Worker did not settle')
    with patch.object(insights_worker,'comparison_history',side_effect=history):
        start=time.perf_counter()
        for _ in range(3): page.set_context(scan); wait()
        context_ms=(time.perf_counter()-start)*1000
        equivalent_jobs=len(history_calls)
        history_calls.clear()
        for _ in range(30): page.refresh()
        wait()
        refresh_jobs=len(history_calls)
        history_calls.clear()
        for index in range(40):
            page.page_scroll.verticalScrollBar().setValue(index*10)
            events()
        scroll_jobs=len(history_calls)
    window.close(); events()
    report={'note':'Three repeats; dispatch plus Qt event processing, offscreen Fusion. Navigation row is five sidebar transitions. No scanning or hashing. Equivalent context count includes initial population.',
            'duplicate_6895_groups_ms':duplicates,'five_navigation_transitions_ms':navigation,
            'fresh_duplicate_6895_groups_ms':fresh_duplicates, 'reuse_duplicate_result_ms':reuse_duplicates,
            'duplicate_size_sort_ms':duplicate_sort,
            'baseline_duplicate_page_from_0af88c9':args.baseline_duplicates,
            'insight_clear_and_present_ms':rendering,'three_equivalent_contexts_ms':context_ms,
            'identical_insight_present_ms':reuse_rendering,
            'equivalent_context_jobs':equivalent_jobs,'thirty_refresh_burst_jobs':refresh_jobs,'scroll_jobs':scroll_jobs}
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(report,indent=2),encoding='utf-8')
    print(json.dumps(report,indent=2))


if __name__=='__main__': main()
