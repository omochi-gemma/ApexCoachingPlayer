from collections import deque
from threading import Condition, Thread
from pathlib import Path
import av
from project import fingerprint


class Slot:
    """Only the decoder thread touches the container."""
    def __init__(self, path):
        self.path = Path(path)
        self.cv = Condition()
        self.video = deque()
        self.previous = None
        self.audio = deque(maxlen=160)
        self.request = None
        self.generation = -1
        self.length = self.step = 0
        self.error = ''
        self.closed = self.eof = self.sound = False
        self.thread = Thread(target=self.run, daemon=True)
        self.thread.start()

    def close(self):
        with self.cv:
            self.closed = True
            self.video.clear()
            self.audio.clear()
            self.cv.notify()

    def seek(self, generation, target, rate):
        with self.cv:
            self.generation = generation
            self.request = target, rate
            self.video.clear()
            self.previous = None
            self.audio.clear()
            self.eof = False
            self.cv.notify()

    def frame(self, target, buffer=False, minimum=None):
        with self.cv:
            # The frame covering a cut may still be from the previous recording.
            while self.video and minimum is not None and self.video[0][0]<minimum:
                self.video.popleft()
                self.cv.notify()
            while len(self.video)>1 and self.video[1][0] <= target:
                self.previous = self.video.popleft()[0]
                self.cv.notify()
            if self.video and (len(self.video)>=(10 if buffer else 2) or self.eof):
                pts, frame = self.video[0]
                if (pts <= target or minimum is not None) and abs(target-pts) <= 50:
                    return self.generation, pts, frame
                raise ValueError(f"映像なし / PTS差 {pts-target} ms")
            if self.eof:
                raise ValueError("映像なし")

    def run(self):
        try:
            if not self.path.is_file():
                raise ValueError("ファイルがありません")
            self.identity = fingerprint(self.path)
            with av.open(str(self.path), options={'protocol_whitelist':'file'}) as c:
                v = c.streams.video[0]
                if not v.duration or not v.average_rate:
                    raise ValueError("動画長・fps 不明")
                v.cctx.thread_count = 3
                self.origin = float((v.start_time or 0)*v.time_base)
                self.step = max(1,round(1000/v.average_rate))
                self.sound = bool(c.streams.audio)
                streams = [v] + list(c.streams.audio[:1])
                length = round(v.duration*v.time_base*1000)
                if not 0 < length <= 2147483647:
                    raise ValueError('動画長が対応範囲外です')
                self.length = length
                while True:
                    with self.cv:
                        self.cv.wait_for(lambda:self.closed or self.request)
                        if self.closed:
                            return
                        target, rate = self.request
                        self.request = None
                    self.fill(c, streams, target, rate)
        except Exception as exc:
            self.error = str(exc) if not isinstance(exc,IndexError) else '映像トラックなし'

    def fill(self, c, streams, target, rate):
        v = streams[0]
        tick = int(max(0,target-100)/1000/v.time_base)
        c.seek((v.start_time or 0)+tick, stream=v)
        resampler = av.AudioResampler(format='s16',layout='stereo',rate=round(48000/rate))
        last = None
        earlier = None
        for packet in c.demux(*streams):
            if self.closed or self.request:
                return
            for f in packet.decode():
                if isinstance(f,av.AudioFrame):
                    for a in resampler.resample(f):
                        if a.pts is None:
                            continue
                        start = round((a.time-self.origin)*48000/rate)
                        if start+a.samples > target*48/rate:
                            data = bytes(a.planes[0])[:a.samples*4]
                            with self.cv:
                                if self.request or self.closed:
                                    return
                                self.audio.append((start,data))
                    continue
                if f.pts is None:
                    raise ValueError('精度未検証 / PTSなし')
                pts = round((f.time-self.origin)*1000)
                if last is not None and pts <= last:
                    raise ValueError('精度未検証 / PTS逆行')
                last = pts
                if pts < target-50:
                    earlier = pts
                    continue
                with self.cv:
                    self.cv.wait_for(lambda:self.closed or self.request or len(self.video)<14)
                    if self.closed or self.request:
                        return
                    if earlier is not None:
                        self.previous = earlier
                        earlier = None
                    self.video.append((pts,f))
        with self.cv:
            if not self.request:
                self.eof = True
