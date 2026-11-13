"""Run the existing full suite with this workspace's installed Qt packages/fonts."""

import os
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[3]
os.chdir(ROOT)
os.environ["QT_QPA_PLATFORM"] = "offscreen"
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / ".venv" / "Lib" / "site-packages"))
from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QFontDatabase


if __name__ == "__main__":
    app = QApplication([])
    app.setStyle("Fusion")
    for name in ("segoeui.ttf", "segoeuib.ttf", "seguisb.ttf", "seguisym.ttf"):
        QFontDatabase.addApplicationFont(str(Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts" / name))
    with Path(__file__).with_name("test-results.txt").open("w", encoding="utf-8") as output:
        result = unittest.TextTestRunner(stream=output, verbosity=2).run(unittest.defaultTestLoader.discover("tests"))
    print(f"Tests run: {result.testsRun}; passed: {result.testsRun - len(result.skipped) - len(result.errors) - len(result.failures)}; "
          f"skipped: {len(result.skipped)}; failures: {len(result.failures)}; errors: {len(result.errors)}")
    sys.exit(not result.wasSuccessful())
