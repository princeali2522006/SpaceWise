"""Main application window and sidebar navigation."""

from datetime import datetime
from collections import deque
from time import perf_counter

from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QColor, QCloseEvent, QPainter, QPen, QShortcut, QKeySequence
from PySide6.QtWidgets import (
    QAbstractButton,
    QAbstractSpinBox,
    QButtonGroup,
    QApplication,
    QFileDialog,
    QFrame,
    QHeaderView,
    QHBoxLayout,
    QMainWindow,
    QProxyStyle,
    QStyle,
    QPushButton,
    QStackedWidget,
    QTableView,
    QTableWidget,
    QVBoxLayout,
    QWidget,
)

from ui.components import SelectionCombo as QComboBox
from ui.components import PlainLabel as QLabel, MessageBox as QMessageBox

from core.discovery import discover_local_drives, discover_user_folders, refresh_drive_usage
from core.duplicates import DuplicateAnalysis, DuplicateProgress
from core.history import ScanHistoryStats, ScanHistorySummary, default_history_path
from core.recommendations import CleanupRecommendations, RecommendationProgress
from core.scanner import DriveUsage, ScanProgress, ScanResult
from core.insights import DuplicateEvidence, CleanupEvidence
from ui.cleanup_page import CleanupPage
from ui.dashboard_page import DashboardPage
from ui.duplicates_page import DuplicatesPage
from ui.explorer_page import ExplorerPage
from ui.formatting import format_size
from ui.history_page import HistoryPage
from ui.insights_page import InsightsPage
from ui.organize_page import OrganizePage
from ui.placeholder_page import PlaceholderPage
from ui.design import STYLESHEET
from ui.components import nav_icon
from ui.worker import CleanupWorker, DuplicateWorker, ScanHistoryWorker, ScanWorker


SECTIONS = (
    ("Overview", "⌂"),
    ("Explorer", "▤"),
    ("Duplicates", "▢"),
    ("Cleanup", "♧"),
    ("Insights", ""),
    ("Organize", ""),
    ("History", "◷"),
    ("Settings", "⚙"),
)
HISTORY_PAGE_INDEX = 6


class _ChevronProxyStyle(QProxyStyle):
    def drawPrimitive(
        self,
        element: QStyle.PrimitiveElement,
        option,
        painter: QPainter,
        widget=None,
    ) -> None:
        if (
            element == QStyle.PrimitiveElement.PE_IndicatorArrowDown
            and isinstance(widget, QComboBox)
        ):
            rect = option.rect
            center_x = rect.center().x()
            center_y = rect.center().y()
            painter.save()
            painter.setPen(
                QPen(
                    QColor("#656c76"),
                    1.5,
                    Qt.PenStyle.SolidLine,
                    Qt.PenCapStyle.RoundCap,
                    Qt.PenJoinStyle.RoundJoin,
                )
            )
            painter.drawLine(center_x - 3, center_y - 1, center_x, center_y + 2)
            painter.drawLine(center_x, center_y + 2, center_x + 3, center_y - 1)
            painter.restore()
            return
        super().drawPrimitive(element, option, painter, widget)


