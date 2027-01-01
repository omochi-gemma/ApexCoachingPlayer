import os
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
from copy import deepcopy
from dataclasses import replace,asdict
from PySide6.QtCore import Qt,QRect,QPoint
from PySide6.QtGui import QImage,QPainter,QTextDocument,QTextCursor
from PySide6.QtWidgets import QApplication,QTextEdit
from PySide6.QtTest import QTest
import pytest
from annotations import Stroke
from effects import camera,laser_position,paint_scene,styles,apply_styles
from clip_render import Reader,compose
from clip_editor import ClipEditor
from project import read,save
from test_project import window
from test_sequence import setup as example
from sequence import recalc,bind
from clips import active


@pytest.fixture(scope='module')
def app():
    return QApplication.instance() or QApplication([])


def test_colors(app,tmp_path):
    p,c = example()
    sub = c['subs'][0]
    sub.update(text='合流を待つ。日本語\n'*8,styles=[dict(a=0,b=2,bold=True,color='#ffdb30'),dict(a=3,b=5,underline=True)])
    doc = QTextDocument()
    doc.setPlainText(sub['text'])
    apply_styles(doc,sub['styles'])
    assert styles(doc)==sub['styles']
    r = Reader(p.sources[1].path)
    frame = r.get(10060)
    image = compose(frame,c,3500)
    assert image.pixelColor(0,719).name()==sub['tint']
    save(replace(p,clips=(c,)),tmp_path/'test.apexcoach')
    assert read(tmp_path/'test.apexcoach').clips[0]['subs']==c['subs']
    r.file.close()


@pytest.mark.parametrize('tool',['pen','line','arrow','ellipse','rect','marker','circle'])
def test_partial(app,tool):
    s = Stroke(tool,'#ffffff',.015,45,((.1,.1,.5),(.5,.5,1),(.9,.9,1.4)))
    scene = dict(start=0,end=3000,animation='描く',strokes=[asdict(s)])
    def count(t):
        img = QImage(100,100,QImage.Format_RGB32)
        img.fill(Qt.black)
        q = QPainter(img)
        paint_scene(q,scene,t,(0,0,100,100))
        q.end()
        return sum(bytes(img.constBits())[::4])
    assert count(0)==0<count(500)<count(1100)
    scene['animation']='フェードイン'
    assert count(0)==0<count(500)<count(1100)
    scene['animation']='フェードアウト'
    assert count(100)>count(2500)>count(3000)==0


def test_zoom(app):
    p,c = example()
    d = dict(view='B',start=3000,end=6000,x=50,y=50,factor=200,enter=500,exit=500)
    c['zooms'] = [d]
    rect = QRect(0,0,1280,720)
    assert camera(rect,c,3500,'B')==QRect(-640,-360,2560,1440)
    assert camera(rect,c,3000,'B')==camera(rect,c,3500,'A')==rect
    assert laser_position([(0,0),(1,1)],.5)==(.5,.5)
    c['lasers'] = [dict(view='B',start=3000,end=4000,points=[(.5,.5)],trail=True,color='#ff0000',size=15)]
    r = Reader(p.sources[1].path)
    frame = r.get(10060)
    c['ink'][0]['strokes'] = [asdict(Stroke('line','#ff00ff',.02,100,((.35,.4,1),(.65,.4,1))))]
    zoom = compose(frame,c,3500)
    other = compose(frame,c,3500,'C')
    assert zoom.pixelColor(640,216).name()=='#ff00ff'!=other.pixelColor(640,216).name()
    assert zoom.pixelColor(640,360).name()=='#ffffff'
    assert zoom.copy(0,576,1280,144)==other.copy(0,576,1280,144)
    assert compose(frame,c,4000).pixelColor(640,360).name()!='#ffffff'
    r.file.close()


def test_link():
    p,c = example()
    scene,sub = c['ink'][0],c['subs'][0]
    scene.update(subtitle=sub['id'],delay=100)
    sub.update(start=3200)
    bind(c,sub,'出力')
    assert not recalc(c) and scene['start']==3300
    c['subs'].clear()
    assert scene['id'] in recalc(c)


