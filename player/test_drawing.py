from dataclasses import asdict
from hashlib import sha256
import json

import pytest
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QTabletEvent, QMouseEvent, QPointingDevice, QInputDevice
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from annotations import Notebook, Target, Stroke, normalize, restore
from drawing import TOOLS
from test_phase2 import ui, calibrated
from test_ui import wait


def digest(data):
    return sha256(data).hexdigest()


def capture(w):
    image = w.canvas.grab().toImage()
    return digest(image.constBits())


def at(w,x=.5,y=.5):
    return QPointF(*restore(w.canvas.video_rect().getRect(),(x,y))).toPoint()


def activate(w,tool):
    w.drawing.choose(tool)
    QApplication.processEvents()
    w.refresh()
    QApplication.processEvents()
    return w.drawing


def draw(w,tool='pen'):
    d = activate(w,tool)
    QTest.mousePress(w.canvas,Qt.LeftButton,pos=at(w,.3,.3))
    QTest.mouseMove(w.canvas,at(w,.55,.4))
    QTest.mouseRelease(w.canvas,Qt.LeftButton,pos=at(w,.7,.7))
    return d


def strokes(d):
    page = d.book.get(d.key)
    return page.strokes if page else ()


@pytest.mark.parametrize('r',[(0,0,1920,1080),(130,0,640,480),(0,110,310,600)])
def test_normalize(r):
    for xy in [(0,0),(.25,.2),(.999,.99)]:
        assert normalize(r,*restore(r,xy))==pytest.approx(xy)
    assert normalize(r,r[0]-1,r[1]) is None
    assert normalize(r,r[0],r[1]+r[3]) is None


@pytest.mark.parametrize('tool',sorted(set(TOOLS)-{'laser','eraser'}))
def test_tools(ui,tool):
    d = activate(ui,tool)
    key = d.key
    image = capture(ui)
    original = digest(ui.canvas.image.bits())
    y = digest(ui.canvas.frame.planes[0])
    d.set_color('#ffca00')
    d.opacity.setCurrentIndex(1)
    d.line_width.setCurrentIndex(2)
    draw(ui,tool)
    assert len(strokes(d))==1
    s = strokes(d)[0]
    assert s.tool==tool and s.color=='#ffca00'
    assert s.opacity==(30 if tool=='marker' else 75)
    assert s.width==(.032 if tool=='marker' else .008)
    json.dumps([asdict(key),asdict(s)])
    assert capture(ui)!=image
    assert digest(ui.canvas.image.bits())==original
    assert digest(ui.canvas.frame.planes[0])==y
    d.clear()
    assert not strokes(d) and capture(ui)==image
    d.history(-1)
    assert len(strokes(d))==1
    d.history(1)
    assert not strokes(d)


def test_mouse_freeze_and_revisit(ui):
    c = ui.c
    d = activate(ui,'arrow')
    ui.toggle()
    wait(ui,'PLAYING',lambda:c.t>=100)
    g = c.bar.generation
    draw(ui,'arrow')
    assert not c.clock.playing and not c.want and c.state=='PAUSED'
    t,key = c.t,d.key
    assert c.bar.generation==g and len(c.frames)==3 and len(strokes(d))==1
    ui.select(1)
    assert not strokes(d)
    draw(ui,'rect')
    ui.select(0)
    assert d.key==key and strokes(d)[0].tool=='arrow'
    d.clear()
    ui.select(1)
    assert strokes(d)[0].tool=='rect'
    ui.select(0)
    d.history(-1)
    assert len(strokes(d))==1
    ui.toggle()
    wait(ui,'PLAYING',lambda:c.t>t+80)
    assert d.key is None and not strokes(d)
    c.seek(t+500,False)
    wait(ui)
    assert not strokes(d)
    d.jump(key,t)
    wait(ui)
    assert d.key==key and len(strokes(d))==1
    c.seek(key.pts_ms+1,False)
    wait(ui)
    assert d.key==key and len(strokes(d))==1
    ui.load()
    wait(ui)
    assert not d.book.pages


