"""Repeatable scanner benchmarks using generated fixtures or an explicit test folder."""

import argparse
from collections import Counter
from dataclasses import dataclass
import os
from pathlib import Path
import platform
import statistics
import tempfile
import time
import tracemalloc

from core.scanner import ScanResult
from core.scanner_backends import RecursiveScanner

FIXTURES = (("small", 100), ("medium", 2_000), ("larger", 10_000))
STRUCTURES = ("shallow", "deep", "wide")
# Independent expected categories, without calling the application's categorizer.
FILE_TYPES = (("txt", "Documents"), ("mp4", "Videos"), ("jpg", "Images"),
              ("py", "Code"), ("zip", "Archives"), ("bin", "Other"))


@dataclass(frozen=True)
class FixtureExpectation:
    files: dict[str, tuple[int, str]]
    directories: frozenset[str]  # Relative paths, excluding the fixture root.


@dataclass(frozen=True)
class Measurements:
    seconds: tuple[float, ...]
    python_peak_bytes: tuple[int, ...]
    result: ScanResult


def _make_fixture(root: Path, file_count: int, structure: str = "shallow") -> FixtureExpectation:
    """Write a deterministic fixture and build its independent expected manifest."""
    if file_count < 0 or structure not in STRUCTURES:
        raise ValueError("Invalid file count or directory structure.")
    files: dict[str, tuple[int, str]] = {}
    directories: set[str] = set()

    def mkdir(relative: Path) -> Path:
        for directory in (relative, *relative.parents):
            if directory != Path("."):
                directories.add(directory.as_posix())
        target = root / relative
        target.mkdir(parents=True, exist_ok=True)
        return target

    mkdir(Path("empty") / "nested")
    for index in range(file_count):
        if structure == "shallow":
            relative = Path(f"folder-{index % 4:03}")
        elif structure == "wide":
            relative = Path(f"folder-{index:05}")
        else:
            relative = Path(*(["d"] * (1 + index % 24)))
        directory = mkdir(relative)
        extension, category = FILE_TYPES[index % len(FILE_TYPES)]
        name = f"file-{index:05}.{extension}"
        size = index % 8192
        with (directory / name).open("xb") as output:
            output.write(b"x" * size)
        files[(relative / name).as_posix()] = (size, category)
    return FixtureExpectation(files, frozenset(directories))


def _relative(path: str, root: Path) -> str:
    return Path(os.path.relpath(path, root)).as_posix()


def validate_result(root: Path, expected: FixtureExpectation, result: ScanResult) -> None:
    """Raise on discrepancies; expected values never come from a scanner result."""
    def require(condition: bool, description: str) -> None:
        if not condition:
            raise ValueError(f"Correctness mismatch: {description}")

    actual = {_relative(file.path, root): (file.size, file.category) for file in result.files}
    require(len(actual) == len(result.files), "duplicate file paths")
    require(actual == expected.files, "file paths, sizes or categories")
    require(all(file.name == Path(file.path).name for file in result.files), "file names")
    require(result.total_size == sum(size for size, _ in expected.files.values()), "logical bytes")
    counts = Counter(category for _, category in expected.files.values())
    require(len(result.categories) == len(counts), "category count")
    sizes = Counter()
    for size, category in expected.files.values():
        sizes[category] += size
    require({item.name: (item.size, item.file_count) for item in result.categories}
            == {name: (sizes[name], count) for name, count in counts.items()}, "category summaries")

    def top_files(items, limit):
        return sorted(items, key=lambda path: (
            -expected.files[path][0], Path(path).name.casefold(),
            str(root / Path(path)).casefold(),
        ))[:limit]

    def file_rows(items):
        return [(_relative(file.path, root), file.name, file.size, file.category) for file in items]

    def expected_rows(paths):
        return [(path, Path(path).name, *expected.files[path]) for path in paths]

    require(file_rows(result.largest_files)
            == expected_rows(top_files(expected.files, 10)), "largest files")
    for category in result.categories:
        paths = [path for path, (_, name) in expected.files.items() if name == category.name]
        require(file_rows(category.largest_files)
                == expected_rows(top_files(paths, 5)), "category largest files")
    immediate = {path for path in expected.directories if "/" not in path}
    folder_totals = {path: [0, 0] for path in immediate}
    for path, (size, _) in expected.files.items():
        parts = path.split("/")
        if len(parts) > 1:
            folder_totals[parts[0]][0] += size
            folder_totals[parts[0]][1] += 1
    ordered = sorted(immediate, key=lambda path: (
        -folder_totals[path][0], path.casefold(), str(root / path).casefold(),
    ))[:10]
    require(result.subfolder_count == len(immediate), "immediate subfolder count")
    require([(_relative(item.path, root), item.name, item.size, item.file_count)
             for item in result.subfolders]
            == [(path, path, *folder_totals[path]) for path in ordered], "subfolder summaries")
    require(not any((result.inaccessible_items, result.inaccessible_directories,
                     result.skipped_directories, result.skipped_files, result.hard_link_paths)),
            "unexpected coverage counters")


