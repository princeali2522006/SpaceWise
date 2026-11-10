# SpaceWise Sprint 4 — implemented UI/UX redesign

Review date: 10 November 2026. Baseline commit: `3838f663c907978b7f932eb8b54c548a5e0658e8`.
Implementation is uncommitted and ready for review/manual testing. Nothing was pushed.

## Completed work

All five functional screens now share the requested neutral canvas, white surfaces,
blue accent, Segoe UI hierarchy, compact controls, consistent table density, and
plain-text feedback. Existing scan modes, category drilldown, duplicate verification,
cleanup review, history reopening/rescanning/removal, cancellation and saved-scan
restrictions remain available. The existing Settings placeholder is retained as
a sixth destination; no functioning feature was replaced by a placeholder.

`main.py`, all `core/` files, worker implementations, dependencies and database
schemas are unchanged. The known overlapping-root subfolder-summary defect is
not addressed by this UI sprint; the redesign continues to display scanner data.

### Shared components

- `ui/design.py`: centralized colors, spacing/row-height constants and one shared
  stylesheet. Text/metric/section roles, surfaces, fields, buttons, navigation,
  menus, tables, focus, selected/hover/disabled states and progress use this system.
- `ui/components.py`: shared PageHeader and page layouts; scroll fallback for
  dense states; consistent table configuration and short-list sizing; local
  painted navigation icons; eliding category buttons; PlainLabel, escaped
  tooltips, safe item delegate and plain-text MessageBox wrappers.
- `ui/size_input.py`: shared exact MB/GB formatting/parsing. Bounds and whole-byte
  conversion match the prior Cleanup behavior; pathological input length is
  bounded. No floating-point approximation is used to parse threshold bytes.
- `ActivityPanel`: wrapped details, consistent spacing, retained cancel lifecycle
  and elapsed timer. DuplicateProgress's elapsed value is displayed with its
  counters, without a second competing elapsed label.

The stylesheet's duplicated header/item-padding declarations were removed. Painted
category colors are now blue plus neutral tones, with dark readable legend text;
category names, percentages, sizes, counts and tooltips remain available.
Disabled text was strengthened to `#596577` (calculated contrast 5.18:1 on the
disabled surface and 4.68:1 on disabled primary buttons). Selected navigation text
uses the darker accent tint; the requested primary accent remains `#4865D9`.

## Screen changes

| Screen | Delivered behavior/presentation |
|---|---|
| Shell/navigation | Dashboard is labeled Overview. A narrower clean sidebar uses one painted line-icon set, checked-state tint and visible focus. Alt+1 through Alt+6 navigate; existing click/navigation wiring remains. The saved-scan banner wraps rather than silently losing long scope text. Stale Sprint 3 footer was replaced by a read-only description. |
| Overview | Shared header, restrained primary Scan My Files action, preserved folder/drive actions, compact metrics, neutral category text, and responsive result cards. Category/largest-file cards sit side by side when there is room and stack at minimum size. Blank category-detail controls stay hidden until selection. Tables remain bounded top-file/subfolder views with numeric sorting, tooltips and outer-page scrolling. Windows drive capacity remains separate from logical scanned bytes and coverage notes. |
| Explorer | Header no longer competes with filters. Search, labeled category/location controls, active filters and persistent visible/total counts are explicit. Reset clears query/category/location/size/folder filters. Search still matches filenames only; Enter confirms the count, including when a background result is pending. Tooltips explain Personal files as Windows known-user-folder paths among scanned results. |
| Explorer size/path controls | New optional logical minimum-size filter defaults to Any size. Enabled thresholds support 1 MB through 100,000 GB and exact fractional MB/GB input; plus/minus and direct entry are available. Added explicit copy/reveal buttons, Copy full path and Filter to containing folder context actions. Original Show in Windows Explorer remains the first context action. Double-click reveals the location, never executes the file. Folder filtering means files directly in that containing folder and is cleared by Reset. |
| Duplicates | Purposeful results/path master-detail remains, with coherent whole-row selection and explicit selected filename/group. Short result/path lists are compact while large lists remain model-backed. Detailed analysis counters are behind a disclosure control; failures/cancellation expand the explanation. Completed timing remains visible. Selected groups show distinct copy count, path count, logical path bytes and potential savings separately. Containing-folder column is hidden by default but can be restored through the path-header context menu; full paths/tooltips and copy/reveal remain. |
| Duplicate running state | Stage, wrapped counters, elapsed worker time and Cancel remain visible. Stale result/detail panes are hidden while analysis runs. Busy, incomplete, unverified, no-candidate, failed, cancelled and historical states remain distinct. |
| Cleanup | Compact metrics, clearer installer-age/size labels and step tooltips, local candidate re-filtering, more recommendation rows, and collapsible selected details. Empty details no longer dominate an unscanned page. Full paths and read-only copy/reveal actions remain available; expanded details can scroll at minimum size. Review-only large files/installers are never presented as guaranteed duplicate savings. |
| History | Shared header/margins, clear Open Scan primary action, secondary rescan/remove actions, wrapping metadata, search clear control and consistent dynamic-card cursors. Existing 50-record display batches, integrity warnings, safe removal confirmation, load cancellation and saved/fresh transitions remain. |
| Settings | Existing placeholder restyled consistently; no unapproved preferences were invented. |

