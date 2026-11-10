"""Final correction snapshots with synthetic in-memory metadata with fabricated in-memory data.

No scans, database sessions, hashing, or file-reveal actions are started.
Run with the repository's working system Python; uses existing Qt and fonts.
"""

import os
os.environ["QT_QPA_PLATFORM"] = "offscreen"
import sys
from pathlib import Path
import json
import argparse
import time
from unittest.mock import patch

REPOSITORY = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPOSITORY))
sys.path.insert(0, str(REPOSITORY / ".venv" / "Lib" / "site-packages"))

from PySide6.QtGui import QFontDatabase
from PySide6.QtCore import QEvent
from PySide6.QtWidgets import QApplication, QLabel, QScrollArea
from core.scanner import ScanResult, ScannedFile, CategorySummary, SubfolderSummary
from core.duplicates import DuplicateAnalysis, DuplicateGroup, DuplicateProgress, UnverifiedFile
from core.recommendations import CleanupRecommendations, FileReviewOpportunity
from core.history import ScanHistorySummary, ScanHistoryStats
from ui.main_window import MainWindow


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path(__file__).resolve().parent)
    output = parser.parse_args().output
    output.mkdir(parents=True, exist_ok=True)
    app = QApplication([])
    app.setStyle("Fusion")
    # This host's offscreen backend exposes no system font families by default.
    # Register already installed fonts for this process; nothing is installed.
    fonts = []
    for name in ("segoeui.ttf", "segoeuib.ttf", "segoeuii.ttf", "seguisb.ttf", "seguisym.ttf"):
        font_id = QFontDatabase.addApplicationFont(str(Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts" / name))
        fonts.append({"file": name, "loaded": font_id >= 0})
    if "Segoe UI" not in QFontDatabase.families():
        raise RuntimeError("Cannot render audit accurately without existing Segoe UI fonts.")
    with patch("ui.main_window.discover_local_drives", return_value=()), patch(
        "ui.main_window.default_history_path", return_value="unused-audit-history.sqlite3"
    ):
        window = MainWindow()
    root = r"C:\SpaceWise Audit Fixture"  # Display strings only; no such folder is read.
    files = tuple(ScannedFile(name, root + "\\" + folder + "\\" + name, size, category)
                  for name, folder, size, category in (
                      ("product-demo.mp4", "Videos", 2400 * 1024**2, "Videos"),
                      ("product-demo-copy.mp4", "Archive", 2400 * 1024**2, "Videos"),
                      ("proposal-final.pdf", "Documents", 16 * 1024**2, "Documents"),
                      ("setup-2024.exe", "Downloads", 850 * 1024**2, "Installers"),
                      ("capture.png", "Images", 12 * 1024**2, "Images"),
                      ("budget.xlsx", "Documents", 1024**2, "Documents")))
    rank = lambda file: (-file.size, file.name.casefold(), file.path.casefold())
    categories = tuple(CategorySummary(category, sum(f.size for f in files if f.category == category),
                                      sum(f.category == category for f in files),
                                      tuple(sorted((f for f in files if f.category == category), key=rank)[:5]))
                       for category in sorted({f.category for f in files}))
    folders = tuple(SubfolderSummary(folder, root + "\\" + folder,
                                    sum(f.size for f in files if ("\\" + folder + "\\") in f.path),
                                    sum(("\\" + folder + "\\") in f.path for f in files))
                    for folder in ("Videos", "Archive", "Documents", "Downloads", "Images", "Empty"))
    result = ScanResult(root_path=root, files=files, categories=categories,
                        subfolders=tuple(sorted(folders, key=lambda f: (-f.size, f.name))),
                        subfolder_count=6, largest_files=tuple(sorted(files, key=rank)),
                        scanned_size=sum(f.size for f in files), elapsed_seconds=8.6,
                        inaccessible_items=0, inaccessible_directories=0, skipped_directories=0,
                        scan_scope="Selected folder", scan_roots=(root,), requested_roots=(root,),
                        completed_at="2026-11-03T10:00:00+00:00")
    group = DuplicateGroup(files[0].size, "a" * 64, (files[0].path, files[1].path), 2)
    analysis = DuplicateAnalysis((group,), (UnverifiedFile(root + r"\Documents\locked.zip",
                                                        "File changed during validation."),),
                                 3, 2, 872.0, 2 * files[0].size, 1, 0)
    recommendations = CleanupRecommendations((group,), (FileReviewOpportunity(files[3], 365),),
                                             (FileReviewOpportunity(files[0], 30), FileReviewOpportunity(files[1], 45)),
                                             6, (), False)
    notes = []

    def capture(name, index, size=(1180, 760)):
        window.stack.setCurrentIndex(index)  # Avoid navigation's history-load action.
        window.nav_buttons[index].setChecked(True)
        window.resize(*size)
        window.show()
        for _ in range(12):
            app.processEvents()
            app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
            time.sleep(.01)
        assert not window.history_workers
        assert window.scan_worker is window.duplicate_worker is window.cleanup_worker is None
        assert window.grab().save(str(output / (name + ".png")))
        page = window.pages[index]
        clipping = []
        for label in page.findChildren(QLabel):
            if (label.isVisible() and not label.wordWrap() and label.text()
                    and label.fontMetrics().horizontalAdvance(label.text()) > label.contentsRect().width() + 2):
                clipping.append({"text": label.text(), "label_width": label.width(),
                                 "text_width": label.fontMetrics().horizontalAdvance(label.text())})
        notes.append({"capture": name, "requested_size": size,
                      "device_pixel_ratio": window.devicePixelRatioF(),
                      "actual_size": [window.width(), window.height()],
                      "page_size": [page.width(), page.height()],
                      "potential_single_line_clipping": clipping})

    capture("01-overview-empty", 0)
    capture("02-cleanup-empty", 3)
    window.dashboard.set_result(result)
    window.explorer.set_result(result)
    window.duplicates.set_scan_result(result)
    window.duplicates.set_result(analysis)
    window.cleanup.set_scan_result(result)
    window.cleanup.set_result(recommendations)
    records = tuple(ScanHistorySummary(scan_id=i, started_at="2026-11-03T09:59:51+00:00",
                                       completed_at=result.completed_at, saved_at=result.completed_at,
                                       root_path=root if i == 1 else root + r"\Documents",
                                       scan_scope="Selected folder", scan_roots=(root,), requested_roots=(root,),
                                       file_count=6, total_size=result.total_size, elapsed_seconds=8.6,
                                       inaccessible_items=0, inaccessible_directories=0, skipped_directories=0,
                                       hard_link_paths=0, skipped_files=0, subfolder_count=6, drive_usage=None)
                    for i in (1, 2))
    window.history.set_records(records, ScanHistoryStats(2, 65536))
    for name, index in (("03-overview-results", 0), ("04-explorer-results", 1),
                        ("05-duplicates-results", 2), ("06-cleanup-results", 3),
                        ("07-history-results", 4), ("08-settings", 5)):
        capture(name, index)
    capture("09-explorer-minimum", 1, (900, 620))
    capture("10-cleanup-minimum", 3, (900, 620))
    capture("15-overview-minimum", 0, (900, 620))
    capture("16-duplicates-results-minimum", 2, (900, 620))
    capture("17-history-minimum", 4, (900, 620))
    from dataclasses import replace
    window.duplicates.set_result(replace(analysis, unverified_files=()))
    window.duplicates.groups_table.selectRow(0)
    capture("19-verified-group-selected", 2)
    window.explorer.search_input.setText("no-such-file")
    capture("20-explorer-no-matches", 1)
    window.explorer.reset_filters()
    window.explorer.size_unit.setCurrentText("GB")
    window.explorer.size_input.setText("1.5")
    window.explorer._commit_size()
    capture("24-minimum-size-gb", 1)
    window.explorer.reset_filters()
    # A representative large synthetic result, never a scan of the reported user data.
    large_files = tuple(ScannedFile(f"file-{i:05}.bin", root + f"/file-{i:05}.bin", 296000, "Other") for i in range(59725))
    large_result = replace(result, files=large_files, categories=(), subfolders=(), subfolder_count=0,
                           largest_files=large_files[:10], scanned_size=sum(file.size for file in large_files))
    large_groups = tuple(DuplicateGroup(296000, f"{i:064x}", (large_files[2*i].path, large_files[2*i+1].path), 2) for i in range(6895))
    window.duplicates.set_scan_result(large_result)
    window.duplicates.set_result(DuplicateAnalysis(large_groups, (), 13790, 13790, 627))
    capture("21-duplicates-large", 2)
    capture("22-duplicates-large-minimum", 2, (900, 620))
    window.duplicates.groups_table.selectRow(6894)
    window.duplicates.groups_table.scrollTo(window.duplicates.groups_table.currentIndex())
    capture("23-duplicates-last-group", 2)
    window.duplicates.set_scan_result(result)
    window.duplicates.set_analyzing()
    window.duplicates.set_progress(DuplicateProgress(12, 100, 63.2, 3, 1024**3, 1, "verifying SHA-256", 2))
    capture("11-duplicates-progress-minimum", 2, (900, 620))
    window.cleanup.details_toggle.setChecked(True)
    capture("13-cleanup-details", 3)
    capture("14-cleanup-details-minimum", 3, (900, 620))
    window.cleanup.page_scroll.ensureWidgetVisible(window.cleanup.detail_panel)
    capture("18-cleanup-details-actions", 3, (900, 620))
    window.duplicates.activity_panel.stop()
    window.dashboard.set_result(result, historical=True, saved_at=result.completed_at)
    window.saved_scan_label.setText("Viewing Saved Scan — " + root + " — Nov 03, 2026")
    window.saved_scan_banner.show()
    capture("12-saved-scan-banner", 0)
    (output / "render-notes.json").write_text(json.dumps({"fonts": fonts, "captures": notes}, indent=2), encoding="utf-8")
    print(json.dumps({"fonts": fonts, "captures": notes}, indent=2))
    window.saved_scan_banner.hide()
    for number, width in enumerate((1180, 900, 1500, 900, 1500)):
        window.cleanup.page_scroll.verticalScrollBar().setValue(0)
        capture(f"resize-{number}-{width}", 3, (width, 760 if width > 900 else 620))
    window.close()


if __name__ == "__main__":
    main()
