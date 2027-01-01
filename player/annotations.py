"""In-memory, serializable vector model. No frame or Qt references."""
from collections import OrderedDict
from dataclasses import dataclass, field
from uuid import uuid4


@dataclass(frozen=True, slots=True)
class Target:
    match_id: str
    view: str
    common_ms: int  # canonical time of the visible frame
    pts_ms: int


@dataclass(frozen=True, slots=True)
class Stroke:
    tool: str
    color: str
    width: float  # fraction of image width
    opacity: int
    points: tuple  # (normalized x, normalized y, width multiplier)
    id: str = field(default_factory=lambda:uuid4().hex,compare=False)


def normalize(rect, x, y):
    left, top, width, height = rect
    if width<=0 or height<=0:
        return None
    u,v = (x-left)/width,(y-top)/height
    return (u,v) if 0<=u<1 and 0<=v<1 else None


def restore(rect,point):
    left,top,width,height = rect
    return left+point[0]*width,top+point[1]*height


class Page:
    def __init__(self, time_ms):
        self.time_ms = time_ms
        self.states = [()]
        self.index = 0
        self.cost = 0

    @property
    def strokes(self):
        return self.states[self.index]

    def push(self, strokes):
        # Snapshots share immutable strokes. Charge only once per stroke.
        self.states = self.states[max(0,self.index-31):self.index+1]+[strokes]
        unique = {id(s):s for state in self.states for s in state}
        self.cost = sum(len(s.points)+8 for s in unique.values())
        self.index = len(self.states)-1


class Notebook:
    MAX_PAGES = 128
    MAX_COST = 120000
    PAGE_LIMIT = 16000
    MAX_POINTS = 4096
    COMMITTED_LIMIT = 1500000
    TARGET_LIMIT = 4096

    def __init__(self):
        self.saved = {}  # Current confirmed vectors. Never evicted by the LRU.
        self.weight = self.revision = 0
        self.pages = OrderedDict()
        self.total = 0
        self.evicted = 0

    def get(self,key):
        page = self.pages.get(key)
        if page:
            self.pages.move_to_end(key)
        elif key in self.saved:
            t,strokes = self.saved[key]
            page = self.pages[key] = Page(t)
            page.states = [strokes]
            page.cost = self.cost(strokes)
            self.total += page.cost
            self.trim()
        return page

    @staticmethod
    def cost(strokes):
        return sum(8+len(s.points) for s in strokes)

    def confirm(self,key,t,strokes):
        old = self.saved.get(key,(0,()))[1]
        delta = self.cost(strokes)-self.cost(old)
        if self.weight+delta>self.COMMITTED_LIMIT or (
                strokes and key not in self.saved and len(self.saved)>=self.TARGET_LIMIT):
            return False
        self.weight += delta
        if strokes:
            self.saved[key] = t,strokes
        else:
            self.saved.pop(key,None)
        self.revision += 1
        return True

    def near_limit(self):
        return self.weight>=.85*self.COMMITTED_LIMIT or len(self.saved)>=.85*self.TARGET_LIMIT

    def change(self,key,time_ms,strokes):
        if len(strokes)>256 or sum(len(s.points) for s in strokes)>self.PAGE_LIMIT:
            return False
        page = self.get(key)
        if not self.confirm(key,page.time_ms if page else time_ms,strokes):
            return False
        if not page:
            page = self.pages[key] = Page(time_ms)
        self.total -= page.cost
        page.push(strokes)
        # Bound even a single page with alternating clears and long strokes.
        while page.cost>self.MAX_COST:
            page.states.pop(0)
            page.index -= 1
            unique = {id(s):s for state in page.states for s in state}
            page.cost = sum(len(s.points)+8 for s in unique.values())
        self.total += page.cost
        self.trim()
        return True

    def trim(self):
        while len(self.pages)>self.MAX_PAGES or self.total>self.MAX_COST:
            self.total -= self.pages.popitem(last=False)[1].cost
            self.evicted += 1
        return True

    def undo(self,key,step):
        page = self.get(key)
        if page and 0<=page.index+step<len(page.states):
            if not self.confirm(key,page.time_ms,page.states[page.index+step]):
                return False
            page.index += step
            return True
        return False
