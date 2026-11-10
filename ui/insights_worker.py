"""Cancellable metadata-only insight processing, independent of scan workers."""

from dataclasses import dataclass
from threading import Event
from PySide6.QtCore import QThread, Signal

from core.insights import InsightReport, InsightsCancelled, generate_insights, check_cancel
from core.insight_history import comparison_history


@dataclass(frozen=True)
class InsightBundle:
    report: InsightReport
    history_choices: tuple
    previous_id: int | None
    history_status: str


class InsightsWorker(QThread):
    completed = Signal(int, object)
    failed = Signal(int, str)
    cancelled = Signal(int, str)

    def __init__(self, generation, scan, duplicates, cleanup, database_path, selected_id=None):
        super().__init__()
        self.generation = generation
        self.scan = scan
        self.duplicates = duplicates
        self.cleanup = cleanup
        self.database_path = database_path
        self.selected_id = selected_id
        self.cancel_event = Event()

    def cancel(self):
        self.cancel_event.set()

    def run(self):
        try:
            previous, choices, previous_id, status = comparison_history(
                self.scan, self.database_path, self.selected_id, cancel_event=self.cancel_event)
            report = generate_insights(self.scan, duplicates=self.duplicates, cleanup=self.cleanup,
                                       previous=previous, cancel_event=self.cancel_event)
            check_cancel(self.cancel_event)
            self.completed.emit(self.generation, InsightBundle(report, choices, previous_id, status))
        except InsightsCancelled as error:
            self.cancelled.emit(self.generation, str(error))
        except Exception:
            self.failed.emit(self.generation, "Insight generation failed: invalid snapshot metadata or an unexpected processing error. Retry or rescan; files were not changed.")
