"""Cancellable organization jobs. Widgets and source-file mutations are absent."""
from threading import Event
from time import perf_counter
from dataclasses import replace
import ntpath
from PySide6.QtCore import QThread, Signal

from core.organization import analyze_organization, new_plan, validate_plan, OrganizationCancelled, check_cancel
from core.organization_store import OrganizationStore
from core.organization_export import export_plan_csv


class OrganizationWorker(QThread):
    completed = Signal(str, object)
    failed = Signal(str)
    progress = Signal(str, int, int)

    def __init__(self, action, database_path, **arguments):
        super().__init__()
        self.action, self.database_path, self.arguments = action, database_path, arguments
        self.cancel_event = Event()
        self.elapsed_ms = 0
        self._last_progress = 0

    def cancel(self):
        self.cancel_event.set()

    def _progress(self, stage, current, total):
        now = perf_counter()
        if now-self._last_progress >= .1:
            self._last_progress = now
            self.progress.emit(stage, current, total)

    def run(self):
        started = perf_counter()
        try:
            args = self.arguments
            if self.action == 'generate':
                result = new_plan(analyze_organization(**args, cancel_event=self.cancel_event, progress=self._progress))
            elif self.action == 'validate':
                result = validate_plan(args['plan'], cancel_event=self.cancel_event, progress=self._progress)
            elif self.action == 'export':
                result = export_plan_csv(**args, cancel_event=self.cancel_event)
            elif self.action == 'sort':
                plan = args['plan']; column = args['column']
                def sort_key(entry):
                    return (ntpath.basename(entry.source).casefold(), entry.destination.casefold(), entry.category,
                            entry.size, entry.status)[column]
                check_cancel(self.cancel_event)
                entries = tuple(sorted(plan.entries, key=sort_key, reverse=args['reverse']))
                check_cancel(self.cancel_event)
                result = replace(plan, source=replace(plan.source, entries=entries))
            else:
                store = OrganizationStore(self.database_path)
                if self.action == 'list': result = store.list_plans()
                elif self.action == 'save': result = store.save_plan(**args, cancel_event=self.cancel_event)
                elif self.action == 'load': result = store.load_plan(**args, cancel_event=self.cancel_event)
                elif self.action == 'rename': result = store.rename_plan(**args)
                elif self.action == 'duplicate': result = store.duplicate_plan(**args, cancel_event=self.cancel_event)
                elif self.action == 'delete': result = store.delete_plan(**args)
                else: raise ValueError('Unknown organization operation.')
            self.elapsed_ms = (perf_counter()-started)*1000
            self.completed.emit(self.action, result)
        except OrganizationCancelled as error:
            self.failed.emit(str(error))
        except (ValueError, FileExistsError) as error:
            self.failed.emit(str(error))
        except Exception:
            self.failed.emit('The organization operation failed. Check access and available storage, then retry. Scanned files were not changed.')
