"""Bounded in-memory Explorer filter comparison. No filesystem scan or queries."""

import ast
import json
import os
from pathlib import Path
import statistics
import subprocess
import sys
from threading import Event
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / ".venv" / "Lib" / "site-packages"))
from core.scanner import ScannedFile
import ui.explorer_page as module


def main():
    revision = "3838f663c907978b7f932eb8b54c548a5e0658e8"
    source = subprocess.run(["git", "show", revision + ":ui/explorer_page.py"],
                            cwd=ROOT, capture_output=True, encoding="utf-8", check=True).stdout
    node = next(node for node in ast.parse(source).body
                if isinstance(node, ast.FunctionDef) and node.name == "_filter_file_rows")
    namespace = dict(vars(module))
    exec(compile(ast.Module(body=[node], type_ignores=[]), "<baseline filter>", "exec"), namespace)
    functions = {"baseline": namespace["_filter_file_rows"], "redesign": module._filter_file_rows}
    files = tuple(ScannedFile(f"file-{i:06}.txt", f"C:/fixture/file-{i:06}.txt", i * 1024,
                             "Documents" if i % 2 else "Other") for i in range(100000))
    measurements = {}
    for scenario, category, query in (("all", "", ""), ("filename", "", "file-099"), ("category", "Documents", "")):
        expected = None
        samples = {name: [] for name in functions}
        for fn in functions.values():
            rows = fn(files, (), category, query, False, 1, True, Event())
            if expected is None:
                expected = rows
            assert rows == expected
        for index in range(7):
            for name in (("baseline", "redesign") if index % 2 == 0 else ("redesign", "baseline")):
                started = time.perf_counter()
                rows = functions[name](files, (), category, query, False, 1, True, Event())
                seconds = time.perf_counter() - started
                assert rows == expected
                samples[name].append(seconds * 1000)
        measurements[scenario] = {
            name: {"median_ms": statistics.median(values), "min_ms": min(values),
                   "max_ms": max(values), "samples_ms": values}
            for name, values in samples.items()
        }
    output = {"baseline_revision": revision, "rows": 100000, "repetitions": 7,
              "order": "alternating", "filesystem_queries": 0, "result_parity": "passed",
              "measurements": measurements}
    Path(__file__).with_name("filter-timings.json").write_text(json.dumps(output, indent=2), encoding="utf-8")
    print(json.dumps(output, indent=2))


if __name__ == "__main__":
    main()
