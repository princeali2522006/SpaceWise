# Sprint 5 performance and responsiveness corrections

The subsequent [final UX/navigation report](../final-ux/REVIEW.md) records press-time sidebar activation and the newer progressive-disclosure Insights layout.

Implemented and left uncommitted for native Windows review. No push, dependency installation, schema migration or destructive file capability was introduced.

## Confirmed causes

1. Duplicate result installation performed a synchronous Qt proxy sort on the GUI thread. The original model formatted every cell, filename and digest tooltip even for requests for one sort key or an unsupported role. Qt repeatedly crossed into Python for comparisons and index validation. The default hidden Verification column had identical keys for all verified groups, making its comparison pass unnecessary. Initial measurements for 6,895 groups were 615.642 ms median, 571.695–653.066 ms. An intermediate cProfile run still recorded 41,894 comparisons and roughly 83,000 calls each to rowCount/columnCount before eliminating the comparator pass. Profile timings are instrumented and are not mixed with the benchmark rows below.
2. Insights unconditionally cancelled, cleared and regenerated for equivalent contexts. Three identical context submissions started three jobs. A burst of 30 refresh requests started two jobs. New wrapper objects for the same immutable evidence were treated as new work.
3. Every completed History listing called Insights refresh, including unchanged lists. This cleared the page and could coincide with scrolling. Scrolling alone started **zero jobs** in both the baseline and corrected controlled test; a direct scroll-to-refresh cause was not reproduced. The unconditional invalidation is confirmed; attributing the user's exact native sequence to it remains an inference.
4. Every refresh removed the completed presentation and rebuilt cards. Full-path text editors and technical evidence occupied the primary view. Background processing was already off the GUI thread, but result presentation, model sorting and widget construction were GUI-thread work.
5. Duplicate painting was coalesced at the receiving page, but forced engine progress reports could still enqueue many Qt signals before that coalescing occurred. A controlled 10,000-callback burst demonstrates the unnecessary queue traffic. This does not establish how many callbacks occurred during the user's real analysis.

The sidebar handler itself was fast in controlled tests and did not reconstruct pages or execute SQL. Its isolated timing did not establish a navigation bottleneck. Long GUI callbacks elsewhere can delay handling or painting a sidebar click even when that handler is inexpensive.

## Implementation

### Navigation and duplicate results

Pages remain persistent. Navigation updates the checked button from the actual stacked page, and repeated History clicks cannot queue another initial listing while a history worker exists. A bounded, in-memory monotonic navigation timing buffer records handler durations without paths or telemetry.

Duplicate results remain model/view based. The source model caches immutable sort keys once. A small flat `QAbstractProxyModel` maintains a sorted row permutation and inverse lookup instead of asking Qt to compare rows through thousands of Python model callbacks. Sorting uses the same keys and directions; mixed verified/unverified results, original source group numbers, selection, full-path actions and tooltips remain intact. Persistent indexes are remapped on sort. Queued selection restoration yields to a newer user selection. Redisplaying the same completed immutable result does not reset the table or clear its selection.

The duplicate worker now emits progress at most once per 100 ms, with the latest pending progress delivered before completion. This limits cross-thread queue traffic, in addition to the existing GUI refresh timer. Terminal completion/failure/cancellation remain immediate; backend verification, counters, sampling, hashing, cache transactions and cancellation checks are unchanged. Brief stages may be coalesced, and progress can lag by the worker and GUI refresh intervals.

### Insights refresh and lifecycle

- Context identity includes the scan, source analysis/recommendation identity, evidence state/scope, history path and historical-view state. Equivalent wrappers do not invalidate it; no full file-tuple equality comparison is needed.
- A 75 ms single-shot timer coalesces queued requests. Equivalent active work is joined; there is only one active worker. Different contexts cancel stale work and retain a single pending request.
- Completed cards remain visible for same-scan background refreshes, with a small refresh message and Cancel refresh action. A different scan clears the previous findings to avoid presenting them as evidence for the new location.
- History listings invalidate Insights only when the record metadata changes. Analysis-only changes reuse the loaded comparison baseline instead of querying SQLite again. Explicit refresh may reload history.
- Up to three immutable reports are cached for comparison selection. Cached reports do not retain three full historical inventories; only the loaded history evidence/current presentation retain the necessary baseline reference.
- Equal findings keep their existing card widgets. Changed findings preserve expanded evidence sections by stable identifier where possible. Scroll position is captured at delivery, restored after layout and clamped if content becomes shorter.
- All worker deliveries use explicit queued connections and Qt slots. Widget presentation asserts GUI-thread affinity. Generations reject stale deliveries, including after cancellation. Pending timers and active workers are cancelled and drained on closure.
- A failed or cancelled refresh preserves the previous completed report with an explicit status; it never presents partial new findings as complete.

