"""Persistent edit decisions. Output milliseconds on effects are a derived cache."""
from copy import deepcopy
from fractions import Fraction
from math import ceil
from uuid import uuid4
from project import check

TRACKS = ('subs','ink','zooms','lasers')
MODES = ('映像','区間','出力')


def uid():
    return uuid4().hex


def shot(view,a,b,rate=1,length=0):
    return dict(id=uid(),view=view,a=a,b=b,rate=rate,length=length)


def duration(s):
    return Fraction(s['b']-s['a'])/Fraction(s['rate']) if s['rate'] else Fraction(s['length'])


def ranges(c):
    start = Fraction()
    for s in c['shots']:
        end = start+duration(s)
        yield s,start,end
        start = end


def effects(c):
    for k in TRACKS:
        yield from c[k]


def locate(c,t):
    return next(((s,a,b) for s,a,b in ranges(c) if a<=t<b),None)


def common(s,delta):
    return s['a']+int(delta*Fraction(s['rate']))


def bind(c,d,mode=None):
    d.setdefault('id',uid())
    start,end = d['start'],d['end']
    left = locate(c,start)
    right = locate(c,max(start,end-1))
    if mode is None:
        mode = '区間' if left and not left[0]['rate'] else '映像'
    d['mode'] = mode
    d.pop('link',None)
    if mode=='出力':
        return
    if not left or not right:
        d['link'] = {}
        return
    s,a,b = left
    if mode=='区間':
        d['link'] = dict(first=s['id'],x=start-round(a),y=end-round(a))
    else:
        r,u,v = right
        if not s['rate'] or not r['rate']:
            d['link'] = {}
            return
        d['link'] = dict(first=s['id'],last=r['id'],x=common(s,start-a),
                         y=r['b'] if end==round(v) else common(r,end-u))


def prepare(p,c,fresh=False):
    """Materialize v2 once. Its effects remain absolute unless explicitly rebound."""
    for d in c['ink']:
        d.setdefault('animation','即時')
        d.setdefault('duration',1000)
        d.setdefault('delay',0)
    if 'shots' in c:
        return
    from clips import timeline,signature
    try:
        spans = timeline(p,c)
    except ValueError:
        # Keep a stale v2 edit accessible when synchronization or skips changed.
        from types import SimpleNamespace
        fallback = SimpleNamespace(skips=(),matches=())
        from sync_core import Mapping
        fallback.mapping = lambda:Mapping([c['end']-c['start']]*3,[-c['start']]*3)
        spans = timeline(fallback,dict(c,match='base'))
    c.update(shots=[],zooms=[],lasers=[],sound=c.get('sound','追従'),pitch=c.get('pitch',False))
    for span in spans:
        r = float(span.rate)
        a = span.common
        c['shots'].append(shot(span.view,a,a+int(span.rate*(span.end-span.out)),r,
                               0 if r else int(span.end-span.out)))
    for d in effects(c):
        mode = c.get('style',{}).get('creation',{}).get('mode','自動')
        bind(c,d,(None if mode=='自動' else mode) if fresh else '出力')
    c['identities'] = [signature(p,dict(c,view=v)) for v in 'ABC']


def recalc(c):
    """Leave unresolved items at their last known location, never drop them."""
    lookup = {s['id']:(s,a,b) for s,a,b in ranges(c)}
    total = ceil(sum((duration(s) for s in c['shots']),Fraction()))
    subs = {s['id']:s for s in c['subs']}
    errors = {}
    for d in effects(c):
        link = d.get('link',{})
        try:
            if d.get('subtitle'):
                sub = subs[d['subtitle']]
                check(sub['id'] not in errors,'字幕要確認')
                a = sub['start']+d['delay']
                b = a+d['end']-d['start']
            elif d['mode']=='区間':
                s,u,v = lookup[link['first']]
                a,b = round(u)+link['x'],round(u)+link['y']
                check(a>=round(u) and b<=round(v),'区間外')
            elif d['mode']=='映像':
                s,u,v = lookup[link['first']]
                r,w,z = lookup[link['last']]
                x,y = link['x'],link['y']
                check(s['rate'] and r['rate'] and s['a']<=x<s['b'] and r['a']<y<=r['b'],'映像範囲外')
                a = round(u+Fraction(x-s['a'])/Fraction(s['rate']))
                b = round(w+Fraction(y-r['a'])/Fraction(r['rate']))
            else:
                a,b = d['start'],d['end']
            check(0<=a<b<=total,'表示範囲外')
            d.update(start=a,end=b)
        except (KeyError,ValueError) as exc:
            errors[d['id']] = '紐づけ先なし' if isinstance(exc,KeyError) else str(exc)
    return errors


def split(c,t):
    found = locate(c,t)
    check(found,'分割位置を確認してください')
    s,a,b = found
    index = c['shots'].index(s)
    if t==round(a):
        return index
    r = deepcopy(s)
    r['id'] = uid()
    if s['rate']:
        point = common(s,t-a)
        check(s['a']<point<s['b'],'境界では分割できません')
        s['b'] = r['a'] = point
    else:
        point = t-round(a)
        check(0<point<s['length'],'境界では分割できません')
        r['length'] -= point
        s['length'] = point
    c['shots'].insert(index+1,r)
    for d in effects(c):
        link = d.get('link',{})
        if d['mode']=='映像':
            for key,right in [('first',link.get('x',0)>=point),('last',link.get('y',0)>point)]:
                if link.get(key)==s['id'] and right:
                    link[key] = r['id']
        elif link.get('first')==s['id'] and d['start']>=t:
            link.update(first=r['id'],x=d['start']-t,y=d['end']-t)
    return index+1


def resolve(c,d,action,index=0):
    if action=='出力固定':
        d.pop('subtitle',None)
        bind(c,d,'出力')
        return
    link = d.get('link',{})
    rows = list(ranges(c))
    if action=='移動':
        s,a,b = rows[index]
        length = d['end']-d['start']
        d.update(start=ceil(a),end=ceil(a)+length,mode='区間',
                 link=dict(first=s['id'],x=0,y=length))
        d.pop('subtitle',None)
        return
    found = next((v for v in rows if v[0]['id']==link.get('first')),None)
    check(found,'対象区間がありません。移動、出力固定、または元に戻すを選択してください')
    s,a,b = found
    if d['mode']=='区間':
        if action=='短縮':
            check(link['x']<round(b)-round(a),'開始位置が区間外です')
            link['y'] = min(link['y'],round(b)-round(a))
        elif s['rate']:
            s['b'] = max(s['b'],s['a']+ceil(link['y']*s['rate']))
        else:
            s['length'] = max(s['length'],link['y'])
    else:
        last = next((r for r,u,v in rows if r['id']==link.get('last')),None)
        check(last,'終了区間がありません')
        if action=='短縮':
            link.update(x=max(link['x'],s['a']),y=min(link['y'],last['b']))
        else:
            s['a'] = min(s['a'],link['x'])
            last['b'] = max(last['b'],link['y'])


class History:
    def __init__(self,c):
        self.states = [deepcopy(c)]
        self.index = 0

    def record(self,c):
        if self.states[self.index]!=c:
            self.states[self.index+1:] = [deepcopy(c)]
            self.states = self.states[-65:]
            self.index = len(self.states)-1

    def step(self,c,delta):
        if 0<=self.index+delta<len(self.states):
            self.index += delta
            c.clear()
            c.update(deepcopy(self.states[self.index]))
            return True
