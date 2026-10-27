"""All-or-nothing reconciliation of synthetic records against a fixture manifest.

No enumeration or direct OS access. The only I/O is through the supplied fixture
metadata adapter. A successful result certifies the supplied fixture oracle only.
"""

from collections import defaultdict
from dataclasses import dataclass
import os
from pathlib import Path
import threading
from typing import Iterable, Mapping

from core.categorizer import categorize_file
from core.scanner import CategorySummary, ScannedFile, SubfolderSummary
from core.experimental.metadata import (
    DIRECTORY_ATTRIBUTE, REPARSE_ATTRIBUTE, EnrichedPath, FileIdentity,
    FixtureMetadataAdapter, MetadataCancelled, MetadataError, MetadataSnapshot,
    _validate_snapshot,
)
from core.experimental.usn_parser import UsnRecord


class ReconciliationError(ValueError):
    """Incomplete, ambiguous, or changed fixture input; no partial result exists."""


@dataclass(frozen=True)
class ExpectedEntry:
    relative_path: str  # Forward slashes; empty string denotes the supplied root.
    metadata: MetadataSnapshot
    accessible: bool = True
    excluded: bool = False


@dataclass(frozen=True)
class ReconciliationResult:
    entries: tuple[EnrichedPath, ...]  # Includes root and directories.
    files: tuple[ScannedFile, ...]
    logical_size: int
    hard_link_paths: int  # Additional accepted paths, not physical savings.
    categories: tuple[CategorySummary, ...]
    subfolders: tuple[SubfolderSummary, ...]
    subfolder_count: int
    largest_files: tuple[ScannedFile, ...]
    outside_scope_links: tuple[tuple[FileIdentity, int], ...]
    coverage_basis: str = "independent fixture manifest; not volume completeness"


def _component(name: str) -> None:
    if (not isinstance(name, str) or not name or name in (".", "..")
            or name.endswith((".", " "))
            or any(ord(character) < 32 or character in '<>:"/\\|?*' for character in name)):
        raise ReconciliationError("Invalid or escaping Windows filename component.")
    try:
        name.encode("utf-16-le", errors="strict")
    except UnicodeEncodeError as error:
        raise ReconciliationError("Invalid Unicode filename.") from error
    stem = name.split(".", 1)[0].upper()
    if stem in {"CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$"} or (
        len(stem) == 4 and stem[:3] in ("COM", "LPT") and stem[3] in "123456789¹²³"
    ):
        raise ReconciliationError("Reserved Windows device name.")


def _relative(path: str) -> str:
    if not isinstance(path, str):
        raise ReconciliationError("Manifest paths must be strings.")
    if path:
        for part in path.split("/"):
            _component(part)
    return path


def _key(path: str) -> str:
    # Deliberately follows Python's Windows normcase style, without Unicode NFC.
    # This is a fixture comparison policy, not an emulation of NTFS $UpCase.
    return path.lower()


