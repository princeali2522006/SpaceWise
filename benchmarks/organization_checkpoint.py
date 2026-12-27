"""Bounded synthetic generation + controlled metadata and Qt measurements."""
import json
from pathlib import Path
import statistics
import sys
import tempfile
from time import perf_counter, process_time
import tracemalloc
import unittest.mock

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT/'tests'), str(ROOT/'.venv/Lib/site-packages')]
from docs.sprint6.verify import application
from PySide6.QtCore import QTimer
from PySide6.QtTest import QTest
from test_organization import loose, selected_plan
from core.organization import analyze_organization, validate_plan, revise_plan
from ui.main_window import MainWindow

OUTPUT = ROOT/'docs/sprint6'
SUFFIX = '-150pct' if '--150pct' in sys.argv else ''

def timing(callback, repeats=5):
    samples, cpu_samples = [], []
    for _ in range(repeats):
        start, cpu_start = perf_counter(), process_time()
        callback()
        samples.append((perf_counter()-start)*1000)
        cpu_samples.append((process_time()-cpu_start)*1000)
    return {'median_ms': statistics.median(samples), 'minimum_ms': min(samples), 'maximum_ms': max(samples),
            'samples_ms': samples, 'cpu_median_ms': statistics.median(cpu_samples), 'cpu_samples_ms': cpu_samples}


def main():
    app = application(); measurements = {}
    for count in (() if '--render-only' in sys.argv else (10000, 50000)):
        scan = loose(count=count)
        measurements[f'synthetic_{count}'] = timing(lambda: analyze_organization(scan))
        if '--timing-only' not in sys.argv:
            tracemalloc.start(); analyze_organization(scan)
            _, peak = tracemalloc.get_traced_memory(); tracemalloc.stop()
            measurements[f'synthetic_{count}']['peak_python_allocation_mib'] = peak/1024**2
    with tempfile.TemporaryDirectory(prefix='spacewise-organize-fixture-', dir=ROOT) as directory:
        root = Path(directory)
        for i in range(100): (root/f'photo-{i}.jpg').write_bytes(b'0123456789')
        (root/'Pictures').mkdir()
        from core.organization import new_plan
        plan = new_plan(analyze_organization(loose(str(root), count=100)))
        plan = revise_plan(plan, {entry.entry_id:{'selected': True} for entry in plan.entries})
        if '--render-only' not in sys.argv:
            measurements['metadata_validation_100_temporary_files'] = timing(lambda: validate_plan(plan))
    if '--timing-only' in sys.argv:
        previous = json.loads((OUTPUT/'measurements.json').read_text(encoding='utf-8'))
        for label, values in measurements.items():
            if label in previous: previous[label].update(values)
            else: previous[label] = values
        previous = {label: previous[label] for label in measurements}
        previous['timing_note'] = 'Five repeated timing samples rerun without concurrent test or benchmark jobs. Python allocation peaks measured separately under tracemalloc.'
        (OUTPUT/'measurements.json').write_text(json.dumps(previous, indent=2), encoding='utf-8')
        print(json.dumps(measurements, indent=2)); return
    with tempfile.TemporaryDirectory(prefix='spacewise-organize-render-') as directory:
        database = str(Path(directory)/'history.sqlite3')
        with unittest.mock.patch('ui.main_window.discover_local_drives', return_value=()), unittest.mock.patch('ui.main_window.default_history_path', return_value=database):
            window = MainWindow()
        window._history_loaded = True
        page = window.organize
        window._navigate_insight('Organize', ''); window.show()
        def wait():
            for _ in range(10000):
                app.processEvents()
                if not page.is_running(): return
                QTest.qWait(2)
            raise RuntimeError('Organization job timeout')
        wait(); window.resize(1180, 760); app.processEvents()
        window.grab().save(str(OUTPUT/f'organize-empty-1180{SUFFIX}.png'))
        scan = loose(count=10000)
        window.scan_result = scan; window._sync_insights()
        intervals = []; last = [perf_counter()]
        def heartbeat():
            now=perf_counter(); intervals.append((now-last[0])*1000); last[0]=now
        timer = QTimer(); timer.setInterval(5); timer.timeout.connect(heartbeat); timer.start()
        page.generate(); wait(); timer.stop()
        measurements['generation_10000_ui_heartbeat_maximum_ms'] = max(intervals, default=0)
        measurements['qt_model_bind_5000'] = timing(lambda: page.model.set_entries(page.plan.entries))
        page.table.setCurrentIndex(page.proxy.index(0, 0))
        navigation = []
        for _ in range(20):
            for index in (0, 5, 1, 5, 2, 5):
                start=perf_counter(); window.nav_buttons[index].click(); app.processEvents()
                navigation.append((perf_counter()-start)*1000)
        measurements['navigation_dispatch_and_events'] = {'median_ms':statistics.median(navigation), 'minimum_ms':min(navigation), 'maximum_ms':max(navigation), 'samples':len(navigation)}
        for width, height in ((1180,760), (900,620), (1450,850)):
            window.resize(width,height); app.processEvents()
            page.page_scroll.verticalScrollBar().setValue(0); app.processEvents()
            window.grab().save(str(OUTPUT/f'organize-suggestions-{width}{SUFFIX}.png'))
            measurements[f'layout_{width}'] = {'page_viewport_width':page.page_scroll.viewport().width(), 'content_width':page.page_scroll.widget().width(), 'horizontal_page_scroll_max':page.page_scroll.horizontalScrollBar().maximum()}
        window.resize(1180,760)
        page.table.selectRow(0)
        page._bulk({'selected':True}); page.details_button.click(); app.processEvents()
        page.page_scroll.verticalScrollBar().setValue(page.page_scroll.verticalScrollBar().maximum()); app.processEvents()
        window.grab().save(str(OUTPUT/f'organize-preview-1180{SUFFIX}.png'))
        page.save(); wait(); page.refresh_saved(); wait(); page.open_saved(); wait()
        page.page_scroll.verticalScrollBar().setValue(page.page_scroll.verticalScrollBar().maximum()); app.processEvents()
        window.grab().save(str(OUTPUT/f'organize-saved-1180{SUFFIX}.png'))
        long_scan = loose(root='C:/Example/'+('long-folder-'*20))
        window.scan_result = long_scan; window._sync_insights(); page.generate(); wait()
        window.resize(900,620)
        if page.details.isVisible(): page._toggle_details()
        app.processEvents()
        page.page_scroll.verticalScrollBar().setValue(page.page_scroll.verticalScrollBar().maximum()); app.processEvents()
        window.grab().save(str(OUTPUT/f'organize-long-paths-900{SUFFIX}.png'))
        window.insights.cancel(); page.cancel(); wait()
        for _ in range(2000):
            app.processEvents()
            if not window.insights.is_running(): break
            QTest.qWait(2)
        window.close(); app.processEvents()
    filename = 'measurements.json' if '--render-only' not in sys.argv else f'visual-checks{SUFFIX}.json'
    (OUTPUT/filename).write_text(json.dumps(measurements, indent=2), encoding='utf-8')
    print(json.dumps(measurements, indent=2))

if __name__ == '__main__': main()
