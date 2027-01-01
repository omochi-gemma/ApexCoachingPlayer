"""Resolve reference placements once per preview or job, never per frame."""
from dataclasses import dataclass,replace
from fractions import Fraction
from bisect import bisect_right
from copy import deepcopy
from math import ceil
from datetime import date
from PySide6.QtCore import Qt,QRect
from PySide6.QtGui import QImage,QPainter,QFont,QFontMetrics,QColor
from project import check
from clips import validate_output,reading,Span
from clip_render import compose,mix,audio_view
from sequence import uid
from library7 import CONFIG,touch


def review(title,clips=(),targets=(),match=''):
    r = dict(id=uid(),name=title,description='',targets=list(targets),match=match,
             items=[dict(clip=c['id']) for c in clips],good='',improve='',goal='',extra='',
             config=CONFIG.copy())
    touch(r)
    return r


def card(kind,title,body=''):
    return dict(kind=kind,title=title,body=body,date=str(date.today()) if kind=='タイトル' else '',
                subtitle='',players='',match='',length=reading(title+body),background='#101c32',
                color='#f1f6ff',size=68,bar=True)


def card_text(d):
    return '\n'.join(s for s in (d['title'],d['subtitle'],d['players'],d['match'],d['date'],d['body']) if s)


def card_image(d,t,h):
    w = 854 if h==480 else h*16//9
    img = QImage(w,h,QImage.Format_RGB32)
    bg,fg = QColor(d['background']),QColor(d['color'])
    check(bg.isValid() and fg.isValid(),'色を #rrggbb で指定してください')
    def luminance(c):
        return sum(a*(v/12.92 if v<=.04045 else ((v+.055)/1.055)**2.4)
                   for v,a in zip(c.getRgbF(),(.2126,.7152,.0722)))
    ratios = sorted([luminance(bg),luminance(fg)])
    check((ratios[1]+.05)/(ratios[0]+.05)>=3,'カードの文字と背景のコントラストを上げてください')
    img.fill(bg)
    check(0<d['length'] and 12<=d['size']<=160,'カードの秒数・サイズを確認してください')
    text = card_text(d)
    check(text.strip(),'画面の文字を入力してください')
    area = QRect(w//12,h*18//100,w*5//6,h*65//100)
    flags = Qt.AlignCenter.value|Qt.TextWrapAnywhere.value
    font = QFont('Yu Gothic UI')
    font.setBold(True)
    for px in range(round(d['size']*h/1080),max(8,h//50),-1):
        font.setPixelSize(px)
        if area.contains(QFontMetrics(font).boundingRect(area,flags,text)):
            break
    else:
        raise ValueError('文字が小さすぎます。サイズを上げるか複数画面に分けてください')
    q = QPainter(img)
    try:
        small = QFont('Yu Gothic UI')
        small.setPixelSize(max(12,h//35))
        small.setLetterSpacing(QFont.AbsoluteSpacing,h/350)
        q.setFont(small)
        q.setPen(fg)
        q.drawText(QRect(w//12,h//14,w*5//6,h//13),Qt.AlignCenter,d['kind'])
        q.fillRect(w//2-w//36,h*16//100,w//18,max(2,h//240),fg)
        q.setFont(font)
        q.setPen(fg)
        q.drawText(area,flags,text)
        if d['bar']:
            q.fillRect(area.x(),h*9//10,round(area.width()*(1-t/d['length'])),max(3,h//150),fg)
    finally:
        q.end()
    return img


@dataclass
class Part:
    start: Fraction
    end: Fraction
    name: str
    item: dict
    clip: dict
    spans: list


class Program:
    def __init__(self,p,obj,config=None):
        self.p = p
        self.obj = deepcopy(obj)
        self.config = {**CONFIG,**obj.get('config',{}),**(config or {})}
        if 'items' not in obj and config is None:
            self.config.update({k:obj[k] for k in ('height','fps','crf')})
        by_id = {c['id']:c for c in p.clips}
        if 'items' not in obj:
            by_id[obj['id']] = obj
        self.parts = []
        self.height = self.config['height']
        self.fps = self.config['fps']
        check(self.height in (480,720,1080) and self.fps in (30,60),'出力解像度またはfpsが不正です')
        self.end = Fraction()
        prepared = {}
        for item in self.obj.get('items',[dict(clip=obj['id'])]):
            if 'clip' in item:
                key = item['clip']
                check(key in by_id,'参照クリップがありません。除外または再登録してください '+key[:8])
                if key not in prepared:
                    c = dict(deepcopy(by_id[key]),height=self.height,fps=self.fps)
                    try:
                        spans = validate_output(p,c)
                    except Exception as exc:
                        raise ValueError(c['name']+'  '+str(exc)) from exc
                    prepared[key] = c,spans
                c,spans = prepared[key]
                length,name = spans[-1].end,c['name']
            else:
                card_image(item,0,self.height)
                length,name,c,spans = item['length'],item['title'] or item['kind'],None,[]
            self.parts.append(Part(self.end,self.end+length,name,item,c,spans))
            self.end += length
        check(self.parts,'クリップまたは画面を追加してください')
        self.starts = [part.start for part in self.parts]
        self.total = ceil(self.end*self.fps/1000)

    def index(self,t):
        return max(0,bisect_right(self.starts,t)-1)

    def at(self,t):
        part = self.parts[self.index(t)]
        local = t-part.start
        span = next((s for s in part.spans if local<s.end),None)
        return part,local,span

    def image(self,readers,t):
        part,local,s = self.at(t)
        if part.clip is None:
            return card_image(part.item,local,self.height)
        try:
            return compose(readers[s.view].get(s.pts(local)),part.clip,local,s.view)
        except Exception as exc:
            raise ValueError(part.name+'  '+str(exc)) from exc

    def segments(self):
        for part in self.parts:
            if not part.clip:
                yield Span(part.start,part.end,0,0,'A',None),None
            else:
                for s in part.spans:
                    yield replace(s,out=part.start+s.out,end=part.start+s.end),part.clip

    def preflight(self,readers,poll):
        seen = set()
        for part in self.parts:
            if not part.clip or part.clip['id'] in seen:
                continue
            seen.add(part.clip['id'])
            try:
                c = part.clip
                for s in part.spans:
                    poll()
                    for v in {s.view,audio_view(c,s.view)}:
                        source = self.p.sources['ABC'.index(v)]
                        check(source.accepts(source.path),v+' の素材を再指定してください')
                    readers[s.view].get(s.pts(s.out))
                    readers[s.view].get(s.pts(max(s.out,s.end-1)))
                for sub in c['subs']:
                    self.image(readers,part.start+sub['start'])
                for scene in c['ink']:
                    if scene['visible'] and scene['strokes']:
                        check(any(s.out<scene['end'] and s.end>scene['start'] and s.view==scene['target']['view']
                                  for s in part.spans),'描画の対象視点が表示されません')
            except InterruptedError:
                raise
            except Exception as exc:
                raise ValueError(part.name+'  '+str(exc)) from exc

    def pcm(self,readers,path,poll):
        mix(readers,self.segments(),path,poll)

