# SpaceWise — Sprint 4, Task 4.1: UI/UX audit

Date: 3 November 2026. Baseline: `3838f663c907978b7f932eb8b54c548a5e0658e8`.
Status: inspection and planning only; implementation requires approval.

## Executive assessment

SpaceWise already has a useful foundation for the proposed redesign: Segoe UI,
mostly neutral surfaces, explicit read-only actions, model-backed large result
tables, background workers, reusable progress, and working History navigation.
A replacement UI framework or a broad rewrite is unnecessary.

The highest-value changes are shared layout/typography tokens, accessible text
contrast, a responsive page header, more room for Cleanup results, and a less
verbose progress/status hierarchy. Preserve verified/unverified distinctions,
hard-link caveats, partial coverage, historical-state restrictions, and safe
file-reveal behavior throughout.

Several previously reported problems have already received functional fixes.
Search submission, duplicate analysis duration, and reopening previous scans
are implemented. Duplicate selection and threshold editing are substantially
better supported than those reports imply. Their remaining issues concern
presentation, density, or discovery, rather than absent functionality.

## Evidence and boundaries

**Source inspection:** `main.py`; every Python module under `ui/`; relevant
scanner/result, duplicate, recommendation, and History data definitions; UI tests.
Source references below use repository paths and current line numbers.

**Rendered and visually inspected:** twelve offscreen Qt/Fusion captures of the
existing widgets, using fabricated in-memory results. Normal captures are
1180×760; three minimum-size captures are 900×620. Existing Windows Segoe UI
regular/bold/italic/semibold and symbol fonts were registered only inside the
audit process. The offscreen backend initially exposed no font families; initial
missing-glyph captures were regenerated after loading fonts. They are not evidence
of a production font defect.

No scans, hashing, recommendation analysis, saved-user-history access, database
workers, file reveal, or clipboard actions were started by the capture script.
Drive discovery was mocked; displayed paths do not designate data that was read.
Progress and historical display states were injected, not reached through live
operations. These captures validate layout in this controlled rendering context,
not end-to-end interaction or native Windows accessibility.

**Not verified visually:** native dialogs/menus; actual pointer hover and keyboard
focus transitions; high-contrast mode; Windows Narrator; 125–200% DPI; multiple
monitors; long-running real operations; every error/no-match combination. Existing
README images were not treated as current-version evidence.

**Automated checks:** 52 relevant UI tests passed, zero failures/skips, across
`test_activity_panel.py`, `test_cleanup_ui.py`, `test_explorer.py`,
`test_history_ui.py`, and `test_scan_modes.py`. The existing Qt packages were used
through the documented `.venv/Lib/site-packages` path workaround; nothing was
installed. Tests establish behavior, not aesthetic quality or accessibility
conformance. The entire application suite was not rerun for this inspection task.

### Capture index

| Evidence | Captured state |
|---|---|
| [01](01-overview-empty.png) | Dashboard before a scan |
| [02](02-cleanup-empty.png) | Cleanup without a completed scan |
| [03](03-overview-results.png) | Dashboard populated, six fabricated files |
| [04](04-explorer-results.png) | Explorer populated |
| [05](05-duplicates-results.png) | Verified group plus unverified file, selected result and duration |
| [06](06-cleanup-results.png) | Duplicate, installer, and large-file recommendations |
| [07](07-history-results.png) | Two fabricated History cards |
| [08](08-settings.png) | Existing Settings placeholder |
| [09](09-explorer-minimum.png) | Explorer at 900×620 |
| [10](10-cleanup-minimum.png) | Cleanup at 900×620 |
| [11](11-duplicates-progress-minimum.png) | Duplicate progress at 900×620 |
| [12](12-saved-scan-banner.png) | Fabricated saved-scan display and global banner |

[render_audit.py](render_audit.py) reproduces the captures without changing app
source. [render-notes.json](render-notes.json) records sizes/font loading and
heuristic single-line text-overflow checks. Those heuristics supplement, rather
than replace, image inspection. Screenshot contents are synthetic, not measured
storage or duplicate-verification findings.

## 1. Current architecture