def _signature(result: ScanResult) -> tuple:
    """Repeatability for supplied folders is not independent ground truth."""
    return (frozenset(result.files), len(result.files), result.categories, result.subfolders,
            result.subfolder_count, result.largest_files, result.total_size,
            result.inaccessible_items, result.inaccessible_directories,
            result.skipped_directories, result.skipped_files, result.hard_link_paths,
            result.scanner_backend)


def measure(root: Path, repetitions: int, expected: FixtureExpectation | None = None) -> Measurements:
    if repetitions < 1:
        raise ValueError("Repetitions must be positive.")
    if tracemalloc.is_tracing():
        raise ValueError("Timing requires tracemalloc to be disabled on entry.")
    backend = RecursiveScanner()

    def scan():
        return backend.scan((str(root),), scan_scope="Selected folder", strict_roots=True)

    baseline = scan()  # One warm-up, excluded from all measurements.
    signature = _signature(baseline)

    def validate(result):
        if expected is not None:
            validate_result(root, expected, result)
        if _signature(result) != signature:
            raise ValueError("Correctness mismatch: results changed between runs")

    validate(baseline)
    del baseline
    seconds = []
    peaks = []
    for _ in range(repetitions):
        started = time.perf_counter()
        result = scan()
        seconds.append(time.perf_counter() - started)
        validate(result)  # Validation is outside the timed interval.
        del result
    for index in range(repetitions):
        tracemalloc.start()
        try:
            result = scan()
            peaks.append(tracemalloc.get_traced_memory()[1])
        finally:
            tracemalloc.stop()
        validate(result)  # Validation allocations are excluded from the peak.
        if index != repetitions - 1:
            del result
    return Measurements(tuple(seconds), tuple(peaks), result)


def _scan(label: str, root: Path, repetitions: int = 3,
          expected: FixtureExpectation | None = None) -> None:
    measurement = measure(root, repetitions, expected)
    result = measurement.result
    durations = measurement.seconds
    peaks = measurement.python_peak_bytes
    print(f"{label}: backend={result.scanner_backend}; repetitions={repetitions}; "
          f"correctness={'manifest verified' if expected is not None else 'repeatability only'}")
    print(f"  time_untraced_s median/min/max={statistics.median(durations):.6f}/"
          f"{min(durations):.6f}/{max(durations):.6f}")
    print(f"  Python_traced_peak_MiB median/min/max={statistics.median(peaks) / 1024**2:.3f}/"
          f"{min(peaks) / 1024**2:.3f}/{max(peaks) / 1024**2:.3f}")
    directories = str(len(expected.directories)) if expected is not None else "unknown"
    print(f"  files={len(result.files)}; fixture_directories_excluding_root={directories}; "
          f"scanner_immediate_subfolders={result.subfolder_count}; logical_bytes={result.total_size}; "
          f"inaccessible_items={result.inaccessible_items}; "
          f"inaccessible_directories={result.inaccessible_directories}; "
          f"skipped_directories={result.skipped_directories}; skipped_files={result.skipped_files}; "
          f"hard_link_paths={result.hard_link_paths}")


def _reject_volume_root(root: Path) -> None:
    absolute = root.resolve()
    if absolute == Path(absolute.anchor):
        raise ValueError("This benchmark helper refuses a volume root. Use generated fixtures or a bounded test folder.")


def _positive(value: str) -> int:
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("Value must be positive.")
    return number


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, help="Explicit bounded test folder; repeatability checks only.")
    parser.add_argument("--repetitions", type=_positive, default=3)
    parser.add_argument("--counts", type=_positive, nargs="+", default=[count for _, count in FIXTURES])
    parser.add_argument("--structures", choices=STRUCTURES, nargs="+", default=list(STRUCTURES))
    args = parser.parse_args()
    if args.root is not None:
        if not args.root.is_dir():
            parser.error(f"Folder does not exist: {args.root}")
        try:
            _reject_volume_root(args.root)
        except ValueError as error:
            parser.error(str(error))
    print(f"Python={platform.python_version()}; platform={platform.platform()}")
    print("One warm-up, then separate untraced timing and traced-memory repetitions. "
          "Python peaks are not total process memory. OS caches are not flushed; results are warm-cache oriented.")
    if args.root is not None:
        _scan("provided-folder", args.root.resolve(), args.repetitions)
        return
    with tempfile.TemporaryDirectory(prefix="spacewise-scan-benchmark-") as temporary:
        for count in args.counts:
            for structure in args.structures:
                label = f"{structure}-{count}"
                root = Path(temporary) / label
                root.mkdir()
                expected = _make_fixture(root, count, structure)
                _scan(label, root, args.repetitions, expected)


if __name__ == "__main__":
    main()
