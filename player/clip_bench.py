"""Run from workspace root. Never distribute recordings or local renders."""
from dataclasses import replace
import ctypes
import sys
from tempfile import TemporaryDirectory
from time import perf_counter as monotonic
from pathlib import Path
import av
from PySide6.QtWidgets import QApplication
from project import read,save,Source,fingerprint
from clips import create,signature
from clip_render import render


def sample():
    folder = Path('example')
    p = read(folder/'チーム練習.apexcoach')
    p = replace(p,sources=tuple(replace(s,path=str((folder/s.relative).resolve())) for s in p.sources))
    c,_ = create(p,p.marks[-1])
    c.update(end=5500,height=720,rates=[dict(start=3500,end=4500,rate=.5)])
    assert c['ink']
    return replace(p,clips=(c,)),c


def real():
    p,c = sample()
    sources = []
    for v in 'ABC':
        path = Path(f'recordings/Player_{v}.mp4').resolve()
        with av.open(str(path)) as file:
            s = file.streams.video[0]
            sources.append(Source(v,v,str(path),int(s.duration*s.time_base*1000),*fingerprint(path)))
    p = replace(p,sources=tuple(sources),matches=(),skips=(),offsets=(0,0,0))
    c.update(match='base',start=600000,end=605500,holds=[dict(at=603000,length=c['holds'][0]['length'])],
             rates=[dict(start=603500,end=604500,rate=.5)])
    return p,c


def measure(p,c,path):
    c['signature'] = signature(p,c)
    start = monotonic()
    frames,samples = render(p,c,path)
    elapsed = monotonic()-start
    counters = (ctypes.c_size_t*12)()
    counters[0] = ctypes.sizeof(counters)
    assert ctypes.windll.psapi.GetProcessMemoryInfo(ctypes.c_void_p(-1),ctypes.byref(counters),ctypes.sizeof(counters))
    with av.open(str(path)) as f:
        print(c['view'],c['height'],frames,samples,f.duration,'us',round(elapsed,3),'sec',
              round(frames/elapsed,2),'fps',counters[1]//1048576,'peak MiB',path.stat().st_size,'bytes',flush=True)


if __name__=='__main__':
    app = QApplication([])
    if 'sample' in sys.argv:
        p,c = sample()
        measure(p,c,Path('example/解説.mp4'))
        save(p,Path('example/解説.apexcoach'),True)
    else:
        p,c = real()
        with TemporaryDirectory() as directory:
            path = Path(directory)/'試験 動画.mp4'
            if 'real' in sys.argv:
                for v,h in zip('ABC',(480,720,1080)):
                    c.update(view=v,height=h)
                    measure(p,c,path.with_name(v+'.mp4'))
            else:
                h,seconds = map(int,sys.argv[1:3])
                c.update(view='C',height=h,end=600000+seconds*1000-c['holds'][0]['length']-1000)
                c['signature'] = signature(p,c)
                stopped = []
                def cancel(stage,n,total,elapsed):
                    if n>=15:
                        stopped.append(monotonic())
                try:
                    render(p,c,path,cancel,lambda:bool(stopped))
                except InterruptedError:
                    print('cancel ms',round((monotonic()-stopped[0])*1000,2),path.exists(),flush=True)
                measure(p,c,path)
