# Sprint 3.1 Task 5: recursive scanner optimization

Checkpoint date: 2026-11-01. Python 3.14.7, Windows 11 build 26300.

Task 4D was reviewed and committed locally as
`1446ffed93e8af38b573d82390bed79b225ca952`
(`test(experimental): evaluate NTFS feasibility and parity`). Its 19 focused
integration tests passed. Its three files are confined to benchmarks, tests, and
documentation; production scanning does not import the comparison harness.
No push was performed. NTFS research is paused.

## Change and correctness

`core/scanner.py` now calculates the immediate-subfolder name/key once per opened
non-root directory, reusing it for that directory's accepted files. Immediate
child directories are recognized by whether the current directory is the root.
This removes per-file relative-path calculation, `Path` construction, joining,
and repeated normalization for summary accounting. File-path normalization for
deduplication remains unchanged.

Traversal order, non-following metadata calls, reparse/volume checks, coverage
counters, path-based logical sizes, hard-link accounting, cancellation checks,
and progress call sites are unchanged. The `ScanResult` contract, backend
selection, UI, and database schemas are unchanged. Empty immediate directories
are still registered before traversal, including inaccessible child directories.

Two regression tests cover disjoint roots with same-named immediate folders and
both overlapping-root orders, including root-level files and nested descendants.
These tests passed before and after the change. Existing order-dependent summary
semantics are deliberately preserved: if a child root is scanned first, a later
parent scan registers that child as a zero-byte summary because the directory
was already visited. Changing this behavior would be separate correctness work.

Verification after the change:

- Focused `test_scan*.py`: 52 run, 50 passed, 2 skipped.
- Full suite: 226 run, 224 passed, 2 skipped, zero failures/errors.
- Every baseline and optimized benchmark scan passed independent manifest checks.
- `git diff --check` passed.

The focused/full suites used the existing PySide6 packages through the documented
`sys.path` workaround in `benchmarks/README.md`; a first plain-interpreter focused
run could not import `test_scan_modes` because PySide6 was absent from its path.
No packages were installed. The two skips concern unavailable symlink creation;
mocked reparse exclusions still pass.

## Before and after measurements

The existing benchmark infrastructure required no changes. Command, run before
editing production code and again after tests passed:

```powershell
python -m benchmarks.scan_benchmark --counts 10000 --structures shallow deep wide --repetitions 5
```

The after run used `python -u` solely to flush output promptly. Before and after
used separately generated fixtures with identical layouts and contents, not the
same directory instance. Each scenario has one excluded warm-up, five untraced
timing repetitions, and five separate traced-memory repetitions. Creation,
validation, and cleanup are outside measurement intervals. A short scanner-test
run occurred while the baseline command was active, adding uncertainty to that
comparison. The after-change and alternating comparisons ran without concurrent
tests or other benchmark processes.

All scenarios contained 10,000 files and 35,183,864 logical bytes. Shallow has six
non-root directories, deep has 26 and reaches 24 levels, and wide has 10,002.
Immediate-subfolder counts are 5, 2, and 10,001 respectively; only the largest ten
summaries are retained. All inaccessible/skipped/hard-link counters were zero.
The fixtures contain no hard links; dedicated automated tests cover that behavior.

Times are seconds, median / minimum / maximum:

| Layout | Before | After |
|---|---|---|
| Shallow | 1.731598 / 1.155039 / 3.973546 | 0.470750 / 0.414660 / 0.565590 |
| Deep | 0.775788 / 0.717913 / 0.845488 | 0.383860 / 0.343273 / 0.735006 |
| Wide | 1.661479 / 1.573502 / 1.716033 | 1.466280 / 1.306583 / 1.995099 |

Peak Python-traced allocations are MiB, median / minimum / maximum:

| Layout | Before | After |
|---|---|---|
| Shallow | 5.377 / 5.377 / 5.378 | 5.376 / 5.376 / 5.378 |
| Deep | 5.589 / 5.589 / 5.597 | 5.589 / 5.589 / 5.592 |
| Wide | 9.763 / 9.763 / 9.767 | 9.762 / 9.762 / 9.766 |

Memory is effectively unchanged at this precision. These peaks are not RSS or
total process memory; native allocations and filesystem caches are excluded.
The scanner still retains files and deduplication sets proportional to entries.

These are warm-cache-oriented measurements. Caches were not flushed, and fixture
creation and warm-up affect cache state. Shallow baseline variance is substantial;
wide after-change maximum is higher than before. Sequential-run differences alone
do not establish a reliable general speedup or cold-cache/drive-scan performance.

## Same-fixture alternating confirmation

A second comparison loaded the committed `scan_folders` function from
`1446ffed93e8af38b573d82390bed79b225ca952:core/scanner.py` using read-only
`git show`, selected its function definition with `ast`, and compiled it into
a copy of the current scanner globals. Helpers and dataclasses are unchanged,
so both implementations used the same types, dependencies, and execution context.
This did not check out or overwrite the working scanner, or affect backend
selection. Only generated temporary fixtures were passed to either function.

For each layout, both functions received the exact same 10,000-file fixture.
Each had one warm-up, then five untraced measurements in alternating order
(before/after, after/before, before/after, after/before, before/after).
Each scan passed manifest validation. Entire `ScanResult` dataclass values were
also equal after replacing only `elapsed_seconds` and `completed_at` with fixed
values. Validation, profiling, setup, and cleanup were outside timed intervals.

Seconds, median / minimum / maximum:

| Layout | Committed scanner | Working scanner | Median reduction |
|---|---|---|---|
| Shallow | 0.669383 / 0.507781 / 0.787671 | 0.452721 / 0.403263 / 0.584649 | 32.4% |
| Deep | 0.559591 / 0.525127 / 0.912890 | 0.388071 / 0.350942 / 0.633614 | 30.7% |
| Wide | 1.650257 / 1.512257 / 1.895582 | 1.523438 / 1.319338 / 2.314890 | 7.7% |

Separate `cProfile` scans on those fixtures counted `relpath` calls:

| Layout | Committed scanner | Working scanner |
|---|---|---|
| Shallow | 10,006 | 6 |
| Deep | 10,026 | 26 |
| Wide | 20,002 | 10,002 |

The measurements support a fixture-specific benefit for shallow/deep file-heavy
directories. Wide has fewer opportunities for reuse, overlapping timing ranges,
and a 22.1% higher observed maximum in the paired run despite its lower median.
Wide performance is inconclusive; a reliable improvement across all layouts is
not established. No correctness regressions or meaningful traced-memory changes
were observed. These samples do not establish a statistically controlled speedup
for other machines, cold caches, real user trees, or full drives.

## Recommendation

Keep this small optimization for review, with no observed correctness differences.
Next, profile remaining recursive-scanner work on controlled fixtures, separating
filesystem metadata costs from Python path/deduplication and aggregation costs.
Review overlapping-root summary semantics as a separate correctness task before
attempting further changes to accounting. Keep NTFS research paused.

Task 5 changes remain uncommitted. Scans read only generated temporary fixtures;
no personal folders, entire drives, elevation, dependencies, or user-file changes
were involved.
