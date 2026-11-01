# Task 4D: experimental parity and feasibility checkpoint

`experimental_comparison.py` is a test/benchmark harness, not a production scanner.
It only creates owned isolated temporary fixtures; there is no existing-folder or
`--root` option. It never enumerates a volume, opens raw-volume handles, requests
elevation, changes privileges, or changes production scanner selection.

```powershell
python -m benchmarks.experimental_comparison --counts 100 --repetitions 5
```

Windows is required for actual fixture metadata queries. V2/V3 are selected with
`--versions 2 3`; `--structures shallow deep wide` uses the existing benchmark
layouts. Each generated scenario adds one known nonempty hard-link path with a
different extension. Reported file count is therefore the requested count plus one.
Native hard-link creation must be available; a failure stops the CLI explicitly.
Fixtures and all mutations in tests stay within owned temporary directories.

## What is compared

The fixture writer's paths, categories, logical sizes, and complete directory set
are independent expectations. Setup also captures native metadata and checks its
identities/link counts against fixture `stat` results. Allocation/tag fields come
from the metadata provider and do not independently validate that provider.

The harness encodes synthetic enumeration pages, parses them, enriches allowlisted
fixture paths with real native metadata queries, and reconciles using captured
metadata. Successful comparisons require agreement with the unchanged recursive
scanner on every file row, total logical bytes, categories and largest category
files, hard-link accounting, immediate subfolder summaries/counts, largest files,
requested/accepted roots, and zero recursive incomplete-coverage counters. Additional
allowlisted `stat` checks validate identities and link counts, and the manifest
validates all empty directories (not just the displayed immediate summaries).

`ScanResult` is unchanged. It contains no file identities or complete empty-directory
inventory; supplemental checks are labeled fixture validation, not scanner fields.
Timing/timestamps intentionally differ. No experimental `ScanResult` is fabricated.

**Partial-coverage parity is not implemented.** Reconciliation either certifies its
complete fixture oracle or raises. It does not expose inaccessible/skipped counters.
Controlled failures test that the recursive scanner produces its existing coverage
counts while the experiment aborts without returning a successful partial result.
This is a documented integration gap, not a passing claim of partial-coverage parity.
Rejected missing/reparse roots are tested with strict and non-strict recursive modes.

## Timing boundaries

Each scenario has one warm-up and configurable repeated untraced measurements,
reporting median/minimum/maximum milliseconds. Pipeline/reference execution order
alternates. OS caches are not flushed; fixture setup and warm-up favor warm caches.

| Metric | Included |
|---|---|
| `synthetic_parse` | Parse one already generated enumeration byte page. |
| `native_fixture_metadata` | Sort oracle entries into parent-first order; open, query, validate identity, and close each allowlisted path. |
| `reconcile_captured_metadata` | Graph/path/oracle validation and accounting, using replayed snapshots with no native queries. |
| `experimental_total` | Parsing + enrichment + replay preparation + reconciliation and stage overhead. |
| `recursive_scan` | Existing `scan_folder` execution on the same fixture. |

Record generation, metadata-oracle capture, fixture creation, final comparison, and
report formatting are excluded. The replay adapter avoids counting real metadata
queries twice. A test confirms no native query occurs during reconciliation.
An active `tracemalloc` session is refused to avoid distorting timing.

These measurements **are not live NTFS scanning speed**. USN discovery, volume-wide
parent inventory construction, discovering missing hard-link names, permission
parity, mutation reconciliation, and any elevation overhead are absent. The harness
also performs fixture-only allowlist/ancestor/oracle checks, so its overhead cannot
be extrapolated directly to a proposed production scanner. No process memory or
allocation measurement is claimed by this timing-only harness; use the existing
recursive benchmark for its separately traced Python allocation measurements.

## Mutation and cancellation tests

The integration suite covers file disappearance, directory rename, file replacement,
hard-link addition/removal before enrichment and after metadata capture, and mocked
reparse substitution/access denial. It tests malformed/incomplete/conflicting record
pages and cancellation at every stage boundary, during native queries and replay,
and while recursive scanning. All errors propagate; no partial pipeline result is
returned. Native handle sets must be empty on normal completion and failure.

Parsing one byte page and synchronous metadata calls cannot be interrupted mid-call;
cancellation is observed on return. No snapshot is taken. Final stat checks catch
additional mutations but cannot guarantee detection of changes after the last check,
transient changes that were reverted, or hostile ancestor substitution races.
ACL/reparse failure scenarios are deterministic mocks; no ACL modification or
administrator-dependent symlink creation is required by the new tests.

