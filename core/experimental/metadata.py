"""Fixture-only, injectable metadata enrichment. Never enumerates a volume."""

from dataclasses import dataclass
import os
from pathlib import Path
import stat
import threading
from typing import Iterable, Protocol


DIRECTORY_ATTRIBUTE = 0x10
REPARSE_ATTRIBUTE = 0x400


class MetadataError(ValueError):
    """Unsupported or incomplete metadata; no enriched result is usable."""


class IdentityMismatchError(MetadataError):
    """The opened object does not match the discovery identity."""


class MetadataCancelled(Exception):
    """Cancellation discards this enrichment result."""


@dataclass(frozen=True)
class FileIdentity:
    volume_serial: int
    file_id: bytes  # Exact 8-byte V2 or 16-byte V3 representation; never truncated.


@dataclass(frozen=True)
class MetadataSnapshot:
    identity: FileIdentity
    logical_size: int
    allocated_size: int
    link_count: int
    file_attributes: int
    reparse_tag: int
    is_directory: bool
    delete_pending: bool


@dataclass(frozen=True)
class EnrichedPath:
    path: str
    metadata: MetadataSnapshot


class MetadataAccess(Protocol):
    """open_metadata returns an owned handle; failed opens must retain no handles.

    Queries must be non-following and read-only. close must release ownership or
    raise explicitly. Implementations are trusted; this interface is not a sandbox.
    """

    def open_metadata(self, path: str) -> object: ...
    def query(self, handle: object, identifier_bytes: int) -> MetadataSnapshot: ...
    def close(self, handle: object) -> None: ...


class FixturePaths:
    """Explicit path allowlist within one caller-controlled fixture directory.

    This is lexical confinement, not authorization to use real user directories.
    The native implementation further restricts roots to the OS temporary tree.
    """

    def __init__(self, root: Path, paths: Iterable[Path]) -> None:
        self.root = Path(os.path.abspath(root))
        if self.root == Path(self.root.anchor):
            raise MetadataError("A volume root is not a fixture directory.")
        self._paths = frozenset(self._key(self._inside(path)) for path in paths)
        if not self._paths:
            raise MetadataError("An explicit fixture path allowlist is required.")

    @staticmethod
    def _key(path: Path) -> str:
        return os.path.normcase(str(path))

    def _inside(self, path: Path) -> Path:
        path = Path(path)
        if ".." in path.parts:
            raise MetadataError("Parent traversal is not permitted.")
        absolute = Path(os.path.abspath(path))
        try:
            relative = absolute.relative_to(self.root)
        except ValueError as error:
            raise MetadataError("Path is outside the fixture root.") from error
        if any(":" in part or "\x00" in part for part in relative.parts):
            raise MetadataError("Device, stream or NUL paths are not supported.")
        return absolute

    def require(self, path: Path) -> str:
        absolute = self._inside(path)
        if self._key(absolute) not in self._paths:
            raise MetadataError("Path is not explicitly allowlisted.")
        return str(absolute)


def _validate_identity(identity: FileIdentity) -> None:
    if (not isinstance(identity, FileIdentity)
            or type(identity.volume_serial) is not int
            or not 0 <= identity.volume_serial < 2**64
            or type(identity.file_id) is not bytes
            or len(identity.file_id) not in (8, 16)
            or not any(identity.file_id)):
        raise MetadataError("A complete volume identity and nonzero 8/16-byte file ID are required.")


def _validate_snapshot(snapshot: MetadataSnapshot) -> None:
    if not isinstance(snapshot, MetadataSnapshot):
        raise MetadataError("Unsupported metadata response.")
    _validate_identity(snapshot.identity)
    for value in (snapshot.logical_size, snapshot.allocated_size):
        if type(value) is not int or not 0 <= value < 2**63:
            raise MetadataError("Missing or invalid logical/allocated size.")
    for value in (snapshot.link_count, snapshot.file_attributes, snapshot.reparse_tag):
        if type(value) is not int or not 0 <= value < 2**32:
            raise MetadataError("Missing or invalid count/attributes/tag.")
    if snapshot.link_count == 0:
        raise MetadataError("An object with no links cannot be enriched.")
    if type(snapshot.is_directory) is not bool or type(snapshot.delete_pending) is not bool:
        raise MetadataError("Missing directory or deletion status.")
    if snapshot.delete_pending:
        raise MetadataError("Object is pending deletion.")
    if bool(snapshot.file_attributes & DIRECTORY_ATTRIBUTE) != snapshot.is_directory:
        raise MetadataError("Inconsistent directory metadata.")
    if snapshot.file_attributes & REPARSE_ATTRIBUTE or snapshot.reparse_tag:
        raise MetadataError("Reparse points are excluded.")


class FixtureMetadataAdapter:
    def __init__(self, paths: FixturePaths, access: MetadataAccess) -> None:
        self.paths = paths
        self.access = access

    def enrich(self, path: Path, expected: FileIdentity, *,
               cancel_event: threading.Event | None = None) -> EnrichedPath:
        def check_cancelled():
            if cancel_event is not None and cancel_event.is_set():
                raise MetadataCancelled("Fixture enrichment cancelled.")

        check_cancelled()
        filename = self.paths.require(path)
        _validate_identity(expected)
        handle = self.access.open_metadata(filename)
        try:
            check_cancelled()
            snapshot = self.access.query(handle, len(expected.file_id))
            check_cancelled()
            _validate_snapshot(snapshot)
            if snapshot.identity != expected:
                raise IdentityMismatchError("Opened file identity differs from discovery.")
        finally:
            self.access.close(handle)
        check_cancelled()
        return EnrichedPath(filename, snapshot)


def require_plain_ancestors(path: str, boundary: Path) -> None:
    """Reject links/reparse ancestors before opening (not a hostile-race sandbox)."""
    parent = Path(path).parent
    ancestors = [boundary]
    if parent != boundary:
        relative = parent.relative_to(boundary)
        ancestors.extend(boundary.joinpath(*relative.parts[:index])
                         for index in range(1, len(relative.parts) + 1))
    for ancestor in ancestors:
        metadata = os.lstat(ancestor)
        if (not stat.S_ISDIR(metadata.st_mode) or stat.S_ISLNK(metadata.st_mode)
                or getattr(metadata, "st_file_attributes", 0) & REPARSE_ATTRIBUTE):
            raise MetadataError("Fixture ancestors must be plain directories.")
