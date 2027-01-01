"""Archive coordinates are integer milliseconds. All ranges are half-open."""
from dataclasses import dataclass, field
from uuid import uuid4
from bisect import bisect_right


@dataclass(frozen=True)
class Anchor:
    t: int
    media: tuple[int, int, int]
    id: str = field(default_factory=lambda:uuid4().hex,compare=False)


@dataclass(frozen=True)
class Segment:
    start: int
    end: int
    points: tuple[Anchor, ...]

    def validate(self, lengths):
        if not self.points:
            raise ValueError("各区間に同期点が必要です")
        prev = None
        for p in self.points:
            if type(p.t) is not int or not self.start <= p.t < self.end:
                raise ValueError("同期点の共通時刻は区間内（終了未満）に指定してください")
            if len(p.media)!=3 or any(type(v) is not int or not 0<=v<d
                                      for v,d in zip(p.media,lengths)):
                raise ValueError("素材時刻が動画の範囲外です")
            if prev:
                dt = p.t-prev.t
                if dt<=0 or any(y<=x for x,y in zip(prev.media,p.media)):
                    raise ValueError("共通時刻と各素材時刻はすべて増加させてください")
                if any(not .8 <= (y-x)/dt <= 1.2 for x,y in zip(prev.media,p.media)):
                    raise ValueError("補正比が0.8～1.2の範囲外です。中断は別区間にしてください")
            prev = p
        for t in (self.start,self.end-1):
            if any(not 0<=v<d for v,d in zip(self.local(t),lengths)):
                raise ValueError("区間の端が素材範囲を超えています")

    def transform(self,x,src,dst):
        # Column -1 is common time. Outside measured points the slope is one.
        def value(p,i):
            return p.t if i==-1 else p.media[i]
        j = bisect_right(self.points,x,key=lambda p:value(p,src))
        a = self.points[max(0,j-1)]
        ratio = 1.
        if 0<j<len(self.points):
            b = self.points[j]
            ratio = (value(b,dst)-value(a,dst))/(value(b,src)-value(a,src))
        return round(value(a,dst)+(x-value(a,src))*ratio),ratio

    def local(self,t):
        return tuple(self.transform(t,-1,i)[0] for i in range(3))

    def rates(self,t):
        return tuple(self.transform(t,-1,i)[1] for i in range(3))

    def common(self,i,pts):
        return self.transform(pts,i,-1)[0]

    def extrapolated(self,t):
        return len(self.points)>1 and not self.points[0].t<=t<=self.points[-1].t


@dataclass(frozen=True)
class Match:
    name: str
    segments: tuple[Segment,...]
    id: str = field(default_factory=lambda:uuid4().hex)

    @property
    def start(self):
        return self.segments[0].start

    @property
    def end(self):
        return self.segments[-1].end


@dataclass(frozen=True)
class Skip:
    start: int
    end: int
    name: str = "待機"


def intervals(items, low, high):
    merged = []
    for item in sorted(items,key=lambda s:s.start):
        if not item.name.strip() or not low<=item.start<item.end<=high:
            raise ValueError("スキップ名と有効な開始・終了時刻を指定してください")
        if merged and item.start<=merged[-1].end:
            prev = merged.pop()
            item = Skip(prev.start,max(prev.end,item.end),prev.name+' / '+item.name)
        merged.append(item)
    return tuple(merged)


class Archive:
    def __init__(self,lengths,matches):
        if not matches or any(not m.name.strip() or not m.segments for m in matches):
            raise ValueError("試合名と同期区間を指定してください")
        self.matches = tuple(sorted(matches,key=lambda m:m.start))
        self.segments = tuple(s for m in self.matches for s in m.segments)
        last = None
        for s in self.segments:
            if not -2147483647<=s.start<s.end<=2147483647 or (last is not None and s.start<last):
                raise ValueError("試合・区間の重複、逆転、長さを確認してください")
            s.validate(lengths)
            last = s.end
        self.low,self.high = self.segments[0].start,self.segments[-1].end

    def at(self,t):
        return next((s for s in self.segments if s.start<=t<s.end),None)

    def local(self,t):
        s = self.at(t)
        if not s:
            raise ValueError("映像なし")
        return s.local(t)

    def adjacent(self,t,direction):
        choices = [m.start for m in self.matches if
                   (m.start>t if direction>0 else m.end<=t)]
        if choices:
            return min(choices) if direction>0 else max(choices)
