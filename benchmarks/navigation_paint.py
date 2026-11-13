"""Observe input, checked state, actual page switch and paint in offscreen Qt."""
import os
os.environ['QT_QPA_PLATFORM']='offscreen'
from pathlib import Path
import sys, argparse, json, statistics
from time import perf_counter
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT));sys.path.insert(0,str(ROOT/'.venv/Lib/site-packages'))
from PySide6.QtCore import QObject,QEvent,Qt
from PySide6.QtGui import QFontDatabase
from PySide6.QtWidgets import QApplication
from PySide6.QtTest import QTest
from ui.main_window import MainWindow


class Trace(QObject):
    def __init__(self,window):
        super().__init__(window);self.window=window;self.active=None
        for widget in window.nav_buttons+window.pages:widget.installEventFilter(self)
        for index,button in enumerate(window.nav_buttons):
            button.toggled.connect(lambda checked,index=index:self.stamp('checked',index) if checked else None)
        window.stack.currentChanged.connect(lambda index:self.stamp('page_changed',index))
    def stamp(self,name,index):
        if self.active is not None and index==self.active['target'] and name not in self.active:
            self.active[name]=(perf_counter()-self.active['start'])*1000
    def eventFilter(self,widget,event):
        row=self.active
        if row is not None:
            target=row['target']
            if event.type()==QEvent.Type.MouseButtonPress and widget is self.window.nav_buttons[target]:row['start']=perf_counter()
            if event.type()==QEvent.Type.Paint and row['start']:
                if widget is self.window.nav_buttons[target] and widget.isChecked() and self.window.stack.currentIndex()==target:self.stamp('active_button_paint',target)
                if widget is self.window.pages[target] and self.window.stack.currentIndex()==target:self.stamp('destination_paint',target)
        return False


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--output',type=Path,required=True);args=parser.parse_args()
    app=QApplication([]);app.setStyle('Fusion')
    for name in ('segoeui.ttf','segoeuib.ttf','seguisb.ttf'):QFontDatabase.addApplicationFont(str(Path(os.environ.get('WINDIR','C:/Windows'))/'Fonts'/name))
    with patch('ui.main_window.discover_local_drives',return_value=()),patch('ui.main_window.default_history_path',return_value=''):
        window=MainWindow()
    window._history_loaded=True;window.show();app.processEvents();trace=Trace(window)
    rows=[]
    for size in ((1180,760),(900,620)):
        window.resize(*size);app.processEvents()
        for repeat in range(3):
            for target in (1,2,3,4,5,6,0):
                row={'target':target,'size':size,'repeat':repeat,'start':0};trace.active=row
                button=window.nav_buttons[target]
                QTest.mousePress(button,Qt.MouseButton.LeftButton);app.processEvents()
                row['active_while_pressed']=button.isChecked() and window.stack.currentIndex()==target
                QTest.qWait(50)  # Deliberate input dwell, reported separately from release latency.
                row['release']=(perf_counter()-row['start'])*1000
                QTest.mouseRelease(button,Qt.MouseButton.LeftButton)
                for _ in range(6):app.processEvents()
                for key in ('active_button_paint','destination_paint'):
                    if key in row:row[key+'_after_release']=row[key]-row['release']
                row.pop('start');rows.append(row);trace.active=None
    def spread(name):
        values=[row[name] for row in rows if name in row]
        return {'samples':len(values),'median':statistics.median(values),'minimum':min(values),'maximum':max(values)} if values else None
    output={'note':'42 synthetic mouse interactions; three passes per size. Deliberate 50ms mouse hold. Paint event timings are offscreen Qt delivery, not native display/pixel latency. Negative after-release values mean painting occurred before release.',
            'active_while_pressed':sum(row['active_while_pressed'] for row in rows),
            'milliseconds':{key:spread(key) for key in ('checked','page_changed','active_button_paint','destination_paint','active_button_paint_after_release','destination_paint_after_release')},'observations':rows}
    args.output.parent.mkdir(parents=True,exist_ok=True);args.output.write_text(json.dumps(output,indent=2),encoding='utf-8')
    print(json.dumps({key:value for key,value in output.items() if key!='observations'},indent=2));window.close()


if __name__=='__main__':main()
