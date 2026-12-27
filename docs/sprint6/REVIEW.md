# Sprint 6 — organization planning review

Implemented for manual review. No commit or push was made.

## Product behavior

The new **Organize** page builds virtual file organization plans from completed scan metadata. It supports category grouping, scattered-category and mixed-folder findings, unusually large files, and existing scan-bound SHA-256 duplicate evidence. It does not inspect file contents or infer importance or last use.

The page provides compact selected-entry, affected-folder, logical-byte, warning and exclusion totals; a virtualized table; inclusion checkboxes and bulk add/remove/exclude/restore; filters; background sorting; before/after path previews; destination editing; expandable evidence and related duplicate paths; and explicit metadata validation. Long paths wrap and scroll in the preview. The proposed-path column receives spare width; smaller tables can scroll horizontally.

Suggestions are deterministic and bounded (5,000 entries by default, configurable up to 50,000). The number outside the preview is reported. Generation uses completed metadata only, with a two-entry context cache; scrolling and navigation do not regenerate suggestions. Analysis, sorting, validation, database operations and export use background workers. Cancellation never replaces the current plan with a partial result. Closing waits for workers to finish.

Plans can be saved, reopened, renamed, duplicated and removed. Deleting requires explicit confirmation and removes database records only. Saved plans retain their scan identity and source context independently of scan history. Reopening expires metadata checks. Review links are disabled for a saved/different scan rather than silently changing the active scan.

Explorer provides an **Organization suggestion** action for its selected file. Insights provides **Review organization suggestions**. Organize links to the existing Explorer, Duplicates and Cleanup pages without changing scan identity or their calculations. Historical snapshots can generate suggestions without modifying the stored scan.

## File inventory

- New core modules: `core/organization.py`, `core/organization_paths.py`, `core/organization_store.py`, `core/organization_export.py`.
- New UI modules: `ui/organize_page.py`, `ui/organization_worker.py`.
- UI integration changes: `ui/main_window.py`, `ui/components.py`, `ui/explorer_page.py`, `ui/insights_page.py`.
- New tests: `tests/test_organization.py`, `tests/test_organization_ui.py`.
- Navigation expectations and background-worker teardown: `tests/test_insights_ui.py`, `tests/test_scan_modes.py`, `tests/test_ui_redesign.py`.
- Documentation and verification: `README.md`, `benchmarks/organization_checkpoint.py`, this directory's report, runner, test log, timing JSON and generated Qt screenshots.

## Database compatibility

`OrganizationStore` reuses `ScanHistoryStore` connections and transaction handling. The additive tables are:

- `organization_schema`: independently versioned component schema, currently version 1.
- `organization_plans`: plan identity, name, timestamps, scan identity/context, protected roots and exclusion/coverage information.
- `organization_entries`: proposed source/destination pairs, categories, logical sizes, reasons, selected/rejected states, warnings and duplicate-path evidence.

The history database remains at its existing `PRAGMA user_version = 2`. Its scan tables, full inventories and read-only Insights comparison compatibility are preserved. Plans have no foreign key to scan records, so removing history does not erase plans. Entry records cascade only when their own plan is removed. SQL values are parameterized; plan updates are transactional. Unsupported component versions and corrupt saved paths fail explicitly. Interrupted updates are tested to roll back.

## Read-only and safety protections

- There is no plan execution API or UI, no source-file move/copy/rename/delete/content write, no shell invocation, no network service, no new dependency, and no elevation request.
- Automatic generation uses metadata already in memory. Only the explicit **Check selected paths** action probes source/destination filesystem metadata with `lstat`.
- Lexical checks reject relative/network/device paths, traversal, empty components, alternate streams, invalid characters, reserved Windows names and trailing dots/spaces. Canonical comparisons detect case-insensitive collisions and duplicate entries. Sources and destinations must stay within the same accepted scan root.
- System/application-managed paths, recognized project roots, database/VM environments, game directories, caches and unsupported categories are excluded conservatively. Binary runtime, game-asset and VM-configuration markers also protect otherwise unrecognized folder names. Broad-scope suggestions stay within recognized personal-folder contexts; nothing gathers files into a drive root.
- Validation checks each ancestor before descending, rejects symlink/reparse components, missing/inaccessible sources, existing targets, file-as-directory ancestors, changed source sizes and source identity/metadata changes during the check. Missing virtual folders and long paths stay in **Needs review**; folders are not created.
- Every plan edit expires prior checks. Uncertain coverage and related duplicate-copy reviews remain warnings. Display states are **Suggested**, **Added to plan**, **Needs review**, and **Excluded**.
- CSV export requires an explicit Save File selection. It uses UTF-8 with BOM, quoted fields and formula-trigger escaping (including leading whitespace/BOM). It refuses source/proposed paths and existing output files. Only a new report is written; no directory is created.
- New displays use plain text or plain-text editors for untrusted metadata. Verification artifacts contain synthetic paths; temporary skip messages have their local profile prefix redacted.

