from copy import deepcopy
from dataclasses import replace
import pytest
from clip_bench import sample
from clips import timeline,caption,validate_output
from sequence import bind,prepare,split,resolve,recalc,History,shot,uid,ranges
from project import read,save


def setup():
    p,c = sample()
    prepare(p,c,True)
    return p,c


def test_follow(tmp_path):
    p,c = setup()
    h = next(s for s in c['shots'] if not s['rate'])
    d = caption('字幕',8100)
    d['end'] = 8400
    c['subs'].append(d)
    bind(c,d)
    fixed = dict(caption('固定',10),end=1200)
    bind(c,fixed,'出力')
    c['subs'].append(fixed)
    hist = History(c)
    h['length'] += 5000
    assert not recalc(c) and (d['start'],d['end'])==(13100,13400)
    c['shots'][0]['rate'] = .5
    assert not recalc(c) and c['ink'][0]['start']==6000 and fixed['start']==10
    hist.record(c)
    assert hist.step(c,-1) and c['subs'][1]['start']==8100
    assert hist.step(c,1) and c['subs'][1]['start']==16100
    dest = tmp_path/'v3.apexcoach'
    save(replace(p,clips=(c,)),dest)
    restored = read(dest).clips[0]
    assert not recalc(restored) and restored['subs']==c['subs']


def test_conflict():
    p,c = setup()
    h = next(s for s in c['shots'] if not s['rate'])
    h['length'] = 2000
    assert len(recalc(c))==2
    resolve(c,c['subs'][0],'短縮')
    assert len(recalc(c))==1
    resolve(c,c['ink'][0],'延長')
    assert not recalc(c)
    c['shots'].remove(h)
    assert len(recalc(c))==2
    with pytest.raises(ValueError):
        validate_output(p,c)
    resolve(c,c['subs'][0],'移動',0)
    resolve(c,c['ink'][0],'出力固定')
    assert c['ink'][0]['mode']=='出力' and len(c['subs'])==1


def test_repeated():
    p,c = setup()
    c['shots'].insert(0,shot('A',0,3000))
    assert not recalc(c) and c['subs'][0]['start']==6000
    split(c,1000)
    assert not recalc(c) and c['subs'][0]['start']==6000
    c['shots'].pop(0)
    assert not recalc(c) and c['subs'][0]['start']==5000
    history = History(c)
    for n in range(80):
        c['name'] = str(n)
        history.record(c)
    assert len(history.states)==65 and c['ink']


def test_legacy():
    p,c = sample()
    old = timeline(p,c)
    prepare(p,c)
    assert all(s['mode']=='出力' for s in c['ink']+c['subs'])
    new = timeline(p,c)
    assert [(s.out,s.end,s.pts(s.out)) for s in old]==[(s.out,s.end,s.pts(s.out)) for s in new]
    assert not recalc(c)

def test_multiview():
    p,c = setup()
    c['shots'] = [shot('A',0,1000),shot('B',1000,3000),shot('A',3000,3000,0,15000),shot('C',3000,5000)]
    for t,v in [(8000,'B'),(13000,'C')]:
        c['shots'][split(c,t)]['view'] = v
    spans = timeline(p,c)
    assert [s.view for s in spans]==list('ABABCC')
    assert [s.pts(s.out) for s in spans[2:]]==[3000,10060,16000,16000]
    assert spans[-1].end==20000
    c['shots'][1]['b']=8000
    with pytest.raises(ValueError):
        timeline(p,c)


def test_snap():
    from clip_tracks import snap
    p,c = setup()
    assert snap(c,3004,1000,5,set())==3000
    assert snap(c,999,1000,5,set())==1000
    assert snap(c,3111,1000,5,set())==3117

