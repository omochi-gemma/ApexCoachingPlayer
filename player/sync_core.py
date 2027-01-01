from time import monotonic


class Mapping:
    def __init__(self, lengths, offsets):
        if len(lengths) != 3 or len(offsets) != 3:
            raise ValueError("3視点の登録が必要です")
        self.offsets = tuple(offsets)
        self.low = -min(offsets)
        self.high = min(d-o for d,o in zip(lengths, offsets))
        if self.low >= self.high:
            raise ValueError("共通区間がありません")

    def clamp(self, t):
        return max(self.low, min(self.high-1, t))

    def local(self, t):
        return tuple(t+o for o in self.offsets)

    def common(self, i, pts):
        return pts-self.offsets[i]


class Clock:
    def __init__(self, now=monotonic):
        self.now = now
        self.set(0)

    def set(self, t, playing=False, rate=1):
        self.base, self.playing, self.rate = t, playing, rate
        self.start = self.now()

    def read(self):
        return self.base + int((self.now()-self.start)*1000*self.rate) if self.playing else self.base


class Barrier:
    def __init__(self, now=monotonic):
        self.now = now
        self.generation = 0
        self.active = 0

    def begin(self, indices, resume):
        self.generation += 1
        self.resume = resume
        self.pending = set(indices)
        self.deadline = self.now()+5
        return self.generation

    def accept(self, generation, index):
        if generation == self.generation and not self.expired():
            self.pending.discard(index)

    def expired(self):
        return bool(self.pending) and self.now() >= self.deadline


def aligned(errors):
    return max(map(abs,errors)) <= 50 and max(errors)-min(errors) <= 50
