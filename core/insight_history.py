"""Read-only access to supported existing history for snapshot comparisons.

Never initialize/migrate a history database merely to view Insights.
"""

from pathlib import Path
from datetime import datetime
import sqlite3

from core.history import ScanHistoryStore, HistoryLoadCancelled
from core.insights import compatibility_reasons, check_cancel, InsightsCancelled


class ReadOnlyInsightHistory(ScanHistoryStore):
    def __init__(self, path, cancel_event=None):
        super().__init__(path)
        self.cancel_event = cancel_event

    def _connect(self):
        check_cancel(self.cancel_event)
        connection = sqlite3.connect(Path(self.path).absolute().as_uri() + "?mode=ro", uri=True, timeout=0.25)
        connection.row_factory = sqlite3.Row
        connection.set_progress_handler(lambda: int(self.cancel_event is not None and self.cancel_event.is_set()), 5000)
        try:
            if connection.execute("PRAGMA user_version").fetchone()[0] != self.SCHEMA_VERSION:
                raise ValueError("History version is unsupported for Insights; no migration was attempted.")
            return connection
        except BaseException:
            connection.close()
            raise


def comparison_history(scan, database_path, selected_id=None, *, cancel_event=None):
    """Return one validated inventory plus bounded selector choices and status."""
    check_cancel(cancel_event)
    if not database_path or not Path(database_path).is_file():
        return None, (), None, "No saved history is available. Complete another compatible scan to compare."
    store = ReadOnlyInsightHistory(database_path, cancel_event)
    try:
        records = store.list_scans()
        check_cancel(cancel_event)
        compatible = [record for record in records if not record.load_error and not compatibility_reasons(scan, record)]
        compatible.sort(key=lambda record: (datetime.fromisoformat(record.completed_at), record.scan_id), reverse=True)
        choices = tuple((record.scan_id, record.completed_at, record.root_path) for record in compatible[:100])
        if selected_id is not None:
            record = next((record for record in records if record.scan_id == selected_id), None)
            if record is None or record.load_error:
                return None, choices, None, "Selected history is missing or corrupt; no comparison was made."
            # Engine still rejects an explicitly selected incompatible snapshot.
            previous = store.load_scan(record.scan_id, cancel_event=cancel_event)
            return previous, choices, record.scan_id, "Using selected saved snapshot."
        if not compatible:
            return None, choices, None, "No earlier compatible history: scope, dates, backend and complete coverage must match."
        for record in compatible[:100]:
            check_cancel(cancel_event)
            try:
                previous = store.load_scan(record.scan_id, cancel_event=cancel_event)
            except (ValueError, sqlite3.DatabaseError):
                check_cancel(cancel_event)
                continue
            return previous, choices, record.scan_id, "Using latest earlier compatible snapshot. Up to 100 earlier candidates are offered."
        return None, choices, None, "Earlier history inventories could not be validated."
    except (HistoryLoadCancelled, sqlite3.DatabaseError, ValueError, OSError) as error:
        check_cancel(cancel_event)
        if isinstance(error, HistoryLoadCancelled):
            raise InsightsCancelled("History comparison cancelled.") from error
        # Do not log full database paths or raw SQL/metadata in the UI.
        return None, (), None, "History comparison unavailable: database is unreadable, unsupported or invalid. Existing data was not changed."
