"""Bounded in-memory insight timing; no filesystem scan or hashing."""

from dataclasses import replace
import argparse
import json
from pathlib import Path
import statistics
import time
import tracemalloc

from core.scanner import ScanResult, ScannedFile, CategorySummary
from core.insights import generate_insights


def fixture(count):
    files = tuple(ScannedFile(f'file-{i}.bin', f'C:/synthetic/folder-{i%100}/file-{i}.bin',
                              (i%2048 + 1)*1024**2, 'Other') for i in range(count))
    total = sum(file.size for file in files)
    return ScanResult('C:/synthetic', files, (CategorySummary('Other', total, count, ()),), (), 0, (), total,
                      1, 0, 0, 0, 'Selected folder', ('C:/synthetic',), completed_at='2026-11-10T12:00:00+00:00')


def spread(values):
    return {'median': statistics.median(values), 'minimum': min(values), 'maximum': max(values)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    results = []
    for count in (10000, 100000):
        scan = fixture(count)
        previous = replace(scan, completed_at='2026-11-09T12:00:00+00:00')
        for compare in (False, True):
            times = []
            for _ in range(3):
                start = time.perf_counter()
                report = generate_insights(scan, previous=previous if compare else None)
                times.append(time.perf_counter()-start)
                assert report.comparison.compatible == compare
            # Separate instrumentation: timings above do not include tracemalloc.
            tracemalloc.start()
            report = generate_insights(scan, previous=previous if compare else None)
            current, peak = tracemalloc.get_traced_memory()
            tracemalloc.stop()
            results.append({'file_paths': count, 'with_comparison': compare, 'seconds': spread(times),
                            'peak_additional_python_bytes': peak, 'retained_python_bytes': current,
                            'displayed_findings': len(report.insights)})
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps({'note': 'Synthetic metadata only. No scan, hashing, SQLite loading or UI paint time. Three repeated timings; separate Python allocation peak excluding input fixture.', 'results': results}, indent=2), encoding='utf-8')
    print(json.dumps(results, indent=2))


if __name__ == '__main__':
    main()
