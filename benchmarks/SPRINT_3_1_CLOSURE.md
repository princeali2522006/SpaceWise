# Sprint 3.1 closure and overlapping-root assessment

Assessment date: 2026-11-01. Production code was not modified during this
assessment. Sprint 4 has not been implemented. No push was performed.

## Task 5 commit and verification

Commit: `3838f663c907978b7f932eb8b54c548a5e0658e8`

Message: `perf(scanner): reduce repeated subfolder calculations`

The reviewed commit contains exactly:

- `core/scanner.py`
- `tests/test_scanner.py`
- `benchmarks/RECURSIVE_OPTIMIZATION.md`

Focused scanner-related discovery (`test_scan*.py`): 52 tests run, 50 passed,
2 skipped. Full discovery after commit: 226 run, 224 passed, 2 skipped, zero
failures/errors. Both used the already installed PySide6 packages through the
documented package-path workaround; no dependencies were installed.

The optimization's prior same-fixture alternating measurements showed median
reductions of 32.4% shallow and 30.7% deep. Wide results remain inconclusive:
median decreased 7.7%, but maximum increased 22.1%, with overlapping ranges.
Peak traced Python memory was effectively unchanged. These were warm-cache
10,000-file fixture measurements, not full-drive or general performance claims.
See `RECURSIVE_OPTIMIZATION.md` for exact ranges and methodology. No performance
benchmarks were rerun for closure; these are Task 5 measurements.

## Contract and conclusion

README describes totals as logical bytes per distinct scanned path and says
overlapping locations are deduplicated. The scanner docstring also promises
deduplicated paths and summaries. The dashboard describes immediate-subfolder
sizes as including their recursive contents.

**A pre-existing immediate-subfolder summary defect is confirmed.** A nonempty
child can be reported as zero bytes/zero files when its root is scanned before
its parent. This contradicts the recursive-content description, even though
the existing regression test deliberately preserves this behavior during the
performance-only Task 5 change. Passing that regression test does not establish
correct overlapping-root summaries.

The precise summary inventory for multiple overlapping accepted roots is not
fully specified: should redundant descendant roots contribute their own rows,
or should only effective outermost roots contribute rows? That policy needs to
be explicit. Under either policy, a displayed nonempty child summary should not
be zero solely because root input order changed.

## Controlled assessment

All objects were created inside owned `TemporaryDirectory` fixtures and removed
by their context managers. Expected paths, byte sizes, categories and hard-link
identity groups were declared by the fixture writer, independently of scanner
output and application categorization. No live volumes or personal folders were
scanned, and no elevation or raw-volume access was used.

The main fixture used these file paths (sizes in bytes):

| Relative path | Size | Expected category | Identity group |
|---|---:|---|---|
| `tree/root.txt` | 1 | Documents | A |
| `tree/Documents/direct.txt` | 2 | Documents | B |
| `tree/Documents/nested/deep.mp4` | 3 | Videos | C |
| `tree/link.bin` | 3 | Other | C |
| `tree-other/root.bin` | 4 | Other | D |
| `tree-other/shared/value.txt` | 5 | Documents | E |
| `tree-other/shared/link.jpg` | 3 | Images | C |

There were also empty directories `tree/empty` and `tree/Documents/empty`, and
one extra hard link to C outside every requested root. This checked that an
outside-scope link does not increase accepted hard-link path accounting.
`tree-other` deliberately shares a textual prefix with `tree` while remaining
disjoint.

All 24 permutations of `(tree, tree/Documents, tree/Documents/nested,
tree-other)` were checked. Seven additional cases covered parent-first and
child-first overlap, both disjoint-root orders, a duplicate/dot root spelling,
child-only, and single-root scanning: **31 cases total**.

