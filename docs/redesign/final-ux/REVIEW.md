# Sprint 5 final UX and navigation corrections

Implemented for final manual review. Changes remain uncommitted; no push, dependencies or database migrations.

## Sidebar cause and correction

The remaining reproducible delay was the activation boundary. Qt gave the pressed sidebar button keyboard focus immediately, but the application connected navigation to `QButtonGroup.idClicked`, which fires on release. During a held click the destination had focus while the former button/page remained active. Painting the checked state was deferred as well. The source review and input trace found no heavy scan, hash or SQL operation in the navigation handler itself.

Navigation now activates the **actual stacked page on press**, through `idPressed`. Its selection is synchronized from `QStackedWidget.currentChanged`, covering programmatic navigation too. The destination button gets visible focus for activation. State painting is scheduled with ordinary `update()` requests; there is no forced repaint, nested event-loop processing or highlight-only substitute for switching the page. The release cannot toggle away the active exclusive button or start a second navigation action. Space and Alt+number shortcuts remain functional; moving keyboard focus alone does not navigate.

Existing page objects, content, scroll positions and Insights caches remain in place. Insights preparation continues through the existing deferred, cancellable worker and History loads through its existing worker. Switching pages does not reconstruct them or regenerate unchanged insights.

### Navigation timing

`python benchmarks/navigation_paint.py --output <file.json>` records input, checked state, actual page change and paint events using a monotonic clock. Each run has 42 synthetic mouse interactions: three passes through seven destinations at 1180 x 760 and 900 x 620 logical pixels. Each interaction deliberately holds the mouse for 50 ms before release. These are offscreen Qt event timings, not native display/compositor latency.

Milliseconds from mouse press, **median [minimum, maximum]**:

| Event | Before | Final implementation |
|---|---:|---:|
| Destination checked | 59.954 [51.503, 149.836] | 2.524 [1.033, 7.303] |
| Actual stacked-page change | 64.879 [53.571, 194.124] | 2.544 [1.047, 7.325] |
| Destination page paint | 66.922 [55.010, 217.211] | 4.771 [2.500, 11.124] |
| Active destination-button paint | Not observed in the bounded baseline trace | 3.709 [2.005, 9.568] |

Before, **0/42** interactions activated while the mouse was held; after, **42/42** did. The previous destination paint occurred 8.212 ms median after release. The new destination paints before release. The deliberate hold contributes to the before measurements: this establishes earlier activation and coherent page/selection feedback, rather than a computation-speed multiplier. A missing baseline button-paint observation is not an infinite-latency measurement.

Raw observations: [navigation-before.json](navigation-before.json), [navigation-after-final.json](navigation-after-final.json). The earlier intermediate after trace is retained too. Native post-release lag under the user's actual workload and compositor still requires retesting; this pass does not establish that every source of native latency is eliminated.

## Insights information hierarchy

The primary page now contains:

1. A small heading and one-line, human-readable scan context. Long context text elides, with the full literal value available by tooltip and accessibility name.
2. Three compact summary cards: logical size, scanned file-path count and estimated potential savings from established duplicate evidence. Missing evidence remains Unavailable; limited-scope and incomplete analysis retain explicit notes/tooltips.
3. **What needs your attention**, with five prioritized findings shown initially. Show all findings exposes the remaining bounded findings without recomputation.
4. Compact finding cards with a relevant existing line icon, short title, priority/evidence label, one concise explanation, a numerical measurement and Show details control.
5. A storage comparison summary showing logical-size delta, file-count delta, percentages where defined and up to two important category changes. The full table, dates, location and limitations remain under Show comparison details.

Expanded finding details preserve the original engine explanation, supporting calculations, uncertainty, complete read-only paths and existing Review in Explorer/Cleanup/Duplicates actions. The About this scan disclosure preserves the complete summary, coverage, duplicate scope/status and age-evidence information. No raw path blocks or diagnostic paragraphs are shown in collapsed cards. Counts and labels use the existing human-readable timestamp formatter.

Logical bytes and savings remain distinct. For archives, older installers and duplicate-heavy folders, optional structured `logical_bytes` presentation metadata exposes quantities already represented by the findings. This avoids parsing prose or inventing a savings estimate. Ranking and `impact_bytes` retain their original meanings. In particular, hard-link aliases contribute observed logical path bytes but do not increase recoverable physical-copy savings. Findings can overlap; the primary page says so.

Disclosure changes use normal widget visibility and bounded layouts, with no animations or background analysis. Completed cards and expansion state continue to be reused for identical reports. The normal/minimum screenshots exposed a zero-width numerical-label layout during development; a bounded measurement area and a visible-measurement regression now prevent that failure.

