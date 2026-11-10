"""Bounded duplicate profiling on owned generated fixtures, never existing roots.

Cold/warm refers to the application hash cache, not flushed OS/storage caches.
Instrumentation is a separate diagnostic run; repeated timings are uninstrumented.
"""

import argparse
from collections import defaultdict
from contextlib import contextmanager
import cProfile
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import platform
import statistics
import tempfile
import time

from core import duplicates as engine
from core.scanner import ScannedFile


@dataclass
class Case:
    root: Path
    rows: tuple
    expected: dict
    mutation_path: Path


def make_case(root, kind):
    """Names, digests and physical-copy groups come from fixture creation."""
    root.mkdir()
    rows, expected = [], {}

    def write(name, payload, physical=None):
        path = root / name
        path.write_bytes(payload)
        rows.append(ScannedFile(name, str(path), len(payload), "Other"))
        expected[str(path)] = (len(payload), hashlib.sha256(payload).hexdigest(), physical or name)
        return path

    groups = 96 if kind == "small" else 6
    size = 32768 if kind == "small" else 4 * 1024**2
    copies = 3 if kind == "small" else 2
    for group in range(groups):
        seed = hashlib.sha256(f"group-{group}".encode()).digest()
        payload = seed * (size // len(seed))
        for copy in range(copies):
            write(f"group-{group:03}-{copy}.bin", payload)
        if kind == "large":
            # Same beginning/end samples, changed middle: full hashing is essential.
            changed = bytearray(payload)
            changed[size // 2] ^= 0xff
            write(f"collision-{group:03}.bin", changed)
    if kind == "small":
        for index in range(96):
            seed = hashlib.sha256(f"different-{index}".encode()).digest()
            write(f"different-{index:03}.bin", seed * (size // len(seed)))
        for index in range(32):
            write(f"unique-{index:03}.bin", b"u" * (70000 + index))
    source = root / "group-000-0.bin"
    alias = root / "hard-link.bin"
    os.link(source, alias)
    rows.append(ScannedFile(alias.name, str(alias), size, "Other"))
    expected[str(alias)] = expected[str(source)]
    return Case(root, tuple(rows), expected, root / "group-001-0.bin")


def validate(case, result):
    groups = defaultdict(list)
    for path, (size, digest, physical) in case.expected.items():
        groups[(size, digest)].append((path, physical))
    oracle = {(size, digest): (frozenset(path for path, _ in paths), len({physical for _, physical in paths}))
              for (size, digest), paths in groups.items() if len(paths) > 1}
    actual = {(group.size, group.digest): (frozenset(group.paths), group.verified_copy_count)
              for group in result.groups}
    if actual != oracle or result.unverified_files or result.skipped_files:
        raise AssertionError("Duplicate paths, digests, physical copies or coverage differ from the independent fixture oracle.")
    savings = sum(size * max(0, copies - 1) for (size, _), (_, copies) in oracle.items())
    if result.potential_recoverable_bytes != savings:
        raise AssertionError("Recoverable-byte mismatch.")


@contextmanager
def instrumentation():
    """Single-thread diagnostic only; all original functions restored in finally."""
    metrics = {"seconds": defaultdict(float), "calls": defaultdict(int), "bytes": defaultdict(int),
               "cache_hits": 0, "cache_misses": 0, "progress_callbacks": 0,
               "stage_seconds": defaultdict(float)}
    originals = {}
    for name, target in (("sample", "_sample_stream"), ("sha256", "_hash_stream")):
        original = getattr(engine, target)
        originals[target] = original

        def wrapped(*args, _name=name, _original=original):
            arguments = list(args)
            callback = arguments[-1]

            def counted(count):
                metrics["bytes"][_name] += count
                if callback is not None:
                    callback(count)

            arguments[-1] = counted
            started = time.perf_counter()
            metrics["calls"][_name] += 1
            try:
                return _original(*arguments)
            finally:
                metrics["seconds"][_name] += time.perf_counter() - started

        setattr(engine, target, wrapped)
    cache_get, cache_store = engine._HashCache.get, engine._HashCache.store

    def get(cache, *args):
        started = time.perf_counter()
        try:
            value = cache_get(cache, *args)
            metrics["cache_hits" if value is not None else "cache_misses"] += 1
            return value
        finally:
            metrics["seconds"]["cache_get"] += time.perf_counter() - started

    def store(cache, *args):
        started = time.perf_counter()
        metrics["calls"]["cache_store"] += 1
        try:
            return cache_store(cache, *args)
        finally:
            metrics["seconds"]["cache_store"] += time.perf_counter() - started

    engine._HashCache.get, engine._HashCache.store = get, store
    try:
        yield metrics
    finally:
        for target, original in originals.items():
            setattr(engine, target, original)
        engine._HashCache.get, engine._HashCache.store = cache_get, cache_store


def diagnose(case, cache):
    with instrumentation() as metrics:
        previous_stage, previous_time = "grouping", time.perf_counter()

        def progress(value):
            nonlocal previous_stage, previous_time
            metrics["progress_callbacks"] += 1
            now = time.perf_counter()
            if value.stage != previous_stage:
                metrics["stage_seconds"][previous_stage] += now - previous_time
                previous_stage, previous_time = value.stage, now

        profiler = cProfile.Profile()
        result = profiler.runcall(engine.analyze_duplicates, case.rows, cache_path=cache, progress_callback=progress)
        metrics["stage_seconds"][previous_stage] += time.perf_counter() - previous_time
        validate(case, result)
        if sum(metrics["bytes"].values()) != result.bytes_processed:
            raise AssertionError("Instrumented read-byte accounting differs from result counters.")
        # Function cumulative times overlap with stage times; do not sum these columns.
        stats = []
        for entry in profiler.getstats():
            code = entry.code
            if hasattr(code, "co_name") and code.co_name in (
                "_within_roots", "_same_file_version", "_open_without_following_links", "_cache_record_checksum"
            ):
                stats.append({"function": code.co_name, "calls": entry.callcount, "cumulative_seconds": entry.totaltime})
        metrics["profile"] = stats
        metrics["result"] = {"groups": len(result.groups), "candidates": result.candidate_files,
                             "hashed": result.hashed_files, "cache_reused": result.cached_files_reused,
                             "read_bytes": result.bytes_processed, "savings_bytes": result.potential_recoverable_bytes}
        return dict(metrics)


def summary(values):
    return {"median": statistics.median(values), "minimum": min(values), "maximum": max(values), "samples": values}


def benchmark_case(base, kind, repetitions):
    case = make_case(base / "fixture", kind)
    timings = {"empty_hash_cache": [], "populated_hash_cache": []}
    for index in range(repetitions):
        cache = base / "cache" / f"timing-{index}.sqlite3"
        for label in timings:
            started = time.perf_counter()
            result = engine.analyze_duplicates(case.rows, cache_path=cache)
            timings[label].append(time.perf_counter() - started)
            validate(case, result)
    cache = base / "cache" / "diagnostic.sqlite3"
    diagnostic = {"empty_hash_cache": diagnose(case, cache), "populated_hash_cache": diagnose(case, cache)}
    payload = bytearray(case.mutation_path.read_bytes())
    payload[0] ^= 0xff
    case.mutation_path.write_bytes(payload)  # Owned generated fixture only.
    key = str(case.mutation_path)
    size, _, physical = case.expected[key]
    case.expected[key] = (size, hashlib.sha256(payload).hexdigest(), physical)
    diagnostic["after_fixture_mutation"] = diagnose(case, cache)
    return {"files": len(case.rows), "logical_bytes": sum(file.size for file in case.rows),
            "timing_seconds": {name: summary(values) for name, values in timings.items()},
            "diagnostic_instrumented": diagnostic}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repetitions", type=int, default=3)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if not 1 <= args.repetitions <= 10:
        parser.error("Use 1 through 10 repetitions.")
    report = {"python": platform.python_version(), "platform": platform.platform(),
              "cache_note": "Cold/warm hash cache only; OS caches are not flushed. Diagnostic instrumentation is separate.",
              "cases": {}}
    with tempfile.TemporaryDirectory(prefix="spacewise-duplicate-checkpoint-") as temporary:
        for kind in ("small", "large"):
            base = Path(temporary) / kind
            base.mkdir()
            report["cases"][kind] = benchmark_case(base, kind, args.repetitions)
            print(f"{kind}: repeated timings and independent parity passed", flush=True)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
