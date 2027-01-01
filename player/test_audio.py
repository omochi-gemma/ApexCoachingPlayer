from array import array
from pathlib import Path
import time
import pytest
from controller import Controller
from output import Sound


class Recorder:
    def __init__(self):
        self.data = bytearray()

    def setVolume(self,volume):
        self.volume = volume

    def bufferSize(self):
        return 12800

    def bytesFree(self):
        return 12800

    def write(self,data):
        self.data.extend(data)
        return len(data)


def wait(c):
    start = time.monotonic()
    while c.state not in ('PLAYING','PAUSED'):
        c.tick()
        assert not c.error and time.monotonic()-start<6
        time.sleep(.003)


@pytest.mark.parametrize('rate',[.5,1.,1.5,2.])
def test_output_frequencies(rate):
    paths = [Path(f'samples/検証 {x}.mp4') for x in 'ABC']
    if not all(p.exists() for p in paths):
        pytest.skip('generate 60 fps sources first')
    c = Controller(paths)
    audio = Sound.__new__(Sound)
    recorder = Recorder()
    audio.available = True
    audio.key = audio.volume = None
    audio.io = audio.sink = recorder
    try:
        wait(c)
        c.review([0,7000,13000])
        c.seek(3000,True,rate)
        wait(c)
        for i in range(3):
            c.select(i)
            recorder.data.clear()
            audio.pump(c,1)
            left = array('h',recorder.data)[::2]
            assert len(left)==1920
            crossings = sum(x<0<=y for x,y in zip(left,left[1:]))
            assert abs(crossings*25-(330+220*i)*rate)<=26
            audio.pump(c,0)
            assert recorder.volume==0 and audio.key is None
        c.seek(4200)
        audio.pump(c,1)
        assert recorder.volume==0 and audio.key is None
    finally:
        c.close()
        for slot in c.slots:
            slot.thread.join(2)
