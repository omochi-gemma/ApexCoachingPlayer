"""Capture the desktop UI. With --create, produce a portable synthetic sample."""
from pathlib import Path
from tempfile import TemporaryDirectory
from dataclasses import replace
import shutil
import sys
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from desktop import DesktopWindow
from test_project import PATHS,start
from test_phase2 import calibrated
from test_ui import wait
from test_drawing import at,move
from project import Skip,save

root = Path('example')
sample = root/'チーム練習.apexcoach'


def stroke(tool,color,a,b):
    d = w.drawing
    d.choose(tool)
    d.set_color(color)
    app.processEvents()
    QTest.mousePress(w.canvas,Qt.LeftButton,pos=at(w,*a))
    move(w.canvas,at(w,*b))
    QTest.mouseRelease(w.canvas,Qt.LeftButton,pos=at(w,*b))


def make():
    if sample.exists():
        raise FileExistsError(sample)
    root.mkdir(exist_ok=True)
    start(w)
    w.name = 'チーム練習　振り返り'
    for f,name in zip(w.names,('青空','夕日','新緑')):
        f.setText(name)
    w.install(calibrated(),[Skip(5750,8000,'配信中断')])
    w.automatic.setChecked(True)
    w.notes.update({'project':'今回のテーマは味方との距離。\n\n・展開前にカバー役を決める\n・射線が通る前に声をかける\n・合流の合図を統一する',
                    'A':'先に遮蔽を確認する','B':'展開の開始を声に出す','C':'次の移動経路を見る',
                    w.matches[0].id:'予選はカバーの距離を確認',w.matches[1].id:'決勝は判断の速度を評価'})
    for t,view,title,cat,memo in [
            (1050,0,'降下後の集合','良いプレイ','全員が同じ方向へ移動'),
            (9300,2,'引く判断','要議論','撤退の声が届いていたか'),
            (13100,0,'最終盤の連携','良いプレイ','同時に射線を通せた'),
            (3000,1,'カバーの距離','改善点','味方が見える位置まで下がる。\n合図を待つ。')]:
        w.c.seek(t,False)
        wait(w)
        w.select(view)
        w.notes_ui.add(title,cat,memo,show=False)
    stroke('rect','#3ef1ac',(.32,.39),(.57,.61))
    stroke('arrow','#ff495f',(.17,.79),(.34,.63))
    stroke('arrow','#ffdf35',(.78,.24),(.68,.415))
    p = w.snapshot()
    for f in PATHS:
        if not (root/f.name).exists():
            shutil.copyfile(f,root/f.name)
    sources = tuple(replace(s,path=str((root/Path(s.path).name).resolve())) for s in p.sources)
    save(replace(p,sources=sources),sample,portable=True)


def capture():
    w.resize(1366,768)
    w.show()
    w.activateWindow()
    assert w.open_project(sample)
    assert w.c.state=='PAUSED' and w.drawing.key in w.drawing.book.saved
    w.toggle_notes(True)
    w.notes_ui.items.setCurrentRow(1)
    w.drawing.choose('arrow')
    app.processEvents()
    Path('screenshots').mkdir(exist_ok=True)
    assert w.grab().save('screenshots/phase4-review.png')
    w.toggle_notes(False)
    w.drawing.choose(None)
    w.manage_dialog()
    app.processEvents()
    assert w.manager.grab().save('screenshots/phase4-matches.png')
    w.manager.reject()
    w.export('md',root/'report.md')


if __name__=='__main__':
    app = QApplication(sys.argv)
    with TemporaryDirectory() as tmp:
        w = DesktopWindow(tmp)
        try:
            if '--create' in sys.argv:
                make()
                w.written = w.version
            capture()
        finally:
            w.shutdown()
            w.writer.shutdown()
