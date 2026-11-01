"""Test-only synthetic USN pipeline comparisons on generated temporary fixtures.

This is not live NTFS discovery or an application backend. No --root option exists.
"""

import argparse
from contextlib import contextmanager
from dataclasses import dataclass, replace
import os
from pathlib import Path
import platform
import statistics
import struct
import tempfile
import threading
import time
import tracemalloc
from typing import Callable

from benchmarks.scan_benchmark import FixtureExpectation, STRUCTURES, _make_fixture, _positive
from core.experimental.metadata import (
    FileIdentity, FixtureMetadataAdapter, FixturePaths,
    IdentityMismatchError, MetadataCancelled, MetadataError,
)
from core.experimental.reconciliation import ExpectedEntry, ReconciliationError, ReconciliationResult, reconcile_fixture
from core.experimental.usn_parser import parse_enumeration_buffer
from core.experimental.windows_metadata import WindowsFixtureAccess
from core.scanner import ScanResult, scan_folder


@dataclass(frozen=True)
class ComparisonCase:
    root: Path
    oracle: FixtureExpectation
    expected: tuple[ExpectedEntry, ...]
    buffer: bytes
    adapter: FixtureMetadataAdapter


@dataclass(frozen=True)
class ComparisonRun:
    experimental: ReconciliationResult
    reference: ScanResult
    seconds: dict[str, float]


def _check(event):
    if event is not None and event.is_set():
        raise MetadataCancelled("Synthetic comparison cancelled.")


def _encode_page(expected: tuple[ExpectedEntry, ...]) -> bytes:
    """Encode synthetic directory entries, not bytes obtained from a volume."""
    by_path = {entry.relative_path: entry.metadata for entry in expected}
    output = bytearray(struct.pack("<Q", 123))  # Opaque synthetic continuation cursor.
    for entry in expected:
        if not entry.relative_path:
            continue
        parent, _, name = entry.relative_path.rpartition("/")
        metadata = entry.metadata
        width = len(metadata.identity.file_id)
        fixed = 60 if width == 8 else 76
        filename = name.encode("utf-16-le")
        length = (fixed + len(filename) + 7) & ~7
        record = bytearray(length)
        struct.pack_into("<IHH", record, 0, length, 2 if width == 8 else 3, 0)
        record[8:8 + width] = metadata.identity.file_id
        record[8 + width:8 + 2 * width] = by_path[parent].identity.file_id
        struct.pack_into("<qqIIIIHH", record, 8 + 2 * width,
                         1, 0, 0, 0, 0, metadata.file_attributes, len(filename), fixed)
        record[fixed:fixed + len(filename)] = filename
        output.extend(record)
    return bytes(output)


@contextmanager
def generated_case(file_count: int = 30, structure: str = "shallow", width: int = 8,
                   *, hard_links: bool = True):
    """Own fixture creation/cleanup; never accept an existing user location."""
    if os.name != "nt":
        raise MetadataError("Actual fixture metadata comparison requires Windows.")
    if width not in (8, 16) or file_count < 2:
        raise ValueError("Use 8/16-byte identifiers and at least two generated files.")
    with tempfile.TemporaryDirectory(prefix="spacewise-parity-") as temporary:
        root = Path(temporary) / "fixture"
        root.mkdir()
        oracle = _make_fixture(root, file_count, structure)
        # A nonempty hard link with a different extension, including root-level files.
        if hard_links:
            source = next(path for path, (size, _) in oracle.files.items() if size == 1)
            os.link(root / source, root / "hard-copy.txt")
            oracle.files["hard-copy.txt"] = (1, "Documents")
        relatives = ["", *sorted(oracle.directories), *sorted(oracle.files)]
        paths = [root / relative for relative in relatives]
        scope = FixturePaths(root, paths)
        access = WindowsFixtureAccess(scope)
        expected = []
        for relative, path in zip(relatives, paths):
            observed = os.stat(path, follow_symlinks=False)
            handle = access.open_metadata(str(path))
            try:
                metadata = access.query(handle, width)
            finally:
                access.close(handle)
            identity = FileIdentity(observed.st_dev, observed.st_ino.to_bytes(width, "little"))
            # Known file paths/sizes/categories come from fixture generation. Allocation
            # and tag fields come from native setup and are not an independent oracle.
            logical_size = oracle.files[relative][0] if relative in oracle.files else observed.st_size
            if (metadata.identity != identity or metadata.logical_size != logical_size
                    or metadata.link_count != observed.st_nlink):
                raise ReconciliationError("Fixture setup metadata disagrees with independent expectations.")
            expected.append(ExpectedEntry(relative, replace(metadata, identity=identity, logical_size=logical_size,
                                                           link_count=observed.st_nlink)))
        expected = tuple(expected)
        try:
            yield ComparisonCase(root, oracle, expected, _encode_page(expected), FixtureMetadataAdapter(scope, access))
        finally:
            if access._handles:
                raise RuntimeError("Fixture comparison leaked a native metadata handle.")


