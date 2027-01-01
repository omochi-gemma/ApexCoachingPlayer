import os
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
from dataclasses import replace
from pathlib import Path
from array import array
import av
import pytest
from PySide6.QtWidgets import QApplication
from clip_bench import sample
from clips import active,reading,timeline,signature,validate_output,create
from project import read,save,Source,fingerprint
from clip_render import Reader,compose,render
from clip_editor import ClipEditor
from test_project import window


@pytest.fixture(scope='module')
def app():
    return QApplication.instance() or QApplication([])


def test_reading():
    assert reading('  あ  \n')==2000
    assert [reading('字'*11,v) for v in (4,5,7)]==[4000,3500,3000]


def test_mapping():
    p,c = sample()
    assert timeline(p,c)[-1].end==11500
    span = next(s for s in timeline(p,c) if not s.rate)
    assert span.pts(3000)==span.pts(7999)==10060
    for s in c['subs']+c['ink']:
        assert not active(s,2999) and active(s,3000) and not active(s,8000)
    c.update(holds=[],rates=[])
    assert timeline(p,c)[-1].end==5500
    c.update(holds=[dict(at=100,length=1000),dict(at=200,length=2000)],
             rates=[dict(start=500,end=1500,rate=2)])
    assert timeline(p,c)[-1].end==8000
    for end in (6000,99999):
        with pytest.raises(ValueError):
            timeline(p,dict(c,end=end))
    with pytest.raises(ValueError):
        timeline(replace(p,skips=()),dict(c,end=8500))
    with pytest.raises(ValueError):
        validate_output(replace(p,offsets=(0,1,2)),c)


def test_snapshot(tmp_path):
    p,c = sample()
    assert not read('example/チーム練習.apexcoach').clips
    dest = tmp_path/'復旧.autosave.apexcoach'
    save(replace(p,marks=(),drawings=()),dest)
    restored = read(dest).clips[0]
    assert restored['subs']==c['subs'] and restored['ink'][0]['strokes']
    assert restored['rates']==c['rates'] and restored['holds']==c['holds']


def test_editor(app,window):
    p,c = sample()
    e = ClipEditor(window,p,c)
    e.show()
    app.processEvents()
    assert not e.screen.pixmap().isNull(),e.message.text()
    for key in e.pages:
        e.select(key,0)
        app.processEvents()
    assert e.commit()
    assert window.snapshot().clips[-1]['id']==c['id']
    e.reject()


def test_progress(app):
    p,c = sample()
    r = Reader(p.sources[1].path)
    frame = r.get(10060)
    sub = c['subs'][0]
    sub.update(text='遮蔽を使う\n左へ移動 ABC '*8,end=5000)
    c['subs'].append(dict(sub,start=5000,end=8000))
    for h in (480,720,1080):
        c['height'] = h
        for t,fraction in [(3000,1),(4000,.5),(4999,0),(5000,1),(8000,0)]:
            image = compose(frame,c,t)
            pixels = sum(image.pixelColor(i,h-1).name()==sub['tint'] for i in range(image.width()))
            assert abs(pixels-image.width()*fraction)<2
    r.file.close()


def test_cancel(app,tmp_path):
    p,c = sample()
    path = tmp_path/'test.mp4'
    with pytest.raises(InterruptedError):
        render(p,c,path,cancel=lambda:True)
    assert not path.exists()
    path.write_bytes(b'keep')
    with pytest.raises(ValueError):
        render(p,c,path)
    assert path.read_bytes()==b'keep'


def test_audio_video(app,tmp_path):
    from clip_render import command
    import subprocess
    p,c = sample()
    src = tmp_path/'30 fps.mp4'
    subprocess.run(command('-f','lavfi','-i','testsrc2=size=320x180:rate=30',
                   '-f','lavfi','-i','sine=frequency=500','-t',3,src),check=True)
    p = replace(p,sources=tuple(Source(v,v,str(src),3000,*fingerprint(src)) for v in 'ABC'),
                matches=(),skips=(),offsets=(0,0,0),drawings=(),state=dict(t=1000,view='A'))
    c,trim = create(p)
    assert trim and (c['start'],c['end'])==(0,3000)
    c.update(height=480,holds=[dict(at=1000,length=1000)])
    path = tmp_path/'日本 語.mp4'
    frames,samples = render(p,c,path)
    assert frames==240 and abs(samples-192000)<1024
    with av.open(str(path)) as file:
        pcm = array('f')
        for f in file.decode(audio=0):
            pcm.frombytes(bytes(f.planes[0])[:f.samples*4])
        assert max(pcm[5000:40000])>.01 and max(map(abs,pcm[50000:94000]))<.0001 and max(pcm[100000:130000])>.01
    with av.open(str(path)) as file:
        data = [bytes(f.planes[0]) for i,f in enumerate(file.decode(video=0)) if i in (30,70,100,150)]
        assert data[0]!=data[1]!=data[-1]
        assert sum(abs(x-y) for x,y in zip(*data[1:3]))/len(data[1])<1

def test_scene_position(app):
    from annotations import Stroke
    from dataclasses import asdict
    p,c = sample()
    r = Reader(p.sources[1].path)
    frame = r.get(10060)
    c['ink'][0]['strokes'] = [asdict(Stroke('line','#ff00ff',.025,100,((.1,.25,1),(.6,.25,1))))]
    for height in (480,720,1080):
        c['height'] = height
        image = compose(frame,c,3000)
        assert image.pixelColor(image.width()//3,height//4).name()=='#ff00ff'
        c['subs'][0]['position'] = '映像外'
        image = compose(frame,c,3000)
        assert image.pixelColor(image.width()//3,height//5).name()=='#ff00ff'
        c['subs'][0]['position'] = '下部'
    r.file.close()


def test_restore_editor(window,tmp_path):
    import shutil
    folder = tmp_path/'素材 再配置'
    shutil.copytree('example',folder)
    assert window.open_project(folder/'解説.apexcoach')
    c = window.clips[0]
    assert c['ink'] and validate_output(window.snapshot(),c)
    window.marks.clear()
    window.changed()
    assert window.write(tmp_path/'新規.apexcoach') and window.finish()
    assert read(window.path).clips[0]==c


@pytest.mark.skipif(os.name!='nt',reason='Windows extended paths')
def test_long_output(app,tmp_path):
    from tempfile import TemporaryDirectory
    from clip_render import output_path
    p,c = sample()
    c.update(start=0,end=300,holds=[],rates=[],ink=[],subs=[],height=480)
    with TemporaryDirectory(dir=output_path(tmp_path)) as root:
        dest = Path(str(root)[4:])/('日本語 '*32)/('保存先 '*32)/'確認.mp4'
        assert len(str(dest))>260
        assert render(p,c,dest)==(18,0)
        assert output_path(dest).is_file()

