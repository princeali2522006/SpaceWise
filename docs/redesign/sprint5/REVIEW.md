# Sprint 5: intelligent storage insights

This records the initial implementation. The subsequent [responsiveness correction report](../responsiveness/REVIEW.md) supersedes refresh/presentation behavior and includes newer regression results.

Implemented for manual review. Local, deterministic Python logic; no external AI, network service, new dependency, schema migration or destructive action.

## Features and architecture

Navigation is now Overview, Explorer, Duplicates, Cleanup, **Insights**, History, Settings. Existing destinations and their keyboard shortcuts remain available, with History/Settings shifted to Alt+6/Alt+7 and Insights on Alt+5.

`core/insights.py` owns immutable structured findings, configurable thresholds, transparent ranking and snapshot comparison. Each finding has a stable identifier, type, title, explanation, evidence, bounded supporting paths, optional impact bytes, evidence classification, priority and navigation destination. Identical inputs yield identical output. Priority orders High/Medium/Low, then evidence strength, descending measured impact and identifier. These are review priorities, not safety scores. At most ten grouped findings and five supporting paths per finding are returned by default.

`core/insight_history.py` reuses the existing history reconstruction/validation through a **read-only SQLite connection** (`mode=ro`). It refuses unsupported schema versions instead of initializing or migrating them. Missing history is not created. Database statements have cooperative cancellation via SQLite's progress handler. Only one chosen baseline inventory is retained for generation; up to 100 earlier compatible candidates are offered. Summary listing still uses the existing history API and can read all saved-record summaries.

`ui/insights_worker.py` performs history loading and insight generation in a cancellable QThread. `ui/insights_page.py` displays bounded evidence cards and a previous/current/change table using the Sprint 4 components. Context generations prevent old work from replacing a newer scan; refresh clears the previous report, cancellation never publishes partial findings, and closing the window cancels and drains the worker. Switching pages reuses the completed report; scan/analysis/history changes invalidate it. Refresh explicitly recomputes metadata evidence, not the filesystem scan.

The page includes empty-scan, no-scan, loading, failed, cancelled and unavailable-evidence states. Progress is indeterminate because total work is not established, with elapsed time and a cancel action. A failed refresh clears the previous successful report rather than leaving stale results under the new context.

## Findings supported

| Category | Evidence and behavior |
|---|---|
| Category concentration | Up to two categories occupying at least 40% of scanned logical bytes; inventory-derived totals and extension-classification caveats. |
| Folder concentration | Largest immediate folder when it occupies at least 40%; recursively counts its contained paths once. Derived from the full inventory, not summed nested or top-ten stored folder summaries. Disabled for overlapping roots. |
| Large files | Up to five largest paths, each at least 1 GiB and 10% of the scan. Logical bytes and proportional significance, never a claim that the files are unnecessary. |
| Verified duplicates | Completed existing SHA-256 analysis bound to the exact source snapshot. Retains existing `recoverable_bytes` physical-copy semantics; hard-link aliases add no recoverable copies. Shows group count, estimated savings and high-impact groups. |
| Duplicate-heavy folders | Up to three containing folders with at least 512 MiB of verified-group path bytes. These amounts include logical paths/aliases and are explicitly **not additional savings**. Physical copies cannot be assigned to folders using this metadata. |
| Older installer-like files | At least 90 days old using completed Cleanup candidate metadata bound to the same scan. Preserves protected-path/category exclusions. Modification age does not establish last use or safe removal. |
| Large archives | At least 512 MiB, extension-based classification and conservative protected-directory exclusions. Age, contents and purpose are explicitly unknown. |

The summary includes logical size, path count, largest categories and the largest observed immediate folder. Duplicate savings and metadata availability appear immediately below it. Amounts describe different overlapping views and must not be added together. Scan logical size is not allocated disk usage; no drive-capacity estimate is inferred from a folder scan.

Duplicate states distinguish missing, running, cancelled, failed, stale-scan and conflicting results. An analysis containing unverified/skipped files is labelled incomplete and only its established verified subset contributes savings. A completed empty analysis can honestly report zero verified groups for its stated scope; missing analysis cannot. Personal-folder-only analysis retains that scope label. Existing digest/copy/path/size consistency is checked against the snapshot without new hashing or metadata queries.

## Comparison behavior

Eligibility requires the same lexically canonical absolute Windows root set, the same supported scan mode, accepted roots matching requested roots, an earlier timezone-aware completion date and supported recursive scanner semantics. Known “fast scan unavailable” recursive labels belong to the same measurement family. Unknown/experimental backends are rejected. Any inaccessible or skipped item/directory counter prevents a growth comparison, even if exclusion counts happen to match. Overlapping roots are rejected because coverage/folder accounting is ambiguous.