### Related UI correctness/lifecycle fixes

- Explorer invalidates pending filters when results are cleared and requests
  cancellation when closed, preventing stale rows from being published to an
  empty model. Pending Enter confirmation now appears when its result arrives.
- Cleanup's deferred column-resize callbacks have QObject context, so they do not
  call a deleted C++ table object.
- Cleanup's age/byte-threshold signal carries the byte value as a Python object;
  the previous 32-bit Qt int signal overflowed for multi-GB thresholds. A new test
  verifies delivery of the supported 100,000 GB maximum without truncation.
- Overview responds to the viewport's final resize geometry, not only the earlier
  page resize, so its narrow layout really stacks cards after resizing.

## Visual review

The existing pre-redesign captures are preserved under `docs/audits/sprint4-ui/`.
The current renderer creates **20 controlled states at 100% and 20 at 150% Qt
scale**, with 1180×760 default and 900×620 minimum logical window sizes. Synthetic
in-memory scan/duplicate/cleanup/History results are used; the displayed paths and
statistics are fabricated. Fonts are existing Windows Segoe UI files registered
only in the offscreen process, not installed or bundled.

| Screen/state | Before | After |
|---|---|---|
| Overview | [Before](../../audits/sprint4-ui/03-overview-results.png) | [After](03-overview-results.png) |
| Explorer | [Before](../../audits/sprint4-ui/04-explorer-results.png) | [After](04-explorer-results.png) |
| Duplicates | [Before](../../audits/sprint4-ui/05-duplicates-results.png) | [After](05-duplicates-results.png), [selected verified group](19-verified-group-selected.png) |
| Cleanup | [Before](../../audits/sprint4-ui/06-cleanup-results.png) | [After](06-cleanup-results.png), [expanded details](13-cleanup-details.png) |
| History | [Before](../../audits/sprint4-ui/07-history-results.png) | [After](07-history-results.png) |
| Minimum Explorer | [Before](../../audits/sprint4-ui/09-explorer-minimum.png) | [After](09-explorer-minimum.png) |
| Minimum Cleanup | [Before](../../audits/sprint4-ui/10-cleanup-minimum.png) | [After](10-cleanup-minimum.png), [scroll to path actions](18-cleanup-details-actions.png) |
| Minimum duplicate progress | [Before](../../audits/sprint4-ui/11-duplicates-progress-minimum.png) | [After](11-duplicates-progress-minimum.png) |

Additional captures include no scan, saved context, no matching files, minimum
Overview/History/completed duplicates, and Settings. `render-notes.json` and
`dpi150/render-notes.json` record actual logical sizes, device pixel ratio and
single-line-label overflow heuristics. Those heuristics are not an accessibility
certificate; intentional table elision is checked with tooltips/scrolling.

All 20 normal-scale states were inspected, including the expanded-detail scroll
path. Representative 150% states were inspected for layout/scaling. Native window
chrome, Windows dialogs, monitor changes and assistive technology remain manual
checks; offscreen Qt is not equivalent to a native Windows usability session.

## Automated verification