def reconcile_fixture(
    records: Iterable[UsnRecord], *, root: Path, expected: Iterable[ExpectedEntry],
    adapter: FixtureMetadataAdapter,
    outside_link_counts: Mapping[FileIdentity, int] | None = None,
    cancel_event: threading.Event | None = None,
) -> ReconciliationResult:
    """Validate a complete supplied fixture tree, then account logical bytes by path.

    Root is an explicit anchor, not a USN record. Every non-root directory/file
    needs a supplied record and a separate manifest entry. Outside link counts
    are independent fixture knowledge, never inferred from NumberOfLinks.
    Metadata/OS errors propagate, and cancellation uses MetadataCancelled.
    """
    def check():
        if cancel_event is not None and cancel_event.is_set():
            raise MetadataCancelled("Fixture reconciliation cancelled.")

    check()
    root = Path(os.path.abspath(root))
    if root != adapter.paths.root:
        raise ReconciliationError("Root differs from approved fixture scope.")
    manifest = {}
    for entry in expected:
        check()
        if not isinstance(entry, ExpectedEntry):
            raise ReconciliationError("Unsupported fixture expectation.")
        relative = _relative(entry.relative_path)
        key = _key(relative)
        if key in manifest:
            raise ReconciliationError("Duplicate/case-colliding manifest path.")
        if type(entry.accessible) is not bool or type(entry.excluded) is not bool:
            raise ReconciliationError("Invalid fixture access/exclusion status.")
        if not entry.accessible or entry.excluded:
            raise ReconciliationError("Fixture contains an inaccessible or excluded ancestor/entry.")
        _validate_snapshot(entry.metadata)
        manifest[key] = entry
    if "" not in manifest or not manifest[""].metadata.is_directory:
        raise ReconciliationError("A validated directory root expectation is required.")
    anchor = manifest[""].metadata.identity
    width = len(anchor.file_id)
    for key, entry in manifest.items():
        check()
        identity = entry.metadata.identity
        if identity.volume_serial != anchor.volume_serial or len(identity.file_id) != width:
            raise ReconciliationError("Mixed volume identities or identifier widths.")
        if key:
            parent = key.rpartition("/")[0]
            if parent not in manifest or not manifest[parent].metadata.is_directory:
                raise ReconciliationError("Manifest parent is missing or is not a directory.")

    supplied = []
    directories = {}
    slots = set()
    for record in records:
        check()
        if not isinstance(record, UsnRecord):
            raise ReconciliationError("Unsupported record input.")
        if ((record.major_version, record.minor_version) != (2 if width == 8 else 3, 0)
                or type(record.file_id) is not bytes or len(record.file_id) != width
                or type(record.parent_file_id) is not bytes or len(record.parent_file_id) != width
                or not any(record.file_id) or not any(record.parent_file_id)
                or type(record.file_attributes) is not int or not 0 <= record.file_attributes < 2**32):
            raise ReconciliationError("Malformed record identity/version/attributes.")
        _component(record.filename)
        if record.file_id == anchor.file_id:
            raise ReconciliationError("Root identity cannot also be a child record.")
        if record.file_attributes & REPARSE_ATTRIBUTE:
            raise ReconciliationError("Reparse entry/ancestor is excluded.")
        slot = (record.parent_file_id, _key(record.filename))
        if slot in slots:
            raise ReconciliationError("Duplicate or conflicting directory-entry record.")
        slots.add(slot)
        if record.file_attributes & DIRECTORY_ATTRIBUTE:
            if record.file_id in directories:
                raise ReconciliationError("Directory identity has ambiguous parents/names.")
            directories[record.file_id] = record
        supplied.append(record)

    resolved_directories = {anchor.file_id: ""}

    def directory_path(identifier):
        chain = []
        seen = set()
        while identifier not in resolved_directories:
            check()
            if identifier in seen:
                raise ReconciliationError("Parent cycle detected.")
            seen.add(identifier)
            if identifier not in directories:
                raise ReconciliationError("Missing parent directory record or non-directory parent.")
            record = directories[identifier]
            chain.append(record)
            identifier = record.parent_file_id
        relative = resolved_directories[identifier]
        for record in reversed(chain):
            check()
            relative = f"{relative}/{record.filename}" if relative else record.filename
            resolved_directories[record.file_id] = relative
        return relative

    reconstructed = {}
    for record in supplied:
        check()
        parent = directory_path(record.parent_file_id)
        relative = f"{parent}/{record.filename}" if parent else record.filename
        key = _key(relative)
        if key in reconstructed:
            raise ReconciliationError("Case-colliding reconstructed paths.")
        reconstructed[key] = record
    if set(reconstructed) != set(manifest) - {""}:
        raise ReconciliationError("Incomplete/conflicting path reconstruction versus fixture manifest.")

    ordered = sorted(manifest, key=lambda key: (key.count("/") + bool(key), key))
    entries = []
    grouped = defaultdict(list)
    files = []
    for key in ordered:
        check()
        expectation = manifest[key]
        snapshot = expectation.metadata
        if key:
            record = reconstructed[key]
            if record.file_id != snapshot.identity.file_id or record.file_attributes != snapshot.file_attributes:
                raise ReconciliationError("Record conflicts with independent path identity/attributes.")
        # Use the manifest's spelling only after reconstructing and comparing all paths.
        path = root.joinpath(*expectation.relative_path.split("/")) if key else root
        adapter.paths.require(path)
        enriched = adapter.enrich(path, snapshot.identity, cancel_event=cancel_event)
        check()
        if (not isinstance(enriched, EnrichedPath)
                or os.path.normcase(os.path.abspath(enriched.path)) != os.path.normcase(str(path))):
            raise ReconciliationError("Adapter returned a different path.")
        _validate_snapshot(enriched.metadata)
        if enriched.metadata != snapshot:
            raise ReconciliationError("Metadata changed or conflicts with fixture expectations.")
        entries.append(enriched)
        grouped[snapshot.identity].append(enriched)
        if not snapshot.is_directory:
            files.append(ScannedFile(path.name, str(path), snapshot.logical_size, categorize_file(path.name)))

    external = dict(outside_link_counts or {})
    file_identities = {entry.metadata.identity for entry in entries if not entry.metadata.is_directory}
    if set(external) - file_identities:
        raise ReconciliationError("Outside-link declaration has no accepted file identity.")
    hard_link_paths = 0
    for identity, paths in grouped.items():
        check()
        first = paths[0].metadata
        if any(path.metadata != first for path in paths):
            raise ReconciliationError("Inconsistent metadata/link counts for one identity.")
        if first.is_directory:
            if len(paths) != 1:
                raise ReconciliationError("Directory identity appears at multiple paths.")
            continue
        outside = external.get(identity, 0)
        if type(outside) is not int or outside < 0:
            raise ReconciliationError("Invalid outside-link count.")
        if len(paths) + outside != first.link_count:
            raise ReconciliationError("Incomplete hard-link coverage or inconsistent link count.")
        hard_link_paths += len(paths) - 1

    def rank(file):
        return (-file.size, file.name.casefold(), file.path.casefold())

    categories = []
    for category in sorted({file.category for file in files}):
        check()
        members = [file for file in files if file.category == category]
        categories.append(CategorySummary(category, sum(file.size for file in members), len(members),
                                          tuple(sorted(members, key=rank)[:5])))
    folders = {key: [entry.relative_path, 0, 0] for key, entry in manifest.items()
               if key and "/" not in key and entry.metadata.is_directory}
    for entry in entries:
        check()
        relative = Path(entry.path).relative_to(root).as_posix()
        if not entry.metadata.is_directory and "/" in relative:
            folder = folders[_key(relative.split("/")[0])]
            folder[1] += entry.metadata.logical_size
            folder[2] += 1
    subfolders = [SubfolderSummary(name, os.path.normcase(os.path.abspath(root / name)), size, count)
                  for name, size, count in folders.values()]
    subfolders.sort(key=lambda folder: (-folder.size, folder.name.casefold(), folder.path.casefold()))
    check()
    return ReconciliationResult(tuple(entries), tuple(files), sum(file.size for file in files),
                                hard_link_paths, tuple(categories), tuple(subfolders[:10]),
                                len(subfolders), tuple(sorted(files, key=rank)[:10]),
                                tuple((identity, external[identity]) for identity in sorted(
                                    external, key=lambda item: (item.volume_serial, item.file_id))))