def test_match_and_gap(ui):
    ui.install(calibrated(),[])
    wait(ui)
    d = draw(ui)
    key = d.key
    assert key.match_id==ui.matches[0].id
    ui.go(1)
    wait(ui)
    assert not strokes(d) and d.key.match_id==ui.matches[1].id
    draw(ui,'line')
    ui.c.seek(7000)
    ui.refresh()
    assert d.key is None and not strokes(d)
    ui.go(0)
    wait(ui)
    assert d.key==key and strokes(d)[0].tool=='pen'
    ui.install(calibrated(),[])
    wait(ui)
    assert d.key.pts_ms==key.pts_ms and not strokes(d)


def test_eraser_and_shortcuts(ui):
    ui.setFocus()
    QTest.keyClick(ui,Qt.Key_D)
    assert ui.drawing.tool=='pen'
    d = draw(ui,'rect')
    g = ui.c.bar.generation
    QTest.keyClick(ui,Qt.Key_E)
    QTest.mouseClick(ui.canvas,Qt.LeftButton,pos=at(ui,.3,.5))
    assert not strokes(d)
    QTest.keyClick(ui,Qt.Key_Z,Qt.ControlModifier)
    assert len(strokes(d))==1
    QTest.keyClick(ui,Qt.Key_Z,Qt.ControlModifier|Qt.ShiftModifier)
    assert not strokes(d)
    assert g==ui.c.bar.generation
    QTest.keyClick(ui,Qt.Key_B)
    assert d.tool=='pen'
    QTest.keyClick(ui,Qt.Key_Escape)
    assert not d.tool
    ui.panel.show()
    ui.names[0].setFocus()
    QTest.keyClicks(ui.names[0],'bepd')
    assert not d.tool


def move(canvas,pos):
    event = QMouseEvent(QEvent.MouseMove,QPointF(pos),QPointF(pos),Qt.NoButton,Qt.NoButton,Qt.NoModifier)
    QApplication.sendEvent(canvas,event)


def test_laser(ui):
    d = activate(ui,'laser')
    image = capture(ui)
    move(ui.canvas,at(ui))
    assert d.pointer and capture(ui)!=image
    ui.toggle()
    wait(ui,'PLAYING',lambda:ui.c.t>50)
    g = ui.c.bar.generation
    for i in range(25):
        move(ui.canvas,at(ui,.1+i/40,.45))
        ui.refresh()
        assert ui.c.state=='PLAYING' and len(ui.c.frames)==3
        assert max(abs(f[1]-ui.c.targets()[j]) for j,f in ui.c.frames.items())<=50
    assert not d.book.pages and ui.c.bar.generation==g
    d.choose(None)
    assert not d.pointer


def test_bars_resize_and_fullscreen(ui):
    ui.resize(1200,580)
    d = activate(ui,'pen')
    assert ui.canvas.video_rect().left()>0
    QTest.mouseClick(ui.canvas,Qt.LeftButton,pos=at(ui,-.01,.5))
    assert not strokes(d)
    QTest.mouseClick(ui.canvas,Qt.LeftButton,pos=at(ui,.4,.6))
    assert len(strokes(d))==1
    for width,height in [(950,900),(1280,720),(1920,1080)]:
        ui.resize(width,height)
        QApplication.processEvents()
        pix = ui.canvas.grab()
        ratio = pix.devicePixelRatio()
        pos = at(ui,.4,.6)
        assert pix.toImage().pixelColor(round(pos.x()*ratio),round(pos.y()*ratio)).red()>170
        assert ui.canvas.video_rect().width()/ui.canvas.video_rect().height()==pytest.approx(16/9,abs=.01)
    ui.full()
    QApplication.processEvents()
    QTest.keyClick(ui,Qt.Key_2)
    assert ui.c.active==1
    draw(ui,'line')
    assert strokes(d)
    QTest.keyClick(ui,Qt.Key_Escape)
    assert not d.tool and ui.isFullScreen()
    QTest.keyClick(ui,Qt.Key_Escape)
    assert not ui.isFullScreen()


