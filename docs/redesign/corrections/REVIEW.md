# Sprint 4 final UI corrections

Implemented and left uncommitted for review. No dependencies installed, commits made, or pushes performed. Existing redesign and audit work was preserved.

## Changes

- Overview: restored a restrained, distinct category palette shared by chart segments, legend dots, Explorer category cells and category choices. Slice angles still use actual byte proportions; tiny categories are not inflated. Largest Files content and card align at the top, independently of the category card height.
- Shared selectors: real Qt combo boxes now paint a visible chevron independently of stylesheet arrow suppression. Existing mouse, popup and keyboard behavior remains. This applies to location, category, units, history, drive and Cleanup selectors. Existing light theme, blue selection, disabled, hover and focus treatments remain.
- Explorer: numeric Minimum size plus visible MB/GB selector replaces minus/input/plus. Empty or zero means Any size; clearing immediately removes the threshold. Positive thresholds are 1 MB through 100,000 GB and must represent whole bytes. Unit changes preserve bytes exactly. Reset restores Any size and MB. Existing search submission, category/location filters, sorting, model-backed rows, tooltips and path actions remain.
- Duplicates: verified-only results hide the repeated Verification column, with full SHA-256 status above the table. Mixed/unverified results retain explicit exception status. Filename stretches; other columns resize interactively. Copies use plain language. Selected group position, correct paths, copy/reveal actions and elapsed time remain visible. The underlying model column schema is retained for existing sort behavior.
- Progress: latest worker progress is rendered at most once per 100 ms burst. Stage, measurable counts, elapsed time and cancellation remain; unknown totals remain indeterminate. Completion, failure, cancellation and reset discard pending refreshes so stale progress cannot overwrite final state. Worker processing and signals are unchanged.
- Cleanup: one outer page scroll contains summary, filters, a useful recommendations table and selected details/actions below. Removed the nested detail-card scroll area. The bounded read-only path list and table retain their own scrolling when needed; wheel events at their edges forward to the page. Selecting details brings the section into view. No cleanup mutation actions were added.

## Files

Correction implementation: `ui/design.py`, `ui/components.py`, `ui/dashboard_page.py`, `ui/explorer_page.py`, `ui/size_input.py`, `ui/duplicates_page.py`, `ui/cleanup_page.py`, `ui/main_window.py`, `ui/history_page.py`.

Tests: `tests/test_final_ui_corrections.py`; `tests/test_ui_redesign.py` updated to exercise the replacement numeric/unit control and plain detail panel, retaining the corresponding filtering and visibility assertions. No tracked pre-redesign tests were changed or removed.

Diagnostics: `benchmarks/duplicate_checkpoint.py`; this directory's render, test and progress-profile scripts, JSON measurements, test log and 24 PNG captures.

The overall working tree also contains prior redesign changes to `ui/activity_panel.py` and `ui/placeholder_page.py`, prior redesign/audit documents and the existing Sprint 3.1 closure report. These were preserved. `git diff HEAD -- core` is empty: scanner, duplicate verification, workers, database/cache schemas and backend selection are unchanged.

## Automated validation

Final run: **252 tests run, 250 passed, 2 skipped, 0 failures, 0 errors**, using `python docs/redesign/corrections/verify_corrections.py`. The two skips are existing symlink-permission/environment cases. See [test-results.txt](test-results.txt). The expected interrupted-cache-write diagnostic comes from the cache failure regression test.

The 10 correction regressions cover chart/legend colors and byte math; Largest Files geometry; combo mouse and Alt+Down interactions and visible arrow pixels; MB/GB filtering, clear/reset and exact unit round trips; invalid inputs; verified-only and mixed duplicate results; selection after sorting; progress coalescing and terminal-state safety; Cleanup structure and wheel forwarding; and restoration of profiling instrumentation after exceptions. Existing scanner, duplicate verification, mutation/cancellation/cache, history and UI tests also pass. `git diff --check` passes.

