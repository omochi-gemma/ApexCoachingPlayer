"""Windows editor and export resource probe. No forced collection."""
from pathlib import Path
from tempfile import TemporaryDirectory
import ctypes as ct
import subprocess
import sys
import weakref
from shiboken6 import isValid
import os
from copy import deepcopy
from unittest.mock import patch
from PySide6.QtWidgets import QApplication,QMessageBox
from PySide6.QtGui import QPixmapCache
from PySide6.QtCore import QCoreApplication,QEvent
from phase6_bench import rss
from desktop import DesktopWindow
from clip_editor import ClipEditor
from clip_render import Reader
import editor_stress

def resources():
    kernel = ct.windll.kernel32
    count = ct.c_ulong()
    kernel.GetProcessHandleCount(ct.c_void_p(-1),ct.byref(count))
    kernel.CreateToolhelp32Snapshot.restype = ct.c_void_p
    handle = ct.c_void_p(kernel.CreateToolhelp32Snapshot(4,0))
    row = (ct.c_uint32*7)()
    row[0] = ct.sizeof(row)
    ok = kernel.Thread32First(handle,ct.byref(row))
    threads = 0
    while ok:
        threads += row[3]==os.getpid()
        ok = kernel.Thread32Next(handle,ct.byref(row))
    kernel.CloseHandle(handle)
    return threads,count.value


if __name__=='__main__':
    app = editor_stress.app = QApplication(sys.argv)
    editors,decoders,children = weakref.WeakSet(),weakref.WeakSet(),weakref.WeakSet()
    init,spawn = Reader.__init__,subprocess.Popen
    def reader(self,*a):
        init(self,*a)
        decoders.add(self)
    def child(*a,**kw):
        proc = spawn(*a,**kw)
        children.add(proc)
        return proc
    print('iteration rssMiB ffmpegMiB wrappers Qt_editors decoders threads handles children retained_preview_bytes qt_pixmap_limit_KiB python_blocks widgets',flush=True)
    with TemporaryDirectory() as folder,patch.object(Reader,'__init__',reader),patch('subprocess.Popen',child):
        w = DesktopWindow(Path(folder))
        w.show()
        assert w.open_project(Path('example/team/連携.apexcoach'))
        try:
            loops = 250 if '--extended' in sys.argv else 100
            for i in range(1,loops+1):
                p = w.snapshot()
                e = ClipEditor(w,p,deepcopy(p.clips[0]))
                editors.add(e)
                e.resize(900,560)
                e.show()
                editor_stress.pump(.025)
                e.select('shots',2)
                e.c['shots'][2]['length']+=500
                e.changed_items()
                e.undo(-1)
                e.undo(1)
                e.undo(-1)
                for t in (500,3200,7000):
                    e.seek(t)
                if '--silent' not in sys.argv:
                    e.toggle()
                editor_stress.pump(.09)
                e.stop()
                if i%20==0:
                    assert e.commit()
                e.reject()
                e.deleteLater()
                del e,p
                QCoreApplication.sendPostedEvents(None,QEvent.DeferredDelete)
                editor_stress.pump(.02)
                if i==1 or i%5==0:
                    active = [q for q in children if q.poll() is None]
                    preview = sum(x.screen.pixmap().width()*x.screen.pixmap().height()*4 for x in editors if isValid(x.screen) and x.screen.pixmap())
                    print(i,round(rss(-1)/1048576,1),sum(rss(int(q._handle)) for q in active)//1048576,
                          len(editors),sum(map(isValid,editors)),len(decoders),*resources(),len(active),preview,QPixmapCache.cacheLimit(),sys.getallocatedblocks(),len(app.allWidgets()),flush=True)
        finally:
            with patch.object(QMessageBox,'question',return_value=QMessageBox.Discard):
                w.close()
                editor_stress.pump(.3)
    print('done')

