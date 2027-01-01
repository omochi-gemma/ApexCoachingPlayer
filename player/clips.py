"""Clip documents use milliseconds. Output span boundaries are exact fractions."""
from dataclasses import asdict, dataclass
from fractions import Fraction
from uuid import uuid4
from math import ceil
from project import check, context, valid_ink, valid_mark

RATES = (.25,.5,.75,1,1.5,2)


def reading(text, speed=5):
    return max(2000,500*ceil(2+2*len(''.join(text.split()))/speed))


def caption(text,start):
    return dict(text=text,start=start,end=start+reading(text),size=48,color='#ffffff',
                background='#101827',opacity=80,outline=True,align='中央',position='下部',
                bar=True,tint='#39e3be',speed=5)


def signature(p,c):
    src = p.sources['ABC'.index(c['view'])]
    return [src.digest,src.size,src.duration,list(p.offsets),
            [[s.start,s.end,[[a.t,*a.media] for a in s.points]]
             for m in p.matches if m.id==c['match'] for s in m.segments],
            [[s.start,s.end] for s in p.skips]]


def create(p,b=None):
    view,t = (b.view,b.t) if b else (p.state['view'],p.state['t'])
    mapping = p.mapping()
    mid,seg = context(mapping,t)
    check(seg and (not b or valid_mark(mapping,b)),'同期・ブックマーク要確認')
    lo,hi = (seg.start,seg.end) if p.matches else (mapping.low,mapping.high)
    from library7 import default_style
    style = default_style(p)
    options = style['creation']
    bounds = (t-options['before'],t+options['after'])
    a,z = max(lo,bounds[0]),min(hi,bounds[1])
    # Keep an initial freeze and its output overlays together at skip boundaries.
    for skip in p.skips:
        if skip.end<=t:
            a = max(a,skip.end)
        if skip.start>t:
            z = min(z,skip.start)
    sub = caption(b.memo if b else '',t-a)
    sub.update(style['subs'])
    length = options['hold'] or reading(sub['text'],sub['speed'])
    sub['end'] = sub['start']+length
    ink = [dict(start=t-a,end=sub['end'],visible=True,target=asdict(k),
                strokes=[asdict(s) for s in strokes])
           for k,when,strokes in p.drawings if k.view==view and k.match_id==mid
           and (k.pts_ms==b.pts if b else abs(t-when)<=50) and valid_ink(mapping,k,t)]
    c = dict(id=uuid4().hex,name=b.title if b else '解説',match=mid,view=view,
             bookmark=b.id if b else '',category=b.category if b else '',time=t,
             start=a,end=z,rates=[],holds=[dict(at=t,length=length)] if b or ink else [],
             subs=[sub] if b else [],ink=ink,audio=True,volume=100,height=1080,fps=60,crf=20)
    c['signature'] = signature(p,c)
    from library7 import apply_style
    apply_style(c,style)
    c['stage'] = '下書き'
    return c,(a,z)!=bounds


@dataclass(frozen=True)
class Span:
    out: Fraction
    end: Fraction
    common: int
    rate: Fraction
    view: str
    segment: object

    shot_id: str = ''

    def pts(self,t,view=None):
        return self.segment.local(self.common+int((t-self.out)*self.rate))['ABC'.index(view or self.view)]


def timeline(p,c):
    mapping = p.mapping()
    if 'shots' in c:
        from sequence import ranges
        check(c['shots'],'映像区間がありません')
        spans = []
        for s,out,end in ranges(c):
            a = s['a']
            b = s['b'] if s['rate'] else a+1
            check(mapping.low<=a<b<=mapping.high and out<end,'映像範囲外')
            check(not any(r.start<b and r.end>a for r in p.skips),'スキップ区間を含みます')
            x = a
            while x<b:
                mid,seg = context(mapping,x)
                check(seg and mid==c['match'],'欠落または別試合を含みます')
                y = min([b,seg.end]+[q.t for q in seg.points if q.t>x]) if p.matches else b
                rate = Fraction(s['rate'])
                stop = out+(y-x)/rate if rate else end
                spans.append(Span(out,stop,x,rate,s['view'],seg,s['id']))
                x,out = y,stop
        return spans
    a,b = c['start'],c['end']
    check(mapping.low<=a<b<=mapping.high,'映像範囲外')
    check(not any(s.start<b and s.end>a for s in p.skips),'スキップ区間を含みます。範囲を変更してください')
    cuts = {a,b}
    for m in p.matches:
        for s in m.segments:
            cuts.update(t for t in (s.start,s.end,*(q.t for q in s.points)) if a<t<b)
    last = a
    for r in sorted(c['rates'],key=lambda r:r['start']):
        check(last<=r['start']<r['end']<=b and r['rate'] in RATES,'速度区間の範囲・重複を確認')
        last = r['end']
        cuts.update((r['start'],last))
    for h in c['holds']:
        check(a<=h['at']<b and h['length']>0,'停止位置・長さを確認')
        cuts.add(h['at'])
    spans = []
    out = Fraction()
    times = sorted(cuts)
    for x,y in zip(times,times[1:]):
        mid,seg = context(mapping,x)
        check(seg and mid==c['match'],'欠落または別試合を含みます')
        for h in c['holds']:
            if h['at']==x:
                spans.append(Span(out,out+h['length'],x,Fraction(),c['view'],seg))
                out += h['length']
        rate = Fraction(next((r['rate'] for r in c['rates'] if r['start']<=x<r['end']),1))
        end = out+(y-x)/rate
        spans.append(Span(out,end,x,rate,c['view'],seg))
        out = end
    return spans


def active(item,t):
    return item.get('visible',True) and item['start']<=t<item['end']


def validate_output(p,c):
    check(signature(p,c)==c['signature'],'素材・同期要確認')
    spans = timeline(p,c)
    if 'shots' in c:
        from sequence import recalc
        check(not recalc(c),'要確認の紐づけを解決してください')
        for v in {s.view for s in spans} | ({c['sound']} if c['sound'] in list('ABC') else set()):
            check(c['identities']['ABC'.index(v)]==signature(p,dict(c,view=v)),'素材・同期要確認')
    for item in c['subs']+c['ink']:
        check(0<=item['start']<item['end']<=ceil(spans[-1].end),'字幕・描画の出力範囲を確認')
    return spans
