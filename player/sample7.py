"""Synthetic release fixture. Existing sample files are never overwritten."""
from copy import deepcopy
from dataclasses import replace
from pathlib import Path
import json
import sys
from PySide6.QtWidgets import QApplication
from library7 import styles,touch,CONFIG,revision
from review7 import review,card
from queue7 import enqueue,run_job
from clips import signature,caption
from project import save
from sequence import shot,bind,uid
from test_multiview import project


def example():
    p = project()
    multi = p.clips[0]
    multi.update(targets=['A','B'],tags=['合流','射線'],level='高',category='味方との連携')
    touch(multi)
    def single(name,match,t,view,text,targets):
        a = t+1000
        c = dict(multi,id=uid(),name=name,targets=targets,match=p.matches[match].id,
                 time=a,view=view,start=t,end=t+2500,category='ポジショニング',tags=['カバー'],
                 shots=[shot(view,t,a),shot(view,a,a,0,7500),shot(view,a,t+2500)],
                 subs=[],ink=[],zooms=[],lasers=[])
        c['signature'] = signature(p,c)
        c['identities'] = [signature(p,dict(c,view=v)) for v in 'ABC']
        sub = dict(caption(text,1000),end=8500,position='映像外')
        bind(c,sub)
        c['subs'].append(sub)
        touch(c)
        return c
    first = single('味方の位置を確認',0,0,'A','前に出る前に、味方から自分が見えるか確認しよう。',['team'])
    last = single('カバーの声かけ',1,12000,'B','移動する前に、どこからカバーするか伝えよう。',['A'])
    r = review('合流とカバーの振り返り',targets=['A'])
    r.update(description='味方の位置と射線を確認する練習です。',good='合図を待って動き出せた。',
             improve='味方から見える位置を維持する。',goal='移動前にカバー位置を声に出す。')
    r['config'].update(height=720,fps=30)
    r['items'] = [dict(card('タイトル',r['name']),players='プレイヤー A',match='練習試合 1・2',
                       date='',length=10000,subtitle='位置を確認してから動く'),
          dict(clip=first['id']),dict(clip=multi['id']),
          dict(card('区切り','試合 2','カバー位置を伝える'),length=10000,background='#153b43'),
          dict(clip=last['id']),dict(clip=first['id']),
          dict(card('まとめ','次回の練習目標',r['goal']),length=10000,background='#213055')]
    lib = dict(reviews=[r],styles=styles(),default='標準解説',queue=[],history={})
    return replace(p,name='チーム練習サンプル',clips=(first,multi,last),library=lib)


if __name__=='__main__':
    app = QApplication(sys.argv)
    folder = Path('example/phase7')
    folder.mkdir(exist_ok=True)
    p = example()
    r = p.library['reviews'][0]
    job = enqueue(p,r,folder,r['config'])
    run_job(p,job)
    assert job['status']=='完了' and not job['error'],job
    print(job['result'])
    p.library['history'][r['id']] = dict(revision=job['revision'],path=job['path'])
    save(p,folder/'振り返り.apexcoach',True)
    with (folder/'標準解説.json').open('x',encoding='utf8') as f:
        json.dump(p.library['styles']['標準解説'],f,ensure_ascii=False,indent=2)