| Area | Implementation and responsibility |
|---|---|
| Entry point | `main.py`: QApplication, application identity, Fusion style, MainWindow. |
| Application shell | `ui/main_window.py:87`: 1180×760 default, 900×620 minimum; horizontal shell, fixed 205 px sidebar, six-page QStackedWidget, saved-scan banner above content. |
| Navigation | `SECTIONS`, exclusive QButtonGroup and checkable QPushButtons. Dashboard, Explorer, Duplicates, Cleanup, History, Settings. History loads lazily; Settings is a placeholder. |
| Coordination | MainWindow owns fresh/historical results and worker lifecycles; coordinates cross-page data, history load/save, cancellation, close-after-cancel, and analysis gating. Keep that wiring separate from cosmetic changes. |
| Dashboard | `ui/dashboard_page.py`: scan controls, metadata/status, four StatCards, outer scroll area, painted donut/category drilldown, largest files and subfolder QTableWidgets. |
| Explorer | `ui/explorer_page.py`: model-backed QTableView, asynchronous filename/category/personal-location filtering and sorting, context-menu reveal. |
| Duplicates | `ui/duplicates_page.py`: result model/proxy, selected-file-path model, vertically split master/detail tables, analysis states and safe path actions. |
| Cleanup | `ui/cleanup_page.py`: metric-card factory, category and threshold controls, recommendation model/proxy/table, always-present details panel and path actions. |
| History | `ui/history_page.py`: searchable/sortable scrollable cards, 50-record display batches, open/rescan/remove/refresh, loading and integrity messages. |
| Shared feedback | `ui/activity_panel.py`: one-second elapsed timer, indeterminate progress, details and cooperative-cancel button; reused on four pages. |
| Shared formatting | `ui/formatting.py`: size and timestamp text. Duplicate duration formatting is separately local to `duplicates_page.py:52`; History repeats timestamp formatting. |
| Background work | `ui/worker.py`: QThread workers with progress/completed/failed/cancelled signals. Explorer also uses a bounded thread pool, generation cancellation, and a polling QTimer. |

There is no separate style/token module. The main stylesheet is embedded in
`MainWindow._apply_styles` (`ui/main_window.py:211–407`). Dashboard has additional
inline category colors and custom-painted fonts/colors. Page layouts repeat
construction patterns instead of sharing a page shell/header.

## 2. Previously reported usability concerns

The status describes current evidence, not an assumption that an old report is
still valid. “Already resolved” refers to the original missing behavior; further
polish or native verification can still be appropriate.

