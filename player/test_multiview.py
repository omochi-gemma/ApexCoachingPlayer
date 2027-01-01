from array import array
from copy import deepcopy
from dataclasses import replace
from fractions import Fraction
from pathlib import Path
import os
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
from PySide6.QtWidgets import QApplication
import av
import pytest
from phase6_bench import demo,TONES
from clip_render import Readers,soundtrack,compose,render
from clips import timeline,validate_output
from project import read,save
from sequence import shot


def project():
    folder = Path('example/team')
    p = read(folder/'連携.apexcoach')
    return replace(p,sources=tuple(replace(s,path=str((folder/s.relative).resolve())) for s in p.sources))


def frequency(samples):
    if max(map(abs,samples))<.0001:
        return 0
    return round(sum(a<=0<b for a,b in zip(samples,samples[1:]))*48000/len(samples))


def audio(file):
    pcm = array('f')
    with av.open(str(file)) as m:
        for f in m.decode(audio=0):
            pcm.frombytes(bytes(f.planes[0])[:4*f.samples])
    return pcm


def test_demo_audio():
    path = Path('example/team/連携.mp4')
    pcm = audio(path)
    assert len(pcm)==600000
    for a,b,hz in [(0,1.5,400),(1.5,3,600),(3,9,0),(9,11,800),(11,12.5,400)]:
        assert abs(frequency(pcm[int((a+.1)*48000):int((b-.1)*48000)])-hz)<=4


@pytest.mark.parametrize('rate',[.25,.5,.75,1,1.5,2])
def test_tone(rate,tmp_path):
    p = project()
    c = demo(p)
    c.update(shots=[shot('B',0,2000,rate)],ink=[],subs=[],lasers=[],zooms=[])
    readers = Readers(p)
    file = tmp_path/'test.pcm'
    try:
        for mode,enabled,hz in [('追従',True,600),('C',True,800),('A',False,400 if rate==1 else 0)]:
            c.update(sound=mode,pitch=enabled)
            spans = validate_output(p,c)
            soundtrack(readers,spans,c,file,lambda:None)
            pcm = array('h',file.read_bytes())[::2]
            assert len(pcm)==round(96000/rate)
            assert abs(frequency(pcm[6000:-6000])-hz)<5
    finally:
        readers.close()


def test_audio_failure(monkeypatch,tmp_path):
    p = project()
    readers = Readers(p)
    c = demo(p)
    monkeypatch.setattr('clip_render.command',lambda *a:['missing-encoder-xyz.exe'])
    try:
        with pytest.raises(OSError):
            soundtrack(readers,timeline(p,c),c,tmp_path/'test.pcm',lambda:None)
    finally:
        readers.close()


def test_output(app_for_render,tmp_path):
    p = project()
    c = p.clips[0]
    path = tmp_path/'three.mp4'
    assert render(p,c,path)==(750,600000)
    assert path.read_bytes().index(b'moov')<path.read_bytes().index(b'mdat')
    spans = validate_output(p,c)
    readers = Readers(p)
    try:
        with av.open(str(path)) as movie:
            assert movie.duration==12500000
            for n,f in enumerate(movie.decode(video=0)):
                t = Fraction(n*1000,60)
                span = next(s for s in spans if s.end>t)
                expected = 'A' if t<1500 or t>=11000 else 'B' if t<6000 else 'C'
                assert span.view==expected
                common = int(t if t<3000 else 3000 if t<9000 else 3000+(t-9000)/2 if t<11000 else t-7000)
                pts = p.mapping().at(common).local(common)['ABC'.index(expected)]
                assert span.pts(t)==pts
                src = readers[expected].get(pts)
                image = compose(src,c,t,expected)
                # Compare a grid of decoded RGB samples, allowing lossy H.264.
                plane = f.reformat(format='bgra').planes[0]
                data = memoryview(plane)
                ref = image.constBits()
                err = sum(abs(data[y*plane.line_size+x*4+i]-ref[y*image.bytesPerLine()+x*4+i])
                          for y in range(12,720,40) for x in range(20,1280,40) for i in range(3))
                assert err/(18*32*3)<9
            assert n==749
    finally:
        readers.close()


@pytest.fixture(scope='module')
def app_for_render():
    return QApplication.instance() or QApplication([])


def test_roundtrip(tmp_path):
    p = project()
    path = tmp_path/'v3.autosave.apexcoach'
    save(p,path)
    assert read(path).clips==p.clips
    c = deepcopy(p.clips[0])
    c['subs'][0]['link']['first']='f'*32
    with pytest.raises(ValueError):
        validate_output(p,c)

