"""Capture the real app with local synthetic footage and test input."""
from pathlib import Path
import sys
from PySide6.QtCore import QPointF, Qt
from PySide6.QtWidgets import QApplication
from PySide6.QtTest import QTest
from main import Window
from test_ui import wait
from test_drawing import at,move
from timeline import Match, Segment, Archive, Anchor

app = QApplication(sys.argv)
w = Window()
w.resize(1280,720)
w.show()
w.activateWindow()
w.paths = [f'samples/検証 {name}.mp4' for name in 'ABC']
w.load()
wait(w)
for f,t in zip(w.points,[0,7000,13000]):
    f.setValue(t)
w.commit()
wait(w)
segment = Segment(0,45000,(Anchor(0,(0,7000,13000)),))
w.install(Archive([s.length for s in w.c.slots],[Match('第1試合　同期テスト',(segment,))]),[])
w.c.seek(12500,False)
wait(w)
d = w.drawing


def stroke(tool,color,start,end):
    d.choose(tool)
    d.set_color(color)
    app.processEvents()
    QTest.mousePress(w.canvas,Qt.LeftButton,pos=at(w,*start))
    move(w.canvas,at(w,*end))
    QTest.mouseRelease(w.canvas,Qt.LeftButton,pos=at(w,*end))
    app.processEvents()


def save(name):
    app.processEvents()
    assert w.grab().save('screenshots/'+name+'.png')


Path('screenshots').mkdir(exist_ok=True)
try:
    stroke('ellipse','#ffdf35',(.31,.407),(.51,.59))
    stroke('rect','#3ef1ac',(.515,.432),(.743,.568))
    stroke('arrow','#ff495f',(.75,.22),(.63,.411))
    stroke('arrow','#ff495f',(.24,.765),(.378,.605))
    save('drawing')
    d.choose('laser')
    move(w.canvas,at(w,.46,.397))
    save('laser')
finally:
    w.close()
