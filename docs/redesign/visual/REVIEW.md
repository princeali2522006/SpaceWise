# Sprint 5 final visual redesign: Insights only

Implemented and left uncommitted for manual review. This pass changes Insights presentation only. No other SpaceWise screen was redesigned, and no dependency, migration, network service or destructive action was added.

## Files changed in this pass

- `ui/insights_page.py`: metric icons, compact storage band, informative numeric titles, static share indicators and visual comparison rows/directions.
- `ui/insights_visuals.py` (new): bounded category-summary validation/grouping, reused Overview donut, fixed legend rows, static proportion strips and cached directional icons.
- `tests/test_insights_visual.py` (new): twelve visual/data/interaction regressions.
- `benchmarks/insights_visual.py` (new): isolated presentation and painting measurements.
- This directory: renderer/verifier, test log, timing JSON, screenshots and review.

Existing uncommitted Sprint 5 and previous correction work was preserved. No commit or push was performed.

## Visual changes

**Summary:** Three small icon-led cards show logical scanned size, scanned file-path count and verified potential duplicate savings. Unavailable duplicate analysis stays Unavailable; incomplete and limited-scope evidence retain their notes/tooltips. The one-line context retains the completion date, location and saved-scan state without adding another context banner.

**Storage breakdown:** A compact 154 x 154 logical-pixel widget reuses `DashboardPage.DonutChart` unchanged. It uses the established `CATEGORY_COLORS` and existing category summaries, never iterating the file inventory. Up to four named categories of at least 2% are displayed separately. The exact remainder, including small/unclassified categories and native Other, is grouped under the established Other color. The legend shows names, sizes and percentages; grouped members and exact byte counts are available in escaped tooltips. No slice receives a minimum-size inflation. Very small visible shares use `<0.1%` rather than displaying a misleading zero.

Summary totals are validated against the scan's logical bytes. Negative/mismatched category data produces an unavailable explanation, not an invented chart. Excessively large category-summary lists are declined by this compact view. Empty completed scans show a neutral zero-byte ring; partial scans remain explicitly observations of available paths. Individual displayed categories retain the same color as Overview; the aggregate Other segment represents its disclosed members rather than recoloring those individual categories elsewhere.

**Finding cards:** Short titles now carry actual context, such as “One folder uses 63.8% of this scan” and “Large files account for 89.4% of this scan.” Existing category colors appear on category findings. Measured amounts remain prominent, with restrained priority/evidence labels. Thin static strips show logical-byte shares only when there is a valid nonzero scan denominator and the numerator is a supported observed subset between zero and the total. Duplicate potential savings deliberately receive no share strip: estimated recoverable-copy bytes should not be presented as physical disk-usage progress.

The strips are simple painted widgets, not task-progress bars, and have no animation. Full paths, original calculations, verification information, limitations and Review actions remain in the existing disclosures. Prioritization, evidence labels and the initial five-finding limit remain unchanged.

**Comparison:** Small up/down arrows identify positive/negative logical-byte and file-count changes; a gray horizontal marker indicates no change. Blue indicates change without labelling it good or bad. Important category changes have category-color dots, directional icons and signed values. The detailed table remains expandable with the same measurements, compatibility checks and full-value tooltips. Differences continue to be described as snapshot observations, not proof of physical disk growth.

## Correctness and responsiveness

The chart is computed once per immutable scan identity and has at most five segments and five fixed legend rows. New visuals perform no filesystem, hashing or SQL operations. Source-summary processing is bounded; there is no duplicate file traversal or insight generation. Refresh coalescing, report caching, queued GUI-thread delivery, stale-generation prevention, scroll preservation and the recent sidebar activation behavior are unchanged.

The existing scanner, duplicate verifier, hash cache, Cleanup engine, history store, insight engine/prioritization and comparison calculations were not edited during this pass. The Overview chart implementation was imported for reuse without changing that screen. All paths and metadata continue through plain-text controls and safe tooltips.

Final complete suite: **334 tests run, 332 passed, 2 skipped, zero failures/errors**. Run: `python docs/redesign/visual/verify_visual.py`. See [test-results.txt](test-results.txt). Existing environment-dependent symlink skips remain. The interrupted-cache-write diagnostic is expected from the existing cache failure regression.

