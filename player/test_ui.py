import os
import time
from pathlib import Path
import pytest

os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from main import QApplication, Window

paths = [Path(f'samples/mixed/samples/検証 {x}.mp4') for x in 'ABC']
pytestmark = pytest.mark.skipif(not all(p.exists() for p in paths),reason='generate mixed sources')


@pytest.fixture
def window():
    app = QApplication.instance() or QApplication([])
    w = Window()
    w.resize(1280,720)
    w.show()
    w.activateWindow()
    w.paths = list(map(str,paths))
    w.load()
    yield w
    w.close()
    for slot in w.c.slots:
        slot.thread.join(2)
    app.processEvents()


def wait(w,state='PAUSED',extra=lambda:True):
    start = time.monotonic()
    while time.monotonic()-start<6:
        QApplication.processEvents()
        if w.c.state==state and extra():
            return
        time.sleep(.003)
    pytest.fail((w.c.state,w.c.error).__str__())


def setup_review(w):
    wait(w)
    assert w.c.slots[1].step==33 and not w.c.slots[2].sound
    assert w.minimumSizeHint().width()<=1280
    for f,t in zip(w.points,[2000,9000,15000]):
        f.setValue(t)
    w.listen()
    wait(w)
    assert w.c.t==-2000
    w.commit()
    wait(w)
    w.setFocus()


def test_review(window):
    w = window
    setup_review(w)
    c = w.c
    assert c.high==43000
    for _ in range(3):
        QTest.keyClick(w,Qt.Key_Space)
        wait(w,'PLAYING',lambda:c.t>50)
        QTest.keyClick(w,Qt.Key_Space)
        wait(w)
        old = c.t
        QTest.keyClick(w,Qt.Key_3)
        assert c.t==old and c.active==2 and not c.want
        w.jump(-5000)
        wait(w)
        assert c.t==-2000
    for play in [False,True]:
        c.seek(0,play)
        state = 'PLAYING' if play else 'PAUSED'
        wait(w,state)
        for n in [5000,30000,-30000,-5000]:
            target = c.t+n
            w.jump(n)
            wait(w,state)
            assert abs(c.t-target)<50
        w.slider.setSliderDown(True)
        w.slider.setSliderPosition(17001)
        w.slider.setSliderDown(False)
        wait(w,state)
        assert abs(c.t-17001)<50
        assert max(abs(c.frames[i][1]-c.targets()[i]) for i in range(3))<=34
    c.seek(42900,True)
    wait(w)
    assert c.t==42999
    w.resize(1920,1080)
    w.full()
    QTest.keyClick(w,Qt.Key_1)
    assert c.active==0 and w.isFullScreen()
    QTest.keyClick(w,Qt.Key_Escape)
    assert not w.isFullScreen()


def test_click_seek(window):
    w = window
    setup_review(w)
    generation = w.c.bar.generation
    QTest.mouseClick(w.slider,Qt.LeftButton,pos=w.slider.rect().center())
    wait(w)
    assert w.c.bar.generation==generation+1
    assert abs(w.c.t-20500)<200


def test_input_cancel(window):
    w = window
    setup_review(w)
    w.begin()
    wait(w)
    w.points[0].setFocus()
    w.points[0].selectAll()
    QTest.keyClicks(w.points[0],'123')
    QTest.keyClick(w.points[0],Qt.Key_Space)
    assert w.c.active==0 and not w.c.want
    assert w.points[0].value()==123
    w.cancel_edit()
    wait(w)
    assert w.c.mapping.offsets==(2000,9000,15000)


def test_invalid_retry(window,tmp_path):
    w = window
    wait(w)
    bad = tmp_path/'bad.mp4'
    bad.write_bytes(b'broken')
    w.paths[1] = str(bad)
    w.load()
    wait(w,'ERROR')
    assert 'B' in w.c.error and not w.c.frames and not w.play.isEnabled()
    w.paths[1] = str(paths[1])
    w.retry.click()
    wait(w)
    assert not w.c.want and not w.c.mapping