For eligible inventories the engine calculates:

- Logical path-byte and file-path-count changes, including absolute and percentage change.
- Up to five largest category changes by absolute magnitude.
- Up to five largest immediate-folder byte changes, derived independently from each full inventory.
- Counts of paths newly observed or no longer observed. They are not labelled created/deleted physical files; no rename inference is made.

Zero denominators yield no percentage, including zero-to-zero. Negative changes remain signed. Unknown categories, category-summary/inventory disagreement, changed extension assignments, duplicate canonical paths or invalid logical totals prevent unsupported comparison claims. Incompatible data produces explicit reasons and no growth metrics.

Users can select an earlier compatible snapshot, inspect full values through table tooltips/column resizing, and use **Open earlier snapshot** to invoke the existing History load workflow without rescanning. Dates and location are shown. Category findings filter Explorer by category; other findings navigate to their relevant page without pretending a specific file/group or recursive folder has been selected. The latter is deliberate: Explorer's existing containing-folder filter is immediate-only. Existing Copy Path/Show in Explorer actions remain on their original screens.

## Historical limitations

The existing version-2 schema already stores full file inventories, logical totals, categories, limited folder summaries, dates, roots, coverage and backend labels. It does not store file modification times, last-use times, durable file identities, duplicate analyses or a category/measurement-version stamp. No migration was needed or attempted.

Consequences:

- Historical views do not borrow current-session duplicate or Cleanup evidence. Those analyses are unavailable for a saved snapshot.
- Installer ages require completed Cleanup analysis for the current snapshot. Archives are identified by size/classification; no old-age claim is invented.
- File/path changes cannot prove creation, deletion, renames, physical identity or storage allocation changes.
- Folder differences concern nonempty immediate-folder partitions represented by file paths; empty-directory identity changes are not inferred.
- Known backend labels and rechecking extension assignments are useful guards, not a substitute for persisted semantic-version stamps. Future changes to scanner/category semantics should revisit comparison eligibility.
- Canonicalization is lexical and performs no filesystem resolution. Equivalent mapped-drive/UNC aliases may conservatively be rejected as different locations.
- Snapshot measurements are observations, not a consistent filesystem snapshot or live revalidation. Later mutations remain unknown until the relevant analysis is rerun.

## Performance observations

Command: `python -m benchmarks.insight_checkpoint --output docs/redesign/sprint5/insight-performance.json`.

Generated in-memory metadata only; **no filesystem scanning, content reads, hashing, SQLite loading or Qt painting** is included. Each scenario has three uninstrumented measurements. Python allocation peaks were measured separately with tracemalloc, excluding the input fixture and process/Qt memory. Results do not establish end-to-end application throughput.

| Paths | Comparison | Median ms | Minimum ms | Maximum ms | Additional Python peak |
|---:|---|---:|---:|---:|---:|
| 10,000 | No | 78.800 | 77.045 | 82.608 | 992,789 B |
| 10,000 | Yes | 281.937 | 266.389 | 304.947 | 1,986,704 B |
| 100,000 | No | 551.423 | 485.469 | 628.493 | 12,577,070 B |
| 100,000 | Yes | 2,357.303 | 1,703.432 | 2,725.849 | 24,215,389 B |

All cases returned one grouped finding, not a widget per file. Generation builds O(N) metadata indexes, and comparison needs indexes for both inventories. Large history loading can consume additional time/memory beyond this benchmark. Work remains off the UI thread with cooperative cancellation; sorting/bounded selection may delay cancellation until their next check. No scanner, hash-cache or duplicate algorithm optimization was made or claimed.

## Verification and security

Final full suite: **294 run, 292 passed, 2 skipped, zero failures/errors**. See [test-results.txt](test-results.txt), run with `python docs/redesign/sprint5/verify_insights.py`. Existing environment-dependent symlink skips remain. The expected interrupted-cache-write diagnostic belongs to the existing cache failure regression. No test was removed or relaxed; navigation-count assertions were updated to require all seven named destinations.

The 39 added regressions cover determinism and limits, concentration, nested/overlapping folders, hard-link savings, unavailable/stale/conflicting/incomplete duplicates, installer/large/archive evidence, compatible/incompatible/partial history, zero and decreasing baselines, category semantics, missing/corrupt/unsupported history, cancellation, literal adversarial metadata, no file reads/hashing, read-only SQLite enforcement and byte-for-byte unchanged databases. UI tests cover page navigation/actions, baseline selection/opening, minimum/normal resize, long unbroken roots and filenames, worker event-loop heartbeats (including real 20,000-path processing), refresh failure, context replacement and safe closure.