### Readability

Visible timestamps use the existing human-readable date/time formatter; precise ISO values remain unchanged in the data. Cards separate title, priority/evidence, explanation, measured impact and review action. Technical evidence and complete read-only paths are available through Show evidence and paths. Important uncertainty and the distinction between logical bytes and estimated savings remain visible. Comparison measurements and compatibility checks are unchanged; full table values remain accessible through tooltips and column resizing.

## Measurements

All measurements use generated metadata, offscreen Qt/Fusion and installed fonts. There are no filesystem scans or hashes in these UI benchmarks. Times include dispatch and Qt event processing, not native Windows input-to-display latency. Three repetitions are summarized as **median [minimum, maximum]**, in milliseconds. Runs showed host-load variation; earlier diagnostic JSON is retained, including outliers.

The final duplicate comparison instantiates the unchanged duplicate model/page classes from local commit `0af88c9` using the benchmark's `--baseline-duplicates` option, then compares them with the corrected implementation. The remaining application code is current in that reconstructed run; its Insights metrics are not a before-fix Insights baseline.

| Operation, 6,895 groups | Previous duplicate implementation | Corrected implementation |
|---|---:|---:|
| Fresh result installation | 789.593 [624.539, 969.462] | 12.459 [12.415, 13.393] |
| Reuse the completed result | 619.243 [585.612, 682.501] | 0.009 [0.006, 3.849] |
| Alternating size sort direction | 456.431 [453.884, 471.678] | 7.627 [7.220, 8.644] |

Sources: [before-fresh-duplicates-final.json](before-fresh-duplicates-final.json), [after-final.json](after-final.json). Command: `python benchmarks/ui_responsiveness.py --baseline-duplicates --output <baseline.json>` and the same command without the baseline option for the corrected run. The baseline executes trusted local repository classes, not untrusted file metadata or shell command text.

For Insights/navigation, the actual pre-edit snapshot is [before.json](before.json):

| Observation | Before | Corrected final run |
|---|---:|---:|
| Three equivalent context submissions: jobs | 3 | 1 |
| Thirty rapid refresh requests: jobs | 2 | 1 |
| Repeated scrolling: jobs | 0 | 0 |
| Five sidebar transitions, ms | 4.072 [3.862, 7.155] | 4.020 [3.608, 7.234] |
| Forced clear/rebuild/presentation, ms | 19.711 [19.610, 40.408] | 39.320 [21.084, 43.293] |

There is **no demonstrated isolated sidebar speed improvement**. Forced reconstruction is slower in the final small-fixture measurement; the fix is to avoid it on equivalent updates and keep completed content usable. An identical report presentation in the corrected run measured 0.174 [0.075, 0.443] ms without rebuilding the cards. Three context submissions took 114.027 ms before and 138.009 ms after; the deliberate debounce adds latency on trivial jobs while reducing redundant work. These numbers do not justify claiming faster insight computation or faster end-to-end duplicate analysis. No engine algorithm was changed.

Worker history/generation durations and GUI presentation durations use monotonic timers and bounded buffers. They are diagnostic data only and are not written to logs containing user paths.

## Validation

Final complete suite: **310 run, 308 passed, 2 skipped, zero failures/errors**. Command: `python docs/redesign/responsiveness/verify_responsiveness.py`; [full log](test-results.txt). Skips are the existing environment-dependent symlink cases. The expected interrupted-cache-write diagnostic belongs to an existing cache failure test.

