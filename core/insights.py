"""Deterministic snapshot insights. No filesystem, hashing, database or Qt access.

Amounts are logical path bytes. Findings overlap and are never a cleanup budget.
Duplicate/age evidence is explicitly bound to the immutable scan it came from.
"""

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime
import heapq
from itertools import islice
import ntpath
from threading import Event

from core.categorizer import CATEGORY_EXTENSIONS, categorize_file
from core.duplicates import DuplicateAnalysis
from core.recommendations import CleanupRecommendations, PROTECTED_DIRECTORY_NAMES
from core.scanner import ScanResult


RECURSIVE_LABELS = frozenset(("Standard scan", "Standard scan · fast scan unavailable",
                              "Standard scan · fast NTFS scan unavailable"))


class InsightsCancelled(Exception):
    pass


def check_cancel(event):
    if event is not None and event.is_set():
        raise InsightsCancelled("Insight generation cancelled. No partial report was published.")


def canonical(path):
    """Windows lexical normalization only; never resolve or probe a path."""
    path = str(path).replace("/", "\\")
    if path.startswith("\\\\?\\UNC\\"):
        path = "\\\\" + path[8:]
    elif path.startswith("\\\\?\\"):
        path = path[4:]
    return ntpath.normcase(ntpath.normpath(path))


def roots_of(scan):
    return tuple(sorted(set(canonical(path) for path in scan.scan_roots)))


def inside(path, root):
    return path == root or path.startswith(root.rstrip("\\") + "\\")


def overlapping(roots):
    return any(inside(a, b) or inside(b, a) for i, a in enumerate(roots) for b in roots[i + 1:])


def amount(value):
    for unit in ("B", "KB", "MB", "GB", "TB", "PB"):
        if abs(value) < 1024 or unit == "PB":
            return f"{value:.1f} {unit}" if unit != "B" else f"{int(value):,} B"
        value /= 1024


@dataclass(frozen=True)
class InsightConfig:
    concentration_share: float = 0.4
    large_file_bytes: int = 1024**3
    large_file_share: float = 0.1
    archive_bytes: int = 512 * 1024**2
    installer_age_days: int = 90
    duplicate_folder_bytes: int = 512 * 1024**2
    max_insights: int = 10
    max_paths: int = 5

    def __post_init__(self):
        if not 0 < self.concentration_share <= 1 or not 0 < self.large_file_share <= 1:
            raise ValueError("Shares must be greater than zero and at most one.")
        if min(self.large_file_bytes, self.archive_bytes, self.installer_age_days,
               self.duplicate_folder_bytes, self.max_insights, self.max_paths) < 1:
            raise ValueError("Insight limits must be positive.")


@dataclass(frozen=True)
class DuplicateEvidence:
    scan: ScanResult
    analysis: DuplicateAnalysis | None
    state: str = "complete"
    scope: str = "All scanned paths"


@dataclass(frozen=True)
class CleanupEvidence:
    scan: ScanResult
    recommendations: CleanupRecommendations


@dataclass(frozen=True)
class Insight:
    identifier: str
    kind: str
    title: str
    explanation: str
    evidence: tuple[str, ...]
    paths: tuple[str, ...]
    impact_bytes: int | None
    evidence_label: str
    priority: str
    destination: str
    category: str = ""
    logical_bytes: int | None = None  # Observed bytes, never an extra savings estimate.


@dataclass(frozen=True)
class Change:
    name: str
    previous: int
    current: int

    @property
    def delta(self):
        return self.current - self.previous

    @property
    def percent(self):
        return self.delta * 100 / self.previous if self.previous > 0 else None


@dataclass(frozen=True)
class ScanComparison:
    compatible: bool
    reasons: tuple[str, ...]
    previous_date: str = ""
    current_date: str = ""
    location: str = ""
    bytes_change: Change | None = None
    files_change: Change | None = None
    categories: tuple[Change, ...] = ()
    folders: tuple[Change, ...] = ()
    added_paths: int | None = None
    removed_paths: int | None = None
    note: str = "Path appearances are not proof of file creation, deletion or physical identity."


@dataclass(frozen=True)
class InsightReport:
    summary: str
    insights: tuple[Insight, ...]
    duplicate_status: str
    age_status: str
    coverage_note: str
    comparison: ScanComparison


def _mode(scan):
    return "Drive scan" if scan.scan_scope.startswith("Drive scan:") else scan.scan_scope


def _date(value):
    try:
        date = datetime.fromisoformat(value)
        return date if date.tzinfo is not None else None
    except (ValueError, TypeError):
        return None