The diff leaves scanning, duplicate verification, hash caching, cleanup calculations, scan-history implementation and Insights calculation modules unchanged. Existing algorithms and database records are exercised by the complete regression suite.

## Automated verification

**372 tests run: 370 passed, 2 skipped, 0 failures, 0 errors.** See [the full test log](test-results.txt).

The 38 new tests cover grouping and thresholds, already organized files, mixed/scattered folders, protected/application/project/game/VM paths, broad-scope boundaries, large-file wording, scan-bound duplicate evidence, conflicts, unsafe Windows paths, missing/inaccessible/reparse ancestors, changed file metadata, cancellation, a 10,000-file inventory, persistence/history compatibility, interrupted-save rollback, corrupt saved data, saved-plan management, CSV injection/overwrite protection, selection and previews, cache reuse, sorting, first-visit Explorer navigation, scan identity, rapid navigation/resize, and worker shutdown (including a queued first-visit request during close).

The two existing skips concern real file/directory symlink creation, unavailable without additional Windows privileges. No elevation was requested. Mocked symlink and junction/reparse-attribute tests passed. All new filesystem tests use isolated disposable fixtures; temporary source contents and modification timestamps are checked for preservation.

One earlier regression run exposed an old UI test teardown that deleted its temporary database before the new plan-list worker finished. The shared teardown now cancels and drains both page workers before deleting the window and fixture. The complete rerun passed; the application's close handler also drains organization work.

Reproduce with existing installed packages:

```powershell
python docs/sprint6/verify.py
python benchmarks/organization_checkpoint.py
```

## Performance evidence

See [raw repeated timings and allocation measurements](measurements.json), [normal-scale Qt measurements](visual-checks.json), and [150% Qt measurements](visual-checks-150pct.json). Each processing scenario records five samples and median/minimum/maximum. Allocation peaks use a separate `tracemalloc` pass, exclude the already-created scan inventory, and are not total process RSS or Qt memory.

The scenarios distinguish synthetic 10,000/50,000-file metadata processing from actual `lstat` costs for 100 generated temporary files. These are organization-planning measurements, not scanning-speed measurements. The fixture preview is capped at 5,000 rows. Background Python work and first paint can still contend for CPU; the measured heartbeat/navigation maxima are reported rather than claiming a universal latency bound. Native Windows behavior needs manual confirmation.

Final repeated processing timings (milliseconds; five runs, no concurrent agent-launched test/benchmark job):

| Scenario | Median | Minimum | Maximum | Separate peak Python allocation |
| --- | ---: | ---: | ---: | ---: |
| Synthetic metadata, 10,000 paths | 1,795.23 | 699.56 | 3,032.49 | 9.39 MiB |
| Synthetic metadata, 50,000 paths | 12,681.77 | 9,366.47 | 21,236.10 | 49.19 MiB |
| Actual metadata validation, 100 temporary files | 304.72 | 154.19 | 965.01 | Not measured |

Host load is uncontrolled and timings varied substantially across diagnostic runs. The 50,000-file processing time is a remaining performance limitation, despite running off the UI thread with cancellation/progress. These results do not support a general speed claim.

Process CPU medians were 1,265.63 ms, 8,203.13 ms and 140.63 ms respectively. They differ from wall time; neither measure is a promise of performance on another machine.

Each scale's visual-check JSON records five 5,000-row model-binding samples, 120 navigation samples and the maximum generation heartbeat interval. These event-loop measurements include queued painting and scheduling, not just handler execution; occasional latency remains for native review. [Runtime details](runtime.json) identify the installed Python/PySide6/Qt versions without recording a machine or account name.

Qt proxy sorting initially caused hundreds of milliseconds of GUI-thread work. Sorting now runs over immutable entries in a worker, leaving Qt to filter and display the model. This is an implementation correction, not a controlled claim of a particular end-to-end speedup. Numeric final results are in the linked measurement files.

