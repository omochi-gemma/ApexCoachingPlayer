"""Versioned, Qt-independent project format and exports."""
from dataclasses import dataclass, asdict, replace, field
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4
import hashlib
import os
import json
import tempfile
import re
import math
from annotations import Stroke, Target, Notebook
from timeline import Anchor, Segment, Match, Archive, Skip, intervals
from sync_core import Mapping

VERSION = 4
MAX_BYTES = 96*1024*1024
DEFAULT_CATEGORIES = ('改善点','良いプレイ','要議論','その他')
RATES = (.5,.75,1.,1.25,1.5,2.)


def check(condition, message='プロジェクトデータが不正です'):
    if not condition:
        raise ValueError(message)


def timestamp():
    return datetime.now(timezone.utc).isoformat()


@dataclass(frozen=True)
class Bookmark:
    id: str
    match_id: str
    t: int
    view: str
    title: str
    category: str
    memo: str
    created: str
    updated: str
    pts: int
    local: tuple

    @classmethod
    def create(cls,match,t,view,title,category,memo,pts,local):
        now = timestamp()
        return cls(uuid4().hex,match,t,view,title,category,memo,now,now,pts,tuple(local))

    def edit(self,title,category,memo):
        return replace(self,title=title,category=category,memo=memo,updated=timestamp())


def filtered(marks,match='',view='',category='',query=''):
    q = query.strip().casefold()
    return sorted((b for b in marks if (not match or b.match_id==match)
                   and (not view or b.view==view) and (not category or b.category==category)
                   and q in (b.title+'\n'+b.memo).casefold()),key=lambda b:(b.t,b.created))


def context(mapping,t):
    if mapping is None or not mapping.low<=t<mapping.high:
        return None,None
    if isinstance(mapping,Archive):
        seg = mapping.at(t)
        if not seg:
            return None,None
        match = next(m for m in mapping.matches if m.start<=t<m.end)
        return match.id,seg
    return 'base',mapping


def valid_mark(mapping,b):
    mid,segment = context(mapping,b.t)
    return mid==b.match_id and segment is not None and segment.local(b.t)==b.local


def valid_ink(mapping,k,t):
    mid,segment = context(mapping,t)
    i = 'ABC'.index(k.view)
    return (mid==k.match_id and segment is not None and segment.common(i,k.pts_ms)==k.common_ms
            and abs(segment.local(t)[i]-k.pts_ms)<=50)


