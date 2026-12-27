"""Independent synthetic and temporary-fixture expectations for virtual planning."""
from dataclasses import replace
from contextlib import closing
from pathlib import Path
from threading import Event
import csv
import os
import sqlite3
import stat
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from test_insights import snapshot, GIB
from core.organization import (analyze_organization, new_plan, revise_plan, validate_plan,
    OrganizationConfig, OrganizationCancelled)
from core.organization_paths import windows_path, key, probe
from core.organization_store import OrganizationStore
from core.organization_export import export_plan_csv, spreadsheet_cell
from core.history import ScanHistoryStore
from core.insights import DuplicateEvidence
from core.duplicates import DuplicateAnalysis, DuplicateGroup


def loose(root='C:/fixture', count=3):
    return snapshot(tuple((f'photo-{index}.jpg', 10) for index in range(count)), root=root)


def selected_plan(root='C:/fixture'):
    plan = new_plan(analyze_organization(loose(root)))
    return revise_plan(plan, {entry.entry_id: {'selected': True} for entry in plan.entries})


class OrganizationTests(unittest.TestCase):
    def test_category_grouping_deterministic_and_no_filesystem_queries(self):
        scan = loose()
        with patch('os.lstat', side_effect=AssertionError('Generation must use metadata only')):
            first = analyze_organization(scan)
            self.assertEqual(first, analyze_organization(scan))
        self.assertEqual(len(first.entries), 3)
        self.assertTrue(all('\\Pictures\\' in entry.destination for entry in first.entries))
        self.assertTrue(all(entry.status == 'Suggested' for entry in first.entries))
        self.assertEqual(first.entries[0].size, 10)

    def test_already_organized_and_weak_evidence_not_suggested(self):
        self.assertFalse(analyze_organization(snapshot((('Pictures/a.jpg', 10), ('Pictures/b.jpg', 20)))).entries)
        self.assertFalse(analyze_organization(loose(count=2)).entries)

    def test_scattered_files(self):
        scan = snapshot(tuple((f'folder-{index%3}/a-{index}.pdf', 10) for index in range(6)))
        result = analyze_organization(scan)
        self.assertEqual(len(result.entries), 6)
        self.assertTrue(all('scattered' in entry.reason for entry in result.entries))
        self.assertTrue(all(key(entry.destination).startswith('c:\\fixture\\documents\\') for entry in result.entries))

    def test_mixed_folder(self):
        result = analyze_organization(snapshot(tuple((f'mixed/{index}.{ext}', 10) for index, ext in enumerate(('jpg','pdf','mp3','jpg','pdf','mp3')))))
        self.assertEqual(len(result.entries), 6)
        self.assertTrue(all('Several file categories' in entry.reason for entry in result.entries))

    def test_protected_projects_databases_games_and_virtual_machines(self):
        for folder in ('Windows', 'Program Files', 'AppData', '.venv', 'node_modules', '.git', 'SteamApps', 'Virtual Machines', 'assets', 'profiles'):
            with self.subTest(folder=folder):
                result = analyze_organization(snapshot(tuple((folder+f'/a-{i}.jpg', 10) for i in range(3))))
                self.assertFalse(result.entries)
                self.assertEqual(result.excluded_count, 3)
        for marker in ('pyproject.toml', 'main.py', 'state.sqlite', 'machine.vhdx', 'package.json',
                       'engine.dll', 'game.pak', 'machine.vmx', 'application.exe'):
            result = analyze_organization(snapshot(((marker, 10),)+tuple((f'a-{i}.jpg', 10) for i in range(3))))
            self.assertFalse(result.entries)

    def test_loose_weak_files_do_not_hide_personal_folder(self):
        wanted = tuple((f'a-{i}.jpg', 10) for i in range(3))+tuple((f'b-{i}.pdf', 10) for i in range(3))
        for folder in ('Downloads', 'Desktop', 'Documents'):
            # Files already in Documents are considered organized, not excluded.
            names = {name for name, _ in wanted if folder != 'Documents' or name.endswith('.jpg')}
            for weak in ('page.html', 'data.json', 'library.jar', 'state.sqlite', 'state.sqlite-wal',
                         'machine.vhdx', 'src/logo.jpg', 'assets/logo.jpg'):
                with self.subTest(folder=folder, weak=weak):
                    result = analyze_organization(snapshot(wanted+((weak, 10),), root='C:/Users/Example/'+folder))
                    self.assertEqual({key(e.source).rsplit('\\', 1)[1] for e in result.entries}, names)
                    self.assertEqual([path for path, _ in result.excluded_examples], ['C:/Users/Example/'+folder+'/'+weak])
                    self.assertFalse(result.protected_roots)

    def test_project_subfolder_in_downloads_stays_excluded(self):
        loose_files = tuple((f'a-{i}.jpg', 10) for i in range(3))
        for project in ('app/main.py', 'app/index.html', 'app/state.sqlite', 'app/library.jar',
                        'app/package.json', 'app/App.sln', 'app/.git/config', 'app/src/main.jpg'):
            with self.subTest(project=project):
                scan = snapshot(loose_files+((project, 10),)+tuple((f'app/images/p-{i}.jpg', 10) for i in range(6)),
                                root='C:/Users/Example/Downloads')
                result = analyze_organization(scan)
                self.assertEqual({key(e.source) for e in result.entries},
                                 {f'c:\\users\\example\\downloads\\a-{i}.jpg' for i in range(3)})
                self.assertEqual(result.protected_roots, ('c:\\users\\example\\downloads\\app',))
                self.assertEqual(result.excluded_count, 7)

    def test_strong_marker_still_protects_personal_folder(self):
        for marker in ('package.json', 'pyproject.toml', 'requirements.txt', 'App.sln', 'App.csproj',
                       'Game.uproject', 'Level.unity', '.git/config', '.hg/store'):
            with self.subTest(marker=marker):
                result = analyze_organization(snapshot(((marker, 10),)+tuple((f'a-{i}.jpg', 10) for i in range(3)),
                                                       root='C:/Users/Example/Downloads'))
                self.assertFalse(result.entries)
                self.assertEqual(result.excluded_count, 4)

    def test_broad_scan_stays_in_recognized_personal_location(self):
        scan = snapshot(tuple((f'Users/Example/Downloads/a-{i}.jpg', 10) for i in range(3))+
                        tuple((f'unknown/a-{i}.jpg', 10) for i in range(3)), root='C:/')
        # Fixture helper joins an extra slash for drive roots; use valid Windows paths.
        scan = replace(scan, files=tuple(replace(f, path=f.path.replace('C://','C:/')) for f in scan.files), scan_scope='Selected drive')
        result = analyze_organization(scan)
        self.assertEqual(len(result.entries), 3)
        self.assertTrue(all('downloads\\pictures' in key(e.destination) for e in result.entries))
        self.assertEqual(result.excluded_count, 3)

    def test_large_file_awareness_is_not_savings(self):
        result = analyze_organization(snapshot((('big.mp4', 3*GIB),)))
        self.assertEqual(len(result.entries), 1)
        self.assertIn('Large files', result.entries[0].destination)
        self.assertIn('does not recover storage', result.entries[0].reason)

    def test_duplicate_awareness_bound_to_exact_scan_and_digest(self):
        scan = loose()
        group = DuplicateGroup(10, 'a'*64, tuple(f.path for f in scan.files[:2]), 2)
        evidence = DuplicateEvidence(scan, DuplicateAnalysis((group,), (), 2, 2))
        result = analyze_organization(scan, duplicates=evidence)
        self.assertEqual(sum(bool(entry.duplicate_paths) for entry in result.entries), 2)
        self.assertFalse(any(e.duplicate_paths for e in analyze_organization(replace(scan), duplicates=evidence).entries))
        broken = replace(evidence, analysis=replace(evidence.analysis, groups=(replace(group, digest='bad'),)))
        self.assertFalse(any(e.duplicate_paths for e in analyze_organization(scan, duplicates=broken).entries))

    def test_case_insensitive_destination_collisions(self):
        scan = snapshot((('a/Report.pdf', 10), ('b/report.pdf', 10), ('c/a.pdf', 10), ('a/b.pdf', 10), ('b/c.pdf', 10), ('c/d.pdf', 10)))
        result = analyze_organization(scan)
        conflicts = [e for e in result.entries if 'report.pdf' in key(e.destination)]
        self.assertEqual(len(conflicts), 2)
        self.assertTrue(all(any('case-insensitive' in w for w in e.warnings) for e in conflicts))

    def test_selected_collision_fails_before_stat(self):
        plan = selected_plan()
        same = plan.entries[0].destination
        plan = revise_plan(plan, {e.entry_id: {'destination': same} for e in plan.entries})
        with patch('core.organization.probe', side_effect=AssertionError('Collision must be lexical')):
            checked = validate_plan(plan)
        self.assertTrue(all(not e.ready and any('collide' in w for w in e.warnings) for e in checked.entries))

    def test_editing_invalidates_all_prior_checks(self):
        plan = selected_plan()
        plan = replace(plan, source=replace(plan.source, entries=tuple(replace(e, validation='checked') for e in plan.entries)))
        edited = revise_plan(plan, {plan.entries[0].entry_id: {'selected': False}})
        self.assertTrue(all(e.validation == 'not_checked' for e in edited.entries))
        self.assertEqual(edited.summary[:3], (2, 2, 20))

    def test_same_path_scope_protected_and_long_paths_fail_closed(self):
        plan = selected_plan()
        for destination, warning in ((plan.entries[0].source, 'same Windows'), ('D:/elsewhere/a.jpg','same accepted'),
                                     ('C:/fixture/AppData/a.jpg','protected'), ('C:/fixture/'+('a'*230)+'.jpg','Long Windows')):
            edited = revise_plan(plan, {plan.entries[0].entry_id: {'destination': destination}})
            with patch('core.organization.probe', side_effect=ValueError('Other selected sources missing')):
                checked = validate_plan(edited)
            self.assertIn(warning, ' '.join(checked.entries[0].warnings))
            self.assertFalse(checked.entries[0].ready)

    def test_partial_coverage_requires_review(self):
        result = analyze_organization(replace(loose(), skipped_files=1))
        self.assertTrue(all(e.base_warnings for e in result.entries))

    def test_inventory_destination_collision_is_reported(self):
        result = analyze_organization(snapshot((('a.jpg',10), ('b.jpg',10), ('c.jpg',10), ('Pictures/a.jpg',10))))
        entry = next(e for e in result.entries if e.source.endswith('/a.jpg'))
        self.assertTrue(any('already exists' in warning for warning in entry.warnings))

    def test_validation_cancellation_never_returns_partial_plan(self):
        plan = selected_plan(); cancel = Event()
        with self.assertRaises(OrganizationCancelled):
            validate_plan(plan, cancel_event=cancel, progress=lambda *_: cancel.set())
        self.assertTrue(all(e.validation == 'not_checked' for e in plan.entries))

    def test_changed_source_size_and_file_as_folder_are_not_ready(self):
        plan = selected_plan()
        changed = SimpleNamespace(st_size=99)
        with patch('core.organization.probe', return_value=changed):
            checked = validate_plan(plan)
        self.assertTrue(all(not e.ready and any('size changed' in w for w in e.warnings) for e in checked.entries))
        edited = revise_plan(plan, {plan.entries[0].entry_id:{'destination':plan.entries[0].source+'/child.jpg'}})
        with patch('core.organization.probe', side_effect=ValueError('A path ancestor is not a directory.')):
            checked = validate_plan(edited)
        self.assertFalse(checked.entries[0].ready)

    def test_conflicting_inventory_and_size_mismatch_explicit_failure(self):
        scan = loose()
        with self.assertRaises(ValueError): analyze_organization(replace(scan, scanned_size=500))
        with self.assertRaises(ValueError): analyze_organization(replace(scan, files=scan.files+(scan.files[0],), scanned_size=40))

    def test_large_inventory_is_bounded_and_cancellable(self):
        result = analyze_organization(loose(count=10000), config=OrganizationConfig(max_entries=100))
        self.assertEqual((len(result.entries), result.omitted_count), (100, 9900))
        cancel = Event()
        def progress(*_): cancel.set()
        with self.assertRaises(OrganizationCancelled): analyze_organization(loose(count=2000), cancel_event=cancel, progress=progress)
        cancel.set()
        with self.assertRaises(OrganizationCancelled): validate_plan(selected_plan(), cancel_event=cancel)

    def test_actual_temporary_metadata_validation_no_mutation(self):
        with tempfile.TemporaryDirectory(prefix='spacewise-plan-', dir=Path.cwd()) as directory:
            root = Path(directory)
            for index in range(3): (root/f'photo-{index}.jpg').write_bytes(b'0123456789')
            plan = selected_plan(str(root))
            before = {p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in root.iterdir()}
            checked = validate_plan(plan)
            self.assertTrue(all(not e.ready and any('virtual/missing' in w for w in e.warnings) for e in checked.entries))
            self.assertFalse((root/'Pictures').exists())
            (root/'Pictures').mkdir()  # test setup only
            checked = validate_plan(plan)
            self.assertTrue(all(e.ready for e in checked.entries))
            self.assertEqual(before, {p.name:(p.read_bytes(),p.stat().st_mtime_ns) for p in root.iterdir() if p.is_file()})
            (root/'photo-0.jpg').unlink()  # fixture mutation
            self.assertIn('missing', ' '.join(validate_plan(plan).entries[0].warnings))

    def test_identity_changes_during_validation_rejected(self):
        metadata = SimpleNamespace(st_size=10, st_dev=1, st_ino=2, st_mtime_ns=3, st_mode=stat.S_IFREG)
        changed = SimpleNamespace(**{**vars(metadata), 'st_ino': 9})
        directory = SimpleNamespace(st_mode=stat.S_IFDIR)
        plan = selected_plan()
        plan = revise_plan(plan, {e.entry_id:{'selected':i==0} for i,e in enumerate(plan.entries)})
        with patch('core.organization.probe', side_effect=(metadata, None, directory, changed)):
            checked = validate_plan(plan)
        self.assertIn('identity', ' '.join(checked.entries[0].warnings))


