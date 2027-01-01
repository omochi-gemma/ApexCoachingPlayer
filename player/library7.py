"""Project-local clip metadata and copy-on-apply styles."""
from copy import deepcopy
import hashlib
import json
import re
from pathlib import Path

from clips import caption,validate_output
from project import check,timestamp
from sequence import effects,uid

CATEGORIES = 'ポジショニング 射線管理 味方との連携 フォーカス 攻めるタイミング 撤退判断 移動・ローテーション 安置判断 物資・リソース管理 戦闘技術 良かった点 その他'.split()
TARGETS = ('A','B','C','team')
ORDER = ('試合・映像時刻','重要度','カテゴリ','作成順')
LEVELS = ('高','中','低')
GROUPS = dict(subs='字幕',ink='描画',zooms='ズーム',lasers='レーザー',audio='音声',creation='新規作成')
CONFIG = dict(height=1080,fps=60,crf=20,aac=128,limit=0,unit='MB')


def styles():
    sub = caption('',0)
    for key in ('text','start','end'):
        del sub[key]
    sub.update(font='Yu Gothic UI',accent='#ffdb30')
    base = dict(subs=sub,ink=dict(color='#ff3045',pen_width=6,opacity=100,marker=45,
                animation='即時',duration=1000),zooms=dict(factor=200,enter=300,exit=300),
                lasers=dict(color='#ff4050',size=14,trail=True),
                audio=dict(audio=True,sound='追従',pitch=False,volume=100),
                creation=dict(before=10000,after=5000,hold=0,mode='自動'))
    result = {'標準解説':base}
    for name,color,size in [('重要な指摘','#ff674f',60),('良かった点','#4af6ae',54),('スマートフォン視聴向け','#ffdf55',74)]:
        d = result[name] = deepcopy(base)
        d['subs'].update(size=size,tint=color,opacity=92)
        d['ink']['color'] = color
    return result


def validate_style(style):
    base = styles()['標準解説']
    check(isinstance(style,dict) and style.keys()==base.keys(),'プリセット形式を確認してください')
    options = dict(speed=[4,5,7],mode=['自動','映像','区間','出力'],sound=['追従','A','B','C'],
                   position=['上部','下部','映像外'],align=['左','中央','右'],animation=['即時','描く','フェードイン','フェードアウト'])
    for section,fields in base.items():
        check(isinstance(style[section],dict) and fields.keys()==style[section].keys())
        for k,default in fields.items():
            v = style[section][k]
            check(type(v)==type(default),k)
            if k in options:
                check(v in options[k],k)
            elif isinstance(v,str):
                check((0<len(v)<=120 and '\0' not in v) if k=='font' else re.fullmatch('#[0-9a-fA-F]{6}',v),k)
            elif type(v)==int:
                low,high = dict(size=(8,160) if section=='subs' else (1,100),factor=(100,400),
                                volume=(0,100),opacity=(0 if section=='subs' else 1,100),
                                pen_width=(1,100),marker=(1,100)).get(k,(int(k in ('after','duration')),3600000))
                check(low<=v<=high,k)
    return style


def import_style(path):
    path = Path(path)
    check(path.stat().st_size<65536,'設定ファイルが大きすぎます')
    return validate_style(json.loads(path.read_text('utf-8-sig')))


def default_style(p):
    return deepcopy(p.library.get('styles',{}).get(p.library.get('default'),styles()['標準解説']))


def capture(c):
    style = deepcopy(c.get('style',styles()['標準解説']))
    for k in ('subs','ink','zooms','lasers','audio'):
        row = c if k=='audio' else next(iter(c.get(k,[])),{})
        style[k].update({key:row[key] for key in style[k] if key in row})
    return validate_style(style)


def apply_style(c,style,groups=GROUPS,overwrite=False):
    validate_style(style)
    current = c.setdefault('style',deepcopy(styles()['標準解説']))
    for k in groups:
        current[k] = deepcopy(style[k])
        if k=='audio':
            c.update(style[k])
        elif k=='ink':
            for d in c['ink']:
                d.update({a:style[k][a] for a in ('animation','duration')})
                if overwrite:
                    for line in d['strokes']:
                        line.update(color=style[k]['color'],width=style[k]['pen_width']/1080,
                            opacity=style[k]['marker' if line['tool']=='marker' else 'opacity'])
        elif k in ('subs','zooms','lasers'):
            for d in c.get(k,[]):
                d.update(style[k])
                if k=='subs' and overwrite:
                    d.pop('styles',None)
    touch(c)


def digest(value):
    return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()


def touch(obj):
    obj['updated'] = timestamp()
    obj.setdefault('created',obj['updated'])
    obj['revision'] = uid()