Final full suite: **242 run, 240 passed, 2 pre-existing skips, zero failures/errors**.
The skips are native symlink-creation tests in this environment; mocked reparse
tests still pass. Existing tests were not removed or weakened.

There are **16 new regressions** in `tests/test_ui_redesign.py`, covering:

- Shared palette and keyboard navigation with all six destinations retained.
- Literal hostile metadata in labels and dialogs; escaped model tooltips.
- Fixed executable plus argument-array file reveal with adversarial path text.
- Exact size parsing/validation, bounds and pathological input; correct byte signal.
- Composed filename/category/size filtering, reset, explicit folder filtering,
  pending Enter feedback, clear-result cancellation and worker cancellation.
- Minimum Cleanup row space/collapsed details and retained path actions.
- Duplicate busy state without stale selection and visible elapsed counters.
- 50,000 model-backed Explorer rows without per-row widgets.
- Deferred callback deletion safety and real Overview viewport reflow.

The full suite exercises scanner totals, hard links, coverage/cancellation,
duplicate verification/cache behavior, read-only Cleanup, History persistence and
reopening, sorting/filtering/reveal actions and large duplicate models as before.
The expected interrupted-cache-write diagnostic is from an existing negative
test, not a new runtime failure. `git diff --check` also passed.

## Security review

Reviewed modified UI paths for filesystem mutation, shell execution, external
URLs/markup, blocking file work, thread/widget ownership, callback lifetime and
unsafe metadata display. In the reviewed scope, no new high-severity issue was
identified. This is not a claim that the application is vulnerability-free.

- Filenames, paths, error text and scan metadata in labels/dialogs are plain text.
  Tooltips escape markup before Qt rich-text handling; table display stays in Qt
  models/delegates. Tests include image/link-like markup and command-like strings.
- File reveal retains fixed `explorer.exe` invocation with an argument list, no
  shell interpolation, and existing missing/non-regular/inaccessible-file checks.
  Fallback is `QUrl.fromLocalFile`, not an arbitrary URL. Clipboard copy preserves
  the literal selected path. Nothing automatically opens a result.
- No scanner, hashing/cache, database or backend-selection implementation changed.
  No delete/move/overwrite action was added for scanned files. History removal
  still affects only saved metadata, with default-No confirmation.
- No network client, telemetry, elevation, downloaded assets or dependencies were
  added. Painted icons are local. No personal-folder or full-drive verification
  scan was performed. Existing native file-reveal behavior is user initiated.
- Background workers still own filesystem/verification/history work. Filter
  computation remains in the bounded executor; Qt model publication stays on the
  UI thread. Widget-context deferred callbacks cancel when their owner is destroyed.

## Performance and responsiveness

Existing table models/proxies, worker threads, hash caching and History pagination
are retained. There are no new widgets per file/duplicate result. Overview's
small tables remain bounded. No RSS/memory reduction or scanner speed improvement
is claimed; production scanner performance was not rebenchmarked in this UI task.

A seven-repetition alternating comparison of the committed and working Explorer
filter functions used the same **100,000 synthetic rows**, one warm-up each,
descending size sort, no filesystem queries, and identical result assertions.
Default optional size/folder filters were off for the parity comparisons.

Milliseconds, median / minimum / maximum:

| Scenario | Baseline | Redesigned filter |
|---|---|---|
| All rows | 29.904 / 28.707 / 33.149 | 31.013 / 28.941 / 49.287 |
| Filename query | 19.107 / 17.879 / 19.487 | 18.231 / 17.570 / 19.548 |
| Category query | 22.936 / 21.808 / 23.528 | 22.639 / 21.519 / 32.645 |

An initial implementation checked inactive optional filters per row and showed
avoidable overhead; those checks now run only when the new filters are active.
Final medians are similar, but some maxima are higher. These measurements do not
establish a speedup or a general no-regression guarantee. They exclude widget
painting, model reset cost, native filesystem work and end-to-end scanning.
New folder/size filtering remains cancellable and runs in the background.
Raw samples and reproducible code are in `filter-timings.json` and
`measure_filters.py`. Manual typing/sorting responsiveness should still be checked
on the user's machine with large controlled results.

## Files and change boundary

Modified application files:

1. `ui/main_window.py`
2. `ui/dashboard_page.py`
3. `ui/explorer_page.py`
4. `ui/duplicates_page.py`
5. `ui/cleanup_page.py`
6. `ui/history_page.py`
7. `ui/activity_panel.py`
8. `ui/placeholder_page.py`

Created application/test files: `ui/design.py`, `ui/components.py`,
`ui/size_input.py`, and `tests/test_ui_redesign.py`.

Created review artifacts: this report, `FILES.txt`, `render_preview.py`,
`measure_filters.py`, `verify_ui.py`, `test-results.txt`, `filter-timings.json`, `render-notes.json`, twenty numbered
PNGs, and a `dpi150/` directory with the same twenty PNGs and render metadata.
[FILES.txt](FILES.txt) lists every file in this task's change set. The previously
untracked audit directory and Sprint 3.1 closure report were preserved.

No commits, pushes, dependency installs, UI framework changes, production scanner
changes or schema migrations were performed.

## Launch and reproduce

With a working Python interpreter that has PySide6 available, run `python main.py`
from the repository root. In this workspace the old virtual-environment launcher
points at an unavailable Python installation; the existing installed Qt packages
can be loaded with the working system interpreter without installing anything:

```powershell
python -c "import sys; sys.path.insert(0, r'.venv\Lib\site-packages'); from main import main; raise SystemExit(main())"
```

This is the native interactive launch command. Do not set `QT_QPA_PLATFORM=offscreen`
for manual application testing. Configure the IDE to use the working interpreter
and existing package location if its Run action still selects the broken launcher.

Reproduce controlled captures and filter measurements:

```powershell
python docs/redesign/sprint4/render_preview.py
python docs/redesign/sprint4/measure_filters.py
python docs/redesign/sprint4/verify_ui.py
```

The capture script uses existing fonts/Qt and creates synthetic states without
starting scan/hash/History workers. A fresh process with `QT_SCALE_FACTOR=1.5`
and `--output docs/redesign/sprint4/dpi150` reproduces scaled captures. The tests
used the documented package-path workaround, offscreen Fusion, and existing fonts
registered before unittest discovery.
`verify_ui.py` repeats that full-suite setup and writes the detailed test list and
result to `test-results.txt`.

## Native Windows manual checklist and remaining limits

- Check all five screens plus retained Settings at minimum/default/maximized sizes,
  then 125/150/200% scaling and a monitor change. Dense expanded-detail states
  deliberately use page scrolling; confirm the path actions remain reachable.
- Check mouse and keyboard hover/pressed/focus/selection combinations, including
  Alt+1–6, Tab/Shift+Tab, table arrows, combo/spin controls, context menus and Cancel.
  Never remove keyboard focus solely to reduce visual noise.
- Use an owned disposable fixture for folder/My Files-equivalent controlled-root
  test flows; no personal/full-drive scan is necessary for review. Confirm
  scanner labels, partial coverage and logical-vs-drive capacity remain clear.
- Verify rapid search/edit/reset/sort with large results, size-unit errors and
  thresholds crossing 1 GB; confirm Enter feedback and containing-folder reset.
- Verify group selection after sorting, full path tooltips/copy/reveal, unverified
  reasons, hard-link notes, elapsed duration, cancellation and retry. The optional
  containing-folder column is accessible from the path-header context menu.
- Check Cleanup threshold editing and details disclosure with both one and many
  paths; do not interpret selections as deletion. Compare duplicate savings with
  distinct verified copies, not the sum of all review-only rows.
- Check History Open/Rescan/Remove, default-No removal, corrupt-record warnings,
  cancelled loading, saved-scan banner and return to fresh results using a test
  database or existing app flow. Historical analysis stays disabled until rescan.
- Inspect native folder picker, unavailable-file dialogs, context menus, Narrator
  announcements and Windows high-contrast mode. These are not established by
  offscreen captures. Color styling may need a separate high-contrast adjustment.

The pre-existing overlapping-root summary issue and lack of a filesystem snapshot
remain separate correctness limitations. Settings remains its original placeholder.
Some long table text intentionally elides and may require column resizing,
horizontal scrolling or a tooltip. The session was not a formal accessibility or
security certification, and long-duration native responsiveness was not measured.
