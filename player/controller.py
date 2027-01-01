from time import monotonic
from sync_core import Barrier, Clock, Mapping, aligned
from media import Slot
from timeline import Archive, intervals


class Controller:
    def __init__(self, paths, factory=Slot):
        self.slots = [factory(p) for p in paths]
        self.clock = Clock()
        self.bar = Barrier()
        self.state = "LOADING"
        self.started = monotonic()
        self.mapping = None
        self.segment = None
        self.minimum = None
        self.skips = ()
        self.auto = False
        self.rates = (1.,)*3
        self.frames = {}
        self.positions = [0]*3
        self.indices = range(3)
        self.t = 0
        self.rate = 1.
        self.error = ''
        self.waits = 0
        self.last_seek_ms = 0
        self.wait_time = 0.
        self.want = False

    @property
    def active(self):
        return self.bar.active

    def close(self):
        self.frames.clear()
        for slot in self.slots:
            slot.close()

    def select(self, i):
        self.bar.active = i
        if not self.mapping:
            self.seek(self.positions[i],False)

    def review(self, offsets, t=0):
        self.mapping = Mapping([s.length for s in self.slots],offsets)
        self.seek(t,False)

    def calibrate(self):
        self.mapping = None
        self.seek(self.positions[self.active],False)

    def use(self, mapping, t, play=False, skips=()):
        ranges = intervals(skips,mapping.low,mapping.high)
        self.mapping = mapping
        self.skips = ranges
        self.seek(t,play)

    def jump_match(self,direction):
        if isinstance(self.mapping,Archive):
            t = self.mapping.adjacent(self.t,direction)
            if t is not None:
                self.seek(t)

    def skip_target(self,t):
        if self.mapping and self.auto and self.want:
            for item in self.skips:
                if item.start<=t<item.end:
                    if item.end==self.high:
                        self.want = False
                        return self.high-1
                    return item.end
        return t

    def gap(self,t):
        self.t = t
        self.clock.set(t)
        self.frames.clear()
        self.want = False
        self.segment = None
        self.state = 'GAP'

    def seek(self, t, play=None, rate=None):
        if self.error:
            return
        if rate is not None:
            self.rate = rate
        if play is not None:
            self.want = play
        self.indices = range(3) if self.mapping else [self.active]
        self.t = max(self.low,min(t,self.high-1))
        self.t = self.skip_target(self.t)
        self.segment = None
        if isinstance(self.mapping,Archive):
            self.segment = self.mapping.at(self.t)
            if not self.segment:
                return self.gap(self.t)
        self.minimum = self.segment.local(self.segment.start) if self.segment else None
        ratios = self.segment.rates(self.t) if self.segment else (1.,)*3
        self.rates = tuple(r*self.rate for r in ratios)
        if self.t == self.high-1:
            self.want = False
        self.clock.set(self.t)
        self.state = 'SEEKING'
        self.frames.clear()
        g = self.bar.begin(self.indices,self.want)
        for i in self.indices:
            self.slots[i].seek(g,self.targets()[i],self.rates[i])

    @property
    def low(self):
        return self.mapping.low if self.mapping else 0

    @property
    def high(self):
        return self.mapping.high if self.mapping else self.slots[self.active].length

    def targets(self):
        if self.state=='GAP':
            return (None,)*3
        return self.mapping.local(self.t) if self.mapping else [self.t]*3

    def audio_remaining(self):
        end = self.segment.end if self.segment else self.high
        if self.mapping and self.auto:
            for item in self.skips:
                if item.start>=self.t:
                    end = min(end,item.start)
                    break
        return round((end-self.t)*48/self.rate)

    def hold(self):
        """Freeze the committed triplet without invalidating decoder queues."""
        if self.state=='PLAYING' and len(self.frames)==3:
            self.clock.set(self.t,False,self.rate)
            self.want = False
            self.state = 'PAUSED'

    def toggle(self):
        if self.state=='GAP':
            if self.auto and any(r.start<=self.t<r.end for r in self.skips):
                self.seek(self.t,True)
            return
        if self.state == 'PAUSED' and self.t < self.high-1:
            self.want = True
            target = self.skip_target(self.t)
            if target!=self.t:
                return self.seek(target)
            self.clock.set(self.t,True,self.rate)
            self.state = 'PLAYING'
        else:
            self.seek(self.t,not self.want)

    def fail(self, msg):
        self.state = 'ERROR'
        self.error = msg
        self.want = False
        self.clock.set(self.t)
        self.frames.clear()

    def tick(self):
        if self.error:
            return
        for i,s in enumerate(self.slots):
            if s.error:
                return self.fail(f"{'ABC'[i]}  {s.error}")
        if self.state == 'LOADING':
            if all(s.length for s in self.slots):
                self.state = 'CHECK'
                g = self.bar.begin(range(3),False)
                for s in self.slots:
                    s.seek(g,0,1)
            elif monotonic()-self.started>15:
                self.fail('読み込み時間超過 '+''.join('ABC'[i] for i,s in enumerate(self.slots) if not s.length))
            return
        if self.state in ('PAUSED','GAP'):
            return
        if self.bar.expired():
            return self.fail('シーク時間超過 '+''.join('ABC'[i] for i in self.bar.pending))
        running = self.state == 'PLAYING'
        if running:
            target = min(self.clock.read(),self.high-1)
            if self.mapping and self.auto:
                edge = min(target,self.segment.end) if self.segment else target
                for item in self.skips:
                    if self.t<item.end and item.start<=edge:
                        return self.seek(max(self.t,item.start))
            if self.segment:
                if target>=self.segment.end:
                    return self.seek(self.segment.end)
                if tuple(r*self.rate for r in self.segment.rates(target))!=self.rates:
                    return self.seek(target)
            self.t = target
        targets = self.targets()
        ready = {}
        for i in self.indices:
            try:
                if self.minimum is not None and targets[i]-self.minimum[i]<50:
                    result = self.slots[i].frame(targets[i],not running,self.minimum[i])
                else:
                    result = self.slots[i].frame(targets[i],not running)
            except ValueError as e:
                return self.fail(f"{'ABC'[i]}  {e}")
            if result and result[0]==self.bar.generation:
                ready[i] = result
        if len(ready)!=len(self.indices):
            if running:
                self.clock.set(self.t)
                self.wait_start = monotonic()
                self.waits += 1
                self.state = 'SYNC_WAIT'
                self.frames.clear()
                self.bar.pending = set(self.indices)
                self.bar.deadline = self.wait_start+5
            for i in ready:
                self.bar.accept(ready[i][0],i)
            return
        errors = [r[1]-targets[i] for i,r in ready.items()]
        if self.segment:
            errors = [self.segment.common(i,r[1])-self.t for i,r in ready.items()]
        if not aligned(errors):
            return self.fail("精度未検証 / フレーム時刻不一致")
        for i,r in ready.items():
            self.bar.accept(r[0],i)
            self.positions[i] = targets[i]
        if self.bar.pending:
            return
        if self.state=='CHECK':
            return self.calibrate()
        if self.state=='SEEKING':
            self.last_seek_ms = round((monotonic()-self.bar.deadline+5)*1000)
        if self.state=='SYNC_WAIT':
            self.wait_time += monotonic()-self.wait_start
        self.frames = ready
        if self.t>=self.high-1:
            self.want = False
        if not running or not self.want:
            self.clock.set(self.t,self.want,self.rate)
        self.state = 'PLAYING' if self.want else 'PAUSED'
