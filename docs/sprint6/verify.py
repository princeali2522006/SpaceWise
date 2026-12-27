"""Full regression runner using already-installed Qt and fonts; no installation."""
import os
from pathlib import Path
import sys
import unittest
import io

ROOT = Path(__file__).resolve().parents[2]
os.chdir(ROOT)
os.environ['QT_QPA_PLATFORM'] = 'offscreen'
sys.path[:0] = [str(ROOT), str(ROOT/'.venv/Lib/site-packages'), str(ROOT/'tests')]
from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QFontDatabase

def application():
    app = QApplication.instance() or QApplication([])
    app.setStyle('Fusion')
    for name in ('segoeui.ttf','segoeuib.ttf','seguisb.ttf','seguisym.ttf'):
        QFontDatabase.addApplicationFont(str(Path(os.environ.get('WINDIR', 'C:/Windows'))/'Fonts'/name))
    return app

if __name__ == '__main__':
    app = application()
    suite = unittest.defaultTestLoader.discover('tests', pattern=sys.argv[1] if len(sys.argv)>1 else 'test*.py')
    stream = io.StringIO()
    result = unittest.TextTestRunner(stream=stream, verbosity=2).run(suite)
    report = stream.getvalue()
    # Existing symlink-skip messages include temporary fixture paths. Keep the
    # checked-in review artifact free of the local account's profile prefix.
    profile = os.environ.get('USERPROFILE', '')
    if profile:
        for multiplier in (4, 2, 1):
            report = report.replace(profile.replace('\\', '\\'*multiplier), '[user profile]')
        report = report.replace(profile.replace('\\', '/'), '[user profile]')
    Path(__file__).with_name('test-results.txt').write_text(report, encoding='utf-8')
    print(f'Run {result.testsRun}; passed {result.testsRun-len(result.skipped)-len(result.errors)-len(result.failures)}; skipped {len(result.skipped)}; failures {len(result.failures)}; errors {len(result.errors)}')
    sys.exit(not result.wasSuccessful())
