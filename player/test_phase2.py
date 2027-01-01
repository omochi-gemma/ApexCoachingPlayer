from pathlib import Path
from dataclasses import asdict
import os
import pytest

os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
from main import QApplication, Window
from generate_phase2 import ROOT, read_strip
from timeline import Anchor, Segment, Match, Archive, Skip, intervals
from test_controller import ready
from test_ui import wait


def calibrated():
    a = Segment(0,6000,(Anchor(0,(0,7000,13000)),Anchor(5500,(5500,12610,18500))))
    b = Segment(8000,12000,(Anchor(8000,(8000,13120,21000)),Anchor(11500,(11500,16690,24500))))
    s = Segment(12000,15000,(Anchor(12000,(12000,17200,25000)),Anchor(14900,(14900,20158,27900))))
    return Archive([16000,22000,29000],[Match('決勝',(s,)),Match('予選',(a,b))])


def test_transform():
    m = calibrated()
    assert asdict(m.matches[0])['name']=='予選'
    assert m.local(5000)==(5000,12100,18000)
    assert m.at(8000).rates(8100)==(1,1.02,1)
    assert m.local(5600)[1]==12710 and m.at(5600).extrapolated(5600)
    for t in range(0,15000,11):
        s = m.at(t)
        if s:
            for i,v in enumerate(s.local(t)):
                assert abs(s.common(i,v)-t)<=1
    with pytest.raises(ValueError):
        m.local(6000)
    assert m.adjacent(7000,1)==12000
    assert m.adjacent(12000,-1)==0


@pytest.mark.parametrize('point',[
    Anchor(0,(1,1,1)),Anchor(100,(0,100,100)),Anchor(100,(110,400,100)),
    Anchor(100,(100,100,-2)),Anchor(1200,(1200,1200,1200)),Anchor(50,(50,50))])
def test_bad_points(point):
    with pytest.raises(ValueError):
        Segment(0,1000,(Anchor(0,(0,0,0)),point)).validate([2000]*3)


def test_invalid_parts():
    first = calibrated().matches[0]
    with pytest.raises(ValueError):
        Archive([30000]*3,[first,first])
    with pytest.raises(ValueError):
        Archive([30000]*3,[Match('A',(Segment(0,5,()),))])
    with pytest.raises(ValueError):
        Segment(0,100,(Anchor(10,(0,0,0)),)).validate([200]*3)


@pytest.mark.parametrize('a,b',[(1,1),(10,3),(-1,1),(1,101)])
def test_bad_skips(a,b):
    with pytest.raises(ValueError):
        intervals([Skip(a,b)],0,100)


def test_skip_manual_end_and_rewind():
    c = ready()
    c.use(c.mapping,0,False,[Skip(20,100),Skip(40,200),Skip(200,250),Skip(2000,2700)])
    assert len(c.skips)==2
    c.auto = True
    c.seek(40,False)
    c.tick()
    assert c.t==40
    c.toggle()
    c.tick()
    assert c.t==250 and c.want
    c.seek(2010)
    c.tick()
    assert c.state=='PAUSED' and c.t==2699
    c.seek(60,True)
    assert c.t==250
    c.auto = False
    c.seek(60)
    assert c.t==60


@pytest.fixture
def ui():
    paths = [ROOT/f'{name}.mp4' for name in 'ABC']
    if not all(p.exists() for p in paths):
        pytest.skip('run generate_phase2.py')
    app = QApplication.instance() or QApplication([])
    w = Window()
    w.show()
    w.paths = list(map(str,paths))
    w.load()
    wait(w)
    for f,v in zip(w.points,[0,7000,13000]):
        f.setValue(v)
    w.commit()
    wait(w)
    yield w
    w.close()
    app.processEvents()


def check_pixels(c):
    times = [read_strip(c.frames[i][2]) for i in range(3)]
    assert max(times)-min(times)<=34,(c.t,times)
    assert max(abs(t-c.t) for t in times)<=34,(c.t,times)
    return max(times)-min(times)


