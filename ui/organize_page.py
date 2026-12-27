"""Model-backed virtual organization planning; filesystem execution is unavailable."""
from collections import OrderedDict
from dataclasses import replace
import ntpath

from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt, Signal, QSortFilterProxyModel, QEvent
from PySide6.QtWidgets import (QWidget, QHBoxLayout, QVBoxLayout, QPushButton, QTableView,
    QHeaderView, QLineEdit, QPlainTextEdit, QFileDialog, QInputDialog, QSpinBox,
    QAbstractItemView, QFrame)
from ui.components import (PlainLabel, ElidingLabel, PageHeader, SelectionCombo,
    scroll_page_layout, configure_table, MessageBox, category_icon, forward_wheel_at_edge)
from ui.formatting import format_size, format_scan_time
from ui.design import CATEGORY_COLORS
from ui.organization_worker import OrganizationWorker
from core.organization import revise_plan, OrganizationConfig


class OrganizationModel(QAbstractTableModel):
    edit_requested = Signal(str, bool)
    HEADERS = ('Include / filename', 'Proposed path', 'Category', 'Logical size', 'Review status')

    def __init__(self, parent=None):
        super().__init__(parent)
        self.entries = ()
        self.editable = True

    def set_entries(self, entries):
        self.beginResetModel()
        self.entries = entries
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.entries)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.HEADERS)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if orientation == Qt.Orientation.Horizontal and role in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.ToolTipRole):
            return self.HEADERS[section]

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid(): return None
        entry = self.entries[index.row()]
        if role == Qt.ItemDataRole.CheckStateRole and index.column() == 0:
            return Qt.CheckState.Checked if entry.selected and not entry.rejected else Qt.CheckState.Unchecked
        if role == Qt.ItemDataRole.DecorationRole and index.column() == 2:
            return category_icon(CATEGORY_COLORS.get(entry.category, '#667085'))
        if role == Qt.ItemDataRole.UserRole:
            return (ntpath.basename(entry.source), entry.destination, entry.category, entry.size, entry.status)[index.column()]
        if role in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.ToolTipRole):
            return (entry.source if role == Qt.ItemDataRole.ToolTipRole else ntpath.basename(entry.source),
                    entry.destination, entry.category, format_size(entry.size), entry.status)[index.column()]

    def flags(self, index):
        flags = super().flags(index)
        if index.isValid() and index.column() == 0 and self.editable:
            flags |= Qt.ItemFlag.ItemIsUserCheckable
        return flags

    def setData(self, index, value, role=Qt.ItemDataRole.EditRole):
        if role == Qt.ItemDataRole.CheckStateRole and index.isValid() and index.column() == 0 and self.editable:
            self.edit_requested.emit(self.entries[index.row()].entry_id, value in (Qt.CheckState.Checked, Qt.CheckState.Checked.value))
            return True
        return False


class OrganizationFilter(QSortFilterProxyModel):
    status = 'All suggestions'

    def filterAcceptsRow(self, row, parent):
        entry = self.sourceModel().entries[row]
        return (self.status == 'All suggestions' or
                self.status == 'Selected plan' and entry.selected and not entry.rejected or
                entry.status == self.status)


