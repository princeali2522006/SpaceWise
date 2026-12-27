"""App-owned SQLite plans with an additive, independently versioned migration."""
from dataclasses import replace
import json
import uuid

from core.history import ScanHistoryStore
from core.organization import OrganizationAnalysis, OrganizationPlan, PlanEntry, check_cancel, utc_now
from core.organization_paths import key


def _strings(value):
    result=json.loads(value)
    if not isinstance(result,list) or not all(isinstance(item,str) for item in result):
        raise ValueError('Plan metadata contains invalid text lists.')
    return tuple(result)


class OrganizationStore(ScanHistoryStore):
    """Scan-history version stays unchanged; organization_schema records v1."""
    def _initialize(self, connection):
        super()._initialize(connection)
        connection.execute('BEGIN IMMEDIATE')
        try:
            connection.execute('CREATE TABLE IF NOT EXISTS organization_schema (singleton INTEGER PRIMARY KEY CHECK(singleton=1), version INTEGER NOT NULL)')
            row=connection.execute('SELECT version FROM organization_schema WHERE singleton=1').fetchone()
            if row is not None and row['version'] != 1:raise ValueError('Unsupported organization-plan schema; no plan migration performed.')
            connection.execute('''CREATE TABLE IF NOT EXISTS organization_plans (
                plan_id TEXT PRIMARY KEY, name TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
                scan_identity TEXT NOT NULL, scan_location TEXT NOT NULL, scan_completed_at TEXT NOT NULL,
                scan_scope TEXT NOT NULL, roots_json TEXT NOT NULL, protected_json TEXT NOT NULL,
                excluded_count INTEGER NOT NULL, excluded_json TEXT NOT NULL, omitted_count INTEGER NOT NULL,
                duplicate_status TEXT NOT NULL, validated_at TEXT NOT NULL)''')
            connection.execute('''CREATE TABLE IF NOT EXISTS organization_entries (
                plan_id TEXT NOT NULL REFERENCES organization_plans(plan_id) ON DELETE CASCADE,
                entry_id TEXT NOT NULL, source TEXT NOT NULL, destination TEXT NOT NULL, category TEXT NOT NULL,
                logical_size INTEGER NOT NULL CHECK(logical_size>=0), reason TEXT NOT NULL,
                base_warnings_json TEXT NOT NULL, warnings_json TEXT NOT NULL,
                selected INTEGER NOT NULL CHECK(selected IN (0,1)), rejected INTEGER NOT NULL CHECK(rejected IN (0,1)),
                validation TEXT NOT NULL, duplicates_json TEXT NOT NULL, PRIMARY KEY(plan_id,entry_id))''')
            connection.execute('INSERT OR IGNORE INTO organization_schema(singleton,version) VALUES(1,1)')
            connection.commit()
        except BaseException:
            connection.rollback();raise

    @staticmethod
    def _name(name):
        if not isinstance(name,str) or not name.strip() or len(name)>160 or any(ord(c)<32 for c in name):
            raise ValueError('Use a nonempty plan name of at most 160 characters without control characters.')
        return name.strip()

    @classmethod
    def _validate_shape(cls, plan, cancel_event=None):
        """Reject corrupt records before publishing any part of a loaded plan."""
        cls._name(plan.name)
        source = plan.source
        if (len(source.scan_identity) != 64 or any(c not in '0123456789abcdef' for c in source.scan_identity)
                or not source.scan_roots or min(source.excluded_count, source.omitted_count) < 0
                or len(plan.entries) > 50000):
            raise ValueError('Invalid saved plan metadata.')
        for path in (*source.scan_roots, *source.protected_roots): key(path)
        identifiers, paths = set(), set()
        for index, entry in enumerate(plan.entries):
            if index % 256 == 0: check_cancel(cancel_event)
            path = key(entry.source)
            key(entry.destination)
            for related in entry.duplicate_paths: key(related)
            if path in paths or entry.entry_id in identifiers or entry.size < 0:
                raise ValueError('Invalid or duplicate saved plan entries.')
            paths.add(path); identifiers.add(entry.entry_id)

    def save_plan(self, plan, *, cancel_event=None):
        check_cancel(cancel_event)
        self._validate_shape(plan, cancel_event)
        name=self._name(plan.name)
        if len(plan.entries)>50000:raise ValueError('Plan exceeds the 50,000-entry persistence limit.')
        ids={entry.entry_id for entry in plan.entries}
        if len(ids)!=len(plan.entries):raise ValueError('Duplicate plan entry identifiers.')
        source=plan.source
        if len(source.scan_identity)!=64 or any(c not in '0123456789abcdef' for c in source.scan_identity):
            raise ValueError('Invalid source scan identity.')
        saved=replace(plan,name=name,updated_at=utc_now())
        with self._connection() as connection:
            connection.execute('BEGIN IMMEDIATE')
            connection.execute('''INSERT INTO organization_plans VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                ON CONFLICT(plan_id) DO UPDATE SET name=excluded.name, updated_at=excluded.updated_at,
                scan_identity=excluded.scan_identity,scan_location=excluded.scan_location,scan_completed_at=excluded.scan_completed_at,
                scan_scope=excluded.scan_scope,roots_json=excluded.roots_json,protected_json=excluded.protected_json,
                excluded_count=excluded.excluded_count,excluded_json=excluded.excluded_json,omitted_count=excluded.omitted_count,
                duplicate_status=excluded.duplicate_status,validated_at=excluded.validated_at''',
                (saved.plan_id,saved.name,saved.created_at,saved.updated_at,source.scan_identity,source.scan_location,
                 source.scan_completed_at,source.scan_scope,json.dumps(source.scan_roots),json.dumps(source.protected_roots),
                 source.excluded_count,json.dumps(source.excluded_examples),source.omitted_count,source.duplicate_status,saved.validated_at))
            connection.execute('DELETE FROM organization_entries WHERE plan_id=?',(saved.plan_id,))
            for index,entry in enumerate(saved.entries):
                if index%256==0:check_cancel(cancel_event)
                connection.execute('INSERT INTO organization_entries VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)',
                    (saved.plan_id,entry.entry_id,entry.source,entry.destination,entry.category,entry.size,entry.reason,
                     json.dumps(entry.base_warnings),json.dumps(entry.warnings),int(entry.selected),int(entry.rejected),entry.validation,json.dumps(entry.duplicate_paths)))
            check_cancel(cancel_event)
        return saved

    def list_plans(self):
        with self._connection() as connection:
            return tuple((row['plan_id'],row['name'],row['updated_at'],row['scan_location']) for row in connection.execute(
                'SELECT plan_id,name,updated_at,scan_location FROM organization_plans ORDER BY updated_at DESC,plan_id'))

    def load_plan(self, plan_id, *, cancel_event=None):
        check_cancel(cancel_event)
        with self._connection() as connection:
            row=connection.execute('SELECT * FROM organization_plans WHERE plan_id=?',(plan_id,)).fetchone()
            if row is None:raise ValueError('That saved plan no longer exists.')
            entries=[]
            for index,item in enumerate(connection.execute('SELECT * FROM organization_entries WHERE plan_id=? ORDER BY rowid',(plan_id,))):
                if index%256==0:check_cancel(cancel_event)
                if index>=50000:raise ValueError('Saved plan is too large.')
                if item['validation'] not in ('not_checked','checked','stale'):raise ValueError('Invalid validation state in saved plan.')
                warnings=_strings(item['warnings_json'])
                if item['validation']=='checked':warnings+=('Saved metadata checks have expired; validate this preview again.',)
                entries.append(PlanEntry(item['entry_id'],item['source'],item['destination'],item['category'],int(item['logical_size']),item['reason'],
                    _strings(item['base_warnings_json']),warnings,bool(item['selected']),bool(item['rejected']),'stale',_strings(item['duplicates_json'])))
            excluded=json.loads(row['excluded_json'])
            if not isinstance(excluded,list) or any(not isinstance(item,list) or len(item)!=2 or not all(isinstance(v,str) for v in item) for item in excluded):
                raise ValueError('Invalid saved exclusion metadata.')
            analysis=OrganizationAnalysis(row['scan_identity'],row['scan_location'],row['scan_completed_at'],row['scan_scope'],
                _strings(row['roots_json']),tuple(entries),int(row['excluded_count']),tuple(tuple(item) for item in excluded),
                int(row['omitted_count']),row['duplicate_status'],_strings(row['protected_json']))
            check_cancel(cancel_event)
            plan = OrganizationPlan(row['plan_id'],row['name'],row['created_at'],row['updated_at'],analysis,row['validated_at'])
            self._validate_shape(plan, cancel_event)
            return plan

    def rename_plan(self, plan_id, name):
        name=self._name(name)
        with self._connection() as connection:
            if connection.execute('UPDATE organization_plans SET name=?,updated_at=? WHERE plan_id=?',(name,utc_now(),plan_id)).rowcount!=1:
                raise ValueError('That saved plan no longer exists.')

    def duplicate_plan(self, plan_id, name, *, cancel_event=None):
        plan=self.load_plan(plan_id,cancel_event=cancel_event)
        now=utc_now()
        return self.save_plan(replace(plan,plan_id=str(uuid.uuid4()),name=self._name(name),created_at=now,updated_at=now),cancel_event=cancel_event)

    def delete_plan(self, plan_id):
        with self._connection() as connection:
            if connection.execute('DELETE FROM organization_plans WHERE plan_id=?',(plan_id,)).rowcount!=1:
                raise ValueError('That saved plan no longer exists.')
