"""Deterministic organization suggestions and virtual plans. No execution API."""
from collections import Counter, defaultdict
from dataclasses import dataclass, replace
from datetime import datetime, timezone
import hashlib
import json
import ntpath
import stat
import uuid

from core.categorizer import categorize_file
from core.organization_paths import windows_path, key, parents, within, probe
from core.recommendations import PROTECTED_DIRECTORY_NAMES


CATEGORY_FOLDERS = {'Documents':'Documents','Images':'Pictures','Videos':'Videos','Audio':'Music','Archives':'Archives','Installers':'Installers'}
ALIASES = {'Documents':{'documents','docs'},'Images':{'pictures','images','photos'},'Videos':{'videos','movies'},
           'Audio':{'music','audio'},'Archives':{'archives'},'Installers':{'installers'}}
MANAGED = PROTECTED_DIRECTORY_NAMES | frozenset({'appdata','application data','local settings','cache','caches','browser','profiles',
    'google','mozilla','microsoftedge','windowsapps','applications','apps','tools','sdk','projects','repos','repositories','source','src',
    'assets','resources','content','packages','games','steam','steamapps','epic games','gog games','virtual machines','virtualbox vms','vms',
    '$windows.~bt','recovery','config.msi','msocache','onedrivetemp','.hg','.idea','.vs','.vscode','__pycache__','site-packages'})
MARKERS = frozenset({'pyproject.toml','package.json','cargo.toml','cmakelists.txt','go.mod','pom.xml','build.gradle','manage.py','setup.py','requirements.txt'})
ENVIRONMENT_EXTENSIONS = frozenset({'.dll','.sys','.pdb','.so','.dylib','.asar','.jar','.class',
    '.pak','.pck','.uasset','.umap','.unity3d','.vmx','.vmsd','.nvram','.vbox','.avhdx','.vmrs','.vmcx'})
PERSONAL = frozenset({'downloads','desktop','inbox','incoming','unsorted','documents','pictures','videos','music'})
PROJECT_FILE_SUFFIXES = ('.csproj','.sln','.uproject','.unity')
DATABASE_JOURNAL_SUFFIXES = ('.db-wal','.db-shm','.sqlite-wal','.sqlite-shm')


class OrganizationCancelled(Exception):
    pass


def check_cancel(event):
    if event is not None and event.is_set():
        raise OrganizationCancelled("Organization planning cancelled; no partial result was accepted.")


def utc_now():
    return datetime.now(timezone.utc).isoformat()


@dataclass(frozen=True)
class OrganizationConfig:
    category_min_files: int = 3
    mixed_min_files: int = 6
    scattered_min_files: int = 6
    scattered_min_folders: int = 3
    large_file_bytes: int = 2*1024**3
    max_entries: int = 5000

    def __post_init__(self):
        if min(self.category_min_files,self.mixed_min_files,self.scattered_min_files,self.scattered_min_folders,self.large_file_bytes,self.max_entries) < 1 or self.max_entries > 50000:
            raise ValueError("Planning thresholds must be positive; the preview limit is at most 50,000 entries.")


@dataclass(frozen=True)
class PlanEntry:
    entry_id: str
    source: str
    destination: str
    category: str
    size: int
    reason: str
    base_warnings: tuple[str,...] = ()
    warnings: tuple[str,...] = ()
    selected: bool = False
    rejected: bool = False
    validation: str = 'not_checked'
    duplicate_paths: tuple[str,...] = ()

    @property
    def status(self):
        if self.rejected: return 'Excluded'
        if self.warnings or (self.selected and self.validation != 'checked'): return 'Needs review'
        return 'Added to plan' if self.selected else 'Suggested'

    @property
    def ready(self):
        return self.selected and not self.rejected and self.validation == 'checked' and not self.warnings


@dataclass(frozen=True)
class OrganizationAnalysis:
    scan_identity: str
    scan_location: str
    scan_completed_at: str
    scan_scope: str
    scan_roots: tuple[str,...]
    entries: tuple[PlanEntry,...]
    excluded_count: int
    excluded_examples: tuple[tuple[str,str],...]
    omitted_count: int
    duplicate_status: str
    protected_roots: tuple[str,...] = ()