## Feasibility assessment

Measured checkpoint run on 2026-11-01, Windows 11 build 26300, Python 3.14.7:
`python -m benchmarks.experimental_comparison --counts 100 --structures shallow --repetitions 5`.
Each format used 101 file paths, 108 total entries, 4,951 logical bytes, six non-root
directories, and one additional hard-link path. All repetitions passed comparison.
These are milliseconds, median/minimum/maximum, rounded to three decimal places:

| Stage | V2 | V3 |
|---|---|---|
| Synthetic parsing | 0.294 / 0.286 / 0.308 | 0.425 / 0.379 / 1.096 |
| Native fixture metadata | 26.371 / 22.341 / 28.722 | 44.106 / 31.267 / 63.765 |
| Reconciliation of captured metadata | 9.106 / 8.348 / 11.398 | 11.989 / 9.971 / 16.345 |
| Total experimental processing | 35.099 / 31.812 / 39.648 | 59.982 / 41.751 / 81.314 |
| Recursive scanning | 6.540 / 5.662 / 7.675 | 8.177 / 6.169 / 19.727 |

The focused integration tests finished before this run. The extra fixture-validation work makes
these measurements unsuitable for predicting a finished NTFS backend's speed, but
they establish no current speed advantage. Summed stage medians need not equal the
median total. Native query/validation costs dominate the measured experimental path.

| Risk | Status at this checkpoint |
|---|---|
| Validating supported synthetic V2/V3 records | Addressed for the documented input subset; real enumeration pages remain untested. |
| Logical accounting and pathname-specific categories | Verified against controlled manifests and recursive results. |
| Native handle ownership/cleanup | Verified for controlled success/error/cancellation paths; failed OS close remains explicit. |
| Cooperative cancellation | Partially addressed; blocked native calls and whole-page parsing remain non-interruptible. |
| Administrator/standard-user operation | Unresolved for live USN enumeration. Microsoft documents administrator privileges for change-journal operations. |
| Volume-wide discovery | Unresolved; filtering records to a folder does not make enumeration folder-scoped. |
| Directory-access and coverage parity | Unresolved; metadata access and manifest accessibility do not reproduce directory enumeration semantics. |
| Hard-link completeness | Unresolved without the independent fixture oracle/outside-count declarations. |
| Snapshot/mutation races | Partially addressed by rejection/final checks; no consistent snapshot guarantee. |
| End-to-end production performance | Unresolved; only synthetic processing and bounded native metadata costs are measured. |
| Maintenance | Significant remaining work: record versions, identity formats, Unicode casing, permissions, races, Windows API lifecycle, and coverage semantics. |

Recommendation: **prioritize measured recursive-scanner optimization**, keeping NTFS
research isolated. These tests justify retaining the experimental components, but
do not yet justify production integration or a live-volume experiment. A later live
experiment needs a separate approval, disposable dedicated NTFS test-volume plan,
explicit privilege policy, and access/hard-link completeness acceptance criteria.

Official references:

- [Administrator requirements for change journals](https://learn.microsoft.com/en-us/windows/win32/fileio/using-the-change-journal-identifier)
- [Volume-scoped USN enumeration](https://learn.microsoft.com/en-us/windows/win32/api/winioctl/ni-winioctl-fsctl_enum_usn_data)
- [Cancellation completion requirements](https://learn.microsoft.com/en-us/windows/win32/api/ioapiset/nf-ioapiset-cancelioex)

Focused verification: `python -m unittest discover -s tests -p test_experimental_comparison.py -v`.
Task 4C was already committed locally as
`60b37fc89645fc37381f24229e9bb7302882fa27`, with exactly three files:
`core/experimental/reconciliation.py`, `core/experimental/RECONCILIATION.md`,
and `tests/test_reconciliation.py`. Review confirmed all-or-nothing reconstruction,
identity validation, cooperative cancellation, and fixture-adapter-only access.
Its focused reconciliation suite passed all 31 tests on this checkpoint run.
The Task 4D suite passes 19 tests, including mutations after capture and before
final comparison. Final full-suite verification ran 224 tests: 222 passed,
2 skipped, zero failures/errors, using the existing Qt packages as documented in
`benchmarks/README.md`. A plain system-interpreter discovery initially reported
five UI import errors because PySide6 was absent from that interpreter's path;
the documented package-path workaround resolved them without installing anything.
Task 4D files remain uncommitted for review; nothing was pushed.
The project virtual-environment launcher remains unusable; full-suite runs use the
previously documented working system interpreter with existing PySide6 packages.
No dependency installation or environment recreation is required.