class _ReplayAdapter:
    """Reconciliation-only stage: reuse already validated snapshots, with zero OS I/O."""

    def __init__(self, paths, entries):
        self.paths = paths
        self._entries = {os.path.normcase(entry.path): entry for entry in entries}

    def enrich(self, path, expected, *, cancel_event=None):
        _check(cancel_event)
        name = self.paths.require(path)
        entry = self._entries[os.path.normcase(name)]
        if entry.metadata.identity != expected:
            raise IdentityMismatchError("Replay identity mismatch.")
        return entry


def process_case(case: ComparisonCase, *, cancel_event: threading.Event | None = None,
                 hook: Callable[[str], None] | None = None):
    """Parse, perform real fixture enrichment, then reconcile captured metadata."""
    timings = {}

    def boundary(stage):
        if hook is not None:
            hook(stage)
        _check(cancel_event)

    boundary("before_parse")
    total_started = time.perf_counter()
    started = time.perf_counter()
    page = parse_enumeration_buffer(case.buffer)
    timings["synthetic_parse"] = time.perf_counter() - started
    boundary("after_parse")
    entries = []
    started = time.perf_counter()
    for expected in sorted(case.expected, key=lambda entry: (
        entry.relative_path.count("/") + bool(entry.relative_path), entry.relative_path.lower(),
    )):
        _check(cancel_event)
        entries.append(case.adapter.enrich(case.root / expected.relative_path, expected.metadata.identity,
                                           cancel_event=cancel_event))
    timings["native_fixture_metadata"] = time.perf_counter() - started
    boundary("after_metadata")
    replay = _ReplayAdapter(case.adapter.paths, entries)
    started = time.perf_counter()
    result = reconcile_fixture(page.records, root=case.root, expected=case.expected, adapter=replay,
                               cancel_event=cancel_event)
    timings["reconcile_captured_metadata"] = time.perf_counter() - started
    boundary("after_reconcile")
    timings["experimental_total"] = time.perf_counter() - total_started
    return result, timings


