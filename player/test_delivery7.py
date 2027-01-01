from copy import deepcopy
from dataclasses import replace
import json
import pytest
from test_multiview import app_for_render,project
from test_review7 import short
from review7 import Program,review,card
from library7 import CONFIG
from deliver7 import limit_rate,produce,OverLimit,EnvironmentFailure
from sharing7 import clean,chapter_time,documents
from queue7 import run_job,enqueue,restore


def test_limit():
    p = project()
    config = dict(CONFIG,limit=10)
    a = Program(p,p.clips[0],config)
    size,rate,_ = limit_rate(a)
    assert size==10000000 and rate==5952000
    assert limit_rate(Program(p,p.clips[0],dict(config,unit='MiB')))[0]==10485760
    with pytest.raises(ValueError):
        limit_rate(Program(p,review('長い',list(p.clips)*100),config))


def test_names():
    assert clean('CON')=='_CON'
    assert clean('日本語/ABC:..  ')=='日本語_ABC_'
    assert chapter_time(3605000)=='01:00:05'


def test_documents(app_for_render):
    p = project()
    c = p.clips[0]
    r = review('共有',[c,c])
    r['items'].insert(0,dict(card('タイトル','はじめに'),length=10000))
    r['description']='C:/private/info\nhttps://example.invalid/private'
    docs,warnings = documents(Program(p,r))
    assert not warnings
    assert '00:10' in docs['YouTubeチャプター.txt'] and '00:22' in docs['YouTubeチャプター.txt']
    assert '添付動画' in docs['Discord.txt']
    assert all('private' not in s for s in docs.values())


def test_twopass(tmp_path,app_for_render):
    p = project()
    c = short(p)
    p = replace(p,clips=(c,))
    job = enqueue(p,c,tmp_path,dict(CONFIG,height=480,fps=30,limit=1))
    assert not run_job(p,job)
    assert job['status']=='完了',job
    assert job['result']['bytes']<=1000000 and len(job['result']['passes'])==2
    assert json.loads((tmp_path/'manifest.json').read_text('utf8'))['outputs'][0]['verified']
    job.update(status='生成中')
    restore([job])
    assert job['status']=='中断'
    job.update(policy='スキップ')
    run_job(p,job)
    assert job['status']=='スキップ'


def test_cancel(tmp_path,app_for_render):
    p = project()
    c = short(p)
    dest = tmp_path/'x.mp4'
    dest.write_bytes(b'old')
    plan = Program(p,c,dict(CONFIG,height=480,limit=1))
    for phase in ('1/2','2/2'):
        def progress(stage,n,*rest):
            if phase in stage and n>=3:
                raise InterruptedError
        with pytest.raises(InterruptedError):
            produce(plan,dest,progress,overwrite=True)
        assert dest.read_bytes()==b'old' and list(tmp_path.iterdir())==[dest]


def test_retry(tmp_path,monkeypatch):
    p = project()
    c = short(p)
    plan = Program(p,c,dict(CONFIG,limit=2))
    calls = []
    monkeypatch.setattr('deliver7.encode',lambda *a:calls.append(a[-1]))
    monkeypatch.setattr('deliver7.verify',lambda *a:dict(bytes=2100000))
    from deliver7 import passes
    with pytest.raises(OverLimit):
        passes(plan,None,None,None,None,None)
    assert calls==[1,2]*3


def test_common(tmp_path,monkeypatch):
    p = project()
    job = enqueue(p,p.clips[0],tmp_path,CONFIG)
    def fail(*args):
        raise EnvironmentFailure('空き容量不足')
    monkeypatch.setattr('queue7.produce',fail)
    assert run_job(p,job) and job['status']=='失敗'
    job['ref']='missing'
    assert not run_job(p,job) and job['status']=='失敗'



def test_variants_and_stale(tmp_path,app_for_render):
    from library7 import revision
    p = project()
    c = p.clips[0]
    r = review('共有',[c])
    p.library.update(reviews=[r])
    first = enqueue(p,r,tmp_path,dict(CONFIG,limit=25))
    r['config'] = dict(CONFIG,height=480,fps=30)
    assert first['revision']==revision(p,r) and first['config']['height']==1080
    c['name'] = '変更'
    assert not run_job(p,first)
    assert first['status']=='失敗' and '変更' in first['error']
    assert not list(tmp_path.iterdir())


def test_private_url_and_warning(app_for_render):
    p = project()
    r = review('共有',[p.clips[0]])
    r['description']='文'*2000
    plan = Program(p,r)
    with pytest.raises(ValueError):
        documents(plan,'C:/Users/Someone/movie.mp4')
    link = 'https://example.invalid/test'
    docs,warnings = documents(plan,link)
    assert [k for k,v in docs.items() if link in v]==['Discord.txt']
    assert len(warnings)==2


def test_protect_existing_manifest(tmp_path,app_for_render):
    p = project()
    path = tmp_path/'manifest.json'
    path.write_text('{}')
    j = enqueue(p,p.clips[0],tmp_path,CONFIG)
    run_job(p,j)
    assert j['status']=='失敗' and path.read_text()=='{}' and not list(tmp_path.rglob('*.mp4'))