| Field | Assessment |
|---|---|
| Distinct file paths and counts | Correct in all 31 cases. |
| Total logical bytes | Correct in all 31 cases. |
| Category byte totals and file counts | Correct in all 31 cases, including differently categorized hard-link names. |
| Additional hard-link paths | Correct in all 31 cases; based on accepted paths per identity, excluding the outside link. |
| Coverage counters | All zero as independently expected for these accessible, plain fixtures. |
| Disjoint/single-root summaries | Correct in all tested cases; same-named subfolders stayed separate. |
| Overlapping-root summaries | Order dependent and can undercount a displayed nonempty folder. |

With all roots included, independent totals are seven files, 21 logical bytes,
two additional hard-link paths; categories are Documents 8 bytes/3 files,
Videos 3/1, Other 7/2, Images 3/1. These agree for all 24 permutations.

For summary inventory comparison only, the assessment used the union of the
immediate child directories of every accepted root, deduplicated by absolute
path. Each row should contain all accepted file paths beneath that directory;
empty rows remain present. All 26 overlapping cases disagreed with that oracle
through missing rows and/or undercounting. The other five cases matched.
The missing-row classification depends on the inventory policy described above;
the displayed zero-byte nonempty child is the unambiguous defect.

## Minimal reproduction

Run from the repository root with the existing Python interpreter:

```python
from pathlib import Path
from tempfile import TemporaryDirectory
from core.scanner import scan_folders

with TemporaryDirectory(prefix="spacewise-overlap-repro-") as temporary:
    parent = Path(temporary)
    child = parent / "child"
    (child / "nested").mkdir(parents=True)
    (child / "nested" / "a.txt").write_bytes(b"abc")
    result = scan_folders((child, parent), scan_scope="Scan My Files")
    print(result.total_size, len(result.files))
    print([(row.name, row.size, row.file_count) for row in result.subfolders])
```

Observed: total 3 bytes, one file; summaries `nested: 3 bytes/1 file` and
`child: 0 bytes/0 files`. Independent expected recursive contents of `child`
are 3 bytes/1 file. Reversing root order reports `child: 3 bytes/1 file` and
omits `nested` entirely.

The same child-first reproduction was executed against both current production
code and the pre-Task-5 `scan_folders` function from commit
`1446ffed93e8af38b573d82390bed79b225ca952`, loaded read-only via `git show` and
compiled into a copy of scanner globals with its unchanged helpers/types. Both
returned the same erroneous child summary. No checkout or production edit was
needed.

## Cause and recommended Sprint 4 fix

`seen_directories` is shared across roots. After scanning the child, the parent
walk registers a child summary with zero counters, then skips that already
visited directory. No earlier file contributions are replayed into the parent's
summary. Conversely, parent-first traversal prevents discovery of immediate
summary rows relative to a subsequently requested child root.

Prioritize a narrowly scoped summary-aggregation correction:

1. Define an order-independent inventory policy. Recommended: immediate child
   directories of all accepted roots, deduplicated by absolute path, with each
   row describing its recursive accepted contents. Overlapping summary rows
   are not additive; global totals still count each path only once.
2. Separate summary accounting from first-visit traversal ownership. Use the
   deduplicated accepted file rows and discovered directory inventory to build
   the summary rows, preserving empty/inaccessible directory representation.
3. Preserve requested/accepted root reporting, global file/category totals,
   hard-link semantics, coverage, progress, cancellation, and backend selection.
   Avoid extra filesystem traversal solely for summaries.
4. Replace the order-dependent regression expectation with independent expected
   rows; test every root order, three nested roots, disjoint same-named folders,
   empty directories, hard links, and inaccessible ancestors. Rebenchmark the
   aggregation change on all three controlled layouts.

Do not merely sort or discard descendant roots: explicit descendant roots may
remain accessible when enumeration through an ancestor fails. That access case
must be covered before implementing root coalescing.

Remaining limitations: no point-in-time snapshot for live mutations; two native
symlink tests remain skipped in this environment (mocked reparse tests pass);
memory remains proportional to retained entries; wide-layout performance is
unresolved; NTFS research remains paused. This assessment does not prove behavior
under all access-denial, alias, or concurrent-mutation conditions.

Only this closure report is left uncommitted for review. No Sprint 4 code was
implemented, and nothing was pushed.
