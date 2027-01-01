import ctypes
import sys
from tempfile import TemporaryDirectory
from pathlib import Path
from desktop import DesktopWindow
from annotations import Stroke
from project import read
from time import perf_counter as now, sleep
from math import ceil, sin, cos
from PySide6.QtGui import QMouseEvent
from PySide6.QtCore import QEvent, QPointF
from PySide6.QtWidgets import QApplication
from PySide6.QtTest import QTest
from PySide6.QtCore import Qt
from main import Window


def rss():
    counters = (ctypes.c_size_t*12)()
    counters[0] = ctypes.sizeof(counters)
    assert ctypes.windll.psapi.GetProcessMemoryInfo(ctypes.c_void_p(-1),ctypes.byref(counters),ctypes.sizeof(counters))
    return counters[2]//1048576


def pump():
    app.processEvents()
    if c.error:
        raise RuntimeError(c.error)
    sleep(.002)


def until(fn,limit=7):
    start = now()
    while not fn():
        pump()
        assert now()-start<limit,(c.state,c.error,c.t,c.active,painted)
    return round((now()-start)*1000,2)


def play(seconds, switch):
    w.toggle()
    begin = now()
    prev = c.t
    next_switch = 0.2 if switch else (30 if project else seconds-1)
    next_mark = 5 if long else 1
    hide_notes = None
    report = 60
    next_pointer = 0
    pointer_updates = 0
    waits = c.waits
    duration = c.wait_time
    samples.clear()
    while now()-begin<seconds:
        pump()
        assert c.t>=prev
        prev = c.t
        if c.state!='PLAYING' or not c.frames:
            continue
        elapsed = now()-begin
        if laser and elapsed>=next_pointer:
            r = w.canvas.video_rect()
            pos = QPointF(r.center())+QPointF(r.width()*.25*cos(elapsed),r.height()*.25*sin(elapsed))
            event = QMouseEvent(QEvent.MouseMove,pos,pos,Qt.NoButton,Qt.NoButton,Qt.NoModifier)
            QApplication.sendEvent(w.canvas,event)
            assert w.drawing.pointer and c.state=='PLAYING'
            pointer_updates += 1
            next_pointer = elapsed+1/30
        if project and elapsed>=next_mark:
            before = len(w.marks)
            QTest.keyClick(w,Qt.Key_M)
            assert len(w.marks)==before+1
            w.notes_ui.note.appendPlainText(f'連携の確認 {len(w.marks)}')
            hide_notes = elapsed+2
            next_mark += 60
        if hide_notes is not None and elapsed>=hide_notes:
            w.toggle_notes(False)
            hide_notes = None
        if elapsed>=next_switch:
            change()
            next_switch += .2 if switch else 60
        if elapsed>=report:
            print('minute',report//60,c.t,rss(),c.waits,c.wait_time,flush=True)
            report += 60
    if project:
        print('bookmarks',len(w.marks),'autosaves',w.auto_count,'drawings',len(w.drawing.book.saved),flush=True)
    if laser:
        print('pointer events',pointer_updates,flush=True)
    print('play',seconds,c.rate,len(samples),max(samples),c.waits-waits,
          round(c.wait_time-duration,4),rss(),c.t,flush=True)
    w.toggle()
    until(lambda:c.state=='PAUSED')


samples = []
painted = []
last_frame = None
def capture(frame):
    global last_frame
    if c.mapping and c.frames and c.frames[c.active][2] is frame:
        painted[:] = [c.active]
        if c.state=='PLAYING':
            times = [(c.segment or c.mapping).common(i,c.frames[i][1]) for i in range(3)]
            tag = (c.active,c.frames[c.active][1])
            if not laser or tag!=last_frame:
                samples.append(max(times)-min(times))
            last_frame = tag
            assert max(abs(t-c.t) for t in times)<=50


def change():
    painted.clear()
    i = (c.active+1)%3
    start = now()
    g = c.bar.generation
    QTest.keyClick(w,Qt.Key_1.value+i)
    until(lambda:painted==[i])
    assert g==c.bar.generation
    switches.append(round(1000*(now()-start),2))


def report_times(name,data):
    print(name,len(data),sorted(data)[ceil(.95*len(data))-1],max(data),flush=True)


def add_drawings():
    for i in range(3):
        w.select(i)
        lines = tuple(Stroke('pen','#ff495f',.003,100,
                       tuple((j/100,.4+.1*sin(j/10+n),1.) for j in range(100)))
                      for n in range(12))
        w.drawing.apply(lines)
        app.processEvents()
    assert len(w.drawing.book.saved)==3


if __name__=='__main__':
    long = '--long' in sys.argv
    laser = '--laser' in sys.argv
    app = QApplication(sys.argv)
    project = '--project' in sys.argv
    if project:
        work = TemporaryDirectory()
        w = DesktopWindow(work.name)
        w.set_autosave(True,60 if long else 10)
    else:
        w = Window()
    w.resize(1280,720)
    w.canvas.on_paint = capture
    w.mute.setChecked('--mute' in sys.argv)
    w.show()
    w.activateWindow()
    root = 'samples/long/samples' if long else 'samples'
    w.paths = [f'{root}/検証 {x}.mp4' for x in 'ABC']
    w.load()
    c = w.c
    switches = []
    try:
        until(lambda:c.state=='PAUSED')
        print('size',w.size(),w.minimumSizeHint(),'audio',w.sound.available,flush=True)
        for i,t in enumerate([0,7000,13000]):
            w.select(i)
            c.seek(t)
            until(lambda:c.state=='PAUSED')
            w.register()
        w.commit()
        w.setFocus()
        until(lambda:c.state=='PAUSED')
        assert c.mapping.offsets==(0,7000,13000)
        if laser:
            w.drawing.choose('laser')
            app.processEvents()
        if long:
            from timeline import Anchor, Archive, Match, Segment, Skip
            def point(t):
                return Anchor(t,c.mapping.local(t))
            pieces = [Segment(a,b,(point(a),point(b-1))) for a,b in
                      [(0,900000),(900000,1810000)]]
            archive = Archive([s.length for s in c.slots],
                              [Match(str(i),(s,)) for i,s in enumerate(pieces)])
            w.automatic.setChecked(True)
            w.install(archive,[Skip(600000,601000)])
            until(lambda:c.state=='PAUSED')
            if project:
                add_drawings()
            play(1805,False)
            print('generations',c.bar.generation,'switch',switches,flush=True)
        else:
            if '--matches' in sys.argv:
                from timeline import Anchor, Archive, Match, Segment
                def make_match(a,b):
                    points = tuple(Anchor(t,c.mapping.local(t)) for t in (a,b-1))
                    return Match(str(a),(Segment(a,b,points),))
                archive = Archive([s.length for s in c.slots],
                                  [make_match(0,22000),make_match(22000,45000)])
                w.install(archive,[])
                until(lambda:c.state=='PAUSED')
            if project:
                add_drawings()
            for _ in range(21):
                change()
            report_times('paused',switches)
            switches.clear()
            seeks = []
            for i in range(24):
                c.seek(300)
                c.seek(i*7531%44000)
                seeks.append(until(lambda:c.state=='PAUSED'))
                assert c.t==i*7531%44000
            report_times('seeks',seeks)
            for rate in (1,.5,1.5,2):
                c.seek(0,False,rate)
                until(lambda:c.state=='PAUSED')
                play(6,True)
            report_times('playing',switches)
            c.seek(c.high,True)
            until(lambda:c.state=='PAUSED')
            assert c.t==c.high-1
        if project:
            assert w.finish()
            assert w.auto_count >= (29 if long else 1),w.message
            backup = read(w.recovery)
            assert len(backup.drawings)==3 and backup.marks
            assert len(w.marks)>=(30 if long else 4)
            assert max(samples)<=50
            assert w.write(Path(work.name)/'final.apexcoach') and w.finish()
            saved = read(w.path)
            assert len(saved.marks)==len(w.marks) and len(saved.drawings)==3
            if long:
                report_times('playing',switches)
                print('final time',saved.state['t'],'wait ratio',c.wait_time/1805)
        print('done',w.sound.available,flush=True)
    finally:
        if project:
            w.finish()
            w.shutdown()
            w.writer.shutdown()
            work.cleanup()
        else:
            w.close()
        for s in c.slots:
            s.thread.join(2)