| Concern | Status | Current evidence and remaining work |
|---|---|---|
| Cleanup clutter/awkward layout | **Confirmed in current implementation** | Source stacks title/action, metrics, scope, filters, summary, safety/status, results and persistent details. Captures 02/06/10 show the imbalance: empty details dominate before analysis; only roughly one result row remains visible at minimum size. |
| Unclear duplicate-selection feedback | **Partially resolved** | Selected row, filename/group title, copy/savings summary, first-path selection and identity restoration after sorting exist (`duplicates_page.py:579–639`; selection regression tests). Capture 05 clearly identifies the selected unverified file. The 3 px left border is applied to every selected cell, producing repeated blue separators rather than one row indicator. |
| Seemingly redundant duplicate-result sections | **Partially resolved** | Current upper table is results/groups and lower table is paths for the selected result, not two copies of the same data. Preserve both functions. Summary, detailed counters, state paragraph and detail summary still repeat verification/savings language; “Containing folder” and “Full path” repeat location information. Capture 05 shows the density. |
| Heading spacing/alignment | **Confirmed in current implementation** | Most pages use 30/26 px margins; History uses 26/22. Dashboard/Explorer/Cleanup use title stacks with 3 px spacing, Duplicates/History use separate outer-layout rows. Outer spacing varies 10/12/14/16/18. Source alone establishes inconsistency; captures show different vertical rhythms. |
| Excess whitespace below tables | **Partially resolved** | Dashboard tables already fit their rows and forward wheel scrolling to the page (`_fit_table_height`, regression tests). Explorer intentionally expands to fill the viewport; blank space with six rows in capture 04 is not evidence of an incorrect row count. Duplicates has 150 px table minima and a splitter; Cleanup's empty details are visibly oversized. Fix by context rather than globally shrinking all tables. |
| Explorer filter labels confusing | **Confirmed in current implementation** | Category and location combos have no persistent field labels; “Personal files” has no inline definition. It means matching Windows known-user-folder paths among already scanned rows, not ownership, file sensitivity, or a new personal-folder scan. Source `explorer_page.py:186–200` and `_filter_file_rows`. Captures 04/09 show the ambiguity. |
| No search-submission feedback | **Already resolved** | Explorer Enter shows a matching-file count or “Updating search results…” without restarting filtering (`_handle_search_return`). History Enter shows matching scans. Dedicated tests cover both. Live filtering remains implicit while typing; a stable visible count/busy state would be additional polish. |
| Difficult threshold adjustment | **Partially resolved** | Editable MB/GB input, plus/minus, 1 MB minimum, bounds, validation/reversion, and local candidate re-filtering exist; tests cover units, minimum, direct entry and cached re-filtering. Age is an editable spin box. Adaptive 1/10/100 MB steps are not explained in the UI; labels “Age ≥”/“Large ≥” are terse and the control row is dense. |
| Heavy focus outlines | **Requires manual visual verification** | Source declares mostly 1 px focus borders, not a heavy global outline. Category/nav/checkbox focus uses different gray values. Selected-cell blue bars are selection styling, not proof of a focus defect. Keyboard and pointer focus sequences were not inspected natively. Do not remove focus visibility to make the UI calmer. |
| Inconsistent hover states | **Requires manual visual verification** | Rules already exist for buttons, category/nav controls, fields, sortable headers, table rows, checkbox indicators and scrollbars; mouse tracking is enabled. State specificity and dynamic History buttons still need interaction checks. The one-time cursor/event-filter setup does not automatically configure newly created History card buttons. No native hover sequence was performed. |
| Difficulty revisiting previous scans | **Already resolved** | History navigation, search/sort, Open Scan, Rescan Location, lazy load, cancellation, and persistent Saved Scan/Exit banner are implemented and covered by tests. Capture 07 and 12 show the presentation. Native discoverability with a real user's workflow remains a usability question, not a missing feature. |
| Duplicate scan/analysis elapsed time unclear | **Already resolved** | Completed duplicate analysis has `Analysis time: 14 min 32 sec` in capture 05; missing legacy timing is left blank rather than invented. Running ActivityPanel has elapsed time; detailed duplicate progress also contains elapsed text. Scan time is separate in Overview/History. Narrow progress text clips in capture 11, so consolidate the two running-time presentations. |

## 3. Design-system inventory and comparison

### Colors and surfaces

| Role | Current values/use | Proposed direction and recommendation |
|---|---|---|
| Main background/surface | Global QWidget white `#FFFFFF`; sidebar `#F6F7F9`; cards white. | Separate canvas `#F7F8FA` from surface `#FFFFFF`; avoid assigning an opaque background to every child widget. |
| Primary text | `#17191D`; donut `#15171A`; dark primary buttons use `#17191D`. | Unify text to `#181B21`; retain calm dark primary actions or use the single blue accent sparingly, after design approval. |
| Secondary text | `#747C88`, chart `#737B87`, banner `#525A65`, headers `#616975`, navigation `#434953`. | Define intentional secondary vs label/heading roles; proposed `#667085` is a stronger secondary text baseline. |
| Faint/disabled text | Footer `#9AA1AB`; disabled `#9BA1AA`/`#AEB3BC`; disabled primary text `#E4E5E7` on `#8E9299`. | Keep disabled distinct, but do not use disabled contrast for important metadata. |
| Borders | `#E7E9ED`, inputs `#DFE2E7`, details `#ECEEF1`, row separators `#F0F1F3`. | Start with `#E5E7EB`; retain stronger control boundaries where required for legibility/focus. |
| Neutral state fills | Nav hover `#ECEEF2`, pressed `#E1E3E7`, checked `#E7E9ED`; generic hover `#F1F2F5`, pressed `#E5E7EB`; secondary hover `#F6F7F9`; details/alternating rows `#FAFBFC`; empty `#FBFBFC`. | Define a small set of surface/hover/pressed/selected tokens instead of near-duplicates. |
| Accent/state blues | Focus `#8CA4D7`; row selection `#DBE5FA`; selected duplicate borders `#5579BD`; input selection `#E9EDF7`, popup selection `#E9EDF2`. | One accent `#4865D9` plus derived tints; distinguish keyboard focus from selection and hover. |
| Warning | History integrity text `#8B4B12`. | Preserve meaningful warning semantics, even in a monochrome-led design; use text/icon as well as color. |
| Progress/scrollbars | Progress `#202328` on `#ECEEF2`; scrollbar `#C9CDD4`, hover `#AEB4BD`; chevrons `#656C76`. | Reuse the same neutral/accent role system and keep activity indeterminate when no trustworthy denominator exists. |