## Duplicate performance investigation

Only generated fixtures inside owned temporary directories were analyzed. The benchmark accepts no user folder argument. Expected groups, SHA-256 digests, independent physical copies and savings come from fixture creation and are checked for each run. A hard-link alias is included. After warm analysis, an owned file is changed and cache invalidation is checked against updated independent expectations. No personal directories were scanned.

Command: `python -m benchmarks.duplicate_checkpoint --output docs/redesign/corrections/duplicate-profile.json --repetitions 3`.

Cold/warm below means **empty/populated application hash cache**. OS caches were not flushed. These are bounded diagnostic fixtures, not predictions for 59,725 real files. Each timed cold/warm pair is uninstrumented; cProfile and stage/function instrumentation run separately. All timings are seconds.

| Fixture | Cache | Median | Minimum | Maximum |
|---|---|---:|---:|---:|
| Small: 417 paths, 14,856,176 logical bytes | Empty | 1.080715 | 1.030133 | 7.734479 |
| Small | Populated | 0.117989 | 0.116297 | 0.129450 |
| Large: 19 paths, 79,691,776 logical bytes | Empty | 0.189380 | 0.167634 | 0.387600 |
| Large | Populated | 0.008784 | 0.008427 | 0.009924 |

The first small cold outlier is retained; it was not discarded as warmup. Three repetitions and filesystem/cache conditions limit generalization.

Small fixture: 96 three-copy groups of 32 KiB, 96 equal-size sample-dissimilar files, 32 unique-size files and one hard-link alias. Large fixture: six two-copy groups of 4 MiB, six equal-size files sharing beginning/end samples but differing in the middle, and one hard-link alias. The latter explicitly requires full hashing to reject sample collisions.

Separate instrumented stage timings (not the repeated timing rows):

| Stage | Small cold | Small warm | Large cold |
|---|---:|---:|---:|
| Candidate grouping | 0.010597 | 0.008389 | 0.000649 |
| Candidate validation | 0.010854 | 0.007361 | 0.006824 |
| Sampling phase including checks/cache lookup | 0.109436 | 0.124900 | 0.006634 |
| SHA-256 phase including cache persistence | 0.933911 | 0.001047 | 0.135477 |
| Final path validation | 0.009420 | 0.003837 | 0.000632 |

Nested function measurements overlap these stages and must not be added to them:

| Measurement | Small cold | Small warm | Large cold | Large warm |
|---|---:|---:|---:|---:|
| Sample calls | 384 | 384 | 18 | 18 |
| Sample bytes read | 12,582,912 | 12,582,912 | 2,359,296 | 2,359,296 |
| Sample function seconds | 0.021224 | 0.023767 | 0.002401 | 0.002349 |
| Full hashes | 288 | 0 | 18 | 0 |
| Full-hash bytes read | 9,437,184 | 0 | 75,497,472 | 0 |
| Full-hash function seconds | 0.201248 | 0 | 0.088522 | 0 |
| Cache hits / misses | 0 / 384 | 288 / 96 | 0 / 18 | 18 / 0 |
| Cache lookup seconds | 0.024575 | 0.038157 | 0.001145 | 0.001673 |
| Cache stores | 288 | 0 | 18 | 0 |
| Cache store seconds | 0.642234 | 0 | 0.040387 | 0 |

Small cold analysis read 22,020,096 content bytes and produced 96 groups with 6,291,456 bytes savings. Large cold read 77,856,768 bytes and produced six groups with 25,165,824 bytes savings. Savings are not bytes processed. Warm sampling remains intentional cache validation. The hard-link alias does not add another physical-file hash. Small files can be read for both sample and full verification; no additional unexplained full-content pass was found.

After controlled mutation, small-cache hits/misses changed to 287/97, preserving 96 groups but reducing savings to 6,258,688 bytes; large changed to 17/1, five groups and 20,971,520 bytes savings. Changed files were rejected at sampling, without needless new full hashes. All expected results matched.