Sixteen new regressions cover scrolling/visibility/navigation without work, equivalent evidence wrappers, refresh bursts and joining active work, unchanged versus changed History notifications, history reuse/invalidation, stale delivery, GUI-thread affinity, cancellation before launch, large duplicate sets and no sort-time formatting, navigation during progress, expandable literal paths/readable dates, newer selection winning over queued restore, every sort key/direction and inverse mapping, bounded worker signals and unchanged cancellation delivery. Existing lifecycle/closure, comparison, read-only, scanner, duplicate/hard-link/cache and history tests pass.

Two existing assertions were updated for explicitly requested behavior: visible dates are human-readable while internal dates remain exact; a failed refresh now preserves the previous report and card identity with failure feedback. No test was removed to obtain a pass.

The application remains read-only. Existing `core/scanner.py`, `scanner_backends.py`, `categorizer.py`, `duplicates.py`, `recommendations.py` and `history.py` are unchanged relative to the start of this correction task. SQLite schema, cache policy, comparison semantics and file operations are unchanged. `ui/worker.py` changes only progress delivery for DuplicateWorker. New strings use the existing plain-text labels/read-only text controls and safe tooltip delegate. No network, telemetry, elevation, shell-based path execution or file-changing action was added. Tests use synthetic data and temporary application-owned databases only.

## Screenshots

Generated 13 captures at scale 1 and 13 at scale 1.5, with normal 1180 x 760 and minimum 900 x 620 logical windows. Inspected [compact results](03-results.png), [refresh retaining content](11-refresh-keeps-results.png), [expanded evidence](10-evidence-expanded.png), and [minimum duplicate results](13-duplicates-large-minimum.png), plus representative comparison and high-DPI layouts. Capture notes record page overflow. These are actual offscreen Qt widgets, not native Windows responsiveness verification.

## Files changed in this correction pass

- `ui/insights_page.py`: identity/caching/coalescing, stable refresh presentation, Qt slots, evidence hierarchy and readable dates.
- `ui/insights_worker.py`: optional history reuse and phase timings.
- `ui/main_window.py`: navigation timing/highlight consistency, duplicate initial-history-load prevention and conditional history invalidation.
- `ui/duplicates_page.py`: efficient role handling, cached keys, flat sorting proxy, result reuse and stable selection.
- `ui/worker.py`: bounded duplicate progress signal delivery.
- `tests/test_insights_ui.py`: revised presentation/refresh expectations; `tests/test_ui_responsiveness.py`: new regression coverage.
- `benchmarks/ui_responsiveness.py`, this directory's renderer/verifier, JSON timings, log and screenshots; the initial Sprint 5 report links to this correction report.

Pre-existing uncommitted Sprint 5 engine/history/README/tests and artifacts were preserved. No commit or push was performed during this correction task.

## Remaining limits and native Windows retest

Offscreen measurements do not reproduce the user's full native workload, storage device, accessibility stack or DPI transitions. They establish the identified GUI costs and refresh invariants, not guaranteed latency. Very large inventories still use O(N) metadata memory; larger row permutations and Qt painting can take longer. Pure Python background work shares the GIL. Initial report creation and genuinely changed findings still require a bounded GUI update. The reported original 627-second analysis remains a separate backend-performance investigation.

On an explicitly selected fixture:

1. Rapidly switch between all sidebar pages before, during and after duplicate analysis. Confirm the checked page and displayed page stay aligned, with no delayed History reload loop.
2. Scroll Insights repeatedly with wheel and trackpad, including page edges; switch away/back. It must not regenerate or display a loading screen without a real data change.
3. Trigger repeated refreshes; continue scrolling while one refresh runs. Previous findings should remain visible with a refresh message and cancellation action. Confirm completion preserves scroll position where content still fits.
4. Complete and cancel duplicate analyses, including a large result set. Sort every column in both directions, select another group immediately after sorting, and verify its group number, paths, tooltips and Copy/Show actions.
5. Refresh an unchanged History listing, then create/remove a fixture history record. Only changed history should invalidate Insights. Select an earlier snapshot and verify measurements/open-history actions still work.
6. Expand/collapse evidence, inspect complete long/adversarial paths and readable dates, resize repeatedly, and check 100/125/150/200% scaling and mixed-monitor DPI.
7. Cancel before worker launch and during work; close during refresh/analysis. Confirm clean shutdown, explicit cancellation and no stale result replacement.

Ready for this manual review. Native responsiveness has not been claimed as verified.