@dataclass(frozen=True)
class OrganizationPlan:
    plan_id: str
    name: str
    created_at: str
    updated_at: str
    source: OrganizationAnalysis
    validated_at: str = ''

    @property
    def entries(self): return self.source.entries

    @property
    def summary(self):
        selected = tuple(entry for entry in self.entries if entry.selected and not entry.rejected)
        folders = {ntpath.dirname(key(entry.source)) for entry in selected} | {ntpath.dirname(key(entry.destination)) for entry in selected}
        return (len(selected), len(folders), sum(entry.size for entry in selected),
                sum(bool(entry.warnings) or entry.validation != 'checked' for entry in selected),
                self.source.excluded_count+sum(entry.rejected for entry in self.entries))


def _parts(path):
    return tuple(part.casefold() for part in windows_path(path)[3:].split('\\')[:-1])


def exclusion(path, category, managed_roots=frozenset()):
    parts = _parts(path)
    if set(parts) & MANAGED: return 'Protected or application-managed directory.'
    if any(parent in managed_roots for parent in parents(key(path))): return 'Project, database or virtual-machine environment.'
    if category not in CATEGORY_FOLDERS: return 'Category is not eligible for automatic grouping.'
    return ''


def analyze_organization(scan, *, duplicates=None, config=OrganizationConfig(), cancel_event=None, progress=None):
    """Read completed metadata only; no stat/open, no content hashing or discovery."""
    check_cancel(cancel_event)
    roots = frozenset(key(root) for root in scan.scan_roots)
    if not roots: raise ValueError('Completed scan has no accepted local roots.')
    inventory = {}
    managed = set()
    digest = hashlib.sha256()
    digest.update(json.dumps([sorted(roots),scan.scan_scope,scan.completed_at,scan.scanner_backend],ensure_ascii=True).encode('ascii'))
    for index,file in enumerate(scan.files):
        if index % 512 == 0:
            check_cancel(cancel_event)
            if progress: progress('Reading scan metadata',index,len(scan.files))
        try: path_key = key(file.path)
        except ValueError: path_key = 'invalid:' + file.path
        if path_key in inventory: raise ValueError('Conflicting canonical scan paths; rescan before planning.')
        if file.size < 0: raise ValueError('Snapshot contains invalid file sizes.')
        inventory[path_key] = file
        if not path_key.startswith('invalid:'):
            filename = ntpath.basename(path_key)
            parent = ntpath.dirname(path_key)
            # One loose page.html or data.json does not make Downloads a project.
            # Personal folders need a strong marker; the weak files stay ineligible.
            weak = (file.category in ('Code','Databases','Virtual Machine Disks') or
                    filename.endswith(DATABASE_JOURNAL_SUFFIXES) or
                    ntpath.splitext(filename)[1] in ENVIRONMENT_EXTENSIONS or
                    filename.endswith('.exe') and not set(_parts(file.path)) & PERSONAL)
            if (filename in MARKERS or filename.endswith(PROJECT_FILE_SUFFIXES) or
                    weak and ntpath.basename(parent) not in PERSONAL):
                managed.add(parent)
            components = path_key.split('\\')
            for marker in ('.git','.hg','src','assets'):
                if marker in components:
                    owner = components[:components.index(marker)]
                    if marker in ('.git','.hg') or owner[-1] not in PERSONAL:
                        managed.add('\\'.join(owner))
    if sum(file.size for file in inventory.values()) != scan.scanned_size:
        raise ValueError('Snapshot bytes disagree with its file inventory.')
    for index,path in enumerate(sorted(inventory)):
        if index % 512 == 0: check_cancel(cancel_event)
        file=inventory[path]
        digest.update(json.dumps([path,file.size,file.category],ensure_ascii=True).encode('ascii'))
    scan_identity=digest.hexdigest()
    candidates=[];excluded=[];excluded_count=0
    folders=defaultdict(Counter); scattered=defaultdict(set);counts=Counter()
    broad = scan.scan_scope != 'Selected folder'
    for index,(path,file) in enumerate(inventory.items()):
        if index % 512 == 0: check_cancel(cancel_event)
        reason=''
        try:
            windows_path(file.path)
            ancestors=tuple(parents(path))
            root=next((parent for parent in ancestors if parent in roots),None)
            if root is None: reason='Source is outside accepted scan roots.'
            elif ntpath.basename(path) != ntpath.normcase(file.name): reason='Filename disagrees with the scanned path.'
            elif categorize_file(file.name) != file.category: reason='Category classification is uncertain.'
            else: reason=exclusion(file.path,file.category,managed)
            if not reason and broad and not set(_parts(file.path)) & PERSONAL: reason='Broad-scan location is not a recognized personal folder.'
            if not reason and file.category == 'Installers' and not set(_parts(file.path)) & PERSONAL: reason='Installer purpose is uncertain outside a recognized personal folder.'
        except ValueError as error:
            reason=str(error)
        if reason:
            excluded_count+=1
            if len(excluded)<20: excluded.append((file.path,reason))
            continue
        if set(_parts(file.path)) & ALIASES[file.category]: continue
        parent=ntpath.dirname(path)
        # Broad roots never gather unrelated users' files into the drive root.
        anchor=root
        if broad:
            anchor=next((ancestor for ancestor in ancestors if ntpath.basename(ancestor) in PERSONAL),root)
        folders[parent][file.category]+=1
        scattered[(anchor,file.category)].add(parent)
        counts[(anchor,file.category)]+=1
        candidates.append((path,file,parent,anchor))
    linked={};duplicate_status='Verified duplicate evidence unavailable; identical names are not proof of matching contents.'
    if duplicates is not None and duplicates.scan is scan and duplicates.state == 'complete' and duplicates.analysis is not None:
        valid=True;seen=set()
        for group in duplicates.analysis.groups:
            check_cancel(cancel_event)
            try: keys=tuple(key(path) for path in group.paths)
            except ValueError: valid=False;break
            if (not 2 <= group.verified_copy_count <= len(keys) or len(group.digest)!=64 or any(c not in '0123456789abcdefABCDEF' for c in group.digest)
                    or len(set(keys))!=len(keys) or any(path in seen or path not in inventory or inventory[path].size!=group.size for path in keys)):
                valid=False;break
            seen.update(keys)
            for path in keys: linked[path]=group.paths
        if valid:
            duplicate_status='Existing SHA-256 evidence; scope: '+duplicates.scope+'. No copy deletion is suggested.'
            if duplicates.analysis.unverified_files or duplicates.analysis.skipped_files: duplicate_status+=' Incomplete analysis; verified subset only.'
        else:
            linked.clear();duplicate_status='Duplicate evidence conflicts with the scan and was not used.'
    elif duplicates is not None:
        duplicate_status='Duplicate evidence is unavailable, stale or not completed.'
    partial = any(getattr(scan,field) for field in ('inaccessible_items','inaccessible_directories','skipped_directories','skipped_files')) or bool(scan.requested_roots and {key(root) for root in scan.requested_roots} != roots)
    proposals=[]
    for index,(path,file,parent,anchor) in enumerate(candidates):
        if index%512==0:
            check_cancel(cancel_event)
            if progress: progress('Building virtual suggestions',index,len(candidates))
        kinds=[]
        mix=folders[parent]
        mixed=sum(mix.values())>=config.mixed_min_files and len(mix)>=3 and max(mix.values())/sum(mix.values())<=.8
        scatter=counts[(anchor,file.category)]>=config.scattered_min_files and len(scattered[(anchor,file.category)])>=config.scattered_min_folders
        loose=parent==anchor and counts[(anchor,file.category)]>=config.category_min_files
        large=file.size>=config.large_file_bytes and file.size >= scan.scanned_size*.05
        if mixed:kinds.append('Several file categories share this folder.')
        if scatter:kinds.append('This category is scattered across multiple folders.')
        if loose:kinds.append('Loose files could be grouped by their extension-based category.')
        if large:kinds.append('Unusually large logical file size; a dedicated folder may help review.')
        if not kinds:continue
        base=parent if mixed and not scatter else anchor
        folder=CATEGORY_FOLDERS[file.category] if (mixed or scatter or loose) else 'Large files'
        destination=ntpath.join(base,folder,file.name)
        warnings=[]
        if partial:warnings.append('Scan coverage is incomplete; unobserved conflicts may exist.')
        if len(file.path)>240 or len(destination)>240:warnings.append('Long Windows path needs manual review.')
        if path in linked:warnings.append('Review related verified copies before changing their organization.')
        entry_id=hashlib.sha256((scan_identity+'\0'+path).encode('utf-8','surrogatepass')).hexdigest()
        proposals.append(PlanEntry(entry_id,file.path,destination,file.category,file.size,' '.join(kinds)+' File contents and last use are unknown. Same-drive organization does not recover storage.',tuple(warnings),tuple(warnings),duplicate_paths=linked.get(path,())))
    proposals.sort(key=lambda entry:(-len(entry.duplicate_paths),-entry.size,key(entry.source)))
    omitted=max(0,len(proposals)-config.max_entries)
    entries=tuple(proposals[:config.max_entries])
    destinations=Counter(key(entry.destination) for entry in entries)
    entries=tuple(replace(entry,warnings=entry.warnings+tuple(message for condition,message in (
        (destinations[key(entry.destination)]>1,'Another suggestion proposes the same case-insensitive destination.'),
        (key(entry.destination) in inventory,'Destination already exists in the scan inventory.')) if condition)) for entry in entries)
    check_cancel(cancel_event)
    return OrganizationAnalysis(scan_identity,scan.root_path,scan.completed_at,scan.scan_scope,tuple(scan.scan_roots),entries,
                                excluded_count,tuple(excluded),omitted,duplicate_status,tuple(sorted(managed)))