def compare_results(case: ComparisonCase, result: ReconciliationResult, reference: ScanResult,
                    *, cancel_event=None) -> None:
    """Compare all shared contract fields, plus fixture identities/empty directories.

    ScanResult does not contain file identities or every empty descendant. Explicit
    fixture stat checks supplement it. Partial coverage has no experimental equivalent.
    """
    _check(cancel_event)
    if (reference.scan_roots != (str(case.root),) or reference.requested_roots != (str(case.root),)
            or reference.scan_scope != "Selected folder"):
        raise ReconciliationError("Reference root/scope mismatch.")
    coverage = (reference.inaccessible_items, reference.inaccessible_directories,
                reference.skipped_directories, reference.skipped_files)
    if any(coverage):
        raise ReconciliationError("Partial recursive coverage has no experimental counter parity.")
    if (set(result.files) != set(reference.files) or len(result.files) != len(reference.files)
            or result.logical_size != reference.total_size
            or result.categories != reference.categories or result.subfolders != reference.subfolders
            or result.subfolder_count != reference.subfolder_count
            or result.largest_files != reference.largest_files
            or result.hard_link_paths != reference.hard_link_paths):
        raise ReconciliationError("Experimental versus recursive result mismatch.")
    relative_files = {Path(file.path).relative_to(case.root).as_posix(): (file.size, file.category)
                      for file in result.files}
    if relative_files != case.oracle.files:
        raise ReconciliationError("Results disagree with independent file manifest.")
    relative_entries = {Path(entry.path).relative_to(case.root).as_posix(): entry for entry in result.entries}
    directory_names = {name for name, entry in relative_entries.items() if entry.metadata.is_directory}
    if directory_names != {".", *case.oracle.directories}:
        raise ReconciliationError("Fixture directory/empty-directory mismatch.")
    for entry in result.entries:
        _check(cancel_event)
        path = Path(case.adapter.paths.require(Path(entry.path)))
        observed = os.stat(path, follow_symlinks=False)
        current_identity = FileIdentity(observed.st_dev, observed.st_ino.to_bytes(len(entry.metadata.identity.file_id), "little"))
        if current_identity != entry.metadata.identity:
            raise IdentityMismatchError("Fixture identity changed during final comparison.")
        if (observed.st_nlink != entry.metadata.link_count
                or observed.st_size != entry.metadata.logical_size
                or getattr(observed, "st_file_attributes", 0) != entry.metadata.file_attributes):
            raise ReconciliationError("Fixture metadata changed during final comparison.")
    _check(cancel_event)


def run_comparison(case: ComparisonCase, *, reference_first=False, cancel_event=None, hook=None) -> ComparisonRun:
    _check(cancel_event)

    def recursive():
        started = time.perf_counter()
        result = scan_folder(case.root, cancel_event=cancel_event)
        return result, time.perf_counter() - started

    if reference_first:
        reference, recursive_seconds = recursive()
    result, timings = process_case(case, cancel_event=cancel_event, hook=hook)
    if not reference_first:
        reference, recursive_seconds = recursive()
    timings["recursive_scan"] = recursive_seconds
    if hook is not None:
        hook("before_compare")
    compare_results(case, result, reference, cancel_event=cancel_event)
    return ComparisonRun(result, reference, timings)


def benchmark_case(case: ComparisonCase, repetitions: int = 3):
    if type(repetitions) is not int or repetitions < 1:
        raise ValueError("Repetitions must be positive.")
    if tracemalloc.is_tracing():
        raise ValueError("Untraced timing requires tracemalloc to be disabled.")
    run_comparison(case)  # Untimed warm-up, including correctness comparison.
    samples = []
    for index in range(repetitions):
        samples.append(run_comparison(case, reference_first=bool(index % 2)).seconds)
    return {stage: tuple(sample[stage] for sample in samples) for stage in samples[0]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--counts", type=_positive, nargs="+", default=[30, 100])
    parser.add_argument("--structures", choices=STRUCTURES, nargs="+", default=["shallow"])
    parser.add_argument("--repetitions", type=_positive, default=3)
    parser.add_argument("--versions", type=int, choices=(2, 3), nargs="+", default=[2, 3])
    args = parser.parse_args()
    if os.name != "nt" or any(count < 2 for count in args.counts):
        parser.error("Windows and at least two generated files are required.")
    print(f"Python={platform.python_version()}; platform={platform.platform()}")
    print("Synthetic records + real fixture metadata; NOT live NTFS scanning speed. "
          "One warm-up; untraced timings; alternating pipeline/reference order; setup/verification excluded. "
          "Metadata is captured once per entry, then replayed for pure reconciliation. OS caches are not flushed.")
    for count in args.counts:
        for structure in args.structures:
            for version in args.versions:
                with generated_case(count, structure, 8 if version == 2 else 16) as case:
                    samples = benchmark_case(case, args.repetitions)
                    print(f"{structure}; V{version}; files={count + 1}; entries={len(case.expected)}; "
                          f"repetitions={args.repetitions}; parity=passed")
                    for stage, values in samples.items():
                        print(f"  {stage}_ms median/min/max="
                              f"{statistics.median(values)*1000:.3f}/{min(values)*1000:.3f}/{max(values)*1000:.3f}")


if __name__ == "__main__":
    main()