def test_pen_and_edit(app,window):
    p,c = example()
    e = ClipEditor(window,p,deepcopy(c))
    e.show()
    QTest.qWait(60)
    e.select('ink',0)
    e.set_tool('arrow')
    canvas = e.screen
    center = canvas.rect().center()
    e.toggle()
    QTest.mousePress(canvas,Qt.LeftButton,pos=center)
    QTest.mouseRelease(canvas,Qt.LeftButton,pos=center+QPoint(30,25))
    assert not e.timer.isActive()
    assert len(e.c['ink'][0]['strokes'])==len(c['ink'][0]['strokes'])+1
    e.undo(-1)
    assert e.c['ink'][0]['strokes']==c['ink'][0]['strokes']
    e.select('subs',0)
    box = e.pages['subs'].widget().findChild(QTextEdit)
    cur = box.textCursor()
    cur.setPosition(2,QTextCursor.KeepAnchor)
    box.setTextCursor(cur)
    e.decorate(box,'太字')
    assert e.c['subs'][0]['styles'][0]['bold']
    e.decorate(box,'解除')
    assert not e.c['subs'][0]['styles']
    assert e.commit()
    e.reject()

def test_timeline_layout(app,window):
    from test_multiview import project
    from PySide6.QtWidgets import QPushButton
    p = project()
    e = ClipEditor(window,p,deepcopy(p.clips[0]))
    e.resize(900,560)
    e.show()
    QTest.qWait(90)
    assert e.width()<=900 and e.height()<=560
    for k in e.pages:
        e.select(k,0)
        QTest.qWait(20)
        assert e.pages[k].horizontalScrollBar().maximum()==0
    assert e.scroll.verticalScrollBar().maximum()==0
    for button in e.findChildren(QPushButton):
        if button.isVisible() and button.parent() is e:
            assert e.rect().contains(button.geometry())
    QTest.keyClick(e,Qt.Key_3)
    assert e.current_view=='C' and e.history.index==0
    e.preview_view.setCurrentIndex(0)
    e.select('subs',0)
    text = e.pages['subs'].widget().findChild(QTextEdit)
    QTest.keyClick(text,Qt.Key_1)
    assert '1' in text.toPlainText() and not e.override
    QTest.keyClick(text,Qt.Key_Z,Qt.ControlModifier)
    assert e.c['subs'][0]['text']==p.clips[0]['subs'][0]['text']
    e.snap.setChecked(False)
    e.seek(7100)
    QTest.qWait(60)
    t = e.tracks
    def box(k):
        return next(r for r,key,i in t.boxes if key==k and i==0)
    QTest.mouseClick(t,Qt.LeftButton,pos=box('zooms').center())
    QTest.mouseClick(t,Qt.LeftButton,Qt.ControlModifier,pos=box('lasers').center())
    assert len(t.selected)==2
    point = box('lasers').center()
    QTest.mousePress(t,Qt.LeftButton,pos=point)
    for step in (2,4,6,8):
        QTest.mouseMove(t,point+QPoint(step,0))
    QTest.mouseRelease(t,Qt.LeftButton,pos=point+QPoint(8,0))
    assert e.history.index==1
    assert e.c['zooms'][0]['start']>6000
    assert e.c['lasers'][0]['start']-e.c['zooms'][0]['start']==400
    e.undo(-1)
    assert e.c['zooms'][0]['start']==6000
    e.reject()


def test_order(app,window):
    p,c = example()
    e = ClipEditor(window,p,deepcopy(c))
    d = e.c['ink'][0]
    first,second = d['strokes'][:2]
    e.change_line(d,'後へ')
    assert d['strokes'][:2]==[second,first]
    e.change_line(d,'線削除')
    assert first not in d['strokes']
    e.undo(-1)
    assert first in e.c['ink'][0]['strokes']
    e.undo(-1)
    e.reject()

