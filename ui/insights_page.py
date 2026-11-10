"""Bounded evidence cards and compatible snapshot comparison presentation."""

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QWidget, QVBoxLayout, QHBoxLayout, QPushButton, QTableWidget, QTableWidgetItem, QHeaderView, QPlainTextEdit
from PySide6.QtGui import QTextOption

from core.insights import amount
from ui.components import PlainLabel, PageHeader, SelectionCombo, scroll_page_layout, configure_table
from ui.activity_panel import ActivityPanel
from ui.insights_worker import InsightsWorker


class InsightsPage(QWidget):
    navigate_requested = Signal(str, str)
    background_finished = Signal()

    def __init__(self):
        super().__init__()
        self._generation = 0
        self._context = None
        self._dirty = False
        self.worker = None
        self.bundle = None
        self.selected_history_id = None
        layout = scroll_page_layout(self)
        self.refresh_button = QPushButton("Refresh insights")
        self.refresh_button.setObjectName("secondaryButton")
        self.refresh_button.clicked.connect(self.refresh)
        layout.addWidget(PageHeader("Insights", "Understand patterns in completed scans. Review evidence before taking any action.", self.refresh_button))
        self.context_label = self._label("Complete a scan to see storage insights.")
        self.context_label.setObjectName("pathBanner")
        layout.addWidget(self.context_label)
        self.activity = ActivityPanel("Cancel insights")
        self.activity.cancel_requested.connect(self.cancel)
        layout.addWidget(self.activity)
        self.state_label = self._label("No scan data. Choose a location on Overview.")
        layout.addWidget(self.state_label)
        self.summary_label = self._label("")
        self.summary_label.setObjectName("sectionTitle")
        layout.addWidget(self.summary_label)
        self.coverage_label = self._label("")
        self.coverage_label.setObjectName("mutedText")
        layout.addWidget(self.coverage_label)
        self.duplicate_status = self._label("")
        self.age_status = self._label("")
        layout.addWidget(self.duplicate_status)
        layout.addWidget(self.age_status)
        actions = QHBoxLayout()
        for text, destination in (("Review duplicates", "Duplicates"), ("Review Cleanup metadata", "Cleanup"), ("Browse saved scans", "History")):
            button = QPushButton(text)
            button.clicked.connect(lambda checked=False, destination=destination: self.navigate_requested.emit(destination, ""))
            actions.addWidget(button)
        actions.addStretch()
        layout.addLayout(actions)
        self.cards = QWidget()
        self.cards_layout = QVBoxLayout(self.cards)
        self.cards_layout.setContentsMargins(0, 0, 0, 0)
        self.cards_layout.setSpacing(12)
        layout.addWidget(self.cards)
        title = self._label("Scan comparison")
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
        layout.addLayout(comparison_actions)
        self.comparison_label = self._label("No comparison available.")
        layout.addWidget(self.comparison_label)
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
        layout.addWidget(self.comparison_table)
        self.history_status = self._label("")
        self.history_status.setObjectName("mutedText")
        layout.addWidget(self.history_status)
        layout.addStretch()
        self.refresh_button.setEnabled(False)
        self.history_selector.setEnabled(False)

    @staticmethod
    def _label(text):
        label = PlainLabel(text)
        label.setWordWrap(True)
        label.setMinimumWidth(0)
        label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        return label

    def set_context(self, scan, duplicates=None, cleanup=None, database_path=None, historical=False):
        self._generation += 1
        self.cancel()
        self._context = (scan, duplicates, cleanup, database_path) if scan is not None else None
        self.selected_history_id = None
        self.bundle = None
        self._dirty = scan is not None
        self._clear_report()
        self.refresh_button.setEnabled(scan is not None)
        self.context_label.setText((f"{'Saved snapshot' if historical else 'Completed scan'}: {scan.root_path}\n"
                                   f"{scan.completed_at or 'Completion date unavailable'} | {scan.scan_scope}")
                                  if scan is not None else "Complete a scan to see storage insights.")
        self.state_label.setText("Insights ready to generate from snapshot metadata." if scan is not None else "No scan data. Choose a location on Overview.")
        if self.isVisible():
            self._start_if_needed()

    def _clear_report(self):
        for label in (self.summary_label, self.coverage_label, self.duplicate_status, self.age_status, self.history_status):
            label.clear()
        while self.cards_layout.count():
            widget = self.cards_layout.takeAt(0).widget()
            widget.hide(); widget.deleteLater()
        self.history_selector.blockSignals(True)
        self.history_selector.clear()
        self.history_selector.blockSignals(False)
        self.history_selector.setEnabled(False)
        self.comparison_label.setText("No comparison available.")
        self.comparison_table.hide()

    def refresh(self):
        if self._context is None:
            return
        self._generation += 1
        self.cancel()
        self._dirty = True
        self._clear_report()
        if self.isVisible():
            self._start_if_needed()

    def _select_history(self, index):
        if index < 0:
            return
        self.selected_history_id = self.history_selector.itemData(index)
        self.refresh()

    def showEvent(self, event):
        super().showEvent(event)
        self._start_if_needed()

    def _start_if_needed(self):
        if not self._dirty or self._context is None or self.worker is not None:
            return
        self._dirty = False
        scan, duplicates, cleanup, database_path = self._context
        self.worker = InsightsWorker(self._generation, scan, duplicates, cleanup, database_path, self.selected_history_id)
        self.worker.completed.connect(self._completed)
        self.worker.failed.connect(self._failed)
        self.worker.cancelled.connect(self._failed)
        self.worker.finished.connect(self._finished)
        self.activity.start("Analyzing snapshot evidence", "Metadata and saved history only; no file-content reads or hashing.")
        self.activity.progress_bar.setRange(0, 0)
        self.activity.set_details("Metadata and saved history only; no file-content reads or hashing.")
        self.state_label.setText("Generating insights and validating comparison coverage...")
        self.refresh_button.setEnabled(False)
        self.worker.start()

    def _completed(self, generation, bundle):
        if generation != self._generation or (self.worker is not None and self.worker.cancel_event.is_set()):
            return
        self.bundle = bundle
        self.activity.stop()
        report = bundle.report
        self.state_label.setText("Insights ready. Priorities use evidence strength, measured impact and stable tie-breaks; they are not safety scores."
                                 if report.insights else "No findings meet the configured thresholds. Missing analyses remain unavailable below.")
        self.summary_label.setText(report.summary)
        self.coverage_label.setText(report.coverage_note)
        self.duplicate_status.setText(report.duplicate_status)
        self.age_status.setText(report.age_status)
        self.history_status.setText(bundle.history_status)
        self.history_selector.blockSignals(True)
        self.history_selector.addItem("Latest earlier compatible snapshot", None)
        for scan_id, date, location in bundle.history_choices:
            self.history_selector.addItem(f"{date} | {location} (#{scan_id})", scan_id)
        index = self.history_selector.findData(bundle.previous_id) if self.selected_history_id is not None else 0
        self.history_selector.setCurrentIndex(max(0, index))
        self.history_selector.blockSignals(False)
        self.history_selector.setEnabled(bool(bundle.history_choices))
        for insight in report.insights:
            card = QWidget()
            card.setObjectName("panel")
            body = QVBoxLayout(card)
            body.setContentsMargins(16, 12, 16, 12)
            heading = self._label(f"{insight.priority} priority | {insight.evidence_label} | {insight.title}")
            heading.setObjectName("sectionTitle")
            body.addWidget(heading)
            body.addWidget(self._label(insight.explanation))
            evidence = self._label("\n".join(insight.evidence))
            evidence.setObjectName("mutedText")
            body.addWidget(evidence)
            if insight.paths:
                paths = QPlainTextEdit()
                paths.setPlainText("\n".join(insight.paths))
                paths.setReadOnly(True)
                paths.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)
                option = paths.document().defaultTextOption()
                option.setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
                paths.document().setDefaultTextOption(option)
                paths.setFixedHeight(64)
                paths.setAccessibleName("Supporting paths for " + insight.title)
                body.addWidget(paths)
            action = QPushButton("Review in " + insight.destination)
            action.setToolTip("Opens the relevant page; category filters are applied when supported. No individual file selection is implied.")
            action.clicked.connect(lambda checked=False, item=insight: self.navigate_requested.emit(item.destination, item.category))
            body.addWidget(action, alignment=Qt.AlignmentFlag.AlignLeft)
            self.cards_layout.addWidget(card)
        self._show_comparison(report.comparison)

    def _show_comparison(self, comparison):
        if not comparison.compatible:
            self.comparison_label.setText("Comparison unavailable: " + " ".join(comparison.reasons))
            self.comparison_table.hide()
            return
        self.comparison_label.setText(f"{comparison.location}\nPrevious: {comparison.previous_date}\nCurrent: {comparison.current_date}\n"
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

    def _failed(self, generation, message):
        if generation == self._generation:
            self.activity.stop()
            self.state_label.setText(message)

    def _finished(self):
        worker, self.worker = self.worker, None
        if worker is not None:
            worker.deleteLater()
        self.refresh_button.setEnabled(self._context is not None)
        if self._dirty and self.isVisible():
            self._start_if_needed()
        self.background_finished.emit()

    def cancel(self):
        self._dirty = False
        if self.worker is not None:
            self.worker.cancel()
            self.state_label.setText("Cancelling insights; no partial report will be displayed.")
        self.activity.stop()

    def is_running(self):
        # Retain the thread until its finished signal has been handled.
        return self.worker is not None
