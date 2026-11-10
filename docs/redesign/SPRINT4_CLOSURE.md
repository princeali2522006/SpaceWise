# Sprint 4 closure

User-reported native Windows review: all 27 manual checks passed. This report distinguishes that report from automated/offscreen checks performed here.

Final closure suite: **255 run, 253 passed, 2 skipped, zero failures/errors**. Existing environment-dependent symlink cases remain skipped. The full log is `corrections/test-results.txt`. The suite includes literal untrusted metadata/tooltips, threshold validation and 64-bit signals, duplicate verification/mutation/cache/cancellation, scanner coverage, history integrity and read-only recommendations tests. No existing test was removed. The width-fill test now explicitly supplies a sufficiently wide page; new tests require horizontal overflow rather than crushed headings at minimum width.

Reviewed the complete Sprint 4 changes: shared light design tokens/components, Overview, Explorer filters and navigation, Duplicates presentation/progress coalescing, Cleanup layout, History styling and placeholders; associated regressions and isolated benchmark diagnostics. `git diff HEAD -- core ui/worker.py` is empty. Scanning, hashing, duplicate verification, cache persistence and database schemas are unchanged. Existing reveal commands use argument lists, not shell interpolation; metadata is plain text with escaped rich tooltips. No new network, elevation or destructive file capability was added. Benchmark writes/mutation are limited to its own generated temporary fixtures.

## Resize regression

Cleanup's percentage widths with a 48-pixel floor squeezed labels regardless of their text. Column floors are now 132/220/88/116/142 logical pixels, increased when font measurements plus padding/sort indicator require more. The filename/group receives remaining width. When the total exceeds the viewport, the existing horizontal scrollbar exposes the remaining columns. Widths are recalculated after resize/show and deferred layout, so shrink/enlarge cycles recover. Sorting, row selection, interactive resizing and tooltips remain.

The shared theme styled header sections but not the unused header viewport and corners. These surfaces could inherit a dark native palette. A new dark-palette pixel regression reproduced a black unused header region during development; explicit header/viewport, table corner-button and scroll-corner styling plus palette fills now make it white. No covering widget was used. All configured Overview, Explorer, Duplicates and Cleanup tables share this fix. The exact native screenshot was not attached to this turn, so the Windows-specific paint sequence itself was not reproduced.

Cleanup detail headings wrap, the path chooser no longer expands its size hint to long entries, and the read-only path editor scrolls horizontally without expanding the page. A long adversarial path test verifies exact text, scrolling and unchanged selected path.

Repeated 1180/900/1500/900/1500 widths rendered at scale 1 and 1.5. Inspected `resize/resize-1-900.png`, `resize/resize-4-1500.png` and `resize/dpi150/resize-1-900.png`: light header, readable Category, narrow-view horizontal scrollbar and restored wide layout. Offscreen Qt/Fusion scaling is not a substitute for native mixed-monitor DPI transitions. User should review this final small resize fix natively.

## Artifact and scope review

Sprint 4 audit/redesign evidence comprises 158 documentation/script/JSON/text/PNG files, 11,012,772 bytes total, largest 167,023 bytes. Captures use fabricated display data. No database, cache, executable, unexpected extension, or large individual artifact is included. A targeted private-key/cloud-token pattern scan found no matches; this is not an exhaustive secret scanner. Machine paths in test tracebacks refer to this development workspace, not scanned personal content. Existing ignore rules exclude local databases, virtual environments and Python caches. The unrelated untracked `benchmarks/SPRINT_3_1_CLOSURE.md` is deliberately excluded from this commit.

## Remaining technical limits

- Native DPI, theme and accessibility behavior still needs review after the resize fix; prior 27 checks were reported by the user.
- The reported 627-second duplicate run remains undiagnosed; controlled profiling points to durable per-hash cache writes for small files, not a proven explanation of that dataset. Verification and cache policy remain unchanged.
- Existing cache metadata/sample invalidation limits, extension-based categories and logical-path versus physical-disk semantics remain documented in the earlier reports.

Sprint 4 is verified for local commit. No push. Sprint 5 changes, if subsequently requested, are outside this closure commit.
