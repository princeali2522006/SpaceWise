"""Cancellable metadata-only insight processing, independent of scan workers."""

from dataclasses import dataclass, field
from threading import Event
from time import perf_counter
from PySide6.QtCore import QThread, Signal

from core.insights import InsightReport, InsightsCancelled, generate_insights, check_cancel
from core.insight_history import comparison_history


@dataclass(frozen=True)
class InsightBundle:
    report: InsightReport
    history_choices: tuple
    previous_id: int | None
    history_status: str
    history_evidence: object = field(default=None, compare=False, repr=False)
    timings_ms: tuple = field(default=(), compare=False)


class InsightsWorker(QThread):
    completed = Signal(int, object)
    failed = Signal(int, str)
    cancelled = Signal(int, str)

    def __init__(self, generation, scan, duplicates, cleanup, database_path, selected_id=None, history_evidence=None):
        super().__init__()
        self.generation = generation
        self.scan = scan
        self.duplicates = duplicates
        self.cleanup = cleanup
        self.database_path = database_path
        self.selected_id = selected_id
        self.cancel_event = Event()
        self.history_evidence = history_evidence

    def cancel(self):
        self.cancel_event.set()

    def run(self):
        try:
            started = perf_counter()
            history = self.history_evidence
            if history is None:
                history = comparison_history(self.scan, self.database_path, self.selected_id, cancel_event=self.cancel_event)
            previous, choices, previous_id, status = history
            enriched = perf_counter()
            report = generate_insights(self.scan, duplicates=self.duplicates, cleanup=self.cleanup,
                                       previous=previous, cancel_event=self.cancel_event)
            check_cancel(self.cancel_event)
            self.completed.emit(self.generation, InsightBundle(report, choices, previous_id, status, history,
                (("history", (enriched-started)*1000), ("generation", (perf_counter()-enriched)*1000))))
        except InsightsCancelled as error:
            self.cancelled.emit(self.generation, str(error))
        except Exception:
            self.failed.emit(self.generation, "Insight generation failed: invalid snapshot metadata or an unexpected processing error. Retry or rescan; files were not changed.")
