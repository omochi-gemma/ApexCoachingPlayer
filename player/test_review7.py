import pytest
from copy import deepcopy
from dataclasses import replace
from fractions import Fraction
from test_multiview import project,audio,app_for_render
from test_project import window
from library7 import duplicate,state,revision
from review7 import review,card,Program
from deliver7 import produce
from project import save,read


def short(p):
    c = duplicate(p.clips[0])
    c.update(subs=[],ink=[],lasers=[],zooms=[],shots=[dict(c['shots'][0],b=801)])
    return c


def test_snapshot(app_for_render,tmp_path):
    p = project()
    a,b = short(p),short(p)
    p = replace(p,clips=(a,b))
    r = review('まとめ',[a,b,a])
    r['items'].insert(0,dict(card('タイトル','連携'),length=500))
    r['config'].update(height=480,fps=30)
    plan = Program(p,r)
    assert plan.starts==[0,500,1301,2102] and plan.end==2903
    p.library.update(history={r['id']:dict(revision=revision(p,r))},reviews=[r])
    a['name']='変更'
    assert state(p,r)=='旧版出力あり'
    assert plan.parts[1].name!=a['name']==Program(p,r).parts[1].name
    assert plan.parts[1].clip is plan.parts[-1].clip
    assert state(replace(p,clips=(b,)),r)=='要確認'
    with pytest.raises(ValueError):
        Program(replace(p,clips=(b,)),r)
    save(p,tmp_path/'v4.apexcoach')
    assert read(tmp_path/'v4.apexcoach').library==p.library
    result = produce(plan,tmp_path/'demo.mp4')
    assert result['frames']==88 and abs(result['samples']-2903*48)<=1024
    pcm = audio(tmp_path/'demo.mp4')
    assert max(map(abs,pcm[100:23000]))==0 and max(pcm[25000:30000])>.01


def test_card(app_for_render):
    p = project()
    r = review('連携')
    r['items'] = [card('区切り','射線を意識'),card('まとめ','目標','日本語です。'*20)]
    plan = Program(p,r)
    assert plan.image(None,0).height()==1080
    assert plan.index(plan.starts[1])==1
    r['items'][0]['color'] = r['items'][0]['background']
    with pytest.raises(ValueError):
        Program(p,r)


def test_fractional():
    p = project()
    c = short(p)
    c['shots'][0].update(rate=1.5,b=800)
    p = replace(p,clips=(c,))
    plan = Program(p,review('100件',[c]*100))
    assert plan.end==Fraction(160000,3)
    assert plan.total==3200
    assert list(plan.segments())[-1][0].end==plan.end


def test_review_widget(window):
    from studio7 import Studio
    from review_ui import Preview
    from PySide6.QtWidgets import QApplication
    assert window.open_project('example/team/連携.apexcoach')
    w = Studio(window)
    w.show()
    r = review('構成',[window.clips[0]]*2)
    w.reviews.items.append(r)
    w.reviews.reload()
    w.tabs.setCurrentWidget(w.reviews.page)
    QApplication.processEvents()
    assert w.reviews.list.count()==2
    preview = Preview(w,Program(window.snapshot(),r))
    preview.show()
    preview.jump(1)
    assert preview.t==12500
    preview.reject()
    w.saved = w.backup()
    w.reject()