def test_four_three():
    from test_ui import paths
    from main import Window
    if not all(p.exists() for p in paths):
        pytest.skip('generate mixed sources')
    app = QApplication.instance() or QApplication([])
    w = Window()
    try:
        w.paths = list(map(str,paths))
        w.show()
        w.load()
        wait(w)
        for f,t in zip(w.points,[0,7000,13000]):
            f.setValue(t)
        w.commit()
        wait(w)
        d = draw(w,'ellipse')
        r = w.canvas.video_rect()
        assert r.width()/r.height()==pytest.approx(4/3,abs=.01)
        assert strokes(d)[0].points[-1][:2]==pytest.approx((.7,.7),abs=.005)
    finally:
        w.close()
        app.processEvents()


def test_tablet(ui):
    d = activate(ui,'pen')
    dev = QPointingDevice('test',82,QInputDevice.DeviceType.Stylus,
        QPointingDevice.PointerType.Pen,QInputDevice.Capability.Position|QInputDevice.Capability.Pressure,1,2)
    def send(kind,x,pressure,buttons):
        pos = QPointF(at(ui,x,.5))
        event = QTabletEvent(kind,dev,pos,pos,pressure,0,0,0,0,0,Qt.NoModifier,
            Qt.NoButton if kind==QEvent.TabletMove else Qt.LeftButton,buttons)
        QApplication.sendEvent(ui.canvas,event)
        assert event.isAccepted()
    assert ui.canvas.hasTabletTracking()
    send(QEvent.TabletMove,.1,0,Qt.NoButton)
    assert not strokes(d)
    d.choose('laser')
    send(QEvent.TabletMove,.3,0,Qt.NoButton)
    assert d.pointer
    d.choose('pen')
    for use in [True,False]:
        d.pressure.setChecked(use)
        send(QEvent.TabletPress,.2,.25,Qt.LeftButton)
        send(QEvent.TabletMove,.4,.95,Qt.LeftButton)
        send(QEvent.TabletRelease,.4,0,Qt.NoButton)
        p = strokes(d)[-1].points
        assert (p[0][2]!=p[1][2])==use
        capture(ui)
    QTest.mouseClick(ui.canvas,Qt.LeftButton,pos=at(ui))
    assert len(strokes(d))==2
    d.tablet_until = 0
    pos = QPointF(at(ui))
    for k,b in [(QEvent.MouseButtonPress,Qt.LeftButton),(QEvent.MouseButtonRelease,Qt.NoButton)]:
        ev = QMouseEvent(k,pos,pos,pos,Qt.LeftButton,b,Qt.NoModifier,Qt.MouseEventSynthesizedByQt)
        QApplication.sendEvent(ui.canvas,ev)
    assert len(strokes(d))==2
    assert d.eventFilter(ui.canvas,QEvent(QEvent.TouchBegin))
    d.pressure.setChecked(True)
    send(QEvent.TabletPress,.6,0,Qt.LeftButton)
    send(QEvent.TabletRelease,.7,0,Qt.NoButton)
    assert all(p[2]==1 for p in strokes(d)[-1].points)


def test_limits():
    book = Notebook()
    for i in range(500):
        k = Target('test','A',i,i)
        book.change(k,i,(Stroke('pen','#fff',.01,100,((.5,.5,1),)),))
    assert len(book.pages)==book.MAX_PAGES and book.evicted==500-book.MAX_PAGES
    for i in range(100):
        book.change(k,i,(Stroke('pen','#fff',.01,100,((.5,.5,1),)*4096),))
    assert len(book.get(k).states)<=33 and book.total<=book.MAX_COST