def new_plan(analysis, name='Organization review'):
    now=utc_now()
    return OrganizationPlan(str(uuid.uuid4()),name,now,now,analysis)


def revise_plan(plan, updates):
    """Only virtual values change. Any edit expires prior metadata checks."""
    allowed={'selected','rejected','destination'}
    entries=[]
    for entry in plan.entries:
        change=updates.get(entry.entry_id,{})
        if set(change)-allowed:raise ValueError('Unsupported virtual plan edit.')
        if 'destination' in change:change={**change,'destination':windows_path(change['destination'])}
        entries.append(replace(entry,**change,validation='not_checked',warnings=entry.base_warnings))
    return replace(plan,source=replace(plan.source,entries=tuple(entries)),updated_at=utc_now(),validated_at='')


def validate_plan(plan, *, cancel_event=None, progress=None):
    """Validate selected preview metadata. Never create destination directories."""
    selected=[entry for entry in plan.entries if entry.selected and not entry.rejected]
    sources=Counter();destinations=Counter()
    for entry in selected:
        check_cancel(cancel_event)
        try:sources[key(entry.source)]+=1;destinations[key(entry.destination)]+=1
        except ValueError:pass
    roots=tuple(key(root) for root in plan.source.scan_roots)
    checked={}
    for index,entry in enumerate(selected):
        check_cancel(cancel_event)
        if progress:progress('Checking selected preview metadata',index,len(selected))
        warnings=list(entry.base_warnings)
        try:
            source,destination=key(entry.source),key(entry.destination)
            if not any(within(source,root) and within(destination,root) for root in roots):
                raise ValueError('Source and destination must stay within the same accepted scan root.')
            managed=frozenset(plan.source.protected_roots)
            if exclusion(entry.source,entry.category,managed) or exclusion(entry.destination,entry.category,managed):
                raise ValueError('Source or proposed destination is protected/application-managed.')
            if source==destination:raise ValueError('Source and destination are the same Windows path.')
            if sources[source]>1:raise ValueError('Duplicate source entry in the selected plan.')
            if destinations[destination]>1:raise ValueError('Selected entries collide at the same case-insensitive destination.')
            if max(len(entry.source),len(entry.destination))>240:raise ValueError('Long Windows path cannot be marked checked automatically.')
            first=probe(entry.source,file_required=True,cancel=lambda:check_cancel(cancel_event))
            if first.st_size != entry.size:raise ValueError('Source size changed since the scan.')
            target=probe(entry.destination,allow_missing=True,cancel=lambda:check_cancel(cancel_event))
            if target is not None:raise ValueError('Destination already exists; no overwrite is proposed.')
            directory=probe(ntpath.dirname(entry.destination),allow_missing=True,cancel=lambda:check_cancel(cancel_event))
            if directory is None:raise ValueError('Destination folder is virtual/missing; review required. It was not created.')
            if not stat.S_ISDIR(directory.st_mode):raise ValueError('Proposed containing path is not a directory.')
            second=probe(entry.source,file_required=True,cancel=lambda:check_cancel(cancel_event))
            if tuple(getattr(first,field,None) for field in ('st_dev','st_ino','st_size','st_mtime_ns')) != tuple(getattr(second,field,None) for field in ('st_dev','st_ino','st_size','st_mtime_ns')):
                raise ValueError('Source identity or metadata changed during validation.')
        except ValueError as error:warnings.append(str(error))
        checked[entry.entry_id]=replace(entry,warnings=tuple(dict.fromkeys(warnings)),validation='checked')
    check_cancel(cancel_event)
    entries=tuple(checked.get(entry.entry_id,entry) for entry in plan.entries)
    return replace(plan,source=replace(plan.source,entries=entries),updated_at=utc_now(),validated_at=utc_now())
