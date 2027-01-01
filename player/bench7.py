"""Phase 7 delivery benchmarks. Test output lives only in a temporary folder."""
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from unittest.mock import patch
from fractions import Fraction
import subprocess
import sys
import os
import av
from PySide6.QtWidgets import QApplication
from memory7 import resources
from phase6_bench import rss,real,demo
from test_multiview import project
from project import Source,fingerprint,save,read
from sequence import shot
from clips import signature
from library7 import CONFIG,duplicate
from review7 import Program,review,card
from deliver7 import produce,encode,limit_rate,verify
from clip_render import command,Readers
from queue7 import enqueue,run_job,restore


class Meter:
    def __init__(self,root):
        self.root = root
        self.peak = [0]*4
        self.process = None
        self.last = 0

    def __enter__(self):
        original = subprocess.Popen
        def start(*a,**kw):
            self.process = original(*a,**kw)
            return self.process
        self.patch = patch('subprocess.Popen',start)
        self.patch.start()
        self.begin = perf_counter()
        return self

    def poll(self,*args):
        now = perf_counter()
        if now-self.last<.1:
            return
        self.last = now
        own = rss(-1)
        child = rss(int(self.process._handle)) if self.process and self.process.poll() is None else 0
        size = sum(f.stat().st_size for d in self.root.rglob('.apex-*') for f in d.rglob('*') if f.is_file())
        self.peak = [max(a,b) for a,b in zip(self.peak,[own,child,own+child,size])]

    def __exit__(self,*args):
        self.patch.stop()
        self.patch = None
        self.elapsed = round(perf_counter()-self.begin,3)
        self.running = int(self.process is not None and self.process.poll() is None)
        self.process = None
        self.stats = [round(v/1048576,2) for v in self.peak]+[*resources(),self.running]


def fixture(root):
    # Repeat a moving FFmpeg video test pattern with the existing synthetic audio.
    file = root/'pattern.mp4'
    subprocess.run(command('-f','lavfi','-i','testsrc2=duration=15:size=1280x720:rate=30',
                   '-i','example/team/A.mp4','-map','0:v','-map','1:a','-t',15,
                   '-c:v','libx264','-preset','veryfast','-crf',14,'-c:a','copy',file),check=True)
    p = project()
    sources = tuple(Source(v,v,str(file),15000,*fingerprint(file)) for v in 'ABC')
    p = replace(p,sources=sources,offsets=(0,0,0),matches=(),skips=(),notes={},state=dict(p.state,t=0))
    c = demo(p,0,15)
    c.update(shots=[shot('A',0,15000)],ink=[],subs=[],lasers=[],zooms=[],name='動き')
    still = duplicate(c)
    still.update(shots=[shot('A',0,1000),shot('A',1000,1000,0,14000)],name='静止')
    return replace(p,clips=(c,still))


def run_size(root):
    p = fixture(root)
    print('pattern seconds limitMB bytes cap_bps measured_video_bps measured_audio_bps python child combined tempMiB threads handles running seconds passes retries result warning',flush=True)
    for c in p.clips:
        for seconds,mb in [(30,10),(60,10),(60,25),(180,25),(180,50),(300,100)]:
            r = review('試験',[c]*(seconds//15))
            plan = Program(p,r,dict(CONFIG,height=720,fps=30,limit=mb))
            path = root/'test.mp4'
            size,rate,warn = limit_rate(plan)
            try:
                with Meter(root) as meter:
                    info = produce(plan,path,meter.poll)
                with av.open(str(path)) as f:
                    video,audio = [s.codec_context.bit_rate for s in (f.streams.video[0],f.streams.audio[0])]
                print('moving' if c is p.clips[0] else 'still',seconds,mb,path.stat().st_size,
                      info['rate'],video,audio,*meter.stats,meter.elapsed,info['passes'],info['attempts'],
                      path.stat().st_size<=size,bool(warn),flush=True)
                path.unlink()
            except Exception as exc:
                print('failed',seconds,mb,str(exc),flush=True)
                raise


def run_perf(root):
    p = real()
    print('technical test: local matched project offsets',flush=True)
    a,b = demo(p,600000,30,1080),demo(p,690000,30,1080)
    a.update(name='A',targets=['A'])
    b.update(name='チーム',targets=['team'])
    p = replace(p,clips=(a,b))
    print('seconds height limitMB wall_s fps python child combined scratchMiB threads handles running verification',flush=True)
    start = perf_counter()
    for secs,h,limit in [(60,1080,0),(60,720,0),(180,720,0),(300,720,0),(60,720,25)]:
        r = review('A向け',[a,b]*(secs//60),['A'])
        p.library['reviews'] = [r]
        cfg = dict(CONFIG,height=h,limit=limit)
        job = enqueue(p,r,root,cfg)
        with Meter(root) as meter:
            run_job(p,job,meter.poll)
        assert job['status']=='完了' and not job['error'],job
        result = job['result']
        print(secs,h,limit,meter.elapsed,round(result['frames']/meter.elapsed,2),*meter.stats,result,flush=True)
    print('batch seconds',round(perf_counter()-start,3),flush=True)
    # Verify game audio on both sides of the frozen frames without retaining it.
    from array import array
    for out in sorted(root.glob('reviews/*.mp4')):
        levels = [0.0]*4
        with av.open(str(out)) as movie:
            for f in movie.decode(audio=0):
                if f.time>12:
                    break
                for index,(a0,b0) in enumerate(((.1,1.4),(1.6,2.9),(3.2,8.8),(9.1,10.9))):
                    if a0<f.time<b0:
                        samples = array('f',bytes(f.planes[0])[:4*f.samples])
                        levels[index] = max(levels[index],max(map(abs,samples)))
        print('audio A B hold C',levels,flush=True)
        assert min(levels[0],levels[1],levels[3])>0 and levels[2]<.0001


def compare(root):
    p = project()
    c = p.clips[0]
    plan = Program(p,c,dict(CONFIG,height=720,fps=30,limit=10))
    with Meter(root) as meter:
        info = produce(plan,root/'direct.mp4',meter.poll)
    print('direct',meter.elapsed,meter.stats,info,flush=True)
    work = root/'.apex-bench'
    work.mkdir()
    path = work/'lossless.mkv'
    out,pcm = work/'test.mp4',work/'audio.raw'
    readers = Readers(p)
    try:
        with Meter(root) as meter:
            plan.preflight(readers,lambda:None)
            plan.pcm(readers,pcm,lambda:None)
            args = command('-f','rawvideo','-pix_fmt','bgra','-s','1280x720','-r',30,'-i','-','-c:v','ffv1',path)
            with subprocess.Popen(args,stdin=subprocess.PIPE,creationflags=subprocess.CREATE_NO_WINDOW) as proc:
                for i in range(plan.total):
                    image = plan.image(readers,Fraction(i*1000,30))
                    proc.stdin.write(image.constBits())
                    meter.poll()
                proc.stdin.close()
                assert proc.wait()==0
            for n in [1,2]:
                encode(plan,readers,work,pcm,out,meter.poll,info['rate'],n,path)
            result = verify(plan,out,meter.poll)
        print('ffv1',meter.elapsed,meter.stats,result,'extra bytes',path.stat().st_size,flush=True)
    finally:
        readers.close()


if __name__=='__main__':
    app = QApplication(sys.argv)
    with TemporaryDirectory() as tmp:
        {'size':run_size,'perf':run_perf,'compare':compare}[sys.argv[1]](Path(tmp))