def duplicate(c):
    d = deepcopy(c)
    d.update(id=uid(),name=c['name']+' コピー',created=timestamp())
    if 'shots' in d:
        nodes = [*d['shots'],*effects(d)]
        ids = {n['id']:uid() for n in nodes}
        for n in nodes:
            n['id'] = ids[n['id']]
            for key in ('first','last'):
                link = n.get('link',{})
                if link.get(key) in ids:
                    link[key] = ids[link[key]]
            if n.get('subtitle') in ids:
                n['subtitle'] = ids[n['subtitle']]
    for scene in d['ink']:
        for stroke in scene['strokes']:
            stroke['id'] = uid()
    touch(d)
    return d


def views(c):
    return ''.join(dict.fromkeys(s['view'] for s in c.get('shots',[c])))


def filtered(p,query='',target='',team=True,match='',category='',tag='',level='',order=ORDER[0]):
    rows = {}
    for c in p.clips:
        targets = c.get('targets',[])
        if target=='未設定':
            if targets:
                continue
        elif target and target not in targets and not (team and 'team' in targets):
            continue
        if match and match!=c['match'] or category and category!=c['category']:
            continue
        if tag and tag not in c.get('tags',[]) or level and level!=c.get('level','中'):
            continue
        if query.casefold() not in ' '.join([c['name'],c['category'],*c.get('tags',[]),
                               *(s['text'] for s in c['subs'])]).casefold():
            continue
        rows[c['id']] = c
    indices = {m.id:i for i,m in enumerate(p.matches)}
    key = {ORDER[0]:lambda c:(indices.get(c['match'],-1),c['time']),
           ORDER[1]:lambda c:LEVELS.index(c.get('level','中')),ORDER[2]:lambda c:c['category'],
           ORDER[3]:lambda c:c.get('created','')}[order]
    return sorted(rows.values(),key=key)


def dependencies(lib,ids):
    return [r['name'] for r in lib.get('reviews',[]) if any(item.get('clip') in ids for item in r['items'])]


def revision(p,obj):
    by_id = {c['id']:c for c in p.clips}
    return digest([{k:v for k,v in obj.items() if k!='config'},[by_id.get(item['clip']) for item in obj.get('items',[]) if 'clip' in item],
                   [s.digest for s in p.sources],p.offsets,[str(m) for m in p.matches],list(map(str,p.skips))])


def state(p,obj):
    if 'items' not in obj:
        try:
            validate_output(p,deepcopy(obj))
        except Exception:
            return '要確認'
    elif any(i.get('clip') and not any(c['id']==i['clip'] for c in p.clips) for i in obj['items']):
        return '要確認'
    previous = p.library.get('history',{}).get(obj['id'])
    if obj.get("stage")=="要確認":
        return "要確認"
    if previous:
        return '出力済み' if previous['revision']==revision(p,obj) else '旧版出力あり'
    return obj.get('stage','編集済み')


def validate_library(lib):
    check(type(lib) is dict)
    for style in lib.get('styles',{}).values():
        validate_style(style)
    for name in ('reviews','queue'):
        check(type(lib.get(name,[])) is list)
    check(type(lib.get('history',{})) is dict)


    from project import uid as id_check,string,integer
    def config(d):
        check(d['height'] in (480,720,1080) and d['fps'] in (30,60))
        check(0<=integer(d['crf'])<=51 and d['aac'] in (64,96,128,160,192,256))
        check(0<=integer(d['limit'])<=100000 and d['unit'] in ('MB','MiB'))
    for d in lib.get('outputs',{}).values():
        config(d)
    for key,h in lib.get('history',{}).items():
        id_check(key)
        string(h['revision'])
    seen = set()
    for r in [*lib.get('reviews',[]),*lib.get('queue',[])]:
        check(id_check(r['id']) not in seen)
        seen.add(r['id'])
        string(r['name'])
        check(isinstance(r['targets'],list) and all(v in TARGETS for v in r['targets']))
        config(r['config'])
    for r in lib.get('reviews',[]):
        for k in ('description','good','goal','improve','extra','match'):
            string(r[k])
        check(type(r['items']) is list)
        for item in r['items']:
            if 'clip' in item:
                id_check(item['clip'])
            else:
                for key in ('title','body','date','players','match','subtitle','background','color','kind'):
                    string(item[key])
                check(integer(item['length'])>0 and 12<=integer(item['size'])<=160 and type(item['bar']) is bool)
    for job in lib.get('queue',[]):
        id_check(job['ref'])
        check(job['kind'] in ('reviews','clips') and job['policy'] in ('連番','上書き','スキップ'))
        check(job['status'] in ('待機中','事前検査中','生成中','検証中','完了','失敗','キャンセル','スキップ','中断'))
        for key in ('root','file','revision','error'):
            string(job[key])
        check(Path(job['file']).name==job['file'] and job['file'].endswith('.mp4'))
        check(0<=integer(job['progress'])<=100 and integer(job['duration'])>0)
        check(type(job['keep']) is bool and type(job['elapsed']) in (int,float))