**Measured bottleneck:** durable per-hash SQLite writes dominate the small cold diagnostic (0.642 s versus 0.201 s hashing). The existing FULL-synchronous transactional cache preserves completed entries through cancellation. Batching requires a separately scoped durability/cancellation design and tests; no cache or verification algorithm was changed here.

**UI overhead:** the engine emitted 198 callbacks in the small diagnostic, including bursts from group transitions. A separate 200-update offscreen burst with Qt event processing applied 200 direct refreshes versus one coalesced refresh. Total dispatch/paint time was 134.612 ms direct and 0.738 ms coalesced; per-dispatch median/min/max was 0.598/0.483/2.100 ms direct and 0.0018/0.0017/0.361 ms coalesced. The final timer wait was measured separately (about 141 ms, including an intentional 140 ms wait). This supports reducing redundant GUI work, not a backend speed claim. See [progress-ui-comparison.json](progress-ui-comparison.json).

**Reported 627-second analysis remains unexplained.** File count, group count and savings cannot establish storage throughput or content bytes hashed. These fixtures establish cache behavior and local costs, not a regression or an acceptable runtime for that dataset. Next investigation should collect stage times, physical candidates, bytes sampled/hashed, cache hits/misses/write times and storage conditions on an explicitly approved fixture. Keep full verification and mutation checks. Investigate cache transaction policy separately before altering it.

## Rendered inspection

Generated 24 offscreen Qt/Fusion captures with installed Segoe UI, including normal **1180 x 760** and minimum **900 x 620** windows. These are actual rendered widgets with synthetic results, not mockups. The 59,725-file / 6,895-group view is synthetic UI data and performs no corresponding filesystem analysis.

Inspected captures: [Overview](03-overview-results.png), [minimum Overview](15-overview-minimum.png), [Explorer GB filter](24-minimum-size-gb.png), [minimum Explorer](09-explorer-minimum.png), [large duplicate list](21-duplicates-large.png), [minimum duplicate list](22-duplicates-large-minimum.png), [minimum Cleanup details](14-cleanup-details-minimum.png), and [Cleanup actions reached by scrolling](18-cleanup-details-actions.png). Inspection caught and corrected a clipped MB label by widening its selector; the final minimum capture confirms both letters and chevron fit.

Confirmed distinct category colors/matching dots, table immediately beneath Largest Files heading, visible selector arrows, four-column verified summary, selected-group details, natural outer Cleanup scrolling and accessible lower actions. At minimum width some Cleanup cells and long paths elide; full values remain available through tooltips/details and resizable columns. Very small chart segments remain proportionally tiny. Minimum windows deliberately require vertical scrolling to lower content. No crashes or freezes occurred in automated interaction/render checks; this does not prove responsiveness under every native workload.

## Native Windows checks still required

- At 100%, 125%, 150% and 200% display scale, check combo popups, fonts, focus visibility, hover/disabled contrast, minimum-size layout and column resizing.
- Tab through filters and actions; open selectors with keyboard, select items, submit search and numeric thresholds with Enter, clear/reset, and inspect error feedback. Automated mouse/Alt+Down checks already pass offscreen.
- Verify wheel/trackpad behavior over the Cleanup table and path list, especially at both scroll edges; open/close details and reach copy/reveal actions.
- On an explicitly chosen nonpersonal fixture, exercise native folder dialogs, clipboard and Show in Windows Explorer. These external/native integrations were not invoked during this pass.
- Check ongoing analysis, stage changes, elapsed time, cancel, immediate completion and window closure under native event delivery. Synthetic timer tests cover terminal-state safety but cannot establish all real-device responsiveness.
- Check long Unicode/adversarial filenames, high contrast and assistive technology. Offscreen Fusion inspection is not native Windows theme or accessibility certification.

The application remains read-only. No user files were deleted, moved or renamed, no schema changed, and no unsafe shell execution was introduced. Ready for manual review; no commit or push.
