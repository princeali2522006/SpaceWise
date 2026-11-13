"""Independent snapshot expectations; no personal folders or content reads."""

from collections import defaultdict
from contextlib import closing
from dataclasses import replace
from pathlib import Path
import sqlite3
from threading import Event
import tempfile
import unittest
from unittest.mock import patch

from core.categorizer import categorize_file
from core.scanner import ScanResult, ScannedFile, CategorySummary, SubfolderSummary
from core.duplicates import DuplicateAnalysis, DuplicateGroup, UnverifiedFile
from core.recommendations import CleanupRecommendations, FileReviewOpportunity
from core.history import ScanHistoryStore
from core.insights import (generate_insights, compare_scans, DuplicateEvidence, CleanupEvidence,
                           InsightConfig, InsightsCancelled, canonical)
from core.insight_history import comparison_history, ReadOnlyInsightHistory


GIB = 1024**3


def snapshot(entries=(), *, date="2026-11-10T12:00:00+00:00", root="C:/fixture"):
    files = tuple(ScannedFile(Path(name).name, root + "/" + name, size, categorize_file(name)) for name, size in entries)
    totals, counts = defaultdict(int), defaultdict(int)
    for file in files:
        totals[file.category] += file.size
        counts[file.category] += 1
    categories = tuple(CategorySummary(category, totals[category], counts[category], ()) for category in sorted(totals))
    return ScanResult(root, files, categories, (), 0, files[:10], sum(file.size for file in files),
                      1.0, 0, 0, 0, "Selected folder", (root,), requested_roots=(root,), completed_at=date)


def earlier(scan):
    return replace(scan, completed_at="2026-11-09T12:00:00+00:00")