def compatibility_reasons(current, previous):
    """Also accepts existing history summaries, without loading inventories."""
    reasons = []
    roots = roots_of(current)
    if not roots or roots != roots_of(previous):
        reasons.append("Accepted scan locations differ or are missing.")
    if any(not ntpath.isabs(root) for root in roots + roots_of(previous)):
        reasons.append("Scan locations are not absolute Windows paths.")
    if overlapping(roots) or overlapping(roots_of(previous)):
        reasons.append("Overlapping roots make folder coverage ambiguous.")
    if _mode(current) != _mode(previous) or _mode(current) not in ("Selected folder", "Scan My Files", "Drive scan"):
        reasons.append("Scan modes differ or are unsupported.")
    for scan in (current, previous):
        requested = tuple(sorted(set(canonical(path) for path in (scan.requested_roots or scan.scan_roots))))
        if requested != roots_of(scan):
            reasons.append("Not all requested roots were accepted.")
        if any(getattr(scan, field) for field in (
            "inaccessible_items", "inaccessible_directories", "skipped_directories", "skipped_files")):
            reasons.append("Incomplete or excluded coverage prevents a reliable growth comparison.")
    if current.scanner_backend not in RECURSIVE_LABELS or previous.scanner_backend not in RECURSIVE_LABELS:
        reasons.append("Measurement backend semantics differ or are not established.")
    before, after = _date(previous.completed_at), _date(current.completed_at)
    if before is None or after is None or before >= after:
        reasons.append("A strictly earlier, dated completed snapshot is required.")
    return tuple(dict.fromkeys(reasons))


def _metrics(scan, event):
    files, categories, folders = {}, defaultdict(int), defaultdict(int)
    roots = roots_of(scan)
    if overlapping(roots):
        roots = ()  # Never sum ambiguous/nested stored folder summaries.
    for index, file in enumerate(scan.files):
        if index % 1024 == 0:
            check_cancel(event)
        key = canonical(file.path)
        if key in files or file.size < 0:
            raise ValueError("Snapshot contains conflicting file paths or negative sizes.")
        files[key] = file
        categories[file.category] += file.size
        for root in roots:
            if inside(key, root):
                relative = key[len(root.rstrip("\\")) + 1:]
                if "\\" in relative:
                    folders[root.rstrip("\\") + "\\" + relative.split("\\", 1)[0]] += file.size
                break
    if sum(file.size for file in files.values()) != scan.scanned_size:
        raise ValueError("Snapshot logical bytes do not match its file inventory.")
    check_cancel(event)
    return files, dict(categories), dict(folders)


def compare_scans(current, previous=None, *, cancel_event=None, current_metrics=None):
    check_cancel(cancel_event)
    if previous is None:
        return ScanComparison(False, ("No earlier compatible snapshot is available.",))
    reasons = compatibility_reasons(current, previous)
    if reasons:
        return ScanComparison(False, reasons, previous.completed_at, current.completed_at, current.root_path)
    try:
        now_files, now_categories, now_folders = current_metrics or _metrics(current, cancel_event)
        old_files, old_categories, old_folders = _metrics(previous, cancel_event)
    except ValueError as error:
        return ScanComparison(False, (str(error),))
    known = set(CATEGORY_EXTENSIONS) | {"Other"}
    if (set(now_categories) | set(old_categories)) - known:
        return ScanComparison(False, ("Unknown category semantics in the snapshots.",))
    # Stored category summaries must agree with the inventories before comparison.
    for scan, totals in ((current, now_categories), (previous, old_categories)):
        if {item.name: item.size for item in scan.categories if item.size} != {k: v for k, v in totals.items() if v}:
            return ScanComparison(False, ("Stored categories disagree with the file inventory.",))
        for index, file in enumerate(scan.files):
            if index % 1024 == 0:
                check_cancel(cancel_event)
            if categorize_file(file.name) != file.category:
                return ScanComparison(False, ("Historical category assignments differ from current extension semantics.",))
    def changes(old, now):
        values = (Change(key, old.get(key, 0), now.get(key, 0)) for key in old.keys() | now.keys())
        return tuple(heapq.nsmallest(5, values, key=lambda item: (-abs(item.delta), item.name)))
    check_cancel(cancel_event)
    comparison = ScanComparison(
        True, (), previous.completed_at, current.completed_at, current.root_path,
        Change("Logical path bytes", previous.scanned_size, current.scanned_size),
        Change("File paths", len(previous.files), len(current.files)),
        changes(old_categories, now_categories), changes(old_folders, now_folders),
        sum(key not in old_files for key in now_files), sum(key not in now_files for key in old_files))
    check_cancel(cancel_event)
    return comparison


def _reviewable(file):
    segments = set(canonical(file.path).split("\\"))
    return not segments & PROTECTED_DIRECTORY_NAMES and file.category not in ("Databases", "Virtual Machine Disks")


