"""Bounded GUI presentation/paint timings; no filesystem scanning or hashing."""
import os
os.environ['QT_QPA_PLATFORM']='offscreen'
from pathlib import Path
import sys,json,argparse,statistics
from time import perf_counter
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT));sys.path.insert(0,str(ROOT/'.venv/Lib/site-packages'));sys.path.insert(0,str(ROOT/'tests'))
from PySide6.QtGui import QFontDatabase
from PySide6.QtWidgets import QApplication
from ui.main_window import MainWindow
from ui.insights_worker import InsightBundle
from core.insights import generate_insights,DuplicateEvidence,CleanupEvidence
from core.duplicates import DuplicateGroup,DuplicateAnalysis
from core.recommendations import CleanupRecommendations,FileReviewOpportunity
from benchmarks.insight_checkpoint import fixture
from test_insights import snapshot,GIB


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--output',type=Path,required=True);args=parser.parse_args()
    app=QApplication([]);app.setStyle('Fusion')
    for name in ('segoeui.ttf','segoeuib.ttf','seguisb.ttf'):QFontDatabase.addApplicationFont(str(Path(os.environ.get('WINDIR','C:/Windows'))/'Fonts'/name))
    with patch('ui.main_window.discover_local_drives',return_value=()),patch('ui.main_window.default_history_path',return_value=''):
        window=MainWindow()
    window._history_loaded=True;window.show();app.processEvents();page=window.insights
    small=snapshot((('VM/work.vhdx',40*GIB),('VM/linux.vmdk',20*GIB),('Videos/a.mp4',12*GIB),('Archive/copy.mp4',12*GIB),('Downloads/backup.zip',8*GIB),('Downloads/setup.msi',2*GIB)))
    group=DuplicateGroup(12*GIB,'a'*64,(small.files[2].path,small.files[3].path),2)
    dup=DuplicateEvidence(small,DuplicateAnalysis((group,),(),2,2))
    installer=FileReviewOpportunity(small.files[5],180)
    cleanup=CleanupEvidence(small,CleanupRecommendations((),(installer,),(),1,(),False,installer_candidates=(installer,)))
    cases=((small,dup,cleanup),(fixture(100000),None,None))
    def measure(function,repetitions=3):
        values=[]
        for _ in range(repetitions):
            start=perf_counter();function()
            for _ in range(4):app.processEvents()
            values.append((perf_counter()-start)*1000)
        return {'median':statistics.median(values),'minimum':min(values),'maximum':max(values)}
    results=[]
    for scan,duplicate,metadata in cases:
        report=generate_insights(scan,duplicates=duplicate,cleanup=metadata) # Untimed metadata engine.
        bundle=InsightBundle(report,(),None,'No benchmark history')
        page.set_context(scan,duplicate,metadata)
        page._dirty=False;page._refresh_timer.stop() # Deliver precomputed fixture report, no worker launch.
        window.nav_buttons[4].click();app.processEvents()
        slot_values=[]
        def fresh():
            page._clear_report();page._completed(page._generation,bundle)
            slot_values.append(page.timings_ms[-1][1])
        fresh_ms=measure(fresh)
        build_count=page.breakdown.build_count
        cached_ms=measure(lambda:page._completed(page._generation,bundle),10)
        paint_ms=measure(lambda:page.breakdown.chart.grab())
        assert page.breakdown.build_count==build_count
        results.append({'paths':len(scan.files),'findings':len(report.insights),'chart_slices':len(page.breakdown.slices),
                        'fresh_presentation_ms':fresh_ms,'cached_delivery_ms':cached_ms,'chart_grab_paint_ms':paint_ms,
                        'presentation_slot_ms':{'median':statistics.median(slot_values),'minimum':min(slot_values),'maximum':max(slot_values)},
                        'category_rebuilds_during_cached_deliveries':page.breakdown.build_count-build_count})
    window.close();app.processEvents()
    output={'note':'Offscreen Fusion; three fresh/paint repetitions and ten cached deliveries. Input creation and insight generation excluded. Different report shapes; not a throughput comparison. No scans, hashes or SQL. Fresh timing includes clearing/rebuilding presentation; chart grab includes forced pixmap rendering.', 'results':results}
    args.output.parent.mkdir(parents=True,exist_ok=True);args.output.write_text(json.dumps(output,indent=2),encoding='utf-8');print(json.dumps(output,indent=2))


if __name__=='__main__':main()