def test_drift_and_cut(ui):
    c = ui.c
    c.seek(5000)
    wait(ui)
    raw = abs(read_strip(c.frames[1][2])-5000)
    assert raw>=95
    ui.install(calibrated(),[])
    wait(ui)
    errors = []
    for t in (0,500,2101,3800,5000,5500,5999,8000,8800,11000,11999,12000,14000):
        c.seek(t)
        wait(ui)
        errors.append(check_pixels(c))
    print('raw ms',raw,'corrected spread',max(errors))
    c.seek(5900,True)
    wait(ui,'GAP')
    assert not c.want and not c.frames and '映像なし' in ui.status.text()
    ui.resume_segment()
    wait(ui)
    assert c.t==8000
    check_pixels(c)


def test_play_skip_switch(ui):
    c = ui.c
    ui.install(calibrated(),[Skip(5750,8000)])
    ui.automatic.setChecked(True)
    c.seek(5620,True)
    wait(ui,'PLAYING',lambda:c.t>=8000)
    assert 8000<=c.t<8300 and c.want
    check_pixels(c)
    ui.move_match(1)
    wait(ui,'PLAYING')
    assert 12000<=c.t<12300
    check_pixels(c)
    ui.move_match(-1)
    wait(ui,'PLAYING')
    assert c.t<300
    c.toggle()
    wait(ui)
    ui.go(1)
    wait(ui)
    assert c.t==12000 and not c.want
    ui.prev.click()
    wait(ui)
    assert c.t==0
    c.seek(11930,True)
    wait(ui,'PLAYING',lambda:c.t>=12000)
    check_pixels(c)


def test_manager(ui):
    ui.manage_dialog()
    d = ui.manager
    d.new()
    d.parts.item(0,2).setText('6000')
    d.add_point()
    for j,v in enumerate([5000,5000,12100,18000]):
        d.points.item(1,j).setText(str(v))
    d.visual()
    wait(ui)
    assert ui.adjustment and not ui.c.mapping
    ui.jump(1)
    wait(ui)
    assert ui.c.frames[0][1]==5017
    ui.jump(-1)
    wait(ui)
    assert ui.c.frames[0][1]==ui.c.t==5000
    ui.register()
    ui.commit()
    wait(ui)
    d.split()
    d.parts.item(1,1).setText('8000')
    d.parts.item(1,2).setText('12000')
    for j,v in enumerate([8000,8000,13120,21000]):
        d.points.item(0,j).setText(str(v))
    d.new()
    d.parts.item(2,1).setText('12000')
    d.parts.item(2,2).setText('15000')
    for j,v in enumerate([12000,12000,17200,25000]):
        d.points.item(0,j).setText(str(v))
    d.add_skip()
    d.apply()
    wait(ui)
    assert len(ui.matches)==2 and len(ui.matches[0].segments)==2
    assert len(ui.matches[0].segments[0].points)==2
    ui.manage_dialog()
    d = ui.manager
    d.parts.setCurrentCell(0,0)
    d.points.removeRow(1)
    d.remove_part()
    d.reject()
    assert len(ui.matches[0].segments)==2
    ui.manage_dialog()
    d = ui.manager
    d.ranges.setRowCount(0)
    while d.ids:
        d.remove_part()
    d.apply()
    wait(ui)
    assert not ui.matches and ui.c.mapping is ui.base

