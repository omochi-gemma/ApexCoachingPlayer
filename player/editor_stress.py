"""Exercise the modal editor, project restore and actual worker lifecycle offscreen."""
from copy import deepcopy
import gc
import weakref
import ctypes
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter,sleep
import sys
from unittest.mock import patch
import subprocess
from PySide6.QtCore import Qt,QEvent,QCoreApplication
from PySide6.QtWidgets import QApplication,QFileDialog,QMessageBox,QDoubleSpinBox
from PySide6.QtTest import QTest
from desktop import DesktopWindow
from clip_editor import ClipEditor
from phase6_bench import rss


def pump(seconds):
    end = perf_counter()+seconds
    while perf_counter()<end:
        app.processEvents()
        QCoreApplication.sendPostedEvents(None,QEvent.DeferredDelete)
        sleep(.003)


def export(e,path,cancel):
    with patch.object(QFileDialog,'getSaveFileName',return_value=(str(path),'MP4')):
        e.export()
    assert e.job
    start = perf_counter()
    while e.job:
        pump(.02)
        if cancel and e.job and '映像' in e.progress.text():
            e.export()
            break
        assert perf_counter()-start<60
    while e.job:
        pump(.01)
        assert perf_counter()-start<60
    assert path.exists()!=cancel,e.progress.text()
    if cancel:
        assert 'キャンセル' in e.progress.text()
    else:
        path.unlink()


def exercise(w,folder,i):
    p = w.snapshot()
    e = ClipEditor(w,p,deepcopy(p.clips[0]))
    e.setModal(True)
    e.resize(900,560)
    e.show()
    pump(.1)
    assert e.spans and not e.screen.pixmap().isNull(),e.message.text()
    e.select('shots',2)
    pump(.08)
    if i==0:
        print('window',e.width(),e.height(),'preview',e.screen.size(),flush=True)
        e.seek(7250)
        e.grab().save('logs/phase6-editor.png')
    for j in range(5):
        e.select('shots',2)
        spin = e.pages['shots'].widget().findChildren(QDoubleSpinBox)[1]
        spin.setValue(3.5)
        assert e.c['subs'][1]['start']==6500==e.c['ink'][1]['start']
        QTest.keyClick(e,Qt.Key_Z,Qt.ControlModifier)
        assert e.c['subs'][1]['start']==6000
        QTest.keyClick(e,Qt.Key_Z,Qt.ControlModifier|Qt.ShiftModifier)
        assert e.c['subs'][1]['start']==6500
        e.undo(-1)
        e.seek(2000)
        e.cut('C')
        assert e.current_view=='C'
        e.undo(-1)
        assert e.current_view=='B'
        e.seek(5800)
        e.toggle()
        pump(.32)
        e.stop()
        assert e.t>=6000
    assert e.commit()
    if i in (0,2,4):
        export(e,folder/'full.mp4',False)
        export(e,folder/'cancel.mp4',True)
    e.reject()
    e.deleteLater()
    QCoreApplication.sendPostedEvents(None,QEvent.DeferredDelete)
    dest = folder/f'check{i}.apexcoach'
    assert w.write(dest) and w.finish()
    assert w.open_project(dest)
    assert w.clips[0]['subs'][1]['start']==6000
    return weakref.ref(e)


if __name__=='__main__':
    app = QApplication(sys.argv)
    children = []
    original = subprocess.Popen
    def spawn(*args,**kwargs):
        proc = original(*args,**kwargs)
        children.append(proc)
        return proc
    with TemporaryDirectory() as folder,patch('subprocess.Popen',spawn):
        root = Path(folder)
        w = DesktopWindow(root)
        w.show()
        try:
            assert w.open_project(Path('example/team/連携.apexcoach'))
            for i in range(8):
                ref = exercise(w,root,i)
                gc.collect()
                pump(.1)
                assert all(proc.poll() is not None for proc in children)
                gc.collect()
                assert ref() is None,'editor retained'
                print('iteration',i+1,'rss MiB',round(rss(-1)/1048576,1),'children finished',len(children),flush=True)
        finally:
            with patch.object(QMessageBox,'question',return_value=QMessageBox.Discard):
                w.close()
                app.processEvents()
    pump(.3)
    open_file = ctypes.windll.kernel32.CreateFileW
    open_file.restype = ctypes.c_void_p
    for path in Path('example/team').glob('?.mp4'):
        handle = open_file(str(path.resolve()),0x80000000,0,None,3,0,None)
        assert handle!=ctypes.c_void_p(-1).value,'file locked'
        ctypes.windll.kernel32.CloseHandle(ctypes.c_void_p(handle))
    print('no retained editor or running child, exclusive reopen OK',flush=True)
    print('done',flush=True)