def generate_insights(scan, *, duplicates=None, cleanup=None, previous=None,
                      config=InsightConfig(), cancel_event=None):
    check_cancel(cancel_event)
    metrics = _metrics(scan, cancel_event)
    files, categories, folders = metrics
    total = scan.scanned_size
    findings = []
    def add(identifier, kind, title, explanation, evidence, paths=(), impact=None,
            label="Measured", priority="Medium", destination="Explorer", category="", logical_bytes=None):
        findings.append(Insight(identifier, kind, title, explanation, tuple(evidence), tuple(islice(paths, config.max_paths)),
                                impact, label, priority, destination, category, logical_bytes))

    top_categories = sorted(categories.items(), key=lambda item: (-item[1], item[0]))
    for category, size in top_categories[:2]:
        if total and size / total >= config.concentration_share:
            add("category:" + category, "concentration", f"{category} is a major storage category",
                "A concentration of logical bytes, not a deletion recommendation.",
                (f"{amount(size)} of {amount(total)} ({size / total:.1%}); extension-based category.",),
                impact=size, category=category)
    if folders and total:
        folder, size = min(folders.items(), key=lambda item: (-item[1], item[0]))
        if size / total >= config.concentration_share:
            add("folder:" + folder, "concentration", "One immediate folder dominates this scan",
                "Recursive contents are counted once in this immediate-folder partition.",
                (f"{amount(size)} ({size / total:.1%}) of scanned logical bytes.",), (folder,), size)

    top_files = heapq.nsmallest(config.max_paths, scan.files, key=lambda file: (-file.size, canonical(file.path)))
    large = [file for file in top_files if file.size >= config.large_file_bytes and
             (not total or file.size / total >= config.large_file_share)]
    if large:
        size = sum(file.size for file in large)
        add("large-files", "large-files", f"{len(large)} unusually large file path(s)",
            "Review their purpose in Explorer. Large does not mean unnecessary; hard-link aliases remain logical paths.",
            (f"Largest {len(large)} qualifying paths: {amount(size)} of {amount(total)}.",
             f"Each is at least {amount(config.large_file_bytes)} and {config.large_file_share:.0%} of this scan."),
            (file.path for file in large), size, priority="High")

    duplicate_status = "Verified duplicate results unavailable. Run duplicate analysis for this scan."
    verified = ()
    analysis = duplicates.analysis if duplicates is not None else None
    if duplicates is not None and duplicates.scan is not scan:
        duplicate_status = "Verified duplicate results unavailable: evidence belongs to a different (stale) scan."
    elif duplicates is not None and duplicates.state != "complete":
        duplicate_status = f"Verified duplicate results unavailable: analysis is {duplicates.state}."
    elif analysis is not None:
        seen_paths = set()
        valid = True
        for index, group in enumerate(analysis.groups):
            if index % 256 == 0:
                check_cancel(cancel_event)
            keys = tuple(canonical(path) for path in group.paths)
            if (not 2 <= group.verified_copy_count <= len(keys) or group.size <= 0 or len(group.digest) != 64
                    or any(character not in "0123456789abcdefABCDEF" for character in group.digest)
                    or len(set(keys)) != len(keys) or any(key in seen_paths or key not in files or files[key].size != group.size for key in keys)):
                valid = False
                break
            seen_paths.update(keys)
        if not valid:
            duplicate_status = "Verified duplicate results unavailable: evidence conflicts with this snapshot."
        else:
            verified = analysis.groups
            incomplete = bool(analysis.unverified_files or analysis.skipped_files)
            savings = sum(group.recoverable_bytes for group in verified)
            duplicate_status = (f"{'Incomplete analysis; verified subset only' if incomplete else 'Completed analysis'}: "
                                f"{len(verified):,} verified groups; {amount(savings)} estimated potential savings. "
                                f"Scope: {duplicates.scope}. Snapshot evidence, not live revalidation.")
            if verified:
                high_groups = heapq.nsmallest(3, verified, key=lambda group: (-group.recoverable_bytes, group.digest, group.paths))
                add("verified-duplicates", "duplicates", f"{len(verified):,} verified duplicate groups to review",
                    "Estimated savings retain one physical copy per group; hard-link aliases do not add recoverable copies. Nothing is guaranteed safe to remove.",
                    (duplicate_status, "Existing full SHA-256 verification and cache validation; no new hashing.",
                     "Highest-impact groups: " + "; ".join(f"{amount(g.recoverable_bytes)} across {g.verified_copy_count} distinct copies" for g in high_groups)),
                    (path for group in high_groups for path in group.paths), savings, "Verified", "High", "Duplicates")
                by_folder = defaultdict(lambda: [0, 0])
                for group in verified:
                    check_cancel(cancel_event)
                    for path in group.paths:
                        folder = ntpath.dirname(canonical(path))
                        by_folder[folder][0] += group.size
                        by_folder[folder][1] += 1
                heavy = heapq.nsmallest(3, ((folder, values) for folder, values in by_folder.items()
                                         if values[0] >= config.duplicate_folder_bytes), key=lambda item: (-item[1][0], item[0]))
                if heavy:
                    add("duplicate-folders", "duplicate-folders", "Folders with concentrated duplicate paths",
                        "Folder amounts are logical duplicate-path bytes, not additional savings. Physical copies cannot be assigned to folders from this metadata.",
                        tuple(f"{folder}: {amount(values[0])}, {values[1]} verified-group paths" for folder, values in heavy),
                        (folder for folder, _ in heavy), label="Verified", destination="Duplicates",
                        logical_bytes=sum(values[0] for _, values in heavy))

    age_status = "Installer ages unavailable. Run Cleanup analysis; scan history does not store modification times."
    if cleanup is not None and cleanup.scan is scan:
        candidates = cleanup.recommendations.installer_candidates or cleanup.recommendations.old_installers
        old = []
        for index, opportunity in enumerate(candidates):
            if index % 256 == 0:
                check_cancel(cancel_event)
            file = opportunity.file
            if (files.get(canonical(file.path)) == file and file.category == "Installers" and _reviewable(file)
                    and opportunity.modified_days_ago >= config.installer_age_days):
                old.append(opportunity)
        old.sort(key=lambda item: (-item.file.size, canonical(item.file.path)))
        age_status = "Installer ages use completed Cleanup metadata, measured at that analysis; last use is unknown."
        if cleanup.recommendations.inaccessible_paths:
            age_status += " Some Cleanup metadata was unavailable; findings are incomplete."
        if old:
            old_size = sum(item.file.size for item in old)
            add("older-installers", "older-installers", f"{len(old)} older installer-like files",
                "Modification age and extension suggest review only; they do not establish that a file is unused or safe to remove.",
                (f"At least {config.installer_age_days} days old in completed Cleanup metadata; {amount(old_size)} logical bytes.",),
                (item.file.path for item in old), label="Suggested for review", priority="Low", destination="Cleanup", logical_bytes=old_size)

    archive_count, archive_size, archive_top = 0, 0, []
    for index, file in enumerate(scan.files):
        if index % 1024 == 0:
            check_cancel(cancel_event)
        if file.category == "Archives" and file.size >= config.archive_bytes and _reviewable(file):
            archive_count += 1
            archive_size += file.size
            item = (file.size, file.path)
            heapq.heappush(archive_top, item)
            if len(archive_top) > config.max_paths:
                heapq.heappop(archive_top)
    if archive_count:
        add("large-archives", "archives", f"{archive_count} large archive path(s) for review",
            "Extension and size only. Archive age, contents, purpose and last use are unknown.",
            (f"Each at least {amount(config.archive_bytes)}; {amount(archive_size)} logical bytes in total.",),
            (path for _, path in sorted(archive_top, key=lambda item: (-item[0], item[1]))),
            label="Suggested for review", priority="Low", category="Archives", logical_bytes=archive_size)

    order = {"High": 0, "Medium": 1, "Low": 2}
    evidence_order = {"Verified": 0, "Measured": 1, "Estimated": 2, "Suggested for review": 3}
    findings.sort(key=lambda item: (order[item.priority], evidence_order[item.evidence_label], -(item.impact_bytes or 0), item.identifier))
    leaders = ", ".join(f"{name} {amount(size)}" for name, size in top_categories[:2]) or "no category bytes"
    summary = f"{amount(total)} logical size across {len(scan.files):,} file paths. Largest categories: {leaders}."
    if folders:
        folder, size = min(folders.items(), key=lambda item: (-item[1], item[0]))
        summary += f" Largest immediate folder: {folder} ({amount(size)})."
    coverage = "Logical path bytes are not allocated disk usage. Findings overlap; do not add their amounts."
    if any(getattr(scan, field) for field in ("inaccessible_items", "inaccessible_directories", "skipped_directories", "skipped_files")) or (scan.requested_roots and set(map(canonical, scan.requested_roots)) != set(roots_of(scan))):
        coverage += " Partial/excluded coverage: insights describe observed paths only."
    if overlapping(roots_of(scan)):
        coverage += " Folder concentration is unavailable for overlapping roots."
    comparison = compare_scans(scan, previous, cancel_event=cancel_event, current_metrics=metrics)
    check_cancel(cancel_event)
    return InsightReport(summary, tuple(findings[:config.max_insights]), duplicate_status, age_status, coverage, comparison)
