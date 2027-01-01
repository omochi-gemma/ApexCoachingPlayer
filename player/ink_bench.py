"""Stress bounded model, then paint and switch loaded views in the real widget."""
from time import perf_counter
from math import sin
import sys
from tracemalloc import start, get_traced_memory, stop
from PySide6.QtWidgets import QApplication
from PySide6.QtTest import QTest
from PySide6.QtCore import Qt
from annotations import Notebook, Stroke, Target
from tempfile import TemporaryDirectory
from desktop import DesktopWindow
from project import read
from bench import rss,report_times
from test_ui import wait


def make_line(i,n):
    return Stroke('pen','#ffdc33',.003,100,tuple(
        (.1+.8*j/n,.10+.8*(i%100)/100+.03*sin(j/9),.4+j/n)
        for j in range(n)))


def stress():
    book = Notebook()
    start()
    begin = perf_counter()
    for page in range(1500):
        key = Target('stress','ABC'[page%3],page*50,page*50)
        lines = ()
        for n in range(12):
            lines += (make_line(n,64),)
            assert book.change(key,page*50,lines)
        if page in (499,999,1499):
            print('pages',page+1,'retained',len(book.pages),'cost',book.total,
                  'heap MiB current/peak',*(round(v/1048576,2) for v in get_traced_memory()),
                  'rss MiB',rss(),flush=True)
    stop()
    print('strokes',1500*12,'points',1500*12*64,'seconds',round(perf_counter()-begin,2))
    assert book.total<=book.MAX_COST and len(book.pages)<=book.MAX_PAGES
    print('confirmed targets',len(book.saved),'weight',book.weight)
    assert len(book.saved)==1500 and book.weight<=book.COMMITTED_LIMIT


def switching():
    work = TemporaryDirectory()
    w = DesktopWindow(work.name)
    w.resize(1280,720)
    w.show()
    w.activateWindow()
    w.paths = [f'samples/検証 {name}.mp4' for name in 'ABC']
    w.load()
    try:
        wait(w)
        for f,t in zip(w.points,(0,7000,13000)):
            f.setValue(t)
        w.commit()
        wait(w)
        w.drawing.choose('pen')
        for i in range(3):
            w.select(i)
            w.drawing.apply(tuple(make_line(n,160) for n in range(100)))
            app.processEvents()
        times = []
        rendered = []
        w.canvas.on_paint = lambda frame:rendered.append(w.c.active)
        for n in range(30):
            if n<3:
                w.drawing.cache.clear()
            rendered.clear()
            begin = perf_counter()
            QTest.keyClick(w,Qt.Key_1.value+n%3)
            while n%3 not in rendered:
                app.processEvents()
                assert perf_counter()-begin<3
            times.append(round(1000*(perf_counter()-begin),2))
        print('cold ms',times[:3])
        report_times('16000 points per view',times)
        print('rss MiB',rss())
        w.autosave()
        assert w.finish() and len(read(w.recovery).drawings)==3
        print('persisted 48000 points',flush=True)
    finally:
        w.shutdown()
        w.writer.shutdown()
        work.cleanup()


if __name__=='__main__':
    app = QApplication(sys.argv)
    stress()
    switching()