def fingerprint(path):
    with Path(path).open('rb') as f:
        size = os.fstat(f.fileno()).st_size
        sha = hashlib.sha256()
        for offset in (0,max(0,size//2-32768),max(0,size-65536)):
            f.seek(offset)
            sha.update(f.read(65536))
    return size,sha.hexdigest()


@dataclass(frozen=True)
class Source:
    view: str
    name: str
    path: str
    duration: int
    size: int
    digest: str
    relative: str = ''

    def ref(self,folder,portable=False):
        path = Path(self.path).resolve()
        try:
            rel = Path(os.path.relpath(path,folder)).as_posix()
        except ValueError:
            rel = ''
        return dict(asdict(self),path='' if portable else str(path),relative=rel)

    def accepts(self,path):
        try:
            p = Path(path)
            return (not str(p).startswith('\\\\') and p.is_file()
                    and p.stat().st_size==self.size and fingerprint(p)==(self.size,self.digest))
        except (OSError,ValueError):
            return False


def resolve_sources(sources,folder,ask):
    found,locations = [],[Path(folder)]
    for src in sources:
        name = Path(src.relative or src.path).name
        choices = [p/name for p in reversed(locations)]
        if src.relative:
            choices.insert(0,Path(folder)/src.relative)
        if src.path:
            choices.append(Path(src.path))
        path = next((p for p in choices if src.accepts(p)),None)
        if path is None:
            # Search only folders already chosen for this project, including renamed siblings.
            for directory in reversed(locations[1:]):
                try:
                    path = next((p for p in directory.iterdir()
                                 if p.suffix.lower() in ('.mp4','.mkv','.mov','.webm') and src.accepts(p)),None)
                except OSError:
                    continue
                if path is not None:
                    break
        warning = any(p.is_file() for p in choices if not str(p).startswith('\\\\')) if not path else False
        while not path:
            selected = ask(src,warning,locations[-1])
            if not selected:
                return None
            if src.accepts(selected):
                path = Path(selected)
            else:
                warning = True
        found.append(str(path.resolve()))
        locations.append(path.resolve().parent)
    return found


@dataclass(frozen=True)
class Project:
    name: str
    sources: tuple
    offsets: tuple
    matches: tuple
    skips: tuple
    notes: dict
    marks: tuple
    drawings: tuple
    categories: tuple
    state: dict
    anchor_id: str
    clips: tuple = ()
    library: dict = field(default_factory=dict)

    def mapping(self):
        lengths = [s.duration for s in self.sources]
        return Archive(lengths,self.matches) if self.matches else Mapping(lengths,self.offsets)

    def document(self,folder,portable=False):
        return dict(schema_version=VERSION,library=self.library,clips=self.clips,name=self.name,
            sources=[s.ref(folder,portable) for s in self.sources],
            anchor_id=self.anchor_id,offsets=self.offsets,
            matches=[asdict(m) for m in self.matches],skips=[asdict(r) for r in self.skips],
            notes=self.notes,bookmarks=[vars(b) for b in self.marks],
            drawings=[dict(target=asdict(key),time=t,strokes=[{k:getattr(s,k) for k in Stroke.__slots__} for s in strokes])
                      for key,t,strokes in self.drawings],
            categories=self.categories,state=self.state)


def integer(x):
    check(type(x) is int and abs(x)<=2147483647)
    return x


def number(x):
    check(type(x) in (int,float) and math.isfinite(x))
    return x


def string(x,limit=2000000):
    check(isinstance(x,str) and len(x)<=limit and '\x00' not in x)
    x.encode('utf8')
    return x


def uid(x):
    check(re.fullmatch('[0-9a-f]{32}',string(x,32)),'識別子が不正です')
    return x


def match_ref(x):
    return 'base' if x=='base' else uid(x)


def parse(data):
    check(type(data) is dict and integer(data.get('schema_version')) in (1,2,3,VERSION),
          '未対応のスキーマバージョンです')
    ids = set()

    def unique(x):
        check(uid(x) not in ids,'識別子が重複しています')
        ids.add(x)
        return x

    sources = tuple(Source(**s) for s in data['sources'])
    check([s.view for s in sources]==list('ABC'))
    for s in sources:
        string(s.name,16)
        string(s.path,32768)
        string(s.relative,32768)
        check(not Path(s.relative).is_absolute() and not Path(s.relative).drive)
        check((s.path or s.relative) and integer(s.duration)>0 and type(s.size) is int and s.size>0)
        check(re.fullmatch('[0-9a-f]{64}',s.digest))
    lengths = [s.duration for s in sources]
    offsets = tuple(data['offsets'])
    check(len(offsets)==3 and all(0<=integer(v)<d for v,d in zip(offsets,lengths)))
    matches = []
    for m in data['matches']:
        parts = []
        for s in m['segments']:
            points = tuple(Anchor(p['t'],tuple(p['media']),unique(p['id'])) for p in s['points'])
            parts.append(Segment(integer(s['start']),integer(s['end']),points))
        matches.append(Match(string(m['name'],500),tuple(parts),unique(m['id'])))
    mapping = Archive(lengths,matches) if matches else Mapping(lengths,offsets)
    skips = tuple(Skip(integer(r['start']),integer(r['end']),string(r['name'],500)) for r in data['skips'])
    intervals(skips,mapping.low,mapping.high)
    categories = tuple(data['categories'])
    check(categories and len(set(categories))==len(categories) and all(string(c,100).strip() for c in categories))
    notes = data['notes']
    for k,v in notes.items():
        if k not in ('project','A','B','C','base'):
            uid(k)
        string(v)
    marks = []
    for row in data['bookmarks']:
        b = Bookmark(**dict(row,local=tuple(row['local'])))
        unique(b.id)
        match_ref(b.match_id)
        integer(b.t)
        check(b.view in list('ABC') and b.category in categories and string(b.title,500).strip())
        check(0<=integer(b.pts)<lengths['ABC'.index(b.view)])
        check(len(b.local)==3 and all(0<=integer(v)<d for v,d in zip(b.local,lengths)))
        string(b.memo)
        for value in (b.created,b.updated):
            datetime.fromisoformat(string(value,64))
        marks.append(b)
    drawings = []
    seen = set()
    weight = 0
    for row in data['drawings']:
        key = Target(**row['target'])
        check(key not in seen and key.view in list('ABC'))
        seen.add(key)
        match_ref(key.match_id)
        integer(key.common_ms)
        check(0<=integer(key.pts_ms)<lengths['ABC'.index(key.view)])
        strokes = []
        for item in row['strokes']:
            s = Stroke(**dict(item,points=tuple(tuple(p) for p in item['points'])))
            unique(item['id'])
            check(s.tool in ('pen','line','marker','arrow','ellipse','circle','rect'))
            check(re.fullmatch('#[0-9a-fA-F]{6}',s.color) and 0<number(s.width)<=1 and 0<integer(s.opacity)<=100)
            check(0<len(s.points)<=Notebook.MAX_POINTS)
            for x,y,p in s.points:
                check(0<=number(x)<1 and 0<=number(y)<1 and 0<number(p)<=2)
            strokes.append(s)
        check(0<len(strokes)<=256 and sum(len(s.points) for s in strokes)<=Notebook.PAGE_LIMIT)
        weight += Notebook.cost(strokes)
        check(weight<=Notebook.COMMITTED_LIMIT and len(seen)<=Notebook.TARGET_LIMIT)
        drawings.append((key,integer(row['time']),tuple(strokes)))
    state = data['state']
    check(mapping.low<=integer(state['t'])<mapping.high)
    check(state['view'] in list('ABC') and number(state['rate']) in RATES)
    check(type(state['auto']) is bool and type(state['mute']) is bool and 0<=integer(state['volume'])<=100)
    name = string(data['name'],120)
    check(name.strip())
    clips = tuple(data['clips']) if data['schema_version']>=2 else ()
    library = data.get('library',{}) if data['schema_version']==4 else {}
    check(type(library) is dict)
    if library:
        from library7 import validate_library
        validate_library(library)
    for clip in clips:
        if 'style' in clip:
            from library7 import validate_style
            validate_style(clip['style'])
        check(clip.get('level','中') in ('高','中','低'))
        check(all(v in ('A','B','C','team') for v in clip.get('targets',[])))
        for tag in clip.get('tags',[]):
            string(tag)
        unique(clip['id'])
        string(clip['name'])
        if 'shots' in clip:
            from sequence import effects,MODES
            check(clip['sound'] in ('追従','A','B','C') and type(clip['pitch']) is bool)
            check(len(clip['identities'])==3)
            for s in clip['shots']:
                unique(s['id'])
                check(s['view'] in list('ABC') and s['rate'] in (0,.25,.5,.75,1,1.5,2))
                integer(s['a'])
                integer(s['b'])
                integer(s['length'])
            for d in effects(clip):
                unique(d['id'])
                check(d['mode'] in MODES and integer(d['start'])<integer(d['end']))
                check(type(d.get('link',{})) is dict)
                link = d.get('link',{})
                if link:
                    uid(link['first'])
                    integer(link['x'])
                    integer(link['y'])
                    if d['mode']=='映像':
                        uid(link['last'])
            for z in clip['zooms']:
                check(z['view'] in list('ABC') and 100<=integer(z['factor'])<=400)
                check(0<=integer(z['x'])<=100 and 0<=integer(z['y'])<=100)
                check(integer(z['enter'])>=0 and integer(z['exit'])>=0)
            for laser in clip['lasers']:
                check(laser['view'] in list('ABC') and 1<=integer(laser['size'])<=100)
                check(type(laser['trail']) is bool and re.fullmatch('#[0-9a-fA-F]{6}',laser['color']))
                check(len(laser['points'])>0)
                for x,y in laser['points']:
                    check(0<=number(x)<=1 and 0<=number(y)<=1)
        check(clip['view'] in list('ABC') and clip['fps'] in (30,60)
              and clip['height'] in (480,720,1080) and 0<=integer(clip['crf'])<=51)
        check(0<=integer(clip['volume'])<=100 and type(clip['audio']) is bool)
        for key in ('start','end','time'):
            integer(clip[key])
        for key in ('subs','ink','holds','rates','signature'):
            check(type(clip[key]) is list)
        for row in clip['subs']+clip['ink']+clip['rates']:
            check(integer(row['start'])<integer(row['end']))
        for sub in clip['subs']:
            string(sub['text'])
            limit = len(sub['text'].encode('utf-16-le'))//2
            for style in sub.get('styles',[]):
                check(0<=integer(style['a'])<integer(style['b'])<=limit)
                if 'color' in style:
                    check(re.fullmatch('#[0-9a-fA-F]{6}',style['color']))
            check(sub['position'] in ('上部','下部','映像外') and sub['align'] in ('左','中央','右'))
            check(sub['speed'] in (4,5,7) and type(sub['bar']) is bool and type(sub['outline']) is bool)
            for color in ('color','background','tint'):
                check(re.fullmatch('#[0-9a-fA-F]{6}',sub[color]))
            check(8<=integer(sub['size'])<=160 and 0<=integer(sub['opacity'])<=100)
        match_ref(clip['match'])
        string(clip['category'])
        if clip['bookmark']:
            uid(clip['bookmark'])
        for scene in clip['ink']:
            target = Target(**scene['target'])
            check(scene.get('animation','即時') in ('即時','描く','フェードイン','フェードアウト'))
            check(integer(scene.get('duration',1000))>0)
            integer(scene.get('delay',0))
            if scene.get('subtitle'):
                uid(scene['subtitle'])
            check(target.view in list('ABC') and target.match_id==clip['match'] and type(scene['visible']) is bool)
            for row in scene['strokes']:
                stroke = Stroke(**row)
                check(stroke.tool in ('pen','line','marker','arrow','ellipse','circle','rect'))
                check(re.fullmatch('#[0-9a-fA-F]{6}',stroke.color))
                check(0<number(stroke.width)<=1 and 0<integer(stroke.opacity)<=100)
                check(0<len(stroke.points)<=Notebook.MAX_POINTS)
                for x,y,pressure in stroke.points:
                    check(0<=number(x)<1 and 0<=number(y)<1 and 0<number(pressure)<=2)
        for rate in clip['rates']:
            check(rate['rate'] in (.25,.5,.75,1,1.5,2))
        for hold in clip['holds']:
            integer(hold['at'])
            check(integer(hold['length'])>0)
    return Project(name,sources,offsets,tuple(matches),skips,notes,tuple(marks),tuple(drawings),
                   categories,state,unique(data['anchor_id']),clips,library)


def read(path):
    try:
        path = Path(path)
        check(path.stat().st_size<=MAX_BYTES,'ファイルが大きすぎます')
        return parse(json.loads(path.read_text(encoding='utf-8-sig')))
    except (KeyError,IndexError,TypeError,AttributeError,OverflowError,RecursionError,json.JSONDecodeError) as e:
        raise ValueError('プロジェクト形式が不正です') from e


def atomic(path,write):
    path = Path(path)
    fd,name = tempfile.mkstemp(dir=path.parent,prefix='.acp-',suffix='.tmp')
    try:
        with os.fdopen(fd,'w',encoding='utf8',newline='') as f:
            write(f)
            f.flush()
            check(f.tell()<=MAX_BYTES,'保存容量の上限（96 MiB）を超えました')
            os.fsync(f.fileno())
        os.replace(name,path)
    finally:
        Path(name).unlink(missing_ok=True)


def save(snapshot,path,portable=False):
    path = Path(path)
    check(path.suffix.lower()=='.apexcoach','拡張子は .apexcoach です')
    check(all(path.resolve()!=Path(s.path).resolve() for s in snapshot.sources),'素材には保存できません')
    if path.exists():
        read(path)  # never silently downgrade or replace an unreadable project
    doc = snapshot.document(path.parent,portable)
    parse(doc)
    atomic(path,lambda f:json.dump(doc,f,ensure_ascii=False,allow_nan=False,separators=(',',':')))


def clock_text(t):
    s,ms = divmod(abs(t),1000)
    return f"{'-' if t<0 else ''}{s//3600:02}:{s//60%60:02}:{s%60:02}.{ms:03}"


def report(p,match='',view=''):
    def text(v):
        return v.replace('\r','').replace('\n','  \n')
    titles = {m.id:m.name for m in p.matches}
    titles['base'] = '共通'
    lines = ['# '+p.name,'## 全体メモ',text(p.notes.get('project',''))]
    for s in p.sources:
        if not view or s.view==view:
            lines += [f'## {s.view}　{s.name}',text(p.notes.get(s.view,''))]
    for key in dict.fromkeys([*titles,*p.notes]):
        if key in ('project','A','B','C') or (match and key!=match):
            continue
        if key=='base' and p.matches and not p.notes.get(key):
            continue
        lines += ['## '+titles.get(key,'要確認 '+key),text(p.notes.get(key,''))]
    lines.append('## ブックマーク')
    mapping = p.mapping()
    for b in filtered(p.marks,match,view):
        flag = '' if valid_mark(mapping,b) else ' [要確認]'
        lines += [f'### {clock_text(b.t)}　{titles.get(b.match_id,"未登録")} / {b.view} / {b.category}{flag}',
                  b.title,text(b.memo)]
    return '\n\n'.join(lines)+'\n'