class MainWindow(QMainWindow):
    _chevron_style: _ChevronProxyStyle | None = None

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("SpaceWise")
        self.resize(1180, 760)
        self.setMinimumSize(900, 620)
        self.selected_folder: str | None = None
        self.scan_result: ScanResult | None = None
        self._fresh_scan_result: ScanResult | None = None
        self._fresh_duplicate_analysis: DuplicateAnalysis | None = None
        self._fresh_cleanup_recommendations: CleanupRecommendations | None = None
        self._insight_duplicates = None
        self._insight_cleanup = None
        self._duplicate_run_scope = "All scanned paths"
        self._pending_insight_scan_id = None
        self.navigation_timings_ms = deque(maxlen=64)
        self.scan_worker: ScanWorker | None = None
        self.duplicate_worker: DuplicateWorker | None = None
        self.cleanup_worker: CleanupWorker | None = None
        self.history_workers: list[ScanHistoryWorker] = []
        self.history_database_path = default_history_path()
        self._history_loaded = False
        self._is_historical_snapshot = False
        self._historical_scan_id: int | None = None
        self._pending_history_operations: list[
            tuple[str, ScanResult | None, int | None]
        ] = []
        self.active_scan_scope: str | None = None
        self._close_after_scan = False
        self.local_drives = discover_local_drives()
        self.nav_buttons: list[QPushButton] = []
        self._build_ui()
        self.organize.set_context(None, database_path=self.history_database_path)
        self.dashboard.set_drives(self._drive_options())
        self._apply_styles()

    def _build_ui(self) -> None:
        root = QWidget()
        root_layout = QHBoxLayout(root)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)

        sidebar = QFrame()
        sidebar.setObjectName("sidebar")
        sidebar.setFixedWidth(184)
        sidebar_layout = QVBoxLayout(sidebar)
        sidebar_layout.setContentsMargins(12, 16, 12, 16)
        sidebar_layout.setSpacing(4)
        brand = QLabel("SpaceWise")
        brand.setObjectName("brand")
        sidebar_layout.addWidget(brand)
        sidebar_layout.addSpacing(16)

        self.stack = QStackedWidget()
        self.dashboard = DashboardPage()
        self.explorer = ExplorerPage()
        self.duplicates = DuplicatesPage()
        self.cleanup = CleanupPage()
        self.insights = InsightsPage()
        self.organize = OrganizePage()
        self.history = HistoryPage()
        self.pages = [
            self.dashboard,
            self.explorer,
            self.duplicates,
            self.cleanup,
            self.insights,
            self.organize,
            self.history,
            PlaceholderPage("Settings", "Application preferences will be available here."),
        ]

        self.nav_group = QButtonGroup(self)
        self.nav_group.setExclusive(True)
        for index, (label, icon) in enumerate(SECTIONS):
            button = QPushButton(label)
            button.setIcon(nav_icon(index))
            button.setAccessibleName(label)
            button.setToolTip(f"{label} (Alt+{index + 1})")
            shortcut = QShortcut(QKeySequence(f"Alt+{index + 1}"), self)
            shortcut.activated.connect(button.click)
            button.setObjectName("navButton")
            button.setCheckable(True)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            self.nav_group.addButton(button, index)
            self.nav_buttons.append(button)
            sidebar_layout.addWidget(button)
        sidebar_layout.addStretch()
        version = QLabel("Read-only storage insights")
        version.setObjectName("sidebarFooter")
        sidebar_layout.addWidget(version)

        for page in self.pages:
            self.stack.addWidget(page)
        # Focus arrives on press. Activate the actual page in that same event,
        # rather than leaving the former page selected until mouse release.
        self.nav_group.idPressed.connect(self._activate_navigation)
        self.stack.currentChanged.connect(self._sync_navigation_state)
        self.nav_buttons[0].setChecked(True)
        self.dashboard.select_folder_requested.connect(self.select_folder)
        self.dashboard.scan_requested.connect(self.scan_selected_folder)
        self.dashboard.scan_my_files_requested.connect(self.scan_my_files)
        self.dashboard.scan_drive_requested.connect(self.scan_drive)
        self.dashboard.cancel_scan_requested.connect(self.cancel_scan)
        self.explorer.cancel_scan_requested.connect(self.cancel_scan)
        self.duplicates.find_duplicates_requested.connect(self.find_duplicates)
        self.duplicates.cancel_requested.connect(self.cancel_duplicate_analysis)
        self.cleanup.analyze_requested.connect(self.analyze_cleanup)
        self.cleanup.cancel_requested.connect(self.cancel_cleanup_analysis)
        self.insights.navigate_requested.connect(self._navigate_insight)
        self.insights.open_history_requested.connect(self._open_insight_snapshot)
        self.insights.background_finished.connect(self._maybe_finish_close)
        self.organize.background_finished.connect(self._maybe_finish_close)
        self.organize.navigate_requested.connect(self._navigate_insight)
        self.explorer.organize_requested.connect(self._inspect_organization)
        self.insights.organize_requested.connect(lambda: self._navigate_insight('Organize', ''))
        self.dashboard.open_category_requested.connect(self.open_category_in_explorer)
        self.history.open_scan_requested.connect(self.open_historical_scan)
        self.history.rescan_requested.connect(self.rescan_historical_scan)
        self.history.delete_scan_requested.connect(self.delete_historical_scan)
        self.history.refresh_requested.connect(self.refresh_scan_history)
        self.history.cancel_requested.connect(self.cancel_history_load)
        root_layout.addWidget(sidebar)
        content = QWidget()
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(0, 0, 0, 0)
        content_layout.setSpacing(0)
        self.saved_scan_banner = QFrame()
        self.saved_scan_banner.setObjectName("savedScanBanner")
        banner_layout = QHBoxLayout(self.saved_scan_banner)
        banner_layout.setContentsMargins(16, 8, 16, 8)
        self.saved_scan_label = QLabel()
        self.saved_scan_label.setObjectName("mutedText")
        self.saved_scan_label.setWordWrap(True)
        banner_layout.addWidget(self.saved_scan_label, 1)
        self.rescan_saved_button = QPushButton("Rescan Location")
        self.rescan_saved_button.setObjectName("secondaryButton")
        self.rescan_saved_button.clicked.connect(self._rescan_active_saved_scan)
        banner_layout.addWidget(self.rescan_saved_button)
        self.exit_saved_button = QPushButton("Exit Saved Scan")
        self.exit_saved_button.setObjectName("secondaryButton")
        self.exit_saved_button.clicked.connect(self.exit_saved_scan)
        banner_layout.addWidget(self.exit_saved_button)
        self.saved_scan_banner.hide()
        content_layout.addWidget(self.saved_scan_banner)
        content_layout.addWidget(self.stack, 1)
        root_layout.addWidget(content, 1)
        self.setCentralWidget(root)

    def _apply_styles(self) -> None:
        if not isinstance(QApplication.style(), _ChevronProxyStyle):
            self.__class__._chevron_style = _ChevronProxyStyle(QApplication.style())
            QApplication.setStyle(self.__class__._chevron_style)
        self.setStyleSheet(STYLESHEET)
        for control in self.findChildren(QAbstractButton):
            self._set_interactive_cursor(control)
            control.installEventFilter(self)
        for control in self.findChildren(QComboBox):
            self._set_interactive_cursor(control)
            control.installEventFilter(self)
        for control in self.findChildren(QAbstractSpinBox):
            self._set_interactive_cursor(control)
            control.installEventFilter(self)
        for header in self.findChildren(QHeaderView):
            if header.sectionsClickable():
                header.setObjectName("sortableHeader")
                header.setCursor(Qt.CursorShape.PointingHandCursor)
        for table in self.findChildren(QTableView):
            table.setMouseTracking(True)
            table.viewport().setMouseTracking(True)
        for table in self.findChildren(QTableWidget):
            table.setMouseTracking(True)
            table.viewport().setMouseTracking(True)

    @staticmethod
    def _set_interactive_cursor(control: QWidget) -> None:
        control.setCursor(
            Qt.CursorShape.PointingHandCursor
            if control.isEnabled()
            else Qt.CursorShape.ArrowCursor
        )

    def eventFilter(self, watched, event) -> bool:
        if event.type() == QEvent.Type.EnabledChange and isinstance(
            watched,
            (QAbstractButton, QComboBox, QAbstractSpinBox),
        ):
            self._set_interactive_cursor(watched)
        return super().eventFilter(watched, event)

    def select_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(
            self,
            "Select a folder to scan",
            self.selected_folder or "",
        )
        if not folder:
            return
        self.selected_folder = folder
        self.dashboard.set_folder(folder)

    def scan_selected_folder(self) -> None:
        if self.selected_folder is None:
            QMessageBox.information(self, "Select a folder", "Choose a folder before starting a scan.")
            return
        self._start_scan(
            (self.selected_folder,),
            "Selected folder",
            strict_roots=True,
        )

    def scan_my_files(self) -> None:
        folders = discover_user_folders()
        if not folders:
            QMessageBox.information(
                self,
                "No user folders found",
                "Windows did not report any existing Desktop, Downloads, Documents, Pictures, Videos, or Music folders.",
            )
            return
        self._start_scan(
            folders,
            "Scan My Files",
            strict_roots=False,
        )

    def scan_drive(self, drive_path: str) -> None:
        drive = next((item for item in self.local_drives if item.path == drive_path), None)
        if drive is None:
            QMessageBox.warning(self, "Drive unavailable", "The selected local drive is no longer available.")
            return
        try:
            drive_usage = refresh_drive_usage(drive.path)
        except OSError as error:
            QMessageBox.warning(self, "Drive unavailable", f"Could not read drive capacity: {error}")
            return
        self._start_scan(
            (drive.path,),
            f"Drive scan: {drive.path}",
            drive_usage=drive_usage,
            stay_on_volume=True,
            strict_roots=True,
        )

    def _start_scan(
        self,
        folders: tuple[str, ...],
        scope: str,
        *,
        drive_usage: DriveUsage | None = None,
        stay_on_volume: bool = False,
        strict_roots: bool,
    ) -> None:
        if (
            (self.duplicate_worker is not None and self.duplicate_worker.isRunning())
            or (self.cleanup_worker is not None and self.cleanup_worker.isRunning())
        ):
            self.dashboard.set_scan_failed(
                scope,
                "Wait for the current analysis to finish or cancel it before starting a scan.",
            )
            return
        if self.scan_worker is not None and self.scan_worker.isRunning():
            return
        self.active_scan_scope = scope
        if self._is_historical_snapshot:
            self.rescan_saved_button.setEnabled(False)
            self.exit_saved_button.setEnabled(False)
        self.dashboard.set_scanning(True, scope)
        self.explorer.set_scanning()
        self.scan_worker = ScanWorker(
            folders,
            scan_scope=scope,
            drive_usage=drive_usage,
            stay_on_volume=stay_on_volume,
            strict_roots=strict_roots,
        )
        self.scan_worker.completed.connect(self._scan_completed)
        self.scan_worker.failed.connect(self._scan_failed)
        self.scan_worker.progress.connect(self._scan_progress)
        self.scan_worker.cancelled.connect(self._scan_cancelled)
        self.scan_worker.finished.connect(self._scan_finished)
        self.scan_worker.start()

    def cancel_scan(self) -> None:
        if self.scan_worker is not None and self.scan_worker.isRunning():
            self.scan_worker.cancel()
            self.dashboard.set_cancelling()
            self.dashboard.scan_status_label.setText(
                "Cancelling scan — the last completed results remain displayed."
            )
            self.explorer.scan_status_label.setText(
                "Cancelling scan — the last completed results remain displayed."
            )
            self.explorer.set_cancelling()

    def find_duplicates(self, personal_only: bool) -> None:
        if self._is_historical_snapshot:
            if self.scan_result is not None:
                self.duplicates.set_historical_result(self.scan_result)
            return
        if self.scan_worker is not None and self.scan_worker.isRunning():
            self.duplicates.set_failed("Wait for the active scan to finish first.")
            return
        if self.cleanup_worker is not None and self.cleanup_worker.isRunning():
            self.duplicates.set_failed("Wait for recommendation analysis to finish first.")
            return
        if self.duplicate_worker is not None and self.duplicate_worker.isRunning():
            return
        if self.scan_result is None:
            self.duplicates.set_no_candidates("Complete a scan before searching for duplicates.")
            return

        personal_roots = discover_user_folders() if personal_only else None
        self._duplicate_run_scope = "Windows user folders within this scan" if personal_only else "All scanned paths"
        self._insight_duplicates = DuplicateEvidence(self.scan_result, None, "running", self._duplicate_run_scope)
        self.duplicates.set_analyzing()
        self.cleanup.set_duplicate_pending()
        self._sync_insights()
        self.duplicate_worker = DuplicateWorker(
            self.scan_result.files,
            personal_roots=personal_roots,
        )
        self.duplicate_worker.completed.connect(self._duplicates_completed)
        self.duplicate_worker.failed.connect(self._insight_duplicate_failed)
        self.duplicate_worker.progress.connect(self._duplicates_progress)
        self.duplicate_worker.cancelled.connect(self._insight_duplicate_cancelled)
        self.duplicate_worker.finished.connect(self._duplicates_finished)
        self.duplicate_worker.start()

    def cancel_duplicate_analysis(self) -> None:
        if self.duplicate_worker is not None and self.duplicate_worker.isRunning():
            self.duplicate_worker.cancel()
            self.duplicates.cancel_button.setEnabled(False)
            self.duplicates.cancel_button.setText("Cancelling…")

    def analyze_cleanup(self, age_threshold_days: int, large_file_threshold_bytes: int) -> None:
        if self._is_historical_snapshot:
            if self.scan_result is not None:
                self.cleanup.set_historical_result(self.scan_result)
            return
        if self.scan_worker is not None and self.scan_worker.isRunning():
            self.cleanup.set_failed("Wait for the active scan to finish first.")
            return
        if self.cleanup_worker is not None and self.cleanup_worker.isRunning():
            return
        if self.scan_result is None:
            self.cleanup.set_failed("Complete a scan before analyzing recommendations.")
            return

        self.cleanup.set_analyzing()
        self.cleanup_worker = CleanupWorker(
            self.scan_result.files,
            personal_roots=discover_user_folders(),
            age_threshold_days=age_threshold_days,
            large_file_threshold_bytes=large_file_threshold_bytes,
            duplicate_analysis=self.duplicates.analysis,
        )
        self.cleanup_worker.completed.connect(self._cleanup_completed)
        self.cleanup_worker.failed.connect(self.cleanup.set_failed)
        self.cleanup_worker.progress.connect(self._cleanup_progress)
        self.cleanup_worker.cancelled.connect(self.cleanup.set_cancelled)
        self.cleanup_worker.finished.connect(self._cleanup_finished)
        self.cleanup_worker.start()

    def cancel_cleanup_analysis(self) -> None:
        if self.cleanup_worker is not None and self.cleanup_worker.isRunning():
            self.cleanup_worker.cancel()
            self.cleanup.cancel_button.setEnabled(False)
            self.cleanup.cancel_button.setText("Cancelling…")

    def _cleanup_completed(self, result: object) -> None:
        if not isinstance(result, CleanupRecommendations):
            self.cleanup.set_failed("The analyzer returned an unexpected result.")
            return
        self.cleanup.set_result(result)
        self._fresh_cleanup_recommendations = result
        if self.scan_result is not None:
            self._insight_cleanup = CleanupEvidence(self.scan_result, result)
        self._sync_insights()
        if self.duplicates.analysis is not None:
            self.cleanup.set_duplicate_analysis(self.duplicates.analysis)

    def _cleanup_progress(self, progress: object) -> None:
        if isinstance(progress, RecommendationProgress):
            self.cleanup.set_progress(progress)

    def _cleanup_finished(self) -> None:
        self.cleanup_worker = None
        self._maybe_finish_close()

    def _duplicates_completed(self, result: object) -> None:
        if not isinstance(result, DuplicateAnalysis):
            self.duplicates.set_failed("The analyzer returned an unexpected result.")
            return
        self.duplicates.set_result(result)
        self._fresh_duplicate_analysis = result
        self.cleanup.set_duplicate_analysis(result)
        if self.scan_result is not None:
            self._insight_duplicates = DuplicateEvidence(self.scan_result, result, scope=self._duplicate_run_scope)
        self._sync_insights()

    def _insight_duplicate_failed(self, message):
        self.duplicates.set_failed(message)
        if self.scan_result is not None:
            self._insight_duplicates = DuplicateEvidence(self.scan_result, None, "failed", self._duplicate_run_scope)
        self._sync_insights()

    def _insight_duplicate_cancelled(self, message):
        self.duplicates.set_cancelled(message)
        if self.scan_result is not None:
            self._insight_duplicates = DuplicateEvidence(self.scan_result, None, "cancelled", self._duplicate_run_scope)
        self._sync_insights()

    def _sync_insights(self):
        self.organize.set_context(self.scan_result,
            duplicates=None if self._is_historical_snapshot else self._insight_duplicates,
            database_path=self.history_database_path, historical=self._is_historical_snapshot)
        self.insights.set_context(self.scan_result,
            duplicates=None if self._is_historical_snapshot else self._insight_duplicates,
            cleanup=None if self._is_historical_snapshot else self._insight_cleanup,
            database_path=self.history_database_path, historical=self._is_historical_snapshot)

    def _inspect_organization(self, path):
        self._navigate_insight('Organize', '')
        self.organize.inspect_path(path)

    def _navigate_insight(self, destination, category):
        if destination == "Explorer" and category:
            self.open_category_in_explorer(category)
            return
        # Page-only navigation is deliberate: folder concentration is recursive,
        # while Explorer's containing-folder filter is immediate-only.
        index = next((index for index, item in enumerate(SECTIONS) if item[0] == destination), None)
        if index is not None:
            self.nav_buttons[index].setChecked(True)
            self._navigate_to_page(index)

    def _open_insight_snapshot(self, scan_id):
        self._pending_insight_scan_id = scan_id
        self._navigate_insight("History", "")
        if any(worker.isRunning() for worker in self.history_workers):
            return
        if self.history.get_record(scan_id) is not None:
            self._pending_insight_scan_id = None
            self.open_historical_scan(scan_id)
        else:
            self.refresh_scan_history()

    def _duplicates_progress(self, progress: object) -> None:
        if isinstance(progress, DuplicateProgress):
            self.duplicates.queue_progress(progress)

    def _duplicates_finished(self) -> None:
        self.duplicate_worker = None
        self._maybe_finish_close()

    def _scan_completed(self, result: object) -> None:
        if not isinstance(result, ScanResult):
            QMessageBox.critical(self, "Scan error", "The scanner returned an unexpected result.")
            return
        self.scan_result = result
        self._fresh_scan_result = result
        self._fresh_duplicate_analysis = None
        self._fresh_cleanup_recommendations = None
        self._insight_duplicates = None
        self._insight_cleanup = None
        self._is_historical_snapshot = False
        self._historical_scan_id = None
        self.saved_scan_banner.hide()
        self.rescan_saved_button.setEnabled(True)
        self.exit_saved_button.setEnabled(True)
        self.duplicates.set_scan_result(result)
        self.cleanup.set_scan_result(result)
        self.dashboard.set_result(result)
        self.explorer.set_result(result)
        self._sync_insights()
        self.history.set_busy(
            f"Saving {len(result.files):,} scanned-file records to history…"
        )
        self._start_history_worker("save", result=result)

    def refresh_scan_history(self) -> None:
        self.history.set_busy("Loading saved scans…")
        self._start_history_worker("list")

    def open_historical_scan(self, scan_id: int) -> None:
        record = self.history.get_record(scan_id)
        if record is None:
            self.history.set_error("That saved scan is no longer in the list. Refresh history.")
            return
        if record.load_error is not None:
            self.history.set_error(record.load_error)
            return
        if any(worker.isRunning() for worker in self.history_workers):
            self.history.status_label.setText(
                "Wait for the current scan-history operation to finish."
            )
            return
        if self._scan_or_analysis_running():
            self.history.set_error(
                "Wait for the active scan or analysis to finish before opening a saved scan."
            )
            return
        if not self._is_historical_snapshot and self.scan_result is not None:
            self._fresh_scan_result = self.scan_result
            self._fresh_duplicate_analysis = self.duplicates.analysis
            self._fresh_cleanup_recommendations = self.cleanup.recommendations
        self.history.set_busy("Loading saved scan metadata…", cancellable=True)
        self._start_history_worker("load", scan_id=scan_id)

    def cancel_history_load(self) -> None:
        worker = next(
            (
                worker
                for worker in self.history_workers
                if worker.action == "load" and worker.isRunning()
            ),
            None,
        )
        if worker is not None:
            worker.cancel()
            self.history.cancel_button.setEnabled(False)
            self.history.cancel_button.setText("Cancelling…")

    def _rescan_active_saved_scan(self) -> None:
        if self._historical_scan_id is not None:
            self.rescan_historical_scan(self._historical_scan_id)

    def exit_saved_scan(self) -> None:
        if not self._is_historical_snapshot:
            return
        if self.scan_worker is not None and self.scan_worker.isRunning():
            return
        self._is_historical_snapshot = False
        self._historical_scan_id = None
        self.saved_scan_banner.hide()
        self.scan_result = self._fresh_scan_result
        self._sync_insights()
        if self.scan_result is None:
            self.dashboard.result = None
            self.dashboard.show_empty_state()
            self.explorer.set_result(None)
            self.duplicates.set_scan_result(None)
            self.cleanup.set_scan_result(None)
            return
        self.dashboard.set_result(self.scan_result)
        self.explorer.set_result(self.scan_result)
        self.duplicates.set_scan_result(self.scan_result)
        if self._fresh_duplicate_analysis is not None:
            self.duplicates.set_result(self._fresh_duplicate_analysis)
        self.cleanup.set_scan_result(self.scan_result)
        if self._fresh_cleanup_recommendations is not None:
            self.cleanup.set_result(self._fresh_cleanup_recommendations)
        if self._fresh_duplicate_analysis is not None:
            self.cleanup.set_duplicate_analysis(self._fresh_duplicate_analysis)

    def rescan_historical_scan(self, scan_id: int) -> None:
        record = self.history.get_record(scan_id)
        if record is None:
            self.history.set_error("That saved scan is no longer in the list. Refresh history.")
            return
        if self._scan_or_analysis_running():
            self.history.set_error(
                "Wait for the active scan or analysis to finish before starting another scan."
            )
            return
        roots = record.requested_roots or record.scan_roots
        if not roots:
            self.history.set_error("The saved scan has no locations available to rescan.")
            return
        is_drive_scan = record.scan_scope.startswith("Drive scan:")
        drive_usage = None
        if is_drive_scan:
            try:
                drive_usage = refresh_drive_usage(roots[0])
            except OSError as error:
                self.history.set_error(f"Could not access the saved drive: {error}")
                return
        self._start_scan(
            roots,
            record.scan_scope,
            drive_usage=drive_usage,
            stay_on_volume=is_drive_scan,
            strict_roots=record.scan_scope != "Scan My Files",
        )
        self.nav_buttons[0].setChecked(True)
        self.stack.setCurrentIndex(0)

    def delete_historical_scan(self, scan_id: int) -> None:
        record = self.history.get_record(scan_id)
        if record is None:
            self.history.set_error("That saved scan is no longer in the list. Refresh history.")
            return
        choice = QMessageBox.question(
            self,
            "Remove saved scan",
            "Remove this saved scan from SpaceWise history? Scanned files will not be changed.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if choice != QMessageBox.StandardButton.Yes:
            return
        self.history.set_busy("Removing saved scan…")
        self._start_history_worker("delete", scan_id=scan_id)

    def _start_history_worker(
        self,
        action: str,
        *,
        result: ScanResult | None = None,
        scan_id: int | None = None,
    ) -> None:
        active_workers = [worker for worker in self.history_workers if worker.isRunning()]
        if active_workers:
            if action != "list" or not any(
                pending_action == "list"
                for pending_action, _, _ in self._pending_history_operations
            ):
                self._pending_history_operations.append((action, result, scan_id))
            self.history.status_label.setText(
                "Scan-history operation queued until the current operation finishes."
            )
            return
        worker = ScanHistoryWorker(
            action,
            self.history_database_path,
            result=result,
            scan_id=scan_id,
        )
        self.history_workers.append(worker)
        worker.completed.connect(self._history_completed)
        worker.failed.connect(self._history_failed)
        worker.cancelled.connect(self._history_cancelled)
        worker.finished.connect(self._history_finished)
        worker.start()

    def _navigate_to_page(self, index: int) -> None:
        if not 0 <= index < self.stack.count():
            return
        started = perf_counter()
        self.stack.setCurrentIndex(index)
        self._sync_navigation_state(self.stack.currentIndex())
        if index == HISTORY_PAGE_INDEX and not self._history_loaded and not self.history_workers:
            self.refresh_scan_history()
        self.navigation_timings_ms.append((index, (perf_counter()-started)*1000))

    def _activate_navigation(self, index: int) -> None:
        self.nav_buttons[index].setFocus(Qt.FocusReason.OtherFocusReason)
        self._navigate_to_page(index)

    def _sync_navigation_state(self, index: int) -> None:
        if 0 <= index < len(self.nav_buttons):
            self.nav_buttons[index].setChecked(True)
            # Schedule, rather than force, painting of the changed states.
            for button in self.nav_buttons:
                button.update()

    def _history_completed(
        self,
        action: str,
        payload: object,
    ) -> None:
        if action == "list" or action == "delete":
            if (
                isinstance(payload, tuple)
                and len(payload) == 2
                and isinstance(payload[0], tuple)
                and isinstance(payload[1], ScanHistoryStats)
            ):
                records = payload[0]
                if all(isinstance(record, ScanHistorySummary) for record in records):
                    changed = records != self.history.records
                    if changed:
                        self.history.set_records(records, payload[1])
                        self.insights.history_changed()
                    else:
                        self.history.set_idle("Saved scan list is up to date.")
                    self._history_loaded = True
                    if action == "delete":
                        self.history.status_label.setText("Saved scan removed.")
                    return
            self.history.set_error("Scan history returned an unexpected response.")
            return
        if action == "save":
            if not isinstance(payload, ScanHistorySummary):
                self.history.set_error("Scan history returned an unexpected save response.")
                return
            self.history.status_label.setText("Completed scan saved to history.")
            self.refresh_scan_history()
            return
        if action == "load":
            if (
                not isinstance(payload, tuple)
                or len(payload) != 2
                or not isinstance(payload[0], int)
                or not isinstance(payload[1], ScanResult)
            ):
                self.history.set_error("Scan history returned an unexpected saved scan.")
                return
            record = self.history.get_record(payload[0])
            if record is None:
                self.history.set_error("The saved scan details are no longer available.")
                return
            scan_result = payload[1]
            self.scan_result = scan_result
            self._is_historical_snapshot = True
            self._historical_scan_id = payload[0]
            self.dashboard.set_result(
                scan_result,
                historical=True,
                saved_at=record.saved_at,
            )
            self.explorer.set_result(
                scan_result,
                historical=True,
                saved_at=record.saved_at,
            )
            self.duplicates.set_historical_result(scan_result)
            self.cleanup.set_historical_result(scan_result)
            self._sync_insights()
            try:
                completed = datetime.fromisoformat(record.completed_at).astimezone()
                completed_text = completed.strftime("%b %d, %Y")
            except ValueError:
                completed_text = record.completed_at
            self.saved_scan_label.setText(
                f"Viewing Saved Scan — {record.root_path} — {completed_text}"
            )
            self.saved_scan_banner.show()
            self.nav_buttons[0].setChecked(True)
            self.stack.setCurrentIndex(0)
            self.history.set_idle(
                "Viewing Saved Scan. Rescan before analyzing current files."
            )
            return
        self.history.set_error(f"Unsupported scan-history response: {action}")

    def _history_failed(
        self,
        action: str,
        message: str,
    ) -> None:
        self.history.set_error(message)
        self._pending_insight_scan_id = None
        if action == "save":
            QMessageBox.warning(
                self,
                "Could not save scan history",
                f"The completed scan remains available in this session, but was not saved: {message}",
            )

    def _history_cancelled(self, action: str, message: str) -> None:
        if action == "load":
            self.history.set_idle(message or "Loading saved scan was cancelled.")

    def _history_finished(self) -> None:
        self.history_workers = [
            worker for worker in self.history_workers if worker.isRunning()
        ]
        if self._pending_history_operations and not self.history_workers:
            action, result, scan_id = self._pending_history_operations.pop(0)
            self._start_history_worker(action, result=result, scan_id=scan_id)
        if self._pending_insight_scan_id is not None and not self.history_workers:
            scan_id, self._pending_insight_scan_id = self._pending_insight_scan_id, None
            if not self._close_after_scan:
                self.open_historical_scan(scan_id)
        self._maybe_finish_close()

    def _scan_or_analysis_running(self) -> bool:
        return any(
            worker is not None and worker.isRunning()
            for worker in (self.scan_worker, self.duplicate_worker, self.cleanup_worker)
        )

    def _maybe_finish_close(self) -> None:
        if not self._close_after_scan:
            return
        if self.organize.is_running() or self.insights.is_running() or self._scan_or_analysis_running() or any(
            worker.isRunning() for worker in self.history_workers
        ):
            return
        self._close_after_scan = False
        self.close()

    def _scan_failed(self, message: str) -> None:
        self.rescan_saved_button.setEnabled(True)
        self.exit_saved_button.setEnabled(True)
        scope = self.active_scan_scope or "requested scan"
        self.dashboard.set_scan_failed(scope, message)
        self.explorer.set_scan_failed(scope, message)
        QMessageBox.warning(self, "Could not scan folder", message)

    def _scan_progress(self, progress: object) -> None:
        if isinstance(progress, ScanProgress):
            self.dashboard.set_scan_progress(progress)
            self.explorer.set_scan_progress(progress)

    def _scan_cancelled(self, message: str) -> None:
        self.rescan_saved_button.setEnabled(True)
        self.exit_saved_button.setEnabled(True)
        scope = self.active_scan_scope or "requested scan"
        self.dashboard.set_scan_cancelled(scope, message)
        self.explorer.set_scan_cancelled(scope, message)

    def _scan_finished(self) -> None:
        self.dashboard.set_scanning(False)
        self.rescan_saved_button.setEnabled(True)
        self.exit_saved_button.setEnabled(True)
        self.scan_worker = None
        self.active_scan_scope = None
        self._maybe_finish_close()

    def _drive_options(self) -> tuple[tuple[str, str], ...]:
        return tuple(
            (
                drive.path,
                f"{drive.path} · {format_size(drive.usage.total)} total · "
                f"{format_size(drive.usage.used)} used · {format_size(drive.usage.free)} free",
            )
            for drive in self.local_drives
        )

    def open_category_in_explorer(self, category: str) -> None:
        self.nav_buttons[1].setChecked(True)
        self.stack.setCurrentIndex(1)
        self.explorer.set_category_filter(category)

    def closeEvent(self, event: QCloseEvent) -> None:
        scan_running = self.scan_worker is not None and self.scan_worker.isRunning()
        duplicates_running = (
            self.duplicate_worker is not None and self.duplicate_worker.isRunning()
        )
        cleanup_running = self.cleanup_worker is not None and self.cleanup_worker.isRunning()
        history_running = any(worker.isRunning() for worker in self.history_workers)
        insights_running = self.insights.is_running() or self.organize.is_running()
        if scan_running or duplicates_running or cleanup_running or history_running or insights_running:
            self._close_after_scan = True
            self.insights.cancel()
            self.organize.cancel()
            if scan_running:
                self.scan_worker.cancel()
            if duplicates_running:
                self.duplicate_worker.cancel()
            if cleanup_running:
                self.cleanup_worker.cancel()
            for worker in self.history_workers:
                if worker.action == "load":
                    worker.cancel()
            event.ignore()
            return
        super().closeEvent(event)