New tests cover exact byte shares and grouping, tiny categories without inflation, color identity with Overview, empty/zero-byte/partial/unclassified scans, inconsistent summaries, unavailable duplicate savings, meaningful versus invalid denominators, cached chart reuse across scrolling/navigation/refresh, dynamic folder titles, read-only disclosure paths, positive/negative/neutral comparison indicators, exact comparison values and repeated minimum-size resizing. All existing expansion, review-action, compatibility, navigation, cancellation and read-only regressions also pass. No test was removed or weakened.

## Performance observations

All measurements use generated metadata and offscreen Qt/Fusion, not live file scanning or native display latency. Input creation and insight generation are excluded from the visual benchmark. Fresh measurements include clearing/rebuilding the presentation plus Qt event processing; slot-only measurements are narrower. Chart grab includes forced pixmap rendering. Three fresh/paint repetitions and ten cached deliveries are recorded as median [minimum, maximum], milliseconds.

| Fixture | Fresh presentation | GUI presentation slot | Cached delivery | Forced chart grab/paint |
|---|---:|---:|---:|---:|
| 6 paths, 7 findings, 4 chart slices | 48.402 [46.812, 71.203] | 32.645 [28.419, 43.613] | 0.169 [0.110, 7.914] | 2.282 [1.192, 52.256] |
| 100,000 paths, 1 finding, 1 chart slice | 13.484 [13.316, 25.542] | 5.176 [4.577, 9.666] | 1.071 [0.335, 6.703] | 0.307 [0.242, 2.102] |

Source: [visual-timings-final.json](visual-timings-final.json), generated with `python benchmarks/insights_visual.py --output <path>`. Report shapes differ, so the rows are not a file-count throughput comparison. The forced-paint outlier is retained. Initial Qt widget/font/style work can still span several frames; no guarantee of hitch-free native initial rendering is claimed. Scrolling and equivalent cached deliveries avoid that construction work.

The existing repeated UI checkpoint was run before and after. Five sidebar transitions measured 14.939 [11.878, 16.927] ms before and 5.217 [3.964, 6.556] ms after; forced report reconstruction measured 87.419 [62.507, 92.076] ms before and 26.140 [25.688, 31.883] ms after. These small, host-load-sensitive samples do not establish an isolated navigation or backend speed improvement; those implementations were not changed here. Raw evidence: [before.json](before.json), [after.json](after.json).

The more important invariants stayed stable: one job for equivalent contexts, one job for a burst of thirty refresh requests, **zero jobs from scrolling**, and **zero category-data rebuilds during cached deliveries**.

## Screenshots and manual review

Generated **32 actual Qt captures**: sixteen each at 100% and 150% scaling. Normal size is 1180 x 760 and minimum size is 900 x 620 logical pixels. See `render-notes.json` in this directory and `dpi150/` for actual size, scale and horizontal-overflow observations.

Representative inspected captures:

- [Normal dashboard](03-results.png) and [minimum dashboard](04-results-minimum.png).
- [Grouped small categories](17-grouped-small-categories.png).
- [Expanded evidence](10-evidence-expanded.png).
- [Comparison summary](14-comparison-summary.png) and [decreasing comparison](18-comparison-reduction.png).
- [Partial scan](16-partial.png), [empty completed scan](09-empty-completed.png) and [saved scan with missing analysis](07-saved-missing-analysis.png).
- [150% minimum dashboard](dpi150/04-results-minimum.png).

The layout uses natural vertical scrolling, no horizontal page overflow in the capture notes, the shared light header treatment and no animations. Category grouping and unknown-data states are intentional limitations of the compact view; tooltips retain the complete group membership. Tiny arcs remain subject to the reused Qt chart's angular/pixel quantization. This is not native Windows DPI/accessibility or responsiveness certification.

Native Windows retest should check the normal/minimum layout and mixed-monitor DPI, grouped-category tooltips, known-color consistency with Overview, empty/partial/missing-analysis states, evidence expansion and review actions, positive/negative/neutral comparisons, and repeated scrolling/navigation during a refresh. Confirm that saved-scan identity remains visible and no scroll/disclosure action starts analysis. No personal-folder or whole-drive testing is needed to review these changes.

Ready for manual review. No commit or push.
