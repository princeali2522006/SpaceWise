# Scanner benchmark

Run from the repository root with a working Python interpreter; no extra dependencies
are needed. A small generated run:

```powershell
python -m benchmarks.scan_benchmark --counts 100 300 --repetitions 3
```

Defaults: 100, 2,000 and 10,000 files, each in shallow, deep and wide trees, with
three timing and three memory repetitions. Use `--structures shallow deep` to
select layouts. Deep trees reach 24 levels; wide trees have one directory per file;
shallow trees have four file-bearing directories. Every tree also has two empty
directories. Files cycle through six extensions/categories, including unknown
`.bin` files, and sizes cycle from zero through 8,191 bytes.

Fixtures are created in an isolated temporary directory and cleaned up afterward.
Only fixture creation/cleanup writes files; scanning reads metadata. No drive or
personal-folder scan is started by default. The preserved `--root <test-folder>`
option reads an explicitly supplied bounded folder and rejects resolved volume
roots. Use it only on a controlled test folder. It checks repeatability against
the first scan, not independent correctness; changes between runs cause failure.

## Measurement and correctness

Each scenario has one untimed warm-up, followed by configurable untraced timing
repetitions and separate traced-memory repetitions. Reports show median, minimum
and maximum. Fixture generation, validation and reporting are outside measurement
intervals. Memory tracing is stopped even if a scan fails. Timing refuses an
already active tracer rather than reporting distorted measurements.

Python-traced peak allocations are **not total process memory or RSS**. They exclude
pre-existing harness allocations, native allocations not tracked by Python, and OS
filesystem caches. Traced runs are not used for speed comparisons. OS caches are not
flushed: creation plus warm-up makes these warm-cache-oriented results. Antivirus,
storage, background activity, Python version and OS affect results. Keep the printed
platform header, parameters and all min/max values when comparing implementations.
Small fixture timing differences should not be treated as demonstrated speedups.

The fixture writer builds an expected manifest without invoking scanner or
categorizer code. Every scan, including warm-up and memory runs, is checked for
exact paths, sizes, categories, logical totals, category totals/counts, largest-file
ordering, immediate-subfolder totals/counts/order (including empty folders), and
zero inaccessible/skipped/hard-link counters. A disagreement raises an error and
does not produce a successful scenario report. Generated fixtures contain no links
or inaccessible entries; those semantics remain covered by scanner tests.

The report distinguishes the known number of fixture directories (excluding the
root) from the scanner's immediate-subfolder count. `ScanResult` has no total
traversed-directory counter, so the benchmark cannot claim to verify traversal of
every empty descendant directory. No scanner instrumentation or behavior is changed.

For future backend comparisons, use the same unchanged fixture and manifest for
each backend, compare results before timings, and alternate backend execution order
to limit cache/order bias. Larger controlled fixtures and dedicated hard-link,
reparse, access-denied and changing-file integration cases are required before
claiming full NTFS parity or real-world drive performance.

## Current local environment

The project's `.venv/Scripts/python.exe` launcher points to an inaccessible Python
installation. Task 2 used `C:/Python314/python.exe` without recreating the environment.
For the full suite, the working interpreter can load the already installed Qt
packages explicitly:

```powershell
python -c "import sys; sys.path.insert(0, r'.venv\Lib\site-packages'); import unittest; result = unittest.TextTestRunner().run(unittest.defaultTestLoader.discover('tests')); sys.exit(not result.wasSuccessful())"
```

This is a local verification workaround, not an environment migration.