class InsightsTests(unittest.TestCase):
    def test_deterministic_ranking_ids_and_bounded_display(self):
        scan = snapshot((('video/a.mp4', 4*GIB), ('video/b.mp4', 2*GIB), ('a.zip', GIB)))
        first = generate_insights(scan)
        self.assertEqual(first, generate_insights(scan))
        self.assertEqual(len({item.identifier for item in first.insights}), len(first.insights))
        self.assertLessEqual(len(first.insights), 10)
        capped = generate_insights(scan, config=InsightConfig(max_insights=1, max_paths=1))
        self.assertEqual(len(capped.insights), 1)
        self.assertLessEqual(len(capped.insights[0].paths), 1)

    def test_concentration_uses_inventory_and_disjoint_immediate_folders(self):
        scan = snapshot((('main/child/a.mp4', 7*GIB), ('other/b.bin', 3*GIB)))
        scan = replace(scan, subfolders=(SubfolderSummary('bogus', 'C:/fixture/main/child', 100*GIB, 50),))
        findings = generate_insights(scan).insights
        category = next(item for item in findings if item.identifier == 'category:Videos')
        folder = next(item for item in findings if item.identifier.startswith('folder:'))
        self.assertEqual(category.impact_bytes, 7*GIB)
        self.assertEqual(folder.impact_bytes, 7*GIB)
        self.assertEqual(folder.paths, ('c:\\fixture\\main',))
        self.assertIn('70.0%', category.evidence[0])

    def test_overlapping_roots_disable_folder_concentration_and_comparison(self):
        scan = replace(snapshot((('main/a.bin', GIB),)), scan_roots=('C:/fixture', 'C:/fixture/main'), requested_roots=())
        report = generate_insights(scan, previous=earlier(scan))
        self.assertFalse(any(item.identifier.startswith('folder:') for item in report.insights))
        self.assertIn('overlapping', report.coverage_note)
        self.assertFalse(report.comparison.compatible)

    def test_duplicate_savings_and_hard_links_use_existing_physical_copy_count(self):
        scan = snapshot((('one/a.bin', GIB), ('two/b.bin', GIB), ('one/link.bin', GIB)))
        group = DuplicateGroup(GIB, 'a'*64, tuple(file.path for file in scan.files), 2)
        analysis = DuplicateAnalysis((group,), (), 3, 2)
        report = generate_insights(scan, duplicates=DuplicateEvidence(scan, analysis))
        finding = next(item for item in report.insights if item.kind == 'duplicates')
        self.assertEqual(finding.impact_bytes, GIB)
        self.assertEqual(finding.evidence_label, 'Verified')
        folders = next(item for item in report.insights if item.kind == 'duplicate-folders')
        self.assertIsNone(folders.impact_bytes)
        self.assertEqual(folders.logical_bytes, 3*GIB)  # Observed alias paths, not physical savings.
        self.assertIn('not additional savings', folders.explanation)
        self.assertIn('3.0 GB', report.summary)

    def test_missing_cancelled_running_failed_and_stale_duplicates_are_not_zero(self):
        scan = snapshot((('a.bin', GIB),))
        self.assertIn('unavailable', generate_insights(scan).duplicate_status)
        for state in ('cancelled', 'running', 'failed'):
            report = generate_insights(scan, duplicates=DuplicateEvidence(scan, None, state))
            self.assertIn(state, report.duplicate_status)
            self.assertFalse(any(item.kind == 'duplicates' for item in report.insights))
        report = generate_insights(scan, duplicates=DuplicateEvidence(earlier(scan), DuplicateAnalysis((), (), 0, 0)))
        self.assertIn('stale', report.duplicate_status)

    def test_incomplete_duplicate_analysis_reports_only_verified_subset(self):
        scan = snapshot((('a.bin', GIB), ('b.bin', GIB)))
        group = DuplicateGroup(GIB, 'b'*64, tuple(file.path for file in scan.files), 2)
        analysis = DuplicateAnalysis((group,), (UnverifiedFile('C:/fixture/x', 'changed'),), 3, 2, skipped_files=1)
        report = generate_insights(scan, duplicates=DuplicateEvidence(scan, analysis, scope='Windows user folders within this scan'))
        self.assertIn('Incomplete', report.duplicate_status)
        self.assertIn('verified subset', report.duplicate_status)
        self.assertIn('Windows user folders', report.duplicate_status)
        self.assertEqual(next(item.impact_bytes for item in report.insights if item.kind == 'duplicates'), GIB)

    def test_conflicting_duplicate_evidence_is_rejected(self):
        scan = snapshot((('a.bin', GIB), ('b.bin', GIB)))
        for group in (DuplicateGroup(GIB+1, 'a'*64, tuple(f.path for f in scan.files), 2),
                      DuplicateGroup(GIB, 'a'*64, ('C:/outside', 'C:/elsewhere'), 2),
                      DuplicateGroup(GIB, 'invalid', tuple(f.path for f in scan.files), 2)):
            report = generate_insights(scan, duplicates=DuplicateEvidence(scan, DuplicateAnalysis((group,), (), 2, 2)))
            self.assertIn('conflicts', report.duplicate_status)
            self.assertFalse(any(item.kind == 'duplicates' for item in report.insights))

    def test_completed_empty_duplicate_analysis_is_distinct_from_missing(self):
        scan = snapshot()
        report = generate_insights(scan, duplicates=DuplicateEvidence(scan, DuplicateAnalysis((), (), 0, 0)))
        self.assertIn('Completed analysis: 0 verified groups', report.duplicate_status)

    def test_old_installers_need_bound_cleanup_age_evidence_and_remain_review_only(self):
        scan = snapshot((('Downloads/old.msi', GIB), ('Windows/protected.exe', GIB), ('new.exe', GIB)))
        self.assertIn('ages unavailable', generate_insights(scan).age_status)
        opportunities = tuple(FileReviewOpportunity(file, age) for file, age in zip(scan.files, (100, 500, 2)))
        cleanup = CleanupRecommendations((), opportunities, (), 3, (), False, installer_candidates=opportunities)
        report = generate_insights(scan, cleanup=CleanupEvidence(scan, cleanup))
        item = next(item for item in report.insights if item.kind == 'older-installers')
        self.assertEqual(item.paths, (scan.files[0].path,))
        self.assertIn('do not establish', item.explanation)
        self.assertIsNone(item.impact_bytes)
        stale = generate_insights(scan, cleanup=CleanupEvidence(earlier(scan), cleanup))
        self.assertIn('ages unavailable', stale.age_status)

    def test_archives_use_size_and_classification_without_inventing_age(self):
        scan = snapshot((('backup.zip', GIB), ('tiny.zip', 100), ('Windows/system.zip', GIB)))
        item = next(item for item in generate_insights(scan).insights if item.kind == 'archives')
        self.assertEqual(item.paths, (scan.files[0].path,))
        self.assertIn('age, contents, purpose and last use are unknown', item.explanation)

    def test_large_file_threshold_and_relative_significance(self):
        scan = snapshot(tuple((f'{i}.bin', 2*GIB) for i in range(30)))
        self.assertFalse(any(item.kind == 'large-files' for item in generate_insights(scan).insights))
        scan = snapshot((('one.bin', 2*GIB), ('two.bin', 20)))
        item = next(item for item in generate_insights(scan).insights if item.kind == 'large-files')
        self.assertEqual(item.paths, (scan.files[0].path,))

    def test_comparison_bytes_counts_categories_folders_and_path_appearances(self):
        old = snapshot((('media/a.mp4', GIB), ('old.bin', 10)), date='2026-11-09T12:00:00+00:00')
        now = snapshot((('media/a.mp4', 3*GIB), ('new.bin', 20)))
        comparison = compare_scans(now, old)
        self.assertTrue(comparison.compatible)
        self.assertEqual(comparison.bytes_change.delta, 2*GIB+10)
        self.assertEqual(comparison.files_change.delta, 0)
        self.assertEqual(comparison.added_paths, 1)
        self.assertEqual(comparison.removed_paths, 1)
        self.assertEqual(next(c.delta for c in comparison.categories if c.name == 'Videos'), 2*GIB)
        self.assertEqual(comparison.folders[0].delta, 2*GIB)

    def test_scope_case_normalization_and_zero_baseline(self):
        old = snapshot(root='c:\\fixture\\.', date='2026-11-09T12:00:00+00:00')
        now = snapshot((('a.bin', GIB),))
        comparison = compare_scans(now, old)
        self.assertTrue(comparison.compatible)
        self.assertIsNone(comparison.bytes_change.percent)
        self.assertIsNone(comparison.files_change.percent)
        self.assertEqual(canonical('\\\\?\\C:\\fixture'), canonical('c:/fixture'))
        self.assertEqual(compare_scans(snapshot(), old).bytes_change.delta, 0)

    def test_known_recursive_fallback_labels_share_measurement_semantics(self):
        now = snapshot((('a.bin', GIB),))
        old = replace(earlier(now), scanner_backend='Standard scan · fast NTFS scan unavailable')
        self.assertTrue(compare_scans(now, old).compatible)

    def test_percentage_change_handles_decrease_and_new_categories(self):
        old = snapshot((('a.bin', 100),), date='2026-11-09T12:00:00+00:00')
        now = snapshot((('video.mp4', 50),))
        comparison = compare_scans(now, old)
        self.assertEqual(comparison.bytes_change.percent, -50)
        self.assertEqual(next(item.percent for item in comparison.categories if item.name == 'Other'), -100)
        self.assertIsNone(next(item.percent for item in comparison.categories if item.name == 'Videos'))

    def test_incompatible_scope_mode_backend_dates_and_coverage_are_rejected(self):
        now = snapshot((('a.bin', 10),))
        old = earlier(now)
        variants = (replace(old, scan_roots=('C:/different',)), replace(old, scan_scope='Scan My Files'),
                    replace(old, scanner_backend='Experimental'), replace(old, completed_at=''),
                    replace(old, completed_at=now.completed_at), replace(old, requested_roots=('C:/missing',)),
                    replace(old, inaccessible_items=1), replace(old, skipped_files=1),
                    replace(old, skipped_directories=1), replace(old, inaccessible_directories=1))
        for previous in variants:
            with self.subTest(previous=previous):
                comparison = compare_scans(now, previous)
                self.assertFalse(comparison.compatible)
                self.assertIsNone(comparison.bytes_change)
        partial = generate_insights(replace(now, inaccessible_items=1), previous=old)
        self.assertIn('Partial', partial.coverage_note)

    def test_category_semantics_or_incomplete_inventories_prevent_growth_claims(self):
        now = snapshot((('a.bin', 10),))
        old = earlier(now)
        self.assertFalse(compare_scans(now, replace(old, scanned_size=20)).compatible)
        inconsistent = replace(old, categories=(CategorySummary('Videos', 10, 1, ()),))
        self.assertFalse(compare_scans(now, inconsistent).compatible)
        changed = replace(old, files=(replace(old.files[0], category='Videos'),), categories=(CategorySummary('Videos', 10, 1, ()),))
        self.assertFalse(compare_scans(now, changed).compatible)

    def test_empty_and_missing_history_have_honest_states(self):
        report = generate_insights(snapshot())
        self.assertEqual(report.insights, ())
        self.assertIn('0 file paths', report.summary)
        self.assertFalse(report.comparison.compatible)
        self.assertIn('No earlier', report.comparison.reasons[0])

    def test_engine_never_accesses_filesystem_or_hashes_untrusted_paths(self):
        scan = snapshot((('<img src=x onerror=bad>.bin', GIB), ('$(command); &.zip', GIB)))
        with patch('os.stat', side_effect=AssertionError('filesystem access')), patch('os.lstat', side_effect=AssertionError('filesystem access')), patch('builtins.open', side_effect=AssertionError('file read')), patch('hashlib.sha256', side_effect=AssertionError('hashing')):
            report = generate_insights(scan, previous=earlier(scan))
        self.assertTrue(report.comparison.compatible)
        self.assertEqual(scan.files[0].name, '<img src=x onerror=bad>.bin')

    def test_cancellation_never_returns_partial_report(self):
        event = Event(); event.set()
        with self.assertRaises(InsightsCancelled):
            generate_insights(snapshot(), cancel_event=event)
        class DuringWork:
            calls = 0
            def is_set(self):
                self.calls += 1
                return self.calls >= 4
        scan = snapshot(tuple((f'{index}.bin', GIB) for index in range(5000)))
        with self.assertRaises(InsightsCancelled):
            generate_insights(scan, cancel_event=DuringWork())

    def test_invalid_config_and_conflicting_snapshot_fail_explicitly(self):
        with self.assertRaises(ValueError):
            InsightConfig(max_insights=0)
        scan = snapshot((('a.bin', 1),))
        with self.assertRaises(ValueError):
            generate_insights(replace(scan, files=scan.files*2, scanned_size=2))


class InsightHistoryTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix='spacewise-insight-history-')
        self.addCleanup(self.temporary.cleanup)
        self.path = Path(self.temporary.name) / 'history.sqlite3'
        self.store = ScanHistoryStore(self.path)

    def test_latest_compatible_history_and_explicit_selection_without_writes(self):
        now = snapshot((('a.bin', 20),))
        old = snapshot((('a.bin', 10),), date='2026-11-08T12:00:00+00:00')
        first = self.store.save_scan(old)
        second = self.store.save_scan(earlier(now))
        self.store.save_scan(snapshot(root='C:/unrelated'))
        before = self.path.read_bytes()
        previous, choices, chosen, status = comparison_history(now, self.path)
        self.assertEqual(chosen, second.scan_id)
        self.assertEqual(len(choices), 2)
        self.assertEqual(previous, earlier(now))
        previous, _, chosen, _ = comparison_history(now, self.path, first.scan_id)
        self.assertEqual(previous.scanned_size, 10)
        self.assertEqual(chosen, first.scan_id)
        self.assertEqual(self.path.read_bytes(), before)
        connection = ReadOnlyInsightHistory(self.path)._connect()
        try:
            with self.assertRaises(sqlite3.OperationalError):
                connection.execute('DELETE FROM scans')
        finally:
            connection.close()

    def test_missing_unsupported_and_corrupt_history_are_not_created_or_migrated(self):
        now = snapshot()
        previous, _, _, status = comparison_history(now, self.path)
        self.assertIsNone(previous)
        self.assertFalse(self.path.exists())
        with closing(sqlite3.connect(self.path)) as connection, connection:
            connection.execute('PRAGMA user_version=1')
        before = self.path.read_bytes()
        self.assertIsNone(comparison_history(now, self.path)[0])
        self.assertEqual(self.path.read_bytes(), before)
        with closing(sqlite3.connect(self.path)) as connection, connection:
            self.assertEqual(connection.execute('PRAGMA user_version').fetchone()[0], 1)

    def test_partial_or_corrupt_history_not_offered_as_growth(self):
        now = snapshot((('a.bin', 20),))
        self.store.save_scan(replace(earlier(now), inaccessible_items=1))
        record = self.store.save_scan(earlier(now))
        with closing(sqlite3.connect(self.path)) as connection, connection:
            connection.execute('DELETE FROM scanned_files WHERE scan_id=?', (record.scan_id,))
        previous, choices, chosen, status = comparison_history(now, self.path)
        self.assertIsNone(previous)
        self.assertEqual(choices, ())

    def test_cancelled_history_read_raises_without_results(self):
        event = Event(); event.set()
        with self.assertRaises(InsightsCancelled):
            comparison_history(snapshot(), self.path, cancel_event=event)