Reviewed changes against Sprint 4 commit `9e5b612`: **no changes** to `core/scanner.py`, `scanner_backends.py`, `categorizer.py`, `duplicates.py`, `recommendations.py`, `history.py` or `ui/worker.py`. Existing scanning, hashing, cache policy, schemas and file operations are preserved. New history access uses an enforced read-only connection and never initializes a database. Insight generation does not call stat/lstat/open/hash functions. Paths are untrusted plain text, tooltips use the existing safe delegate, and no new shell, network, telemetry, elevation or destructive action exists.

Only generated metadata and app-owned temporary test history databases were used. No personal-folder or whole-drive scans were performed. No dependencies installed. Targeted secret-pattern and artifact checks found no private keys, cloud-token patterns, databases, generated caches or large individual artifacts in the Sprint 5 deliverables; this is not an exhaustive secret scan.

## Screenshots and manual checklist

Actual Qt/Fusion widgets with installed Segoe UI and fabricated data: nine captures at scale 1 and nine at scale 1.5. Normal windows are 1180 x 760 logical pixels; minimum windows 900 x 620. Capture metadata records zero horizontal page overflow. No native visual verification is claimed for this Sprint 5 implementation.

Inspected representative [results](03-results.png), [minimum results](04-results-minimum.png), [comparison](05-comparison.png), [minimum comparison](06-comparison-minimum.png), [150% minimum](dpi150/04-results-minimum.png) and [error state](08-error.png). Headers remain light, labels wrap, paths stay bounded and long comparison values remain available via tooltips/column resizing. Empty, loading, saved-with-missing-analysis and completed-empty captures are also supplied. These are UI samples, not scans of those displayed locations.

Native Windows manual review:

1. Check all seven navigation destinations, Alt+1 through Alt+7, focus order, keyboard combo selection and screen-reader labels.
2. Complete an explicitly selected fixture scan. Open Insights, switch away/back, refresh and cancel; check elapsed time and responsiveness.
3. Run complete, personal-scope and cancelled duplicate analyses. Verify scope, incomplete/unavailable labels and the unchanged hard-link savings semantics.
4. Run Cleanup analysis and check installer-age evidence. Load a saved snapshot and confirm current-session duplicate/age evidence is not reused.
5. Compare two complete scans of the same fixture; select another earlier scan and open it through History. Confirm incompatible/partial scans are unavailable, and zero/decreasing baselines are clear.
6. Resize 1180/900/1500/900 repeatedly at 100/125/150/200% and across monitors. Inspect header/corner backgrounds, column resize/tooltips, long paths, scrolling and high-contrast accessibility.
7. Close during insight generation/history loading and confirm cooperative shutdown. Confirm no file-changing or scan/hash action starts from Insights navigation.

## Files and Git state

New modules: `core/insights.py`, `core/insight_history.py`, `ui/insights_worker.py`, `ui/insights_page.py`.

Integration: `ui/main_window.py`, `ui/components.py`; README feature/usage notes. Tests: `tests/test_insights.py`, `tests/test_insights_ui.py`, navigation assertions in `tests/test_scan_modes.py` and `tests/test_ui_redesign.py`. Benchmark: `benchmarks/insight_checkpoint.py`. Evidence/tools: this directory's review, verifier, renderer, timing JSON, logs and PNGs.

The requested Sprint 4 closure commit was created locally as **`9e5b612e986897b4b29dcc56f13a0958b9b5111a`**, with 253 passing/2 skipped tests. During Sprint 5 work, **`0af88c9`** appeared externally with the message `WIP: Sprint 4 UI/UX redesign and improvements`, capturing some in-progress Sprint 5 files and the previously untracked Sprint 3.1 closure report. This agent did not create that commit and did not rewrite it. Remaining Sprint 5 changes are uncommitted. No Sprint 5 commit or push was made by this agent. Review the current diff together with `git diff 9e5b612..0af88c9` to see the full Sprint 5 change set.

Remaining risks are the documented history semantics/provenance limits, O(N) memory use and unmeasured SQLite/end-to-end latency, conservative exclusion of partial comparisons, snapshot staleness, limited deep links and pending native DPI/accessibility review. Ready for manual review; no assertion of guaranteed safe cleanup or production performance.
