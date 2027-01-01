"""Re-decode the distributed synthetic review, including every cut."""
from fractions import Fraction
from dataclasses import replace
from pathlib import Path
import av
from PySide6.QtWidgets import QApplication
from project import read
from review7 import Program
from clip_render import Readers
from test_multiview import audio,frequency


def test_release_review():
    app = QApplication.instance() or QApplication([])
    root = Path('example/phase7')
    p = read(root/'振り返り.apexcoach')
    p = replace(p,sources=tuple(replace(s,path=str((root/s.relative).resolve())) for s in p.sources))
    plan = Program(p,p.library['reviews'][0])
    assert plan.starts == [0,10000,20000,32500,42500,52500,62500]
    path = next(root.glob('reviews/*.mp4'))
    chapters = next(root.glob('share/*/*チャプター.txt')).read_text('utf8')
    assert [v.split()[0] for v in chapters.splitlines()]==['00:00','00:10','00:20','00:32','00:42','00:52','01:02']
    for file in root.glob('share/*/*'):
        doc = file.read_text('utf8')
        assert not any(x in doc for x in (':\\','http','recordings','/Users/'))
    pcm = audio(path)
    assert abs(len(pcm)-3480000)<=1024
    for a,b,hz in [(0,10,0),(10,11,400),(11,18.5,0),(20,21.5,400),(21.5,23,600),
                   (23,29,0),(29,31,800),(31,32.5,400),(32.5,42.5,0),(42.5,43.5,600),
                   (52.5,53.5,400),(62.5,72.5,0)]:
        assert abs(frequency(pcm[int((a+.1)*48000):int((b-.1)*48000)])-hz)<=5
    readers = Readers(p)
    try:
        with av.open(str(path)) as movie:
            assert movie.duration==72500000
            for n,f in enumerate(movie.decode(video=0)):
                t = Fraction(n,30)
                assert f.pts*f.time_base==t
                expected = plan.image(readers,t*1000)
                ref = expected.constBits()
                plane = f.reformat(format='bgra',threads=2).planes[0]
                data = memoryview(plane)
                error = sum(abs(data[y*plane.line_size+x*4+i]-ref[y*expected.bytesPerLine()+x*4+i])
                            for y in range(12,720,40) for x in range(20,1280,40) for i in range(3))
                assert error/(18*32*3)<9,n
            assert n==2174
    finally:
        readers.close()
