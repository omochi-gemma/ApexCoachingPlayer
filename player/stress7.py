"""Sequential job, recovery, studio and local resource checks."""
from pathlib import Path
from tempfile import TemporaryDirectory
from dataclasses import replace
from copy import deepcopy
from time import perf_counter
import sys
import ctypes
from unittest.mock import patch
from PySide6.QtCore import Qt,QCoreApplication,QEvent
from PySide6.QtWidgets import QApplication,QMessageBox
from PySide6.QtTest import QTest
from project import save,read
from library7 import CONFIG,apply_style,styles
from studio7 import Studio
from review_ui import Preview
from review7 import review,Program
from queue7 import run_job,enqueue,restore
from desktop import DesktopWindow
from bench7 import Meter,resources
from sample7 import example
from test_review7 import short
from phase6_bench import rss


def batch(root):
    p = example()
    c = short(replace(p,clips=(p.clips[1],)))
    c.update(name='同名')
    long = review('振り返り',[p.clips[1],c,p.clips[2]])
    p = replace(p,clips=(*p.clips,c))
    p.library['reviews'].append(long)
    jobs = p.library['queue']
    cfg = dict(CONFIG,height=480,fps=30)
    for i in range(22):
        obj = long if i in (5,12,19) else c
        jobs.append(enqueue(p,obj,root,dict(cfg,limit=10 if i in (5,8) else 0)))
    jobs[3].update(policy='スキップ')
    jobs[7]['status']='生成中'
    dest = root/'clips'/'同名.mp4'
    dest.parent.mkdir()
    dest.write_bytes(b'original')
    path = root/'queue.autosave.apexcoach'
    save(p,path)
    p = read(path)
    jobs = p.library['queue']
    restore(jobs)
    assert jobs[7]['status']=='中断'
    jobs[7]['status']='待機中'
    ref = jobs[2]['ref']
    jobs[2]['ref']='f'*32
    start = perf_counter()
    print('job status wall_s python child combined scratchMiB threads handles running',flush=True)
    for i,j in enumerate(jobs):
        cancel_at = []
        def notify():
            meter.poll()
            if i==8 and j.get('stage')=='生成中 2/2' and not cancel_at:
                cancel_at.append(perf_counter())
        with Meter(root) as meter:
            halt = run_job(p,j,notify,lambda:bool(cancel_at))
        assert not halt and not meter.running and not list(root.rglob('.apex-*')),j
        print(i+1,{'完了':'ok','失敗':'failed','キャンセル':'cancel','スキップ':'skip'}[j['status']],meter.elapsed,*meter.stats,flush=True)
        if cancel_at:
            print('cancel_ms',round(1000*(perf_counter()-cancel_at[0]),2),flush=True)
        assert j['status']=={2:'失敗',3:'スキップ',8:'キャンセル'}.get(i,'完了'),j
        if i==9:
            save(p,path)
            assert read(path).library['queue'][8]['status']=='キャンセル'
    jobs[2]['ref']=ref
    for i in (2,8):
        j = jobs[i]
        with Meter(root) as meter:
            run_job(p,j,meter.poll)
        assert j['status']=='完了' and not meter.running
        print('retry',i+1,'ok',meter.elapsed,*meter.stats,flush=True)
    assert dest.read_bytes()==b'original' and not list(root.rglob('.apex-*'))
    assert len(list(root.rglob('*.mp4')))==22
    print('done seconds',round(perf_counter()-start,3),'verified files 21 + original',flush=True)


def ui(root):
    source = root/'source.apexcoach'
    p = example()
    save(p,source)
    w = DesktopWindow(root)
    w.show()
    assert w.open_project(source)
    try:
        for i in range(12):
            dialog = Studio(w)
            dialog.resize(980,610)
            dialog.setModal(True)
            dialog.show()
            dialog.list.item(1).setSelected(True)
            QTest.qWait(60)
            if not i:
                for index,name in enumerate(['clips','styles','review','queue','share']):
                    dialog.tabs.setCurrentIndex(index)
                    if index==4:
                        dialog.delivery.generate(dialog.reviews.current())
                    QTest.qWait(50)
                    dialog.grab().save('logs/studio7-'+name+'.png')
                print('window',dialog.size(),flush=True)
            dialog.tabs.setCurrentWidget(dialog.reviews.page)
            dialog.reviews.list.setCurrentRow(1)
            dialog.reviews.repeat()
            dialog.reviews.list.setCurrentRow(2)
            dialog.reviews.exclude()
            apply_style(w.clips[0],styles()['標準解説'],['subs'])
            plan = Program(w.snapshot(),dialog.reviews.current())
            preview = Preview(dialog,plan)
            preview.show()
            preview.jump(2)
            preview.toggle()
            QTest.qWait(180)
            preview.stop()
            preview.jump(3)
            preview.reject()
            preview.deleteLater()
            if i in (0,6):
                q = dialog.delivery
                c = w.clips[0]
                job = enqueue(w.snapshot(),c,root,dict(CONFIG,height=480,fps=30))
                q.queue.append(job)
                q.start()
                start = perf_counter()
                while dialog.job:
                    QTest.qWait(30)
                    if job.get('stage')=='生成中':
                        q.cancel()
                    assert perf_counter()-start<60
                assert job['status']=='キャンセル',job
                q.refresh()
                q.list.setCurrentRow(len(q.queue)-1)
                with patch('delivery_ui.yes',return_value=True):
                    q.retry(False)
                while dialog.job:
                    QTest.qWait(30)
                    assert perf_counter()-start<90
                assert job['status']=='完了',job
                print('cancel and retry OK',flush=True)
            assert dialog.persist()
            dialog.reject()
            dialog.deleteLater()
            QCoreApplication.sendPostedEvents(None,QEvent.DeferredDelete)
            app.processEvents()
            assert w.open_project(source)
            print('cycle',i+1,'rss MiB',round(rss(-1)/1048576,1),'threads handles',*resources(),flush=True)
    finally:
        with patch.object(QMessageBox,'question',return_value=QMessageBox.Discard):
            w.close()
            app.processEvents()
    print('done',flush=True)


if __name__=='__main__':
    app = QApplication(sys.argv)
    with TemporaryDirectory() as tmp:
        (batch if 'batch' in sys.argv else ui)(Path(tmp))

