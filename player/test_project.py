import json
import os
import shutil
from dataclasses import replace
from pathlib import Path
from threading import Event
import pytest
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication,QMessageBox
from PySide6.QtTest import QTest
import desktop
from desktop import DesktopWindow
from project import (read,save,parse,resolve_sources,filtered,report,valid_mark,
                     valid_ink,fingerprint,Source,Project,DEFAULT_CATEGORIES)
from timeline import Anchor,Segment,Match,Skip,Archive
from annotations import Notebook,Stroke,Target
from test_ui import wait
from test_phase2 import calibrated
from test_drawing import draw,strokes

PATHS = [Path(f'samples/phase2/{v}.mp4').resolve() for v in 'ABC']
needs = pytest.mark.skipif(not all(p.exists() for p in PATHS),reason='generate_phase2.py required')


def start(w):
    w.resize(1280,720)
    w.show()
    w.activateWindow()
    w.paths = [str(p) for p in PATHS]
    w.load()
    wait(w)
    for f,t in zip(w.points,(0,7000,13000)):
        f.setValue(t)
    w.commit()
    wait(w)


def analyze(w):
    w.name = '練習試合 第１回'
    for f,name in zip(w.names,('青空','夕日','新緑')):
        f.setText(name)
    w.install(calibrated(),[Skip(5750,8000,'配信中断')])
    w.automatic.setChecked(True)
    w.volume.setValue(36)
    w.mute.setChecked(True)
    w.c.seek(3000,False,1.5)
    wait(w)
    w.select(1)
    draw(w,'arrow')
    w.notes_ui.add('遮蔽の使い方','改善点','左の岩へ\n一歩下がる',False)
    w.notes.update({'project':'チーム全体\n声掛け','A':'早めの報告','B':'射線を切る','C':'索敵',
                    w.matches[0].id:'予選の連携'})
    w.c.seek(12500,False)
    w.select(2)
    wait(w)
    w.notes_ui.add('展開','良いプレイ','右へ展開',False)
    w.notes_ui.rebuild()
    w.c.seek(3000,False)
    w.select(1)
    wait(w)
    w.changed()


@pytest.fixture
def window(tmp_path,monkeypatch):
    if not all(p.exists() for p in PATHS):
        pytest.skip('generate_phase2.py required')
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(QMessageBox,'question',lambda *a:QMessageBox.Discard)
    monkeypatch.setattr(QMessageBox,'warning',lambda *a:QMessageBox.Ok)
    w = DesktopWindow(tmp_path)
    start(w)
    yield w
    w.close()
    app.processEvents()


def test_restart(window,tmp_path):
    w = window
    analyze(w)
    before = w.snapshot()
    path = tmp_path/'日本語 分析.apexcoach'
    assert w.write(path) and w.finish(),w.message
    assert not w.dirty
    assert path.stat().st_size<30000
    loaded = read(path)
    assert loaded.document(path.parent)==before.document(path.parent)
    other = DesktopWindow(tmp_path)
    try:
        other.show()
        assert other.open_project(path),other.message
        assert other.c.state=='PAUSED' and not other.c.want
        assert other.c.t==3000 and other.c.active==1 and other.c.rate==1.5
        assert other.c.auto and other.volume.value()==36 and other.mute.isChecked()
        assert other.snapshot().document(path.parent)==before.document(path.parent)
        assert strokes(other.drawing)[0].id==before.drawings[0][2][0].id
        assert other.notes==w.notes and not other.dirty
        assert str(path) in other.settings.value('recent',[],type=list)
        other.c.seek(12500,True)
        wait(other,'PLAYING')
        other.notes_ui.jump(other.marks[0])
        wait(other)
        assert other.c.t==3000 and other.c.active==1 and strokes(other.drawing)
    finally:
        other.close()


def test_mark_crud(window):
    w = window
    analyze(w)
    u = w.notes_ui
    b,c = w.marks
    assert filtered(w.marks,b.match_id,'B','改善点','一歩')==[b]
    assert filtered(w.marks,view='A')==[]
    assert filtered(w.marks,query='展開')==[c]
    u.adjacent(True)
    wait(w)
    assert w.c.t==c.t
    u.adjacent(False)
    wait(w)
    assert w.c.t==b.t
    updated = b.edit('変更','自作分類','追記')
    u.update_mark(b,updated)
    assert updated.id==b.id and w.marks[0].category=='自作分類'
    assert updated.created==b.created and updated.updated>=b.updated
    u.update_mark(updated,None)
    assert w.marks==[c]


