"""Run from project root. Demo inputs are synthetic. Real outputs are temporary."""
import ctypes
from dataclasses import replace,asdict
from pathlib import Path
from tempfile import TemporaryDirectory
import subprocess
import sys
from time import perf_counter
from unittest.mock import patch
import av
from PySide6.QtWidgets import QApplication
from annotations import Stroke
from clip_render import render,command
from clips import caption,signature,timeline
from sequence import shot,uid,bind,recalc
from project import read,save,Source,fingerprint

TONES = (400,600,800)


def synthetic(folder):
    folder.mkdir(parents=True,exist_ok=True)
    p = read(Path('example/チーム練習.apexcoach'))
    sources = []
    for v,h,freq in zip('ABC',(270,360,450),TONES):
        path = (folder/(v+'.mp4')).resolve()
        subprocess.run(command('-n','-i',Path('example')/(v+'.mp4'),'-f','lavfi','-i',
            f'sine=frequency={freq}:sample_rate=48000','-vf',f'scale=-2:{h}',
            '-r',30 if v=='A' else 60,'-c:v','libx264','-preset','veryfast',
            '-pix_fmt','yuv420p','-c:a','aac','-shortest',path),check=True)
        with av.open(str(path)) as f:
            s = f.streams.video[0]
            length = round(s.duration*s.time_base*1000)
        sources.append(Source(v,v,str(path),length,*fingerprint(path)))
    return replace(p,sources=tuple(sources),name='連携の振り返り',marks=(),drawings=(),
                   notes={},state=dict(p.state,t=0,view='A',mute=False,volume=35))


def demo(p,start=0,seconds=12.5,height=720,many=False):
    a = start
    b = start+3000
    z = start+int((seconds-7)*1000)
    c = dict(id=uid(),name='合流とカバー',match=p.matches[0].id if p.matches else 'base',
             view='A',time=b,bookmark='',category='連携',start=a,end=z,holds=[],rates=[],
             shots=[shot('A',a,a+1500),shot('B',a+1500,b),shot('B',b,b,0,3000),
                    shot('C',b,b,0,3000),shot('C',b,b+1000,.5),shot('A',b+1000,z)],
             subs=[],ink=[],zooms=[],lasers=[],sound='追従',pitch=True,audio=True,
             volume=55,height=height,fps=60,crf=20)
    c['signature'] = signature(p,c)
    c['identities'] = [signature(p,dict(c,view=v)) for v in 'ABC']
    def add(k,d):
        bind(c,d)
        c[k].append(d)
    for i,(view,text,tool,color,pts) in enumerate([
            ('B','味方の合流を待とう','circle','#ff3448',((.25,.26,1),(.61,.69,1))),
            ('C','右からカバーに入る','arrow','#ffda24',((.7,.62,1),(.51,.43,1)))]):
        t = 3000+3000*i
        sub = caption(text,t)
        sub.update(end=t+3000,size=62,styles=[dict(a=0,b=5,bold=True,underline=True,color='#ffdf4f')])
        add('subs',sub)
        s = next(s for s in timeline(p,c) if s.out==t)
        target = dict(match_id=c['match'],view=view,common_ms=b,pts_ms=s.pts(t))
        scene = dict(start=t,end=t+3000,visible=True,animation='描く',duration=900,
                     strokes=[asdict(Stroke(tool,color,.006,100,pts))],target=target)
        add('ink',scene)
        scene.update(subtitle=sub['id'],delay=0)
    add('zooms',dict(view='C',start=6000,end=9000,enter=650,exit=700,factor=155,x=50,y=46))
    add('lasers',dict(view='C',start=6400,end=8750,size=12,trail=True,color='#ff4545',
                      points=[(.33,.45),(.49,.43),(.49,.55),(.6,.53)]))
    if many:
        for i in range(100):
            t = 11000+i*180
            add('subs',dict(caption(f'位置確認 {i+1}',t),end=t+180))
            target = dict(match_id=c['match'],view='A',common_ms=a+t-7000,pts_ms=p.mapping().local(a+t-7000)[0])
            add('ink',dict(start=t,end=t+180,visible=True,target=target,
                strokes=[asdict(Stroke('pen','#ffca44',.004,90,((.45,.3,1),(.55,.42,1))))]))
    assert not recalc(c)
    return c


def real():
    for file in Path('saves').rglob('*.apexcoach'):
        p = read(file)
        paths = [Path('recordings',f'Player_{v}.mp4').resolve() for v in 'ABC']
        if all(s.accepts(path) for s,path in zip(p.sources,paths)):
            return replace(p,sources=tuple(replace(s,path=str(path)) for s,path in zip(p.sources,paths)))
    raise ValueError('一致するローカル同期設定がありません')


def rss(handle):
    counters = (ctypes.c_size_t*12)()
    counters[0] = ctypes.sizeof(counters)
    if ctypes.windll.psapi.GetProcessMemoryInfo(ctypes.c_void_p(handle),ctypes.byref(counters),ctypes.sizeof(counters)):
        return counters[2]
    return 0


def measure(p,c,path,label):
    running = []
    peaks = [0,0]
    def spawn(*args,**kw):
        proc = original(*args,**kw)
        running[:] = [proc]
        return proc
    def progress(stage,n,total,elapsed):
        if n%5==0:
            own = rss(-1)
            child = sum(rss(int(proc._handle)) for proc in running if proc.returncode is None)
            peaks[0] = max(peaks[0],own)
            peaks[1] = max(peaks[1],own+child)
    original = subprocess.Popen
    start = perf_counter()
    with patch('subprocess.Popen',spawn):
        frames,samples = render(p,c,path,progress)
    elapsed = perf_counter()-start
    with av.open(str(path)) as movie:
        audio = next(movie.demux(audio=0)).pts if movie.streams.audio else None
        print(label,frames,samples,movie.duration,audio,round(elapsed,3),round(frames/elapsed,2),
              *(round(x/1048576,1) for x in peaks),path.stat().st_size,flush=True)
    return frames


if __name__=='__main__':
    app = QApplication([])
    if 'sample' in sys.argv:
        folder = Path('example/team')
        p = synthetic(folder)
        c = demo(p)
        measure(p,c,folder/'連携.mp4','demo')
        save(replace(p,clips=(c,)),folder/'連携.apexcoach',True)
    else:
        p = real()
        with TemporaryDirectory() as tmp:
            path = Path(tmp)/'cancel.mp4'
            times = []
            def stop(stage,n,*args):
                if n>=15:
                    times.append(perf_counter())
            try:
                render(p,demo(p,600000,30,1080),path,stop,lambda:bool(times))
            except InterruptedError:
                print('cancel ms',round((perf_counter()-times[0])*1000,2),'exists',path.exists(),flush=True)
            for seconds,h,heavy in [(30,1080,False),(60,1080,False),(30,720,False),(60,720,False),(30,1080,True)]:
                name = f'{seconds}-{h}-{heavy}'
                c = demo(p,600000,seconds,h,heavy)
                measure(p,c,Path(tmp)/(name+'.mp4'),name)