Dashboard category palette (`ui/dashboard_page.py:29–41`): Videos `#6268E8`,
Images `#3ECB86`, Documents `#F5BB37`, Audio `#EF6AA3`, Archives `#FF824D`, Code
`#48AEE8`, Installers `#AA77D4`, Virtual Machine Disks `#CC6C54`, Disk Images
`#607D8B`, Databases `#4C9A8A`, Other `#AEB5C0`. Colors are used for both chart
segments and category-button text. This is the largest departure from the
monochrome/one-blue direction. Prefer neutral text with explicit labels/values;
consider neutral chart segments and a blue selected category, while retaining
enough non-color information to distinguish categories. Do not remove categories.

Calculated source-color contrast, using sRGB relative luminance:

| Pair | Ratio |
|---|---:|
| Current secondary `#747C88` on white | 4.22:1 |
| Proposed secondary `#667085` on white | 4.97:1 |
| Proposed secondary on `#F7F8FA` | 4.68:1 |
| Current yellow category text on white | 1.74:1 |
| Current green category text on white | 2.08:1 |
| Proposed accent `#4865D9` on white | 5.07:1 |

These are role-level calculations, not a complete accessibility certification.
Use 4.5:1 for normal informational text as a design target; W3C's
[Contrast Minimum guidance](https://www.w3.org/WAI/WCAG22/Understanding/contrast-minimum.html)
explains that threshold and its exceptions. This is a useful design benchmark
for the native app, not a legal-compliance conclusion. Keep visible keyboard
focus as explained by [W3C Focus Visible](https://www.w3.org/WAI/WCAG22/Understanding/focus-visible.html).

### Typography, spacing and geometry

| Item | Current implementation | Recommendation |
|---|---|---|
| Font | Global Segoe UI 10 pt; custom donut fonts independently created. | Reuse Segoe UI; derive painted and widget roles from the same font definitions. |
| Hierarchy | Page 20 pt/700; brand 16/700; metrics 18/650 or compact 16/650; sections 10.5/650; nav 9.5; supporting text 9; footer and chart captions 8. | A smaller documented set of page/section/body/metadata/metric roles. Validate actual weights and DPI; avoid shrinking safety text to save space. |
| Spacing | Margins 30/26 and 26/22; many 2/3/5/6/7/9/10/14/18/22/26/28/30 values, alongside 8/12/16/24. | Consolidate layout spacing onto 4/8/12/16/24 logical px; use explicit exceptions only for painted strokes and compact controls. |
| Radii | Cards 10; tables/History/activity 8; controls/details 7; combo corners 6; categories/scrollbars 5; scrollbar handle 4; checkbox focus 3; progress 2. | 8 px surfaces/inputs and 6 px compact controls are a reasonable provisional subset; keep deliberate smaller progress radii. |
| Responsive behavior | Fixed sidebar; horizontal toolbars; minimum combo widths; fixed threshold widths; no general responsive breakpoint system. | Stack toolbars/filters when content is narrow, allow labels to wrap/elide predictably, and prioritize usable results area at 900×620. Qt layout pixels are logical; do not equate them blindly to physical DPI pixels. |

### Tables, buttons, navigation and feedback

- **Tables:** model-backed Explorer/Duplicates/Cleanup; bounded QTableWidgets for
  Dashboard. Interactive headers, numeric sorting, row selection, tooltips, no
  editing, and elision already exist. Dashboard row-fit/outer scrolling differs
  intentionally from full-page result lists. Cleanup has proportional columns
  and 30 px rows. Other row heights/wrapping and default widths vary. Some
  default table headers center text while Dashboard explicitly left-aligns its
  first column. Define a common density/alignment policy without replacing models.
- **Duplicated stylesheet rules:** `QHeaderView::section` appears twice, first
  with 6×8 padding and `#F3F5F7`, later with 9 px padding and `#F7F8FA`;
  table-item padding is declared as 4×6 then overridden to 7 px. SearchInput has
  specific padding/focus rules alongside generic field rules. This is stylesheet
  precedence debt rather than two independent design systems.
- **Buttons:** dark primary, bordered secondary, quiet category buttons,
  checkable navigation, special plus/minus controls. Hover/pressed/disabled/focus
  states already exist. Standardize their roles, dimensions and spacing; keep
  cancel/reveal actions clearly named and read-only.
- **Navigation:** checked nav uses neutral fill/weight; focus has a separate
  border. Footer still reads “Sprint 3.” There are no stored collapse/resizing
  controls or explicit keyboard mnemonics. Keep all six destinations; do not
  silently turn Settings into a real feature in a styling task.
- **Icons:** Unicode glyphs (`⌂`, `▤`, `▢`, `♧`, `◷`, `⚙`, brand `▱`) plus category
  bullets, a custom-painted combo chevron, and QSS spin arrows. No reusable icon
  component or consistent icon-size/stroke system. Replace symbols only after
  approving an icon approach; text labels must remain available.
- **Feedback:** inline status labels and banners, ActivityPanel, empty messages,
  selection details, tooltips, and QMessageBox information/warning/question.
  Native directory selection uses QFileDialog. Dialog/menu styling is not
  separately specified. Failure and cancellation often report the same event
  in multiple labels and sometimes an additional modal; reduce repetition while
  preserving actionable details and previous-result labeling.
- **Accessibility:** several explicit accessible names exist in Cleanup, History
  search, search-count feedback, and duplicate duration. Source has no explicit
  `setBuddy`, `setTabOrder`, or `setShortcut` calls. Qt defaults still supply some
  keyboard behavior and accessible names, so their absence is a gap to test,
  not proof that all controls are inaccessible. Explorer reveal is context-menu
  only, unlike the explicit path-action buttons on other pages.

## 4. Screen-by-screen recommendations

### Shell and navigation — high priority, medium integration risk

**Structure/strengths:** clear six-destination sidebar, persistent page stack,
visible checked state, global saved-scan banner and explicit return/rescan actions.
The same completed ScanResult is coordinated across screens. Capture 12 makes
the historical context obvious.

**Problems:** fixed 205 px width; inconsistent Unicode icon language; stale
Sprint 3 footer; global white QWidget backgrounds create white strips inside
tinted panels/brand/footer in the captures. Style and worker orchestration live
in the same large module. Dynamic History controls miss the one-time interactive
cursor initialization.

**Proposal:** shared token/style module, narrowly scoped surface backgrounds,
consistent text+icon navigation, a shared page header, and a stable saved-context
banner. Keep Dashboard naming unless “Overview” is explicitly approved across
navigation, page copy and tests. Do not move worker/state ownership in a cosmetic
patch. Native keyboard/hover/DPI checks are still needed.

### Dashboard / proposed Overview — high priority, medium risk

**Structure/strengths:** three scan modes, selected-vs-last-scan context, four
metrics, category drilldown into Explorer, logical-vs-drive usage distinction,
coverage notes, outer scrolling and bounded top-file/subfolder tables.

**Problems:** scan entry actions occupy two rows plus metadata/status rows before
results; two dark primary actions compete. Bright category text is low contrast.
Largest-file rows wrap long paths, consuming substantial height; default column
widths can require horizontal scrolling inside a half-width card. Detail controls
are present before category selection. Captures 03/12 show uneven card density;
there is no evidence that all table whitespace is a regression.

**Proposal:** one clear scan-action hierarchy with all modes retained; compact
context block; neutral category labels; explicit selected-category styling;
consistent row density and complete-path tooltips; responsive card stacking
instead of squeezing two wide tables. Preserve empty/zero-byte categories,
coverage explanations and numerical sort roles. The known overlapping-root
summary defect from Sprint 3.1 is a separate correctness backlog item, not a UI
problem to conceal or fix in this audit.

### Explorer — high priority, medium risk

**Structure/strengths:** model-backed table; cancellable asynchronous search/sort;
filename tooltips; composable filters; Enter feedback; safe reveal/error handling.

**Problems:** filters share the title row and lack explicit category/location
labels; “Personal files” is undefined. Capture 09 confirms subtitle clipping at
minimum width and crowded control placement. Large blank table space for a small
dataset is an expanding viewport, not lost data. No persistent result count is
shown until search submission; native keyboard access to reveal needs checking.

**Proposal:** title/context row followed by a responsive labeled filter bar;
“Category” and “Location” labels with a plain explanation that Windows-user-folder
filtering only filters scanned results. Keep “Search filenames” accurate: current
search does not search contents or full paths. Add persistent visible/total count,
nonintrusive updating/no-match states, and a keyboard-accessible reveal action.
Keep async generation guards, numeric sorting, category navigation and clearing
search behavior. Do not replace the table model with per-row widgets.

### Duplicates — high priority, medium-to-high risk

**Structure/strengths:** group/unverified master list, selected paths detail,
verified-copy versus path-count distinction, recoverable-byte semantics, active
and completed timing, preserved group identity after sort, safe path actions.

**Problems:** repeated explanation/counter/state paragraphs precede results;
per-cell selection borders fragment a row. Fixed initial column widths produce
horizontal scrolling and hide part of verification detail. The same path is
represented in filename/folder/full-path columns. Capture 11 confirms truncated
running counters and severely compressed detail/action space at 900×620.

**Proposal:** one summary plus concise state message; secondary telemetry in a
disclosure area; retain two purposeful master/detail views with an adjustable
split; one coherent row-selection marker and prominent selected-result identity;
one elapsed-time presentation. Provide full path without requiring redundant
always-visible location columns. Do not merge unverified candidates into verified
groups or remove verification/cache limitations. Risk comes from preserving
selection/proxy mapping and state transitions, not from changing hashing.

### Cleanup — highest layout priority, medium-to-high risk

**Structure/strengths:** separate duplicate savings and review-only categories,
editable bounded thresholds, local re-filtering of candidates, sortable model,
read-only path detail, explicit no-deletion promise and historical gating.

**Problems:** three cards and multiple text rows compete with a large persistent
details panel. Capture 02 shows a mostly empty detail panel before analysis.
Capture 06 gives only a few visible recommendation rows; 10 gives about one and
compresses path/actions. Summary and status repeat checked/unavailable counts.
Short filter labels and unexplained adaptive steps reduce clarity. Details are
largely non-wrapping; the path is repeated in a text area and selector.

**Proposal:** compact metrics/context, labeled filters that reflow, one summary,
and selection-driven or collapsible/resizable details with usable results height.
Keep complete paths accessible and copy/reveal actions visible. Clarify “Installer
age” and “Minimum file size,” units, validation and step rules. A unit-selector
control is a proposal only; preserve current numeric bounds/conversion semantics.
Do not add deletion, combine review totals into guaranteed savings, or trigger
new filesystem analysis when changing an already analyzed threshold.

### Scan History — medium priority, medium risk

**Structure/strengths:** search, four sort orders, refresh, incremental card
display, date/location/size/count/backend, coverage/integrity warnings, safe
remove confirmation, load cancellation and saved-state integration.

**Problems:** 26/22 margins depart from other pages; three equal-weight buttons
repeat on every card; metrics are long, unwrapped lines; formatted dates are
implemented twice. New card controls do not inherit the initial cursor wiring.
Capture 07 is readable for two records; many cards/long metadata need further
native visual checks. Revisiting scans is already functional.

**Proposal:** align to shared header/spacing; Open Scan as the clear primary card
action with rescan/remove secondary; keep removal labeled as a history operation.
Wrap/elide metadata with full details available. Retain 50-record paging and
integrity errors; do not introduce a schema migration or force all history rows
into memory merely to simplify layout.

### Dialogs, menus, shared states and Settings — medium/low priority

**Strengths:** descriptive unavailable-file messages; default-No removal
confirmation; native folder picker; read-only context menus; real cancellation
and historical restrictions rather than simulated completion.

**Problems:** no shared dialog/message policy or menu-specific design rules;
tooltip-only explanations are hard to discover. Historical warnings and scan
context are repeated. Settings remains a centered “Coming soon” screen.

**Proposal:** standardize dialog titles/action verbs and inline status severity;
support keyboard-invoked context actions; share empty-state and message patterns.
Keep visible keyboard focus. Style the existing Settings placeholder consistently
without adding unapproved settings. Native dialog/menu inspection is required.
Risk is low for copy/style, higher if dialogs are replaced or state wiring moved.

## 5. Reusable component plan

| Existing asset | Reuse strategy |
|---|---|
| ActivityPanel | Keep timer/cancel lifecycle; introduce wrapping/structured counters and optional compact mode. Preserve indeterminate progress where appropriate. |
| StatCard and Cleanup metric factory | Consolidate their visual shell and typography after comparing their different data semantics; avoid making every card the same fixed height. |
| Dashboard `_make_panel` and detail/history cards | Extract a surface/section pattern with explicit background and spacing; retain each page's content. |
| Formatting helpers | Share duration/timestamp presentation without changing stored values, timezone policy, or missing-value behavior. |
| Existing models/proxies | Retain all; standardize table configuration, headers, selection, tooltips and density around them. |
| Copy/reveal actions | Share presentation and accessibility conventions first. Any future logic consolidation must preserve unavailable-path checks and read-only behavior. |
| Saved-scan banner and page scope banners | Common context presentation with concise page-specific details; keep fresh/historical state transitions intact. |
| Current status/empty labels | Common state component supporting ready/loading/empty/no matches/partial/error/cancelled; do not reduce all states to an empty table. |
| Existing primary/secondary/nav styles | Keep their roles, reduce duplicate QSS, and define all interaction states centrally. |

Prefer small UI primitives and configuration helpers over a new universal
page/table abstraction. The result models and domain contracts already differ
for good reasons.

## 6. Proposed Sprint 4 roadmap

These are proposed tasks, not implementation authorization. Acceptance checks
apply to existing features and the new presentation. Keep scanning, duplicate
verification, storage schemas and backend selection outside these patches.

### 4.2 — Shared tokens and stylesheet cleanup — high

**Scope:** move existing style definitions behind named roles; then apply the
approved neutral/blue palette, Segoe hierarchy, spacing and radii. Split extraction
and visual token changes into separately reviewable patches.

**Acceptance:** no conflicting duplicate header/item-padding selectors; cards and
child labels have intentional backgrounds; normal informational text meets the
agreed contrast target; visible focus, hover, selection and disabled states are
distinct; all six pages keep their content and signals.

**Regression:** `test_global_interaction_feedback_styles_and_cursors`,
all-six-navigation test, ActivityPanel test, and the current UI suite. Replace
literal old-color assertions intentionally rather than treating old hex values
as requirements. Add rendered state samples and manual keyboard/contrast checks.

### 4.3 — Shared page header, navigation and context — high

**Scope:** consistent margins/title/subtitle/actions; responsive filter/action
placement; nav icon/label alignment; footer; saved-context banner.

**Acceptance:** no clipped titles/actions at 900×620; consistent page gutters;
checked destination tracks displayed page; saved/fresh context survives navigation;
all scan modes and Settings placeholder remain available. Approve any rename to
Overview before applying it globally.

**Regression:** six-page navigation, shared Dashboard/Explorer ScanResult,
saved-scan opening/exiting, rescan and busy-state tests. Add size/DPI geometry
checks and a keyboard navigation pass; do not assert exact screenshot pixels
across different Windows font/DPI configurations.

### 4.4 — Overview action and result hierarchy — high

**Scope:** scan-action grouping, metric spacing, neutral category styling,
responsive result cards/table density.

**Acceptance:** scan scope and logical-versus-drive bytes remain explicit; category
drilldown works; zero-byte categories, empty folders and coverage notes remain;
no unnecessary nested vertical scrolling; full paths remain discoverable.

**Regression:** Dashboard table expansion/sorting/wheel-forwarding tests, category
navigation, partial/zero-byte tests, drive-usage separation and cancellation tests.
Review long paths and many categories at minimum/default/maximized sizes.

### 4.5 — Explorer filter clarity and feedback — high

**Scope:** labeled category/location controls, definition of user-folder filtering,
responsive toolbar, persistent result count/updating/no-match states.

**Acceptance:** query/category/location remain composable; Enter feedback persists
without restarting work; clearing search retains category; stale async results
cannot overwrite newer queries; no-match differs from no scan; keyboard reveal
is reachable and does not execute files.

**Regression:** existing filter-combination, Enter count, personal roots, async
numeric sorting, large-model, context-menu and unavailable-file tests. Add
rapid-query/sort-state and narrow-header accessibility checks.

### 4.6 — Duplicates selection and status hierarchy — high

**Scope:** coherent row selection, purposeful master/detail layout, concise status,
single running-time display, readable telemetry and responsive path columns.

**Acceptance:** selected filename/group remains identifiable after sorting;
verified/unverified rows and savings exclusions stay explicit; every selected
group path is accessible; busy/cancelled/failed/no-candidate/legacy-timing states
are distinct; primary actions and cancellation remain reachable at minimum size.

**Regression:** selection identity/sort/duration, all-path/copy/reveal, unverified
reason, progress counters, missing timing, thousands-of-groups, cancelled/empty
and unavailable-file tests. Keep domain duplicate tests unchanged and passing.

### 4.7 — Cleanup results-first layout and threshold usability — high

**Scope:** compact metadata, results/detail balance, hidden/collapsed empty details,
labeled threshold editing with explicit units and validation.

**Acceptance:** at least three complete recommendation rows are visible at
900×620 when results exist and progress is inactive; all details/actions remain
reachable by scrolling or resizing; no blank detail editor dominates an empty
state; input bounds, conversion, adaptive stepping (if retained), and cached
re-filtering remain correct. Duplicate savings stay separate from review-only
large/installer bytes; no destructive action is introduced.

**Regression:** threshold minimum/steps/units/direct validation, cached candidates,
category/details/read-only actions, missing/inaccessible paths, sorting and
table-width tests. Preserve concurrent duplicate/recommendation worker behavior.
Add empty-to-results and narrow-layout interaction checks.

### 4.8 — History presentation and safe revisit flow — medium

**Scope:** shared header, clearer card hierarchy, concise/wrapping metadata,
dynamic interaction states and consistent saved-context presentation.

**Acceptance:** Open/Rescan/Remove remain distinct; removal confirmation clearly
affects saved metadata only; integrity errors remain visible with Open disabled;
loading/cancellation restores controls; search/sort/page-size behavior is unchanged;
historical duplicate/cleanup analysis remains gated until rescan.

**Regression:** save/open snapshot, search/sort, exit without fresh results,
backend-label visibility, failed/cancelled loading; add many-card, long-path,
dynamic keyboard/cursor and remove-confirmation checks using a temporary database.

### 4.9 — Accessibility, dialogs and final polish — medium

**Scope:** field names/buddies/tab order, menu keyboard access, unified feedback,
native dialogs, focus/hover/disabled states, DPI and high-contrast review.

**Acceptance:** full scan/filter/selection/cancel/revisit paths work without a
mouse; focus never disappears; status changes are understandable with Narrator;
100/125/150/200% DPI and minimum-size controls remain operable; normal text contrast
targets hold; Settings remains an intentional placeholder. Do not introduce
web-style focus pseudo-selectors without checking Qt stylesheet support.

**Regression:** complete existing automated suite plus explicit QTest keyboard
flows and manual Windows checks. Review screenshots across empty, busy, completed,
partial, failed, cancelled, saved and no-match states before final acceptance.

## 7. Remaining visual checks requested from the user

No personal-folder scan or user-data screenshot is needed. Use an isolated test
folder or fabricated/demo results and redact paths if sharing screenshots.

1. At your usual Windows scaling, compare normal/maximized and 900×620 Explorer,
   Cleanup and Duplicates; confirm the cramped/clipped cases from 09–11 reproduce
   natively. Share screenshots including the window size and scaling setting.
2. Tab/Shift+Tab through sidebar, search, combos, threshold controls, tables,
   detail actions and Cancel; capture any focus ring that feels excessive or
   becomes invisible. The audit did not establish a heavy-outline defect.
3. Check normal/hover/pressed/selected/disabled combinations, including selected
   rows under the pointer and newly loaded History cards. Confirm cursor states.
4. Inspect the folder picker, unavailable-file information/warning dialogs,
   Remove Scan confirmation and context menus; these were reviewed in source only.
5. Check Windows high-contrast mode, Narrator announcements, and changing monitors
   or scaling between 100–200%; offscreen captures do not establish these outcomes.
6. Review long paths, no-match searches, many groups/scans, incomplete coverage,
   cancelled operations and saved-scan transitions. Confirm the hierarchy remains
   clear without hiding safety or historical-data limitations.

## 8. Change boundary and next approval

Only audit artifacts were added under `docs/audits/sprint4-ui/`: this report,
the rendering helper, twelve PNGs, and rendering metadata. No application code,
algorithms, verification, tests, backend selection or database schema was modified.
Nothing was committed or pushed. The pre-existing untracked
`benchmarks/SPRINT_3_1_CLOSURE.md` was left untouched.

Recommended first approval: **4.2 shared design foundations**, followed by the
responsive page header and the screen-by-screen tasks in the order above. Approval of
this report should identify which proposed design tokens and UI tasks may be
implemented; no implementation begins as part of this audit.