## Screenshots and visual inspection

Qt was rendered offscreen using Fusion, installed Segoe UI fonts, and the application stylesheet. Normal and minimum logical sizes (1180×760, 900×620) plus 1450×850 were rendered at 100% and simulated 150% scaling. Page-level horizontal scroll maximum was zero for all three widths at both scales. Tables retain their own horizontal scrolling where necessary. The following representative images were inspected:

- [Suggestions, normal width](organize-suggestions-1180.png).
- [Suggestions, minimum width](organize-suggestions-900.png).
- [Minimum width at 150% Qt scaling](organize-suggestions-900-150pct.png).
- [Selected virtual preview and supporting details](organize-preview-1180.png).
- [Long paths and explicit review warning](organize-long-paths-900.png).
- [Reopened saved plan](organize-saved-1180.png).

Empty-state and additional wide/150% images are in this directory. No black/unpainted header region was observed in the inspected images. These checks do not substitute for native Windows, high-contrast, screen-reader or per-monitor DPI testing.

## Known limitations

1. These are file-entry plans, not directory moves. No execution support is provided or implied. Logical bytes count paths, including any hard-link paths, and are not physical or recoverable storage.
2. Categories are extension-based; folder-purpose rules can over-exclude legitimate personal files. Unknown application layouts cannot be identified perfectly. There is no claim of content understanding or complete organization coverage.
3. Existing scan records lack original file IDs and metadata timestamps. Validation compares the recorded size and observes identity/metadata stability during its own check; it cannot prove that an equal-size file is the original scanned object.
4. Path checks are point-in-time, not an atomic filesystem snapshot. A hostile or concurrent ancestor substitution can race a path-based metadata call. Checks never authorize file operations; saved checks expire on reopen and edits. Revalidation does not make execution safe.
5. UNC/device/relative destinations are unsupported. Long paths and missing virtual folders require manual review. Suggestions never create the folders needed to clear those warnings.
6. Duplicate evidence is accepted only from the existing complete, scan-bound analysis. Saved evidence is historical, and finding related copies is not a deletion recommendation. Finishing a later duplicate analysis does not overwrite an edited plan; explicitly regenerate to incorporate it.
7. CSV export's final write and small atomic database operations may finish after a late cancellation. Their actual outcome is reported. An I/O failure can leave a partial newly created CSV report; it never overwrites an existing file.
8. Timing varies with host load. Preview limits bound widget/model work, but very large optional previews and first paints still cost more. Navigation, scrolling and DPI behavior require final native review.

## Manual Windows review

1. Use a disposable test folder with at least three loose images/documents, a six-file mixed folder and a category scattered across three child folders. Use only generated test files; do not scan personal folders or drives for this review.
2. Scan that fixture. Open Organize using the sidebar and Alt+6. Check active highlight/focus, scan context, category icons, suggestion counts and tooltips at normal and minimum sizes.
3. Include several entries, remove/exclude/restore them, switch filters, sort columns, and inspect the before/after paths. Expand evidence and scroll through the table and page. Verify that no regeneration occurs just from scrolling or navigation.
4. Edit a proposed path. Try a relative path, reserved device name, existing target, case-insensitive conflict and an out-of-scope destination. Use **Check selected paths**. Confirm clear review warnings, and confirm no proposed folder is created.
5. Save, reopen, rename and duplicate a plan. Confirm reopened checks are stale, historical source context remains visible, and the active scan is not silently changed. Cancel a deletion confirmation, then confirm removal of only a disposable saved plan.
6. Export to a new CSV file; inspect it in a spreadsheet. Retry the same output name and confirm overwrite is refused. Confirm all source files and folders remain unchanged.
7. Run duplicate analysis on generated identical test files and generate a new plan afterward. Inspect related verified paths and the Duplicates/Cleanup/Explorer review actions. Start another scan or reopen history and confirm the previous plan remains identifiable, with mismatched review actions disabled.
8. Cancel a large generation or validation, navigate rapidly during analysis, and close while a worker runs. Verify the previous complete preview survives cancellation and shutdown finishes cleanly.
9. Repeat resize and keyboard checks at Windows 100%, 125%, 150% and 200% scaling, including moving between monitors if available. Inspect native focus, hover, header/corner painting and full-path accessibility. No elevation is needed.

All changes remain uncommitted for review. Do not treat this plan feature as permission to execute file operations.