class OrganizePage(QWidget):
    navigate_requested = Signal(str, str)
    background_finished = Signal()

    def __init__(self):
        super().__init__()
        self.scan = self.duplicates = self.plan = self.worker = None
        self.database_path = None
        self.historical = False
        self.dirty = False
        self.plan_scan = None
        self._cache = OrderedDict()
        self._job_key = None
        self._job_scan = None
        self._job_duplicates = None
        self.pending_path = None
        self._listed = False
        self.timings_ms = []
        layout = scroll_page_layout(self)
        layout.addWidget(PageHeader('Organize', 'Build a clearer folder structure. Preview and save a virtual plan.'))
        self.context = ElidingLabel('Complete a scan on Overview to discover organization opportunities.')
        self.context.setObjectName('mutedText')
        layout.addWidget(self.context)
        safety = PlainLabel('Planning only — no files are moved, renamed or deleted. Proposed folders are never created.')
        safety.setWordWrap(True)
        layout.addWidget(safety)
        metrics = QHBoxLayout()
        self.metrics = []
        for title in ('Plan entries', 'Affected folders', 'Logical size', 'Needs review', 'Excluded'):
            card = QFrame(); card.setObjectName('statCard')
            inner = QVBoxLayout(card); inner.setContentsMargins(12, 8, 12, 8)
            value = PlainLabel('—'); value.setObjectName('compactMetric')
            label = PlainLabel(title); label.setObjectName('mutedText')
            inner.addWidget(value); inner.addWidget(label); metrics.addWidget(card, 1)
            self.metrics.append(value)
        layout.addLayout(metrics)
        actions = QHBoxLayout()
        self.generate_button = self._button('Find suggestions', self.generate, actions)
        self.limit = QSpinBox(); self.limit.setRange(100, 50000); self.limit.setValue(5000); self.limit.setSingleStep(1000)
        self.limit.setAccessibleName('Maximum suggestions'); self.limit.setToolTip('Bound the preview; omitted suggestions are reported.')
        actions.addWidget(PlainLabel('Preview limit')); actions.addWidget(self.limit)
        actions.addStretch()
        self.cancel_button = self._button('Cancel', self.cancel, actions)
        self.cancel_button.setEnabled(False)
        layout.addLayout(actions)
        self.status = PlainLabel('No plan yet. Use an existing completed scan; no new scan is started here.')
        self.status.setWordWrap(True); layout.addWidget(self.status)
        heading = QHBoxLayout()
        self.opportunities_title = PlainLabel('Organization opportunities')
        heading.addWidget(self.opportunities_title, 1)
        self.filter = SelectionCombo()
        self.filter.addItems(('All suggestions', 'Suggested', 'Selected plan', 'Needs review', 'Excluded'))
        self.filter.setAccessibleName('Filter organization entries')
        self.filter.currentTextChanged.connect(self._filter_changed)
        heading.addWidget(self.filter); layout.addLayout(heading)
        self.model = OrganizationModel(self)
        self.proxy = OrganizationFilter(self); self.proxy.setSourceModel(self.model); self.proxy.setSortRole(Qt.ItemDataRole.UserRole)
        self.table = QTableView(); self.table.setObjectName('organizationTable'); configure_table(self.table)
        self.table.setModel(self.proxy); self.table.verticalHeader().hide()
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        # QSortFilterProxyModel sorting invokes Python data() O(N log N) on the
        # GUI thread. Sort immutable entries in a worker instead.
        self.table.horizontalHeader().setSectionsClickable(True)
        self.table.horizontalHeader().sectionClicked.connect(self._sort)
        self._sort_column, self._sort_reverse = -1, False
        self.table.setMinimumHeight(220); self.table.setMaximumHeight(330)
        header = self.table.horizontalHeader(); header.setMinimumSectionSize(110)
        for index, width in enumerate((180, 240, 120, 120, 135)):
            header.setSectionResizeMode(index, QHeaderView.ResizeMode.Interactive); header.resizeSection(index, width)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        header.setStretchLastSection(False)
        layout.addWidget(self.table)
        self.table.selectionModel().currentChanged.connect(self._preview)
        self.model.edit_requested.connect(lambda identifier, checked: self._edit({identifier: {'selected': checked, 'rejected': False}}))
        row = QHBoxLayout()
        self.edit_controls = [self._button(title, lambda _=False, change=change: self._bulk(change), row) for title, change in (
            ('Add to plan', {'selected': True, 'rejected': False}), ('Remove', {'selected': False}),
            ('Exclude', {'selected': False, 'rejected': True}), ('Restore', {'selected': False, 'rejected': False}))]
        row.addStretch(); self.validate_button = self._button('Check selected paths', self.validate, row)
        layout.addLayout(row)
        preview = QFrame(); preview.setObjectName('panel'); content = QVBoxLayout(preview)
        self.preview_title = PlainLabel('Before → proposed'); self.preview_title.setObjectName('sectionTitle'); content.addWidget(self.preview_title)
        paths = QHBoxLayout(); self.before = self._path_box('Current path'); self.after = self._path_box('Proposed path')
        paths.addWidget(self.before, 1); paths.addWidget(self.after, 1); content.addLayout(paths)
        self.reason = PlainLabel('Select an entry to inspect its proposed location.'); self.reason.setWordWrap(True); content.addWidget(self.reason)
        self.warnings = PlainLabel(''); self.warnings.setWordWrap(True); content.addWidget(self.warnings)
        edit = QHBoxLayout(); self.destination = QLineEdit(); self.destination.setPlaceholderText('Full proposed file path (virtual only)')
        self.destination.setAccessibleName('Proposed destination file path'); edit.addWidget(self.destination, 1)
        self.apply_button = self._button('Apply destination', self._apply_destination, edit); content.addLayout(edit)
        links = QHBoxLayout()
        self.details_button = self._button('Show supporting details', self._toggle_details, links)
        self.review_controls = []
        for name in ('Explorer', 'Duplicates', 'Cleanup'):
            self.review_controls.append(self._button('Review '+name, lambda _=False, target=name: self.navigate_requested.emit(target, ''), links))
        content.addLayout(links)
        self.details = QPlainTextEdit(); self.details.setReadOnly(True); self.details.setMaximumHeight(150); self.details.hide(); content.addWidget(self.details)
        layout.addWidget(preview)
        save = QHBoxLayout(); self.name = QLineEdit('Organization review'); self.name.setMaxLength(160); self.name.setAccessibleName('Plan name')
        self.name.textEdited.connect(self._name_changed); save.addWidget(self.name, 1)
        self.save_button = self._button('Save plan', self.save, save)
        self.export_button = self._button('Export CSV…', self.export, save); layout.addLayout(save)
        self.saved_context = ElidingLabel('Plans are saved in SpaceWise, independently of source files.'); layout.addWidget(self.saved_context)
        saved = QHBoxLayout(); self.saved = SelectionCombo(); self.saved.setMinimumWidth(100); self.saved.setMinimumContentsLength(12)
        self.saved.setSizeAdjustPolicy(SelectionCombo.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.saved.setAccessibleName('Saved organization plans'); saved.addWidget(self.saved, 1)
        self.saved_controls = [self._button(title, callback, saved) for title, callback in (
            ('Open', self.open_saved), ('Rename', self.rename_saved), ('Duplicate', self.duplicate_saved), ('Delete', self.delete_saved), ('Refresh', self.refresh_saved))]
        layout.addLayout(saved); layout.addStretch()
        self._wheel_views = (self.table, self.before, self.after, self.details)
        for view in self._wheel_views: view.viewport().installEventFilter(self)
        self._enable()

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Type.Wheel:
            for view in self._wheel_views:
                if watched is view.viewport() and forward_wheel_at_edge(view, self.page_scroll, event): return True
        return super().eventFilter(watched, event)

    @staticmethod
    def _button(text, callback, layout):
        button = QPushButton(text); button.clicked.connect(callback); layout.addWidget(button); return button

    @staticmethod
    def _path_box(name):
        box = QPlainTextEdit(); box.setReadOnly(True); box.setFixedHeight(66); box.setAccessibleName(name)
        box.setMinimumWidth(0); return box

    def set_context(self, scan, *, duplicates=None, database_path=None, historical=False):
        self.scan, self.duplicates, self.database_path, self.historical = scan, duplicates, database_path, historical
        self.context.setText(('Saved scan · ' if historical else 'Active scan · ')+scan.root_path+' · '+format_scan_time(scan.completed_at) if scan else 'Complete a scan on Overview to discover organization opportunities.')
        self._enable()

    def showEvent(self, event):
        super().showEvent(event)
        # Page activation only touches existing widgets. Generation is explicit.
        if not self._listed and self.database_path and not self.is_running(): self.refresh_saved()

    def is_running(self):
        return self.worker is not None

    def cancel(self):
        self.pending_path = None
        if self.worker: self.worker.cancel()

    def _start(self, action, **args):
        if self.is_running(): return False
        self.worker = OrganizationWorker(action, self.database_path, **args)
        self.worker.completed.connect(self._result)
        self.worker.failed.connect(self._failed)
        self.worker.progress.connect(lambda stage, count, total: self.status.setText(f'{stage} · {count:,} / {total:,}'))
        self.worker.finished.connect(self._finished)
        self.status.setText({'generate':'Finding opportunities in completed scan metadata…', 'validate':'Checking selected paths without changing files…'}.get(action, 'Updating organization plan…'))
        self._enable(); self.worker.start(); return True

    def _finished(self):
        worker = self.worker
        self.timings_ms.append((worker.action, worker.elapsed_ms)); self.timings_ms = self.timings_ms[-32:]
        self.worker = None; worker.deleteLater(); self._enable(); self.background_finished.emit()
        if worker.action == 'list' and self.pending_path:
            self.inspect_path(self.pending_path)

    def _failed(self, message):
        self.pending_path = None
        self.status.setText(message)

    def _result(self, action, result):
        if action == 'list':
            self._listed = True; self.saved.clear()
            for identifier, name, updated, location in result:
                self.saved.addItem(name+' · '+format_scan_time(updated), identifier)
                self.saved.setItemData(self.saved.count()-1, location, Qt.ItemDataRole.ToolTipRole)
            if self.plan is None: self.status.setText(f'{len(result):,} saved plans. Files were not changed.')
        elif action in ('generate', 'load', 'duplicate', 'save', 'validate', 'sort'):
            if action in ('generate', 'load', 'duplicate'):
                self._sort_column, self._sort_reverse = -1, False
                self.table.horizontalHeader().setSortIndicatorShown(False)
            if action == 'generate':
                self._cache[self._job_key] = (self._job_scan, self._job_duplicates, result.source)
                while len(self._cache) > 2: self._cache.popitem(last=False)
                self.plan_scan = self._job_scan
            elif action in ('load', 'duplicate'): self.plan_scan = None
            self._set_plan(result, dirty=action in ('generate', 'validate') or (action == 'sort' and self.dirty))
            self.status.setText({'generate':f'{len(result.entries):,} suggestions · {result.source.omitted_count:,} beyond preview limit. '+result.source.duplicate_status,
                'validate':'Point-in-time preview checked. Warnings require review; checks do not authorize file operations.',
                'save':'Plan saved in SpaceWise. No source files or folders were changed.',
                'load':'Saved plan reopened. Source data may be outdated; metadata checks have expired.',
                'duplicate':'A separate saved copy was created; metadata checks have expired.',
                'sort':'Preview sorted without regenerating suggestions.'}[action])
            if action in ('save', 'duplicate'):
                index = self.saved.findData(result.plan_id)
                label = result.name+' · '+format_scan_time(result.updated_at)
                if index < 0: self.saved.insertItem(0, label, result.plan_id); index = 0
                else: self.saved.setItemText(index, label)
                self.saved.setCurrentIndex(index)
            if self.pending_path: self._select_path(self.pending_path); self.pending_path = None
        elif action == 'export': self.status.setText('CSV report exported. The virtual plan was not executed.')
        else:
            self._listed = False; self.status.setText('Saved plan metadata updated. Source files were not changed.')
            if action == 'rename' and self.plan and self.plan.plan_id == self.saved.currentData():
                self.plan = replace(self.plan, name=self._rename_value); self.name.setText(self._rename_value)
            if action == 'rename':
                self.saved.setItemText(self.saved.currentIndex(), self._rename_value)
            if action == 'delete' and self.plan and self.plan.plan_id == self.saved.currentData():
                self._set_plan(self.plan, dirty=True)
                self.status.setText('Saved plan removed from SpaceWise. The current preview remains unsaved; source files were not changed.')
            if action == 'delete': self.saved.removeItem(self.saved.currentIndex())

    def _set_plan(self, plan, *, dirty):
        current = self.current_entry()
        self.plan, self.dirty = plan, dirty
        self.name.setText(plan.name); self.model.set_entries(plan.entries)
        self.opportunities_title.setText(f'Organization opportunities · {len(plan.entries):,}'+(f' · {plan.source.omitted_count:,} outside preview' if plan.source.omitted_count else ''))
        for widget, value in zip(self.metrics, plan.summary): widget.setText(format_size(value) if widget is self.metrics[2] else f'{value:,}')
        stale = self.plan_scan is not self.scan or self.plan_scan is None
        self.saved_context.setText(('Saved / different scan — source data may be outdated. ' if stale else 'Plan source matches the active scan. ')+plan.source.scan_location+' · '+format_scan_time(plan.source.scan_completed_at)+' · ID '+plan.source.scan_identity[:12]+(' · Unsaved edits' if dirty else ' · Saved plan'))
        restored = current is not None and self._select_path(current.source, report_missing=False)
        if not restored and self.proxy.rowCount(): self.table.setCurrentIndex(self.proxy.index(0, 0))
        self._preview(); self._enable()

    def _enable(self):
        busy = self.is_running(); has = self.plan is not None
        self.generate_button.setEnabled(not busy and self.scan is not None)
        self.limit.setEnabled(not busy); self.cancel_button.setEnabled(busy)
        self.model.editable = not busy; self.name.setEnabled(not busy)
        for button in (*self.edit_controls, self.apply_button, self.save_button, self.export_button, self.validate_button): button.setEnabled(has and not busy)
        self.validate_button.setEnabled(has and not busy and any(e.selected and not e.rejected for e in self.plan.entries))
        for button in self.saved_controls: button.setEnabled(not busy and self.database_path is not None)
        self.saved.setEnabled(not busy)
        for button in self.review_controls: button.setEnabled(has and self.plan_scan is self.scan and self.scan is not None)

    def _discard_ok(self):
        return not self.dirty or MessageBox.question(self, 'Replace unsaved preview?', 'Unsaved plan edits will be replaced. Source files remain unchanged.') == MessageBox.StandardButton.Yes

    def generate(self):
        if self.scan is None or self.is_running() or not self._discard_ok(): return
        cache_key = (id(self.scan), id(self.duplicates), self.limit.value())
        cached = self._cache.get(cache_key)
        self._job_key, self._job_scan, self._job_duplicates = cache_key, self.scan, self.duplicates
        if cached:
            from core.organization import new_plan
            self.plan_scan = self.scan; self._set_plan(new_plan(cached[2]), dirty=True)
            self.status.setText('Reused cached metadata suggestions; no filesystem queries.')
            if self.pending_path: self._select_path(self.pending_path); self.pending_path = None
            return
        self._start('generate', scan=self.scan, duplicates=self.duplicates, config=OrganizationConfig(max_entries=self.limit.value()))

    def current_entry(self):
        index = self.proxy.mapToSource(self.table.currentIndex())
        return self.model.entries[index.row()] if index.isValid() else None

    def _select_path(self, path, *, report_missing=True):
        wanted = ntpath.normcase(path.replace('/', '\\'))
        for index, entry in enumerate(self.model.entries):
            if ntpath.normcase(entry.source.replace('/', '\\')) == wanted:
                mapped = self.proxy.mapFromSource(self.model.index(index, 0))
                if mapped.isValid(): self.table.setCurrentIndex(mapped); self.table.scrollTo(mapped)
                return True
        if report_missing: self.status.setText('No automatic suggestion for this file: it may be protected, already organized or below the evidence thresholds.')
        return False

    def inspect_path(self, path):
        self.pending_path = path
        if self.plan is not None and self.plan_scan is self.scan:
            self.filter.setCurrentIndex(0); self._select_path(path); self.pending_path = None
        elif not self.is_running(): self.generate()

    def _preview(self, *_):
        entry = self.current_entry()
        self.before.setPlainText(entry.source if entry else 'Current location')
        self.after.setPlainText(entry.destination if entry else 'Proposed location')
        self.destination.setText(entry.destination if entry else '')
        self.reason.setText(entry.reason if entry else 'Select an entry to inspect its proposed location.')
        self.warnings.setText(' · '.join(entry.warnings) if entry and entry.warnings else ('Metadata has not been checked.' if entry and entry.validation != 'checked' else ''))
        if entry:
            self.details.setPlainText(f'{entry.category} · {format_size(entry.size)} · {entry.status}\n'+self.plan.source.duplicate_status+'\n'+
                ('Saved evidence; verify against a current scan.\n' if self.plan_scan is None else '')+'\n'.join(entry.duplicate_paths)+
                '\nExtension-based classification only. Original scan file identity and contents are not re-verified. Validation is a point-in-time metadata preview; paths can change afterward.')
        else:
            self.details.clear()
        if self.plan and self.plan.source.excluded_examples:
            self.details.appendPlainText('\nConservative exclusions (up to 20 examples):\n'+'\n'.join(path+' — '+reason for path, reason in self.plan.source.excluded_examples))

    def _toggle_details(self):
        visible = not self.details.isVisible(); self.details.setVisible(visible)
        self.details_button.setText('Hide supporting details' if visible else 'Show supporting details')

    def _edit(self, updates):
        if self.plan and not self.is_running():
            try: self._set_plan(revise_plan(self.plan, updates), dirty=True)
            except ValueError as error: self.status.setText(str(error))

    def _bulk(self, change):
        self._edit({self.model.entries[self.proxy.mapToSource(index).row()].entry_id: change for index in self.table.selectionModel().selectedRows()})

    def _apply_destination(self):
        entry = self.current_entry()
        if entry: self._edit({entry.entry_id: {'destination': self.destination.text()}})

    def _filter_changed(self, text):
        self.proxy.status = text; self.proxy.invalidateFilter(); self._preview()

    def _sort(self, column):
        if not self.plan or self.is_running(): return
        self._sort_reverse = not self._sort_reverse if self._sort_column == column else False
        self._sort_column = column
        header = self.table.horizontalHeader()
        header.setSortIndicatorShown(True)
        header.setSortIndicator(column, Qt.SortOrder.DescendingOrder if self._sort_reverse else Qt.SortOrder.AscendingOrder)
        self._start('sort', plan=self.plan, column=column, reverse=self._sort_reverse)

    def _name_changed(self, name):
        if self.plan: self.plan = replace(self.plan, name=name); self.dirty = True

    def validate(self):
        if self.plan: self._start('validate', plan=self.plan)

    def save(self):
        if self.plan: self._start('save', plan=replace(self.plan, name=self.name.text()))

    def export(self):
        if not self.plan: return
        path, _ = QFileDialog.getSaveFileName(self, 'Export virtual organization plan (new CSV file)', 'organization-plan.csv', 'CSV report (*.csv)')
        if path: self._start('export', plan=replace(self.plan, name=self.name.text()), output_path=path)

    def refresh_saved(self):
        if self.database_path: self._start('list')

    def open_saved(self):
        if self.saved.currentData() and self._discard_ok(): self._start('load', plan_id=self.saved.currentData())

    def rename_saved(self):
        if not self.saved.currentData(): return
        name, ok = QInputDialog.getText(self, 'Rename saved plan', 'Plan name')
        if ok:
            self._rename_value = name; self._start('rename', plan_id=self.saved.currentData(), name=name)

    def duplicate_saved(self):
        if not self.saved.currentData() or not self._discard_ok(): return
        name, ok = QInputDialog.getText(self, 'Duplicate saved plan', 'Name for the separate plan')
        if ok: self._start('duplicate', plan_id=self.saved.currentData(), name=name)

    def delete_saved(self):
        if self.saved.currentData() and MessageBox.question(self, 'Delete saved plan?', 'Remove only this saved plan from SpaceWise? No source files or folders will be deleted.') == MessageBox.StandardButton.Yes:
            self._start('delete', plan_id=self.saved.currentData())
