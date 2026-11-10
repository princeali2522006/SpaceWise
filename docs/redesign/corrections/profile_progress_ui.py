"""Compare a synthetic rapid stage burst with direct vs coalesced GUI refreshes."""

import json
import os
from pathlib import Path
import statistics
import sys
import time

ROOT = Path(__file__).resolve().parents[3]
os.environ["QT_QPA_PLATFORM"] = "offscreen"
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / ".venv" / "Lib" / "site-packages"))
from PySide6.QtGui import QFontDatabase
from PySide6.QtWidgets import QApplication
from PySide6.QtTest import QTest
from core.duplicates import DuplicateProgress
from ui.duplicates_page import DuplicatesPage
from ui.design import STYLESHEET


def main():
    app = QApplication([])
    app.setStyle("Fusion")
    for font in ("segoeui.ttf", "segoeuib.ttf", "seguisb.ttf", "seguisym.ttf"):
        QFontDatabase.addApplicationFont("C:/Windows/Fonts/" + font)
    results = {}
    for mode in ("direct", "coalesced"):
        page = DuplicatesPage()
        page.setStyleSheet(STYLESHEET)
        page.resize(1000, 760)
        page.show(); page.set_analyzing(); app.processEvents()
        paints = []
        original = page.set_progress

        def counted(value):
            started = time.perf_counter()
            original(value)
            paints.append(time.perf_counter() - started)

        page.set_progress = counted
        values = []
        for index in range(200):
            value = DuplicateProgress(index, 1000, index*.5, index, index*1024**2,
                                      stage="verifying SHA-256" if index % 2 else "validating file paths")
            started = time.perf_counter()
            (page.set_progress if mode == "direct" else page.queue_progress)(value)
            app.processEvents()
            values.append((time.perf_counter() - started)*1000)
        # Include final rendering cost but report the deliberate timer wait separately.
        started = time.perf_counter()
        QTest.qWait(140)
        app.processEvents()
        settle_ms = (time.perf_counter() - started)*1000
        if "Processed: 199" not in page.progress_details.text():
            raise AssertionError("Latest counters were not displayed")
        results[mode] = {"received_updates": 200, "applied_updates": len(paints),
                         "dispatch_and_paint_ms": {"median": statistics.median(values),
                                                   "minimum": min(values), "maximum": max(values), "total": sum(values)},
                         "set_progress_cpu_wall_ms": sum(paints)*1000,
                         "settle_including_intentional_wait_ms": settle_ms}
        page.close()
    output = {"note": "One rapid synthetic burst, offscreen Qt with event processing; not an end-to-end analysis speedup. Timer latency is 100 ms.",
              "results": results}
    Path(__file__).with_name("progress-ui-comparison.json").write_text(json.dumps(output, indent=2), encoding="utf-8")
    print(json.dumps(output, indent=2))


if __name__ == "__main__":
    main()