def test_note_shortcuts(window):
    w = window
    w.setFocus()
    QTest.keyClick(w,Qt.Key_M)
    assert len(w.marks)==1 and w.notes_ui.isVisible()
    edit = w.notes_ui.note
    edit.setFocus()
    edit.setPlainText('メモ\n')
    edit.moveCursor(edit.textCursor().MoveOperation.End)
    QTest.keyClicks(edit,'m123 bdep')
    assert w.notes['project']=='メモ\nm123 bdep'
    assert len(w.marks)==1 and not w.drawing.tool and not w.c.want and w.c.active==0
    w.notes_ui.scope.setCurrentIndex(1)
    edit.setPlainText('プレイヤー')
    assert w.notes['A']=='プレイヤー'


def test_resolve(window,tmp_path):
    refs = window.snapshot().sources
    moved = tmp_path/'移動 先'
    moved.mkdir()
    for p in PATHS:
        shutil.copyfile(p,moved/('名前変更.mp4' if p.name=='C.mp4' else p.name))
    refs = [replace(s,path=str(tmp_path/Path(s.path).name)) for s in refs]
    warnings = []
    def ask(src,warning,folder):
        warnings.append(warning)
        return moved/('B.mp4' if not warning else 'A.mp4')
    paths = resolve_sources(refs,tmp_path,ask)
    assert warnings==[False,True]
    assert paths==[str(moved/name) for name in ('A.mp4','B.mp4','名前変更.mp4')]
    assert resolve_sources(refs,tmp_path,lambda *args:None) is None


def test_missing_keeps_previous(window,tmp_path,monkeypatch):
    w = window
    p = w.snapshot()
    path = tmp_path/'missing.apexcoach'
    save(replace(p,sources=tuple(replace(s,path=str(tmp_path/'absent'/Path(s.path).name)) for s in p.sources)),path)
    old = w.c
    monkeypatch.setattr(w,'ask_source',lambda *args:None)
    raw = path.read_bytes()
    assert not w.open_project(path) and w.c is old and path.read_bytes()==raw


def test_invalid(window,tmp_path):
    path = tmp_path/'bad.apexcoach'
    for content in ('{','{}','{"schema_version":99}'):
        path.write_text(content,encoding='utf8')
        with pytest.raises(ValueError):
            read(path)
        with pytest.raises(ValueError):
            save(window.snapshot(),path)
        assert path.read_text(encoding='utf8')==content
    analyze(window)
    data = window.snapshot().document(tmp_path)
    data['bookmarks'][0]['id']=data['matches'][0]['id']
    with pytest.raises(ValueError):
        parse(data)


def test_atomic_failure(window,tmp_path,monkeypatch):
    w = window
    path = tmp_path/'safe.apexcoach'
    save(w.snapshot(),path)
    old = path.read_bytes()
    def fail(*args):
        raise OSError('disk error')
    monkeypatch.setattr(os,'replace',fail)
    w.name = '更新'
    w.changed()
    assert w.write(path)
    assert not w.finish() and w.dirty
    assert path.read_bytes()==old and not list(tmp_path.glob('.acp-*.tmp'))


def test_generation(window,tmp_path,monkeypatch):
    w = window
    gate = Event()
    def delayed(p,target):
        assert gate.wait(5)
        save(p,target)
    monkeypatch.setattr(desktop,'save',delayed)
    dest = tmp_path/'delay.apexcoach'
    assert w.write(dest)
    w.notes_ui.add('処理中の追記',show=False)
    gate.set()
    assert w.finish() and w.dirty
    assert not read(dest).marks
    assert w.write() and w.finish() and not w.dirty
    assert len(read(dest).marks)==1


def test_recovery(window,tmp_path,monkeypatch):
    w = window
    analyze(w)
    assert w.autosave_timer.interval()==60000
    w.set_autosave(False,30)
    assert not w.autosave_timer.isActive()
    w.set_autosave(True,20)
    assert w.autosave_timer.interval()==20000
    w.autosave()
    assert w.finish() and w.dirty and w.recovery.exists()
    other = DesktopWindow(tmp_path)
    try:
        other.show()
        monkeypatch.setattr(QMessageBox,'question',lambda *args:QMessageBox.Yes)
        other.recover()
        assert other.path is None and other.dirty and other.c.state=='PAUSED'
        assert other.marks==w.marks and strokes(other.drawing)
        assert other.write(tmp_path/'restored.apexcoach') and other.finish()
        assert not w.recovery.exists()
    finally:
        monkeypatch.setattr(QMessageBox,'question',lambda *args:QMessageBox.Discard)
        other.close()