def test_visual_ranges(ui):
    ui.manage_dialog()
    d = ui.manager
    ui.pick(d,'match')
    wait(ui)
    ui.c.seek(1000)
    wait(ui)
    ui.mark.click()
    ui.c.seek(5000)
    wait(ui)
    ui.apply.click()
    wait(ui)
    assert d.isVisible()
    assert d.read(d.parts)[0][1:]==['1000','5000']
    d.apply()
    wait(ui)
    assert ui.c.low==1000 and ui.c.high==5000
    ui.manage_dialog()
    d = ui.manager
    ui.pick(d,'match')
    wait(ui)
    assert ui.c.high==16000
    ui.c.seek(9000)
    wait(ui)
    ui.register()
    ui.c.seek(14000)
    wait(ui)
    ui.commit()
    wait(ui)
    for j,v in enumerate([9000,9000,14140,22000]):
        d.points.item(0,j).setText(str(v))
    d.apply()
    wait(ui)
    assert len(ui.matches)==2
    ui.manage_dialog()
    d = ui.manager
    ui.pick(d,'skip')
    ui.c.seek(4100)
    wait(ui)
    ui.register()
    ui.next.click()
    wait(ui)
    ui.c.seek(9100)
    wait(ui)
    ui.commit()
    wait(ui)
    d.apply()
    wait(ui)
    assert ui.ranges==[Skip(4100,9100)]
    ui.automatic.setChecked(True)
    ui.c.seek(4090,True)
    wait(ui,'PLAYING',lambda:ui.c.t>=9100)
    check_pixels(ui.c)


def test_dialog_rejects_overlap(ui):
    ui.manage_dialog()
    d = ui.manager
    d.new()
    d.new()
    d.apply()
    assert '重複' in d.message.text()
    assert not ui.matches and ui.c.mapping is ui.base
    d.reject()


def test_rate_change_extrapolation(ui):
    ui.install(calibrated(),[])
    ui.c.seek(5420,True,1.5)
    wait(ui,'PLAYING')
    initial = ui.c.bar.generation
    assert ui.c.rates[1]==pytest.approx(1.53)
    wait(ui,'PLAYING',lambda:ui.c.t>=5520)
    assert '精度未確認' in ui.status.text()
    assert ui.c.rates[1]==1.5 and ui.c.bar.generation==initial+1
    check_pixels(ui.c)

def test_resume_from_skip_in_gap(ui):
    ui.install(calibrated(),[Skip(5900,8100)])
    ui.automatic.setChecked(True)
    ui.c.seek(7000,False)
    assert ui.c.state=='GAP'
    ui.toggle()
    wait(ui,'PLAYING')
    assert 8100<=ui.c.t<8300
    check_pixels(ui.c)


def test_skip_at_end_and_off(ui):
    ui.install(calibrated(),[Skip(14100,15000)])
    ui.c.seek(14000,True)
    wait(ui,'PLAYING',lambda:ui.c.t>=14150)
    assert ui.c.t<14999
    ui.automatic.setChecked(True)
    wait(ui)
    assert ui.c.t==14999 and not ui.c.want
    check_pixels(ui.c)


def test_cut_frame_repeated(ui):
    ui.install(calibrated(),[])
    for t in [8000,8001,8007,8014,8016,8030,8050]:
        ui.c.seek(t)
        wait(ui)
        assert read_strip(ui.c.frames[1][2])>=8000
        check_pixels(ui.c)


def test_audio_mapping_and_skip():
    from array import array
    from controller import Controller
    from output import Sound
    from test_audio import Recorder,wait as wait_decoder
    paths = [Path(f'samples/検証 {x}.mp4') for x in 'ABC']
    if not all(p.exists() for p in paths):
        pytest.skip('generate 60 fps sources')
    c = Controller(paths)
    sound = Sound.__new__(Sound)
    sound.io = sound.sink = Recorder()
    sound.available = True
    sound.key = sound.volume = None
    try:
        wait_decoder(c)
        a = Segment(0,8000,(Anchor(0,(0,7000,13000)),Anchor(7000,(7000,14700,20000))))
        c.use(Archive([s.length for s in c.slots],[Match('補正',(a,))]),3000,True,[Skip(3100,5000)])
        c.select(1)
        c.auto = True
        wait_decoder(c)
        sound.pump(c,1)
        samples = array('h',sound.io.data)[::2]
        crossings = sum(x<0<=y for x,y in zip(samples,samples[1:]))
        assert len(samples)==1920 and abs(25*crossings-605)<=26
        c.seek(3080,True)
        wait_decoder(c)
        sound.io.data.clear()
        sound.pump(c,1)
        assert len(sound.io.data)==960*4
    finally:
        c.close()
        for s in c.slots:
            s.thread.join(2)
