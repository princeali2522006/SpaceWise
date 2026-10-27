# Task 4C: fixture record reconciliation

`reconciliation.py` consumes parsed V2/V3 records, an explicit fixture root, an
independent `ExpectedEntry` manifest, and a `FixtureMetadataAdapter`. It makes no
direct OS calls, enumerates nothing, and is not imported by production selection.
The supplied metadata adapter remains the sole I/O boundary and owns its handles.

## Inputs and completeness

The manifest is a test oracle supplied independently of record reconstruction. It
contains the root under relative path `""`, every accepted directory/file path,
expected volume/file identity, sizes, attributes, directory status, and link counts.
All entries must be accessible and unexcluded. Metadata snapshots are validated
again, including reparse/deletion checks. An excluded or inaccessible entry makes
the whole submitted batch fail; there is no partial-coverage result in this experiment.

The root identity anchors the graph. Do not submit a USN root record: its parent
outside the fixture is intentionally not reconstructed. All records in one invocation
must use the same V2 or V3 identifier width and the manifest's volume identity.
Unrelated outside records are rejected, not filtered silently. Mixed-width identities
are never converted or truncated.

Every non-root manifest entry must have exactly one reconstructed directory entry.
Record slots are `(parent identifier, case-insensitive name)`, not file identifiers.
Files may have multiple slots referencing one identity. Directories must have one
unambiguous path; directory hard-link/alias graphs are unsupported. Duplicate slots,
conflicting identities, missing/non-directory parents, cycles, and unanchored paths
fail before metadata enrichment. Graph walking is iterative to avoid recursive
Python call-stack limits.

Filenames must be single Windows components. Separators, traversal, streams, device
aliases, control characters, trailing dots/spaces, and invalid Unicode are rejected.
Manifest paths use forward slashes. Comparisons use a Python Windows-style lowercase
policy without Unicode normalization. Unicode spelling is preserved using the
independent manifest after graph comparison. This is not an exact emulation of the
volume's `$UpCase` table or case-sensitive Windows directory modes; those require a
separate compatibility design. Case-colliding fixture inputs fail explicitly.

All reconstructed paths are compared against the manifest, then checked against
the adapter's explicit allowlist. Root and ancestors are enriched before children.
Their identities and metadata must match the oracle. Access errors, disappearance,
reparse changes, identity changes, or other metadata differences abort the invocation.
The implementation does not turn metadata-access permission into a claim that
directory enumeration would be permitted. Access-state expectations are fixture
knowledge, not a replacement for ACL/coverage validation in a future scanner.

## Hard links and result semantics

All accepted paths sharing an identity must have identical metadata. Their logical
size contributes once per path, categories come from each pathname's extension,
and `hard_link_paths` is the number of additional accepted paths per file identity.
It is not a recoverable-space estimate. Directories contribute no file bytes.

The number of accepted names plus explicitly declared outside-scope links must
equal the metadata link count. Outside counts are independent fixture knowledge
passed as `outside_link_counts`; they never cause a name to be invented or an
outside path to be opened. An undeclared count mismatch is an explicit incomplete
hard-link-coverage error. A missing record also fails the independent path-set check,
even when the remaining records have plausible link counts.

Link count does **not** prove name completeness. A successful result is conditional
on the manifest and outside-count oracle being complete and honest. It cannot
establish volume-wide completeness, independently discover outside link names, or
repair incomplete USN enumeration. The result states this in `coverage_basis` and
reports supplied outside counts separately from accepted-path totals.

`ReconciliationResult` contains enriched entries, `ScannedFile` rows, logical totals,
category summaries (top five files), immediate-subfolder summaries (top ten), top ten
files, and hard-link accounting. Ranking/count conventions match the current recursive
scanner, including normalized subfolder summary paths and empty immediate directories.
It is deliberately not a `ScanResult`: there is no scan backend registration, History
save, UI update, or assertion of live filesystem coverage.

## Failures, cancellation, and limitations

Invalid graphs and oracle conflicts raise `ReconciliationError`; metadata validation,
identity mismatch, and OS errors propagate from the metadata layer. Cancellation uses
`MetadataCancelled`, checked while consuming inputs, walking parents, enriching paths,
and aggregating. No partial result is returned on any failure. Handles are owned and
closed by the existing adapter. Synchronous metadata calls and built-in sorting are
not interrupted mid-call; cancellation is cooperative.

This is not a filesystem snapshot or a hostile-path sandbox. Files and directories
can change after an individual check, including after the final validation. Changes
reflected during enrichment are rejected; there is no guarantee of detecting every
transient mutation or a rename after a handle was opened. The caller must control
fixtures and prevent hostile ancestor replacement. Large-scale memory/performance,
exact NTFS Unicode casing, real ACL enumeration parity, and live USN discovery remain
outside scope. The component supports one root per invocation.

Synthetic tests use independently supplied snapshots/path manifests and parser-built
binary records. The native bounded fixture compares files, category/folder summaries,
logical bytes, and hard-link counts against recursive scanning. Its oracle uses
Python `stat` for file identity, logical size, and link count; allocation and reparse-tag
details are captured from fixture metadata, so those fields are not an independent
validation of the native adapter. No live volume enumeration is involved.

Run `python -m unittest discover -s tests -p test_reconciliation.py -v`. Recommended
next increment: expand controlled mutation/ACL and Unicode-casing parity tests, then
integrate fixture-only correctness comparisons into the benchmark harness. Keep live
volume enumeration behind a separate approval and dedicated test-volume decision.