class OrganizationPathTests(unittest.TestCase):
    def test_windows_lexical_validation(self):
        self.assertEqual(key('c:/Folder/File.jpg'), key('C:\\folder\\file.JPG'))
        self.assertEqual(windows_path('\\\\?\\C:\\safe\\a.jpg'), 'C:\\safe\\a.jpg')
        for value in ('../a', 'C:a', '\\\\server\\share\\a', '\\\\.\\C:', 'C:/a/../b', 'C:/a/./b',
                      'C:/a//b', 'C:/a:stream', 'C:/NUL.jpg', 'C:/COM¹.txt', 'C:/a./b', 'C:/a /b',
                      'C:/a?.jpg', 'C:/a\x00.jpg', 'C:/'+('x'*256)):
            with self.subTest(value=value), self.assertRaises(ValueError): windows_path(value)

    def test_reparse_ancestor_is_not_followed(self):
        directory = SimpleNamespace(st_mode=stat.S_IFDIR, st_file_attributes=0)
        for mode, attributes in ((stat.S_IFLNK, 0), (stat.S_IFDIR, 0x400)):
            link = SimpleNamespace(st_mode=mode, st_file_attributes=attributes)
            with patch('core.organization_paths.os.lstat', side_effect=(directory, link)) as query:
                with self.assertRaisesRegex(ValueError, 'reparse'): probe('C:/link/child/a.jpg')
                self.assertEqual(query.call_count, 2)

    def test_inaccessible_ancestor(self):
        with patch('core.organization_paths.os.lstat', side_effect=PermissionError()):
            with self.assertRaisesRegex(ValueError, 'inaccessible'): probe('C:/folder/a.jpg')


class OrganizationPersistenceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='spacewise-plans-db-'); self.addCleanup(self.temp.cleanup)
        self.database = Path(self.temp.name)/'history.sqlite3'; self.store = OrganizationStore(self.database)

    def test_save_reopen_rename_duplicate_delete_preserves_history(self):
        history = ScanHistoryStore(self.database); record = history.save_scan(loose())
        plan = selected_plan(); saved = self.store.save_plan(plan)
        reopened = self.store.load_plan(saved.plan_id)
        self.assertEqual(reopened.source.scan_identity, plan.source.scan_identity)
        self.assertEqual([e.destination for e in reopened.entries], [e.destination for e in plan.entries])
        self.assertTrue(all(e.selected and not e.ready and e.validation=='stale' for e in reopened.entries))
        self.store.rename_plan(saved.plan_id, "Review '); DROP TABLE scans;--")
        copied = self.store.duplicate_plan(saved.plan_id, 'Separate copy')
        self.assertNotEqual(copied.plan_id, saved.plan_id)
        self.store.delete_plan(saved.plan_id)
        self.assertEqual(len(self.store.list_plans()), 1)
        self.assertEqual(history.load_scan(record.scan_id).scanned_size, 30)
        with closing(sqlite3.connect(self.database)) as connection:
            self.assertEqual(connection.execute('PRAGMA user_version').fetchone()[0], 2)
            self.assertEqual(connection.execute('SELECT version FROM organization_schema').fetchone()[0], 1)

    def test_cancelled_save_rolls_back_and_future_schema_refused(self):
        plan = selected_plan(); self.store.save_plan(plan)
        cancel = Event(); cancel.set()
        with self.assertRaises(OrganizationCancelled): self.store.save_plan(replace(plan, name='Changed'), cancel_event=cancel)
        self.assertEqual(self.store.load_plan(plan.plan_id).name, plan.name)
        with closing(sqlite3.connect(self.database)) as connection:
            connection.execute('UPDATE organization_schema SET version=99'); connection.commit()
        with self.assertRaises(ValueError): self.store.list_plans()

    def test_interrupted_update_rolls_back_existing_plan(self):
        plan = new_plan(analyze_organization(loose(count=1000)))
        self.store.save_plan(plan)
        calls = [0]
        def interrupt(_):
            calls[0] += 1
            if calls[0] == 7: raise OrganizationCancelled('Interrupted during transaction')
        with patch('core.organization_store.check_cancel', side_effect=interrupt):
            with self.assertRaises(OrganizationCancelled): self.store.save_plan(replace(plan, name='Uncommitted change'))
        reopened = self.store.load_plan(plan.plan_id)
        self.assertEqual(reopened.name, plan.name)
        self.assertEqual(len(reopened.entries), 1000)

    def test_corrupt_persisted_paths_refused_before_ui_delivery(self):
        plan = selected_plan(); self.store.save_plan(plan)
        with closing(sqlite3.connect(self.database)) as connection:
            connection.execute('UPDATE organization_entries SET destination=?', ('../unsafe',)); connection.commit()
        with self.assertRaises(ValueError): self.store.load_plan(plan.plan_id)

    def test_export_is_explicit_exclusive_and_formula_safe(self):
        plan = replace(selected_plan(), name='=1+1')
        target = Path(self.temp.name)/'report.csv'
        export_plan_csv(plan, target)
        with target.open(encoding='utf-8-sig', newline='') as stream: rows = list(csv.reader(stream))
        self.assertEqual(rows[1], ['Plan', "'=1+1"])
        self.assertIn('Proposed path', rows[9])
        with self.assertRaises(FileExistsError): export_plan_csv(plan, target)
        with self.assertRaises(ValueError): export_plan_csv(plan, plan.entries[0].source)
        for value in ('=SUM(A1)', '+cmd', '-1', '@x', ' \t=1', '\u2003=1', '\ufeff=1', '\ttext'):
            self.assertTrue(spreadsheet_cell(value).startswith("'"))
        cancel = Event(); cancel.set(); other = Path(self.temp.name)/'cancelled.csv'
        with self.assertRaises(OrganizationCancelled): export_plan_csv(plan, other, cancel_event=cancel)
        self.assertFalse(other.exists())
