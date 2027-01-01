from dataclasses import replace
from copy import deepcopy
import json
import pytest
from library7 import (styles,filtered,duplicate,apply_style,validate_style,import_style,
                      state,revision,dependencies,views)
from test_multiview import project
from test_project import window
from project import save,read
from clips import create,validate_output
from PySide6.QtWidgets import QApplication
from studio7 import Studio


def test_clone():
    p = project()
    c = p.clips[0]
    d = duplicate(c)
    assert d['id']!=c['id'] and d['subs'][0]['id']!=c['subs'][0]['id']
    assert d['ink'][0]['subtitle']==d['subs'][0]['id']
    assert validate_output(p,d)
    d['subs'][0]['text']='独立'
    assert d['subs'][0]['text']!=c['subs'][0]['text']


def test_filter():
    p = project()
    c = p.clips[0]
    assert filtered(p,target='未設定')==[c]
    d = duplicate(c)
    d.update(targets=['A','C'],level='高',tags=['連携'])
    c.update(targets=['team'])
    p = replace(p,clips=(c,d,d))
    assert filtered(p,target='B')==[c]
    assert not filtered(p,target='B',team=False)
    assert filtered(p,target='C',level='高',tag='連携',query='連携')==[d]
    assert 'B' in views(d) and 'B' not in d['targets']


def test_versions(tmp_path):
    p = project()
    c = p.clips[0]
    p.library['history'] = {c['id']:dict(revision=revision(p,c))}
    assert state(p,c)=='出力済み'
    path = tmp_path/'test.apexcoach'
    save(p,path)
    r = read(path)
    assert state(r,r.clips[0])=='出力済み'
    c['name']='変更'
    assert state(p,c)=='旧版出力あり'
    assert dependencies(dict(reviews=[dict(name='構成',items=[dict(clip=c['id'])])]),{c['id']})==['構成']


def test_style(tmp_path):
    p = project()
    style = styles()['スマートフォン視聴向け']
    path = tmp_path/'例.json'
    path.write_text(json.dumps(style))
    assert import_style(path)==style
    c = p.clips[0]
    before = deepcopy(c['ink'][0]['strokes'])
    apply_style(c,style,['subs','ink'])
    assert c['ink'][0]['strokes']==before and c['subs'][0]['styles']
    style['subs']['size']=55
    assert c['subs'][0]['size']==74
    apply_style(c,style,['subs','ink'],True)
    assert 'styles' not in c['subs'][0] and c['ink'][0]['strokes']!=before
    p.library.update(styles={'new':style},default='new')
    fresh,_ = create(p)
    assert fresh['style']==style
    style['subs']['size']=-1
    with pytest.raises(ValueError):
        validate_style(style)


def test_management(window,monkeypatch):
    assert window.open_project('example/team/連携.apexcoach')
    w = Studio(window)
    w.show()
    QApplication.processEvents()
    w.list.item(0).setSelected(True)
    w.copy_clip()
    w.list.selectAll()
    assert len(w.chosen())==2 and len(w.cache)<=16
    monkeypatch.setattr('studio7.yes',lambda *a:False)
    w.delete()
    assert len(window.clips)==2
    w.saved=w.backup()
    w.reject()



def test_batch_selection(window,monkeypatch,tmp_path):
    assert window.open_project('example/phase7/振り返り.apexcoach')
    w = Studio(window)
    q = w.delivery
    q.folder.setText(str(tmp_path))
    monkeypatch.setattr('delivery_ui.yes',lambda *a:True)
    q.add(window.clips)
    q.list.selectAll()
    q.refresh()
    assert len(q.list.selectedItems())==3
    q.remove()
    assert q.queue==[]
    w.saved = w.backup()
    w.reject()
    w.deleteLater()


def test_group_and_build(window,monkeypatch):
    assert window.open_project('example/phase7/振り返り.apexcoach')
    w = Studio(window)
    w.list.selectAll()
    old = list(map(views,window.clips))
    monkeypatch.setattr('studio7.edit',lambda *a:dict(name='スマートフォン視聴向け',subs=True,overwrite=False))
    w.apply()
    assert all(c['subs'][0]['size']==74 for c in window.clips)
    monkeypatch.setattr('studio7.edit',lambda *a:dict(A=True,B=True,C=False,team=False,target=True,
                       level='高',tags='連携,練習,連携',retag=True,stage='',category=''))
    w.metadata()
    assert all(c['tags']==['連携','練習'] and c['targets']==['A','B'] for c in window.clips)
    assert old==list(map(views,window.clips))
    w.person.setCurrentIndex(2)
    w.match.setCurrentIndex(1)
    monkeypatch.setattr('review_ui.ask',lambda *a:'B向け')
    w.reviews.create(w.filtered(),True)
    r = w.reviews.current()
    assert r['targets']==['B'] and len(r['items'])==2
    before = deepcopy(r['items'])
    box = w.reviews.list
    box.addItem(box.takeItem(0))
    w.reviews.reorder()
    assert r['items']==before[::-1]
    w.list.selectAll()
    def protect(_,msg):
        assert 'B向け' in msg
        return False
    monkeypatch.setattr('studio7.yes',protect)
    w.delete()
    assert len(window.clips)==3
    monkeypatch.setattr('studio7.yes',lambda *a:True)
    w.delete()
    assert len(window.clips)==1
    w.saved = w.backup()
    w.reject()
    w.deleteLater()


def test_retry_order(window,monkeypatch,tmp_path):
    assert window.open_project('example/phase7/振り返り.apexcoach')
    w = Studio(window)
    q = w.delivery
    q.folder.setText(str(tmp_path))
    monkeypatch.setattr('delivery_ui.yes',lambda *a:True)
    q.add(window.clips)
    first = q.queue[0]
    q.move(1)
    assert q.queue[1] is first
    for j,status in zip(q.queue,['完了','失敗','キャンセル']):
        j['status'] = status
    monkeypatch.setattr(q,'start',lambda:None)
    q.retry(True)
    assert [j['status'] for j in q.queue]==['完了','待機中','キャンセル']
    w.saved = w.backup()
    w.reject()
    w.deleteLater()