## Files changed in this pass

- `ui/main_window.py`: press-time activation, focus/state synchronization and scheduled state painting.
- `ui/components.py`: reusable literal, accessible `ElidingLabel` for compact context.
- `ui/insights_page.py`: summary cards, progressive disclosure, compact finding cards/icons, important measurements, five-finding initial view and simplified comparison.
- `core/insights.py`: optional presentation-only logical-byte metadata using the existing quantities; no change to scan/duplicate/Cleanup/comparison calculations or ranking.
- `tests/test_final_sprint5_ux.py`: twelve new regression tests; `tests/test_insights.py`: explicit alias-byte versus savings assertion.
- `benchmarks/navigation_paint.py`; this directory's renderer, verifier, timing JSON, test log, screenshots and review.

All previously uncommitted work was preserved. The existing scanning, backend selection, categorization, SHA-256 verification, hash caching, Cleanup calculations and history persistence modules are unchanged in this pass. The comparison algorithm and compatibility rules are unchanged. No network, telemetry, elevation, shell-based path action or destructive filesystem operation was added. Paths and filenames continue to use plain text, read-only editors and escaped tooltips.

## Tests and rendered checks

Final complete suite: **322 run, 320 passed, 2 skipped, zero failures/errors**. Command: `python docs/redesign/final-ux/verify_final_ux.py`; [test-results.txt](test-results.txt). The skips are existing environment-dependent symlink cases. The expected interrupted-cache-write diagnostic belongs to an existing cache failure regression.

New tests cover press/release behavior at both supported sizes, rapid navigation and page reuse, keyboard focus/Space/Alt shortcuts, direct stack switches, navigation during duplicate progress, summary bytes/counts/savings, unavailable evidence, collapsed/expanded evidence and full paths, visible numerical measurements and icons, all review destinations, exact comparison deltas/table disclosure, no regeneration from disclosure/scroll/navigation, and long-context elision/accessibility. Existing security/read-only, cache, lifecycle, cancellation, scrolling, comparison and duplicate-selection regressions pass.

Generated **30 actual offscreen Qt/Fusion captures**, fifteen at scale 1 and fifteen at scale 1.5, with installed Segoe UI and fabricated metadata. Normal size is 1180 x 760; minimum is 900 x 620 logical pixels. Inspected representative [normal results](03-results.png), [minimum results](04-results-minimum.png), [expanded evidence](10-evidence-expanded.png), [comparison summary](15-comparison-summary-minimum.png), detailed comparison and [150% minimum layout](dpi150/04-results-minimum.png). Paths stay hidden until expanded, numbers remain visible, the table is available through disclosure, and capture notes record zero horizontal page overflow. These checks do not constitute native Windows responsiveness verification.

## Remaining limits and Windows retest

- Activation now occurs on press. Releasing after dragging off the button leaves that page active, consistent with the earlier activation policy; check that this interaction feels appropriate.
- Offscreen paint delivery does not measure monitor refresh, compositor latency, remote desktop or native accessibility/theme behavior. The navigation benchmark uses preconstructed pages and an already-loaded History state.
- Large scans still have the previously documented memory, GIL and snapshot-staleness limits. No new backend performance claim is made.
- Compact values are logical observations or explicitly labelled potential savings; they are neither additive cleanup budgets nor guarantees that a file can safely be removed.

Native Windows final review:

1. At normal/minimum sizes, press and hold each sidebar item. The destination and selected item should change together before release. Rapidly switch back and forth and verify scroll positions are retained.
2. Repeat during and after duplicate analysis. Confirm no focus outline is mistaken for an old active selection, no release triggers a second switch, and all original pages remain responsive.
3. Tab between controls, activate with Space and Alt+1 through Alt+7, and verify visible focus. Focus movement alone should not unexpectedly navigate.
4. Inspect the three summary cards and the first five findings. Expand/collapse every kind, show remaining findings, inspect complete literal paths and exercise Review actions.
5. Check complete, missing, personal-scope and incomplete duplicate evidence. Savings/uncertainty must remain accurate. Inspect About this scan for full coverage and age-evidence notes.
6. Compare compatible scans, including zero and decreasing baselines. Verify summary values against the expandable table and confirm incompatible comparisons remain unavailable.
7. Scroll, expand and navigate repeatedly while refreshing. No disclosure or scrolling should start an insight job. Review 100/125/150/200% scaling and mixed-monitor transitions.

Ready for final Sprint 5 review. No commit or push was performed.
