"""Bounded evidence cards and compatible snapshot comparison presentation."""

from collections import OrderedDict, deque
from dataclasses import replace
from time import perf_counter
from PySide6.QtCore import Qt, Signal, Slot, QTimer, QThread
from PySide6.QtWidgets import QWidget, QVBoxLayout, QHBoxLayout, QPushButton, QTableWidget, QTableWidgetItem, QHeaderView, QPlainTextEdit, QSizePolicy, QLabel
from PySide6.QtGui import QTextOption

from core.insights import amount
from ui.components import PlainLabel, ElidingLabel, PageHeader, SelectionCombo, scroll_page_layout, configure_table, nav_icon, safe_tooltip
from ui.activity_panel import ActivityPanel
from ui.insights_worker import InsightsWorker
from ui.formatting import format_scan_time
from ui.design import CATEGORY_COLORS, COLORS
from ui.components import category_icon
from ui.insights_visuals import StorageBreakdown, ProportionStrip, direction_icon, insight_fraction, percentage


class InsightsPage(QWidget):
    navigate_requested = Signal(str, str)
    open_history_requested = Signal(int)
    background_finished = Signal()
    organize_requested = Signal()

    def __init__(self):
        super().__init__()
        self._generation = 0
        self._context = None
        self._dirty = False
        self.worker = None
        self.bundle = None
        self.selected_history_id = None
        self._context_key = None
        self._history_revision = 0
        self._cache = OrderedDict()
        self._history_cache = None
        self._job_key = None
        self._requested_key = None
        self._rendered_insights = None
        self._show_all_findings = False
        self.timings_ms = deque(maxlen=64)
        self._refresh_timer = QTimer(self)
        self._refresh_timer.setSingleShot(True)
        self._refresh_timer.setInterval(75)
        self._refresh_timer.timeout.connect(self._launch)
        layout = scroll_page_layout(self)
        self.refresh_button = QPushButton("Refresh insights")
        self.refresh_button.setObjectName("secondaryButton")
        self.refresh_button.clicked.connect(self.refresh)
        action_bar = QWidget()
        action_layout = QHBoxLayout(action_bar)
        action_layout.setContentsMargins(0, 0, 0, 0)
        action_layout.addWidget(self.refresh_button)
        self.organize_button = QPushButton('Review organization suggestions')
        self.organize_button.clicked.connect(self.organize_requested)
        self.cancel_refresh_button = QPushButton("Cancel refresh")
        self.cancel_refresh_button.clicked.connect(self.cancel)
        self.cancel_refresh_button.hide()
        action_layout.addWidget(self.cancel_refresh_button)
        layout.addWidget(PageHeader("Insights", "See what uses space and what is worth reviewing.", action_bar))
        self.context_label = ElidingLabel("Complete a scan to see storage insights.")
        self.context_label.setObjectName("mutedText")
        layout.addWidget(self.context_label)
        self.activity = ActivityPanel("Cancel insights")
        self.activity.cancel_requested.connect(self.cancel)
        layout.addWidget(self.activity)
        self.state_label = self._label("No scan data. Choose a location on Overview.")
        layout.addWidget(self.state_label)
        layout.addWidget(self.organize_button, 0, Qt.AlignmentFlag.AlignLeft)
        metrics = QHBoxLayout()
        metrics.setSpacing(8)
        self.metric_values, self.metric_notes = {}, {}
        for key, caption, icon_index in (("size", "Logical size", 0), ("files", "Scanned file paths", 1), ("savings", "Potential savings", 2)):
            card, value, note = self._metric(caption, icon_index)
            self.metric_values[key], self.metric_notes[key] = value, note
            metrics.addWidget(card, 1)
        layout.addLayout(metrics)
        self.data_status_label = self._label("Logical size is not disk usage. Findings may overlap; review only.")
        self.data_status_label.setObjectName("mutedText")
        self.scan_details_toggle = QPushButton("About this scan")
        self.scan_details_toggle.setCheckable(True)
        status_row = QHBoxLayout()
        status_row.addWidget(self.data_status_label, 1)
        status_row.addWidget(self.scan_details_toggle)
        layout.addLayout(status_row)
        self.scan_details = QWidget()
        scan_details_layout = QVBoxLayout(self.scan_details)
        scan_details_layout.setContentsMargins(0, 0, 0, 0)
        self.summary_label = self._label("")
        self.coverage_label = self._label("")
        self.duplicate_status = self._label("")
        self.age_status = self._label("")
        for label in (self.summary_label, self.coverage_label, self.duplicate_status, self.age_status):
            scan_details_layout.addWidget(label)
        actions = QHBoxLayout()
        for text, destination in (("Review duplicates", "Duplicates"), ("Review Cleanup metadata", "Cleanup"), ("Browse saved scans", "History")):
            button = QPushButton(text)
            button.clicked.connect(lambda checked=False, destination=destination: self.navigate_requested.emit(destination, ""))
            actions.addWidget(button)
        actions.addStretch()
        scan_details_layout.addLayout(actions)
        self.scan_details.hide()
        self.scan_details_toggle.toggled.connect(self.scan_details.setVisible)
        layout.addWidget(self.scan_details)
        self.breakdown = StorageBreakdown()
        self.breakdown.hide()
        layout.addWidget(self.breakdown)
        attention = self._label("What needs your attention")
        attention.setObjectName("sectionTitle")
        layout.addWidget(attention)
        self.cards = QWidget()
        self.cards_layout = QVBoxLayout(self.cards)
        self.cards_layout.setContentsMargins(0, 0, 0, 0)
        self.cards_layout.setSpacing(12)
        layout.addWidget(self.cards)
        self.more_findings_button = QPushButton("Show all findings")
        self.more_findings_button.setCheckable(True)
        self.more_findings_button.toggled.connect(self._toggle_more_findings)
        self.more_findings_button.hide()
        layout.addWidget(self.more_findings_button, alignment=Qt.AlignmentFlag.AlignLeft)
        title = self._label("Storage comparison")
        title.setObjectName("sectionTitle")
        layout.addWidget(title)
        comparison_actions = QHBoxLayout()
        comparison_actions.addWidget(PlainLabel("Earlier snapshot"))
        self.history_selector = SelectionCombo()
        self.history_selector.setAccessibleName("Earlier compatible snapshot")
        self.history_selector.setSizeAdjustPolicy(SelectionCombo.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.history_selector.setMinimumContentsLength(16)
        self.history_selector.currentIndexChanged.connect(self._select_history)
        comparison_actions.addWidget(self.history_selector, 1)
        self.open_previous_button = QPushButton("Open earlier scan")
        self.open_previous_button.setToolTip("Open the saved metadata using History; no rescan is started.")
        self.open_previous_button.clicked.connect(self._open_previous)
        self.open_previous_button.setEnabled(False)
        comparison_actions.addWidget(self.open_previous_button)
        layout.addLayout(comparison_actions)
        self.comparison_hint = self._label("A matching earlier scan is needed.")
        self.comparison_hint.setObjectName("mutedText")
        layout.addWidget(self.comparison_hint)
        self.comparison_metrics = QWidget()
        change_layout = QHBoxLayout(self.comparison_metrics)
        change_layout.setContentsMargins(0, 0, 0, 0)
        change_layout.setSpacing(8)
        self.change_values, self.change_notes, self.change_icons = {}, {}, {}
        for key, caption in (("size", "Logical size change"), ("files", "File-count change")):
            card, value, note = self._metric(caption)
            self.change_values[key], self.change_notes[key] = value, note
            self.change_icons[key] = card.metric_icon
            change_layout.addWidget(card, 1)
        self.comparison_metrics.hide()
        layout.addWidget(self.comparison_metrics)
        self.category_changes = self._label("")
        self.category_change_rows = []
        for _ in range(2):
            row = QWidget()
            items = QHBoxLayout(row)
            items.setContentsMargins(0, 0, 0, 0)
            items.setSpacing(8)
            arrow, dot, name, delta = PlainLabel(), PlainLabel(), ElidingLabel(), PlainLabel()
            arrow.setFixedWidth(18); dot.setFixedWidth(12)
            items.addWidget(arrow); items.addWidget(dot); items.addWidget(name, 1); items.addWidget(delta)
            layout.addWidget(row)
            row.hide()
            self.category_change_rows.append((row, arrow, dot, name, delta))
        self.comparison_toggle = QPushButton("Show comparison details")
        self.comparison_toggle.setObjectName("comparisonDetailsToggle")
        self.comparison_toggle.setCheckable(True)
        self.comparison_toggle.setEnabled(False)
        layout.addWidget(self.comparison_toggle, alignment=Qt.AlignmentFlag.AlignLeft)
        self.comparison_details = QWidget()
        detail_layout = QVBoxLayout(self.comparison_details)
        detail_layout.setContentsMargins(0, 0, 0, 0)
        self.comparison_label = self._label("No comparison available.")
        detail_layout.addWidget(self.comparison_label)
        detail_layout.addWidget(self.category_changes)
        self.comparison_table = QTableWidget(0, 4)
        self.comparison_table.setObjectName("insightComparisonTable")
        self.comparison_table.setHorizontalHeaderLabels(("Measurement", "Previous", "Current", "Change"))
        self.comparison_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.comparison_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.comparison_table.verticalHeader().hide()
        configure_table(self.comparison_table)
        header = self.comparison_table.horizontalHeader()
        header.setMinimumSectionSize(112)
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for column in (1, 2, 3):
            self.comparison_table.setColumnWidth(column, 136)
        self.comparison_table.setMinimumHeight(150)
        self.comparison_table.setMaximumHeight(320)
        self.comparison_table.hide()
        detail_layout.addWidget(self.comparison_table)
        self.history_status = self._label("")
        self.history_status.setObjectName("mutedText")
        detail_layout.addWidget(self.history_status)
        self.comparison_details.hide()
        self.comparison_toggle.toggled.connect(self.comparison_details.setVisible)
        self.comparison_toggle.toggled.connect(lambda checked: self.comparison_toggle.setText("Hide comparison details" if checked else "Show comparison details"))
        layout.addWidget(self.comparison_details)
        layout.addStretch()
        self.refresh_button.setEnabled(False)
        self.history_selector.setEnabled(False)

    @staticmethod
    def _label(text):
        label = PlainLabel(text)
        label.setWordWrap(True)
        label.setMinimumWidth(0)
        label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        return label

    @classmethod
    def _metric(cls, caption, icon_index=None):
        card = QWidget()
        card.setObjectName("statCard")
        body = QVBoxLayout(card)
        body.setContentsMargins(12, 10, 12, 10)
        body.setSpacing(4)
        label = cls._label(caption)
        label.setObjectName("mutedText")
        value = cls._label("Unavailable")
        value.setObjectName("compactMetric")
        note = cls._label("")
        note.setObjectName("mutedText")
        caption_row = QHBoxLayout()
        caption_row.setSpacing(6)
        card.metric_icon = PlainLabel()
        card.metric_icon.setFixedWidth(18)
        if icon_index is not None:
            card.metric_icon.setPixmap(nav_icon(icon_index).pixmap(18, 18))
        else:
            card.metric_icon.hide()
        caption_row.addWidget(card.metric_icon)
        caption_row.addWidget(label, 1)
        body.addLayout(caption_row); body.addWidget(value); body.addWidget(note)
        return card, value, note

    def _toggle_more_findings(self, checked):
        self._show_all_findings = checked
        self._update_card_visibility()

    def _update_card_visibility(self):
        count = self.cards_layout.count()
        for index in range(count):
            self.cards_layout.itemAt(index).widget().setVisible(index < 5 or self._show_all_findings)
        self.more_findings_button.setVisible(count > 5)
        self.more_findings_button.setText("Show fewer findings" if self._show_all_findings else f"Show all {count} findings")

    def _show_metrics(self, report):
        if self._context is None:
            return
        scan, duplicates, _, _ = self._context
        self.breakdown.set_scan(scan)
        self.breakdown.show()
        self.metric_values["size"].setText(amount(scan.scanned_size))
        self.metric_notes["size"].setText("Scanned file paths")
        self.metric_values["files"].setText(f"{len(scan.files):,}")
        self.metric_notes["files"].setText("Includes hard-link paths")
        finding = next((item for item in report.insights if item.kind == "duplicates"), None)
        # Use the engine's established result, never infer missing analysis as 0.
        if finding is not None:
            self.metric_values["savings"].setText(amount(finding.impact_bytes))
            self.metric_notes["savings"].setText("Verified subset; incomplete" if "Incomplete" in report.duplicate_status else
                "Limited scope; estimate" if duplicates is not None and duplicates.scope != "All scanned paths" else "Verified duplicates; estimate")
        elif duplicates is not None and duplicates.analysis is not None and report.duplicate_status.startswith("Completed analysis: 0 verified groups"):
            self.metric_values["savings"].setText(amount(0))
            self.metric_notes["savings"].setText("No groups in chosen scope")
        else:
            self.metric_values["savings"].setText("Unavailable")
            self.metric_notes["savings"].setText("See About this scan")
        self.metric_notes["savings"].setToolTip(report.duplicate_status)
        self.data_status_label.setText("Some paths were excluded. Findings cover observed files and may overlap." if "Partial/" in report.coverage_note
                                       else "Logical size is not disk usage. Findings may overlap; review only.")

    def set_context(self, scan, duplicates=None, cleanup=None, database_path=None, historical=False):
        duplicate_key = None if duplicates is None else (id(duplicates.scan), id(duplicates.analysis), duplicates.state, duplicates.scope)
        cleanup_key = None if cleanup is None else (id(cleanup.scan), id(cleanup.recommendations))
        key = (id(scan), duplicate_key, cleanup_key, database_path, historical) if scan is not None else None
        if key == self._context_key:
            return
        different_scan = self._context is None or scan is None or self._context[0] is not scan
        self._context_key = key
        self._context = (scan, duplicates, cleanup, database_path) if scan is not None else None
        self._cache.clear()
        if different_scan:
            self._history_cache = None
            self.selected_history_id = None
            self._clear_report()
        self.refresh_button.setEnabled(scan is not None)
        self.context_label.setText((f"{format_scan_time(scan.completed_at) if scan.completed_at else 'Date unavailable'} | "
                                   f"{'Saved scan' if historical else scan.scan_scope} | {scan.root_path}")
                                  if scan is not None else "Complete a scan to see storage insights.")
        if scan is None:
            self.cancel()
            self.state_label.setText("No scan data. Choose a location on Overview.")
        else:
            self._queue_refresh()

    def history_changed(self):
        self._history_revision += 1
        self._history_cache = None
        self._cache.clear()
        if self._context is not None:
            self._queue_refresh()

    def _key(self):
        return (self._context_key, self._history_revision, self.selected_history_id)

    def _history_key(self):
        return (id(self._context[0]), self._context[3], self._history_revision, self.selected_history_id)

    def _queue_refresh(self):
        key = self._key()
        if self.worker is not None and self._job_key == key and not self.worker.cancel_event.is_set():
            return  # Join the equivalent active flight.
        if self._dirty and self._requested_key == key:
            return
        self._generation += 1
        self._requested_key = key
        self._dirty = True
        if self.worker is not None:
            self.worker.cancel()
        if self.bundle is not None:
            self.state_label.setText("Refresh pending. Showing previous completed findings until updated evidence is ready.")
        else:
            self.state_label.setText("Insights ready to generate from snapshot metadata.")
        self._start_if_needed()

    def _clear_report(self):
        self.bundle = None
        self._rendered_insights = None
        self.more_findings_button.hide()
        self.scan_details_toggle.setChecked(False)
        self.comparison_toggle.setChecked(False)
        self.comparison_toggle.setEnabled(False)
        self.comparison_metrics.hide()
        self.breakdown.set_scan(None)
        self.breakdown.hide()
        for row, *_ in self.category_change_rows: row.hide()
        self.category_changes.clear()
        self.comparison_hint.setText("A matching earlier scan is needed.")
        for value in self.metric_values.values(): value.setText("Unavailable")
        for note in self.metric_notes.values(): note.clear()
        for label in (self.summary_label, self.coverage_label, self.duplicate_status, self.age_status, self.history_status):
            label.clear()
        while self.cards_layout.count():
            widget = self.cards_layout.takeAt(0).widget()
            widget.hide(); widget.deleteLater()
        self.history_selector.blockSignals(True)
        self.history_selector.clear()
        self.history_selector.blockSignals(False)
        self.history_selector.setEnabled(False)
        self.open_previous_button.setEnabled(False)
        self.comparison_label.setText("No comparison available.")
        self.comparison_table.hide()

    def refresh(self):
        if self._context is not None:
            # Explicit refresh may re-read history. A burst/equivalent active job
            # is joined; no cancellation/restart loop is created.
            if not self._dirty and self.worker is None:
                self._history_cache = None
            self._queue_refresh()

    def _select_history(self, index):
        if index < 0:
            return
        selected = self.history_selector.itemData(index)
        if selected == self.selected_history_id:
            return
        self.selected_history_id = selected
        cached = self._cache.get(self._key())
        if cached is not None:
            self._generation += 1
            self._refresh_timer.stop()
            self._dirty = False
            if self.worker is not None:
                self.worker.cancel()
            self._completed(self._generation, cached)
        else:
            self._queue_refresh()

    def _open_previous(self):
        if self.bundle is not None and self.bundle.previous_id is not None and self.bundle.report.comparison.compatible:
            self.open_history_requested.emit(self.bundle.previous_id)

    def showEvent(self, event):
        super().showEvent(event)
        self._start_if_needed()

    def _start_if_needed(self):
        if self._dirty and self._context is not None and self.worker is None and self.isVisible():
            if not self._refresh_timer.isActive():
                self._refresh_timer.start()

    @Slot()
    def _launch(self):
        if not self._dirty or self._context is None or self.worker is not None or not self.isVisible():
            return
        self._dirty = False
        self._job_key = self._key()
        scan, duplicates, cleanup, database_path = self._context
        history = self._history_cache[1] if self._history_cache is not None and self._history_cache[0] == self._history_key() else None
        self.worker = InsightsWorker(self._generation, scan, duplicates, cleanup, database_path, self.selected_history_id, history)
        self.worker.completed.connect(self._completed, Qt.ConnectionType.QueuedConnection)
        self.worker.failed.connect(self._failed, Qt.ConnectionType.QueuedConnection)
        self.worker.cancelled.connect(self._failed, Qt.ConnectionType.QueuedConnection)
        self.worker.finished.connect(self._finished, Qt.ConnectionType.QueuedConnection)
        if self.bundle is None:
            self.activity.start("Analyzing snapshot evidence", "Metadata and saved history only; no file-content reads or hashing.")
            self.state_label.setText("Generating insights and validating comparison coverage...")
        else:
            self.state_label.setText("Refreshing insights. Previous completed findings remain visible.")
            self.cancel_refresh_button.show()
        self.worker.start()

    @Slot(int, object)
    def _completed(self, generation, bundle):
        if generation != self._generation:
            return
        if QThread.currentThread() != self.thread():
            raise RuntimeError("Insight widgets must be updated on their GUI thread")
        started = perf_counter()
        position = self.page_scroll.verticalScrollBar().value()
        self.bundle = bundle
        if self._context is not None:
            # Cache bounded reports, not three full historical inventories.
            self._cache[self._key()] = replace(bundle, history_evidence=None)
            self._cache.move_to_end(self._key())
            while len(self._cache) > 3:
                self._cache.popitem(last=False)
            if bundle.history_evidence is not None:
                self._history_cache = (self._history_key(), bundle.history_evidence)
        self.activity.stop()
        self.cancel_refresh_button.hide()
        report = bundle.report
        self.state_label.setText("Ready to review"
                                 if report.insights else "No findings need attention at the current thresholds.")
        self._show_metrics(report)
        self.summary_label.setText(report.summary)
        self.coverage_label.setText(report.coverage_note)
        self.duplicate_status.setText(report.duplicate_status)
        self.age_status.setText(report.age_status)
        self.history_status.setText(bundle.history_status)
        self.history_selector.blockSignals(True)
        self.history_selector.clear()
        self.history_selector.addItem("Latest earlier scan", None)
        for scan_id, date, location in bundle.history_choices:
            self.history_selector.addItem(f"{format_scan_time(date)} (#{scan_id})", scan_id)
            self.history_selector.setItemData(self.history_selector.count()-1, safe_tooltip(location), Qt.ItemDataRole.ToolTipRole)
        index = self.history_selector.findData(bundle.previous_id) if self.selected_history_id is not None else 0
        self.history_selector.setCurrentIndex(max(0, index))
        self.history_selector.blockSignals(False)
        self.history_selector.setEnabled(bool(bundle.history_choices))
        self.open_previous_button.setEnabled(bundle.previous_id is not None and report.comparison.compatible)
        if self._rendered_insights != report.insights:
            expanded = {self.cards_layout.itemAt(i).widget().property("insightId")
                        for i in range(self.cards_layout.count())
                        if self.cards_layout.itemAt(i).widget().findChild(QPushButton, "evidenceToggle").isChecked()}
            while self.cards_layout.count():
                widget = self.cards_layout.takeAt(0).widget()
                widget.hide(); widget.deleteLater()
            for insight in report.insights:
                self.cards_layout.addWidget(self._make_card(insight, insight.identifier in expanded))
            self._rendered_insights = report.insights
        self._update_card_visibility()
        self._show_comparison(report.comparison)
        QTimer.singleShot(0, self, lambda: self.page_scroll.verticalScrollBar().setValue(position))
        self.timings_ms.extend(bundle.timings_ms)
        self.timings_ms.append(("present", (perf_counter()-started)*1000))

    def _make_card(self, insight, expanded=False):
        presentations = {
            "duplicates": ("Duplicate copies to review", "Matching contents were verified; review the copies before making changes.", 2),
            "large-files": ("Large files to review", "These files stand out by size, not by whether you need them.", 1),
            "duplicate-folders": ("Duplicate-heavy folders", "These folders contain substantial duplicate-file bytes, not additional savings.", 0),
            "older-installers": ("Older installers", "Older modification dates can be worth a review; last use is unknown.", 3),
            "archives": ("Large archives", "These archives are large; their contents and age are unknown.", 1),
            "concentration": (("Large share in " + insight.category) if insight.category else "A folder holds a large share",
                              "This category accounts for a large share of the scan." if insight.category else
                              "Much of the scan is concentrated in one folder.", 0),
        }
        title, explanation, icon_index = presentations.get(insight.kind, (insight.title, insight.explanation, 0))
        scan = self._context[0] if self._context is not None else None
        fraction = insight_fraction(insight, scan)
        if fraction is not None:
            share = percentage(fraction)
            if insight.kind == "concentration":
                title = f"{insight.category} · {share} of this scan" if insight.category else f"One folder uses {share} of this scan"
                if not insight.category:
                    explanation = f"{amount(insight.impact_bytes)} concentrated in one folder."
            elif insight.kind == "large-files": title = f"Large files account for {share} of this scan"
            elif insight.kind == "duplicate-folders": title = f"Duplicate paths · {share} of this scan"
            elif insight.kind == "archives": title = f"Large archives account for {share} of this scan"
            elif insight.kind == "older-installers": title = f"Older installers · {share} of this scan"
        elif insight.kind == "duplicates" and self._context is not None:
            evidence = self._context[1]
            if evidence is not None and evidence.analysis is not None:
                count = len(evidence.analysis.groups)
                title = f"{count:,} verified duplicate " + ("group" if count == 1 else "groups")
        card = QWidget()
        card.setObjectName("panel")
        card.setProperty("insightId", insight.identifier)
        body = QVBoxLayout(card)
        body.setContentsMargins(12, 10, 12, 10)
        body.setSpacing(6)
        top = QHBoxLayout()
        top.setSpacing(10)
        icon = PlainLabel()
        icon.setPixmap(category_icon(CATEGORY_COLORS[insight.category]).pixmap(20, 20)
                       if insight.category in CATEGORY_COLORS else nav_icon(icon_index).pixmap(20, 20))
        icon.setFixedWidth(22)
        top.addWidget(icon, 0, Qt.AlignmentFlag.AlignTop)
        titles = QVBoxLayout()
        titles.setSpacing(2)
        heading = self._label(title)
        heading.setObjectName("sectionTitle")
        titles.addWidget(heading)
        meta = self._label(f"{insight.priority} priority | {insight.evidence_label}")
        meta.setObjectName("mutedText")
        titles.addWidget(meta)
        top.addLayout(titles, 1)
        measurement_box = QWidget()
        measurement_box.setMinimumWidth(118)
        measurement_box.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Preferred)
        measurements = QVBoxLayout(measurement_box)
        measurements.setContentsMargins(0, 0, 0, 0)
        measurements.setSpacing(2)
        observed = insight.impact_bytes if insight.impact_bytes is not None else insight.logical_bytes
        value = self._label(amount(observed) if observed is not None else f"{len(insight.paths)} examples")
        value.setObjectName("insightMeasurement")
        value.setWordWrap(False)
        value.setStyleSheet("font-size: 16px; font-weight: 600;")
        value.setAlignment(Qt.AlignmentFlag.AlignRight)
        caption = self._label("Potential savings" if insight.kind == "duplicates" else "Duplicate path bytes" if insight.kind == "duplicate-folders" else
                              "Logical size" if observed is not None else "Example paths")
        caption.setWordWrap(False)
        caption.setObjectName("mutedText")
        caption.setAlignment(Qt.AlignmentFlag.AlignRight)
        measurements.addWidget(value)
        measurements.addWidget(caption)
        top.addWidget(measurement_box)
        toggle = QPushButton("Show details")
        toggle.setObjectName("evidenceToggle")
        toggle.setCheckable(True)
        top.addWidget(toggle, 0, Qt.AlignmentFlag.AlignTop)
        body.addLayout(top)
        body.addWidget(self._label(explanation))
        if fraction is not None:
            strip = ProportionStrip(fraction, CATEGORY_COLORS.get(insight.category, COLORS["accent"]))
            strip.setToolTip(f"{percentage(fraction)} of scanned logical path bytes. Findings may overlap.")
            body.addWidget(strip)
        detail = QWidget()
        detail_layout = QVBoxLayout(detail)
        detail_layout.setContentsMargins(0, 4, 0, 0)
        detail_layout.setSpacing(6)
        # Keep the engine's complete explanation/calculations intact in details.
        detail_layout.addWidget(self._label(insight.title))
        detail_layout.addWidget(self._label(insight.explanation))
        detail_layout.addWidget(self._label("\n".join(insight.evidence)))
        if insight.paths:
            paths = QPlainTextEdit()
            paths.setPlainText("\n".join(insight.paths))
            paths.setToolTip(safe_tooltip("\n".join(insight.paths)))
            paths.setReadOnly(True)
            paths.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)
            option = paths.document().defaultTextOption()
            option.setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
            paths.document().setDefaultTextOption(option)
            paths.setFixedHeight(74)
            paths.setAccessibleName("Complete supporting paths for " + insight.title)
            detail_layout.addWidget(paths)
        action = QPushButton("Review in " + insight.destination)
        action.setToolTip("Opens the relevant page; category filters are applied when supported. No individual file selection is implied.")
        action.clicked.connect(lambda checked=False, item=insight: self.navigate_requested.emit(item.destination, item.category))
        detail_layout.addWidget(action, alignment=Qt.AlignmentFlag.AlignLeft)
        detail.setVisible(expanded)
        toggle.setChecked(expanded)
        toggle.toggled.connect(detail.setVisible)
        toggle.toggled.connect(lambda checked: toggle.setText("Hide details" if checked else "Show details"))
        if expanded: toggle.setText("Hide details")
        body.addWidget(detail)
        return card

    def _show_comparison(self, comparison):
        self.comparison_toggle.setEnabled(True)
        self.comparison_metrics.setVisible(comparison.compatible)
        if not comparison.compatible:
            self.comparison_hint.setText("No compatible earlier scan. Expand details to see why.")
            self.category_changes.clear()
            for row, *_ in self.category_change_rows: row.hide()
            self.comparison_label.setText("Comparison unavailable: " + " ".join(comparison.reasons))
            self.comparison_table.hide()
            return
        self.comparison_hint.setText(f"Compared with {format_scan_time(comparison.previous_date)}")
        for key, change, size in (("size", comparison.bytes_change, True), ("files", comparison.files_change, False)):
            direction = (change.delta > 0) - (change.delta < 0)
            self.change_icons[key].setPixmap(direction_icon(direction).pixmap(18, 18))
            self.change_icons[key].setAccessibleName("Increase" if direction > 0 else "Decrease" if direction < 0 else "No change")
            self.change_icons[key].show()
            if self.change_values[key].property("direction") != direction:
                self.change_values[key].setProperty("direction", direction)
                self.change_values[key].setStyleSheet("color: " + COLORS["accent" if direction else "secondary"] + ";")
            value = amount(change.delta) if size else f"{change.delta:,}"
            self.change_values[key].setText(("+" if change.delta > 0 else "") + value)
            self.change_notes[key].setText(f"{change.percent:+.1f}% from earlier scan" if change.percent is not None else "Zero baseline; percentage unavailable")
        important = [change for change in comparison.categories if change.delta][:2]
        for index, (row, arrow, dot, name, delta) in enumerate(self.category_change_rows):
            row.setVisible(index < len(important))
            if index >= len(important): continue
            change = important[index]
            direction = (change.delta > 0) - (change.delta < 0)
            arrow.setPixmap(direction_icon(direction).pixmap(18, 18))
            arrow.setAccessibleName("Increase" if direction > 0 else "Decrease" if direction < 0 else "No change")
            dot.setPixmap(category_icon(CATEGORY_COLORS.get(change.name, CATEGORY_COLORS["Other"])).pixmap(12, 12))
            name.setText(change.name)
            delta.setText(("+" if change.delta > 0 else "") + amount(change.delta))
            row.setAccessibleName(f"{change.name}: {change.previous:,} to {change.current:,} logical bytes")
        self.category_changes.setText("Largest category changes: " + " | ".join(
            f"{change.name} {'+' if change.delta > 0 else ''}{amount(change.delta)}" for change in important)
            if important else "No category size changes.")
        self.comparison_label.setText(f"{comparison.location}\nPrevious: {format_scan_time(comparison.previous_date)}\nCurrent: {format_scan_time(comparison.current_date)}\n"
                                      "Differences between completed observations, not proof of physical disk growth. " + comparison.note)
        changes = [(comparison.bytes_change, True), (comparison.files_change, False)]
        changes += [(change, True) for change in comparison.categories if change.delta]
        changes += [(change, True) for change in comparison.folders if change.delta]
        self.comparison_table.setRowCount(len(changes))
        for row, (change, size) in enumerate(changes):
            percent = f"{change.percent:+.1f}%" if change.percent is not None else "no percentage (zero baseline)"
            formatter = amount if size else lambda value: f"{value:,}"
            values = (change.name, formatter(change.previous), formatter(change.current),
                      ("+" if change.delta > 0 else "") + formatter(change.delta) + f" ({percent})")
            for column, text in enumerate(values):
                item = QTableWidgetItem(text)
                item.setToolTip(text)
                self.comparison_table.setItem(row, column, item)
        self.comparison_table.show()
        self.history_status.setText(self.history_status.text() + f" Path inventory: {comparison.added_paths:,} appeared; {comparison.removed_paths:,} no longer observed. "
                                   "History does not retain modification times, physical identities or category-version stamps. No rename or last-use inference is made.")

    @Slot(int, str)
    def _failed(self, generation, message):
        if generation == self._generation:
            self.activity.stop()
            self.cancel_refresh_button.hide()
            self.state_label.setText(message + (" Previous completed findings remain visible." if self.bundle is not None else ""))

    @Slot()
    def _finished(self):
        worker, self.worker = self.worker, None
        if worker is not None and worker.cancel_event.is_set() and not self._dirty and self.bundle is None:
            self.state_label.setText("Cancelled. No partial insights were displayed; refresh to try again.")
        if worker is not None:
            worker.deleteLater()
        self.cancel_refresh_button.hide()
        self.refresh_button.setEnabled(self._context is not None)
        if self._dirty and self.isVisible():
            self._start_if_needed()
        self.background_finished.emit()

    def cancel(self):
        self._dirty = False
        self._refresh_timer.stop()
        self._generation += 1
        if self.worker is not None:
            self.worker.cancel()
        self.state_label.setText("Cancelled refresh. Previous completed findings remain visible." if self.bundle is not None
                                 else "Cancelled. No partial insights were displayed; refresh to try again.")
        self.activity.stop()
        self.cancel_refresh_button.hide()
        if self.worker is None:
            QTimer.singleShot(0, self, self.background_finished.emit)

    def is_running(self):
        return self.worker is not None or self._refresh_timer.isActive()