def test_close_cancel(window,monkeypatch):
    window.notes_ui.add(show=False)
    monkeypatch.setattr(QMessageBox,'question',lambda *args:QMessageBox.Cancel)
    assert not window.close() and window.isVisible()
    window.new()
    assert window.c and window.marks
    monkeypatch.setattr(QMessageBox,'question',lambda *args:QMessageBox.Discard)


def test_anchor_edit(window):
    w = window
    analyze(w)
    b = w.marks[0]
    k,t,lines = w.snapshot().drawings[0]
    assert valid_mark(w.model,b) and valid_ink(w.model,k,t)
    w.manage_dialog()
    d = w.manager
    uid = w.matches[0].segments[0].points[0].id
    d.points.item(0,2).setText('7200')
    d.apply()
    wait(w)
    assert w.matches[0].segments[0].points[0].id==uid
    assert not valid_mark(w.model,b) and not valid_ink(w.model,k,t)
    assert not strokes(w.drawing)
    assert len(w.snapshot().drawings)==1
    assert '要確認' in w.message


def test_drawing_protection(window,tmp_path):
    book = window.drawing.book
    first = Target('base','A',0,0)
    for i in range(600):
        assert book.change(Target('base','A',i,i),i,(Stroke('pen','#ff0000',.004,100,((.1,.5,1.),)),))
    assert book.evicted and len(book.saved)==600 and book.get(first).strokes
    p = tmp_path/'large.apexcoach'
    save(window.snapshot(),p)
    assert len(read(p).drawings)==600
    book.COMMITTED_LIMIT = book.weight
    assert book.near_limit()
    assert not book.change(Target('base','A',1000,1000),1000,book.get(first).strokes)
    assert len(book.saved)==600


def test_export(window,tmp_path):
    w = window
    analyze(w)
    data = w.snapshot()
    assert '右へ展開' in report(data) and '左の岩' in report(data)
    assert '右へ展開' not in report(data,match=w.matches[0].id)
    assert '左の岩' not in report(data,view='C')
    for ext in ('md','csv','png'):
        path = tmp_path/('出力.'+ext)
        w.export(ext,path)
        assert path.stat().st_size>40
    assert 'チーム全体' in (tmp_path/'出力.md').read_text(encoding='utf8')

def test_no_laser_or_draft(window,tmp_path):
    from test_drawing import activate,at
    w = window
    d = activate(w,'pen')
    QTest.mousePress(w.canvas,Qt.LeftButton,pos=at(w))
    assert d.draft and not w.snapshot().drawings
    d.choose('laser')
    d.pointer = (.3,.4)
    p = tmp_path/'no draft.apexcoach'
    save(w.snapshot(),p)
    assert not read(p).drawings


def test_duration_mismatch(window,tmp_path):
    w = window
    p = w.snapshot()
    path = tmp_path/'bad-length.apexcoach'
    save(replace(p,sources=(replace(p.sources[0],duration=17500),*p.sources[1:])),path)
    old = w.c
    assert not w.open_project(path) and w.c is old
    assert '長さ' in w.message


def test_save_as_autosave_separate(window,tmp_path):
    w = window
    x,y = tmp_path/'初回.apexcoach',tmp_path/'別名.apexcoach'
    assert w.write(x) and w.finish()
    original = x.read_bytes()
    w.notes_ui.add('追加',show=False)
    w.autosave()
    assert w.finish() and w.recovery.exists() and w.dirty
    assert w.write(y) and w.finish()
    assert w.path==y and x.read_bytes()==original and not w.recovery.exists()
    assert len(read(y).marks)==1
    w.export('md',tmp_path/'shared.md',picture=True)
    image = next(tmp_path.glob('frame-*.png'))
    assert image.name in (tmp_path/'shared.md').read_text(encoding='utf8')


def test_abnormal_exit(tmp_path):
    import subprocess
    import sys
    if not Path('example/チーム練習.apexcoach').exists():
        pytest.skip('sample project required')
    script = """
from desktop import DesktopWindow,QApplication
import sys,os
app = QApplication([])
w = DesktopWindow(sys.argv[1])
assert w.open_project(sys.argv[2])
w.notes_ui.add('復旧テスト',show=False)
w.autosave()
assert w.finish()
os._exit(23)
"""
    result = subprocess.run([sys.executable,'-c',script,str(tmp_path),'example/チーム練習.apexcoach'],
                            timeout=25,env=dict(os.environ,PYTHONPATH=str(Path(__file__).resolve().parent),QT_QPA_PLATFORM='offscreen'))
    assert result.returncode==23
    data = read(next((tmp_path/'ApexCoach').glob('*.autosave.apexcoach')))
    assert any(b.title=='復旧テスト' for b in data.marks)
