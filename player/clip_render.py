"""Local, sequential MP4 export. Only the editor and export worker use this module."""
from fractions import Fraction
from math import ceil
from pathlib import Path
import os
import subprocess
import tempfile
from time import monotonic
import av
import imageio_ffmpeg
from PySide6.QtGui import QImage,QPainter,QColor,QFont,QFontMetrics
from PySide6.QtCore import QRect,Qt
from effects import camera,paint_scene,laser,rich
from clips import active,validate_output,check


class Reader:
    def __init__(self,path):
        self.file = av.open(str(path))
        self.stream = self.file.streams.video[0]
        self.origin = (self.stream.start_time or 0)*self.stream.time_base
        self.frame = self.future = None
        self.last = None

    def get(self,t):
        v = self.stream
        if self.last is None or t<self.last or t-self.last>1000:
            self.file.seek(int((self.origin+Fraction(max(0,t-100),1000))/v.time_base),stream=v)
            self.frames = self.file.decode(v)
            self.frame = self.future = None
        self.last = t
        while True:
            if self.future is None:
                self.future = next(self.frames,None)
            if self.future is None or self.ms(self.future)>t:
                break
            self.frame,self.future = self.future,None
        check(self.frame is not None and t-self.ms(self.frame)<=50,f'映像欠落 {t} ms')
        return self.frame

    def ms(self,f):
        return round((f.pts*f.time_base-self.origin)*1000)


class Readers:
    def __init__(self,p):
        self.paths = {s.view:s.path for s in p.sources}
        self.opened = {}

    def __getitem__(self,v):
        if v not in self.opened:
            self.opened[v] = Reader(self.paths[v])
        return self.opened[v]

    def close(self):
        for r in self.opened.values():
            r.file.close()
        self.opened.clear()


def audio_view(c,view):
    mode = c.get('sound','追従')
    return view if mode=='追従' else mode


def subtitle(q,s,t,box,h):
    scale = h/1080
    margin = max(3,round(12*scale))
    flags = Qt.TextWrapAnywhere.value | Qt.AlignVCenter.value | {
        '中央':Qt.AlignHCenter,'左':Qt.AlignLeft,'右':Qt.AlignRight}[s['align']].value
    area = box.adjusted(margin,margin,-margin,-margin)
    font = QFont(s.get('font','Yu Gothic UI'))
    font.setBold(True)
    for size in range(round(s['size']*scale),1,-1):
        font.setPixelSize(size)
        bounds = QFontMetrics(font).boundingRect(area,flags,s['text'])
        if area.contains(bounds):
            break
    else:
        raise ValueError('字幕が長すぎます。分割してください')
    q.setFont(font)
    bg = QColor(s['background'])
    bg.setAlphaF(s['opacity']/100)
    q.fillRect(box,bg)
    if s.get('styles'):
        rich(q,s,area,scale)
    elif s['outline']:
        q.setPen(Qt.black)
        d = max(1,round(scale*2))
        for x,y in ((d,0),(-d,0),(0,d),(0,-d)):
            q.drawText(area.translated(x,y),flags,s['text'])
    if not s.get('styles'):
        q.setPen(QColor(s['color']))
        q.drawText(area,flags,s['text'])
    if s['bar']:
        left = (s['end']-t)/(s['end']-s['start'])
        q.fillRect(box.x(),box.bottom()-margin//2,round(box.width()*left),
                   margin//2+1,QColor(s['tint']))


def compose(frame,c,t,view=None,layout=None):
    view = view or c['view']
    h = c['height']
    w = {480:854,720:1280,1080:1920}[h]
    image = QImage(w,h,QImage.Format_RGB32)
    image.fill(Qt.black)
    band = h//5
    outside = any(s['position']=='映像外' for s in c['subs'])
    video = QRect(0,0,w,h-band*outside)
    plane = frame.reformat(format='bgra',threads=2).planes[0]
    src = QImage(plane,frame.width,frame.height,plane.line_size,QImage.Format_RGB32)
    rect = QRect(src.rect())
    rect.setSize(rect.size().scaled(video.size(),Qt.KeepAspectRatio))
    rect.moveCenter(video.center())
    q = QPainter(image)
    try:
        q.setRenderHint(QPainter.SmoothPixmapTransform)
        q.setClipRect(rect)
        dest = camera(rect,c,t,view)
        if layout is not None:
            layout[:] = [rect,dest]
        q.drawImage(dest,src)
        q.setRenderHint(QPainter.Antialiasing)
        for scene in c['ink']:
            if scene['target']['view']==view and active(scene,t):
                paint_scene(q,scene,t,dest.getRect())
        for d in c.get('lasers',[]):
            if d['view']==view and active(d,t):
                laser(q,d,t,dest)
        q.setClipping(False)
        for pos,y in [('上部',0),('下部',video.height()-band),('映像外',video.height())]:
            group = [s for s in c['subs'] if s['position']==pos and active(s,t)]
            for i,s in enumerate(group):
                height = band//len(group)
                subtitle(q,s,t,QRect(0,y+i*height,w,height),h)
    finally:
        q.end()
    return image


def command(*args):
    return [imageio_ffmpeg.get_ffmpeg_exe(),'-nostdin','-loglevel','error',*map(str,args)]


def tempo(ratio):
    factors = []
    while ratio<.5:
        factors.append(.5)
        ratio *= 2
    while ratio>2:
        factors.append(2)
        ratio /= 2
    return ','.join(f'atempo={v:.10f}' for v in [*factors,ratio])


def soundtrack(readers,spans,c,target,poll):
    mix(readers,((s,c) for s in spans),target,poll)


def mix(readers,segments,target,poll):
    # Each cut ends at an absolute 48 kHz sample index, including silent spans.
    with open(target,'wb') as f:
        for s,c in segments:
            if c is None or not c['audio']:
                f.seek(round(s.end*48)*4)
                f.truncate()
                continue
            count = round(s.end*48)-round(s.out*48)
            v = audio_view(c,s.view)
            reader,path = readers[v],readers.paths[v]
            if s.rate and (s.rate==1 or c.get('pitch')) and count and reader.file.streams.audio:
                start = s.pts(s.out,v)
                length = s.pts(s.end,v)-start
                if length>0:
                    speed = tempo(float(length/(s.end-s.out)))
                    fade = min(144,count//3)
                    filters = (f'aresample=48000:async=1:first_pts=0,{speed},'
                               f'volume={c["volume"]/100},apad,atrim=end_sample={count}')
                    if fade:
                        filters += f',afade=t=in:ns={fade},afade=t=out:ss={count-fade}:ns={fade}'
                    args = command('-ss',float(reader.origin)+start/1000-(reader.file.start_time or 0)/1e6,
                                   '-t',length/1000,'-i',path,'-map','0:a:0','-af',filters,
                                   '-ac',2,'-ar',48000,'-f','s16le','-')
                    with subprocess.Popen(args,stdout=f,creationflags=subprocess.CREATE_NO_WINDOW) as proc:
                        try:
                            while proc.poll() is None:
                                poll()
                                try:
                                    proc.wait(.05)
                                except subprocess.TimeoutExpired:
                                    pass
                            check(proc.returncode==0 and f.tell()==round(s.end*48)*4,'ゲーム音声変換失敗')
                        finally:
                            if proc.poll() is None:
                                proc.kill()
            f.seek(round(s.end*48)*4)
            f.truncate()


def output_path(path):
    path = Path(os.path.abspath(path))
    if os.name=='nt' and not str(path).startswith('\\\\?\\'):
        name = str(path)
        if name.startswith('\\\\'):
            name = 'UNC\\'+name[2:]
        return Path('\\\\?\\'+name)
    return path


def render(p,c,dest,progress=lambda *args:None,cancel=lambda:False):
    dest = output_path(dest)
    check(dest.suffix.lower()=='.mp4' and not dest.exists(),'新しいMP4ファイル名を指定してください')
    spans = validate_output(p,c)
    fps,h = c['fps'],c['height']
    total = ceil(spans[-1].end*fps/1000)
    start = monotonic()
    done = 0
    stage = '音声'
    def poll():
        if cancel():
            raise InterruptedError('キャンセルしました')
        progress(stage,done,total,monotonic()-start)
    poll()
    dest.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as folder:
        temp = Path(folder)/'partial.mp4'
        pcm = Path(folder)/'game.pcm'
        readers = Readers(p)
        try:
            audio = []
            stage = '素材検査'
            for s in spans:
                poll()
                readers[s.view].get(s.pts(s.out))
                if s.end-s.out>1000:
                    readers[s.view].get(s.pts(s.end-1))
            stage = '音声'
            if c['audio'] and any(readers[audio_view(c,s.view)].file.streams.audio for s in spans):
                soundtrack(readers,spans,c,pcm,poll)
                audio = ['-f','s16le','-ar',48000,'-ac',2,'-i',pcm,'-c:a','aac']
            stage = '映像'
            args = command('-f','rawvideo','-pix_fmt','bgra','-s',f'{854 if h==480 else h*16//9}x{h}',
                           '-r',fps,'-i','-',*audio,'-c:v','libx264','-preset','veryfast',
                           '-crf',c['crf'],'-pix_fmt','yuv420p','-movflags','+faststart',temp)
            with subprocess.Popen(args,stdin=subprocess.PIPE,creationflags=subprocess.CREATE_NO_WINDOW) as proc:
                try:
                    for n in range(total):
                        poll()
                        t = Fraction(n*1000,fps)
                        span = next(s for s in spans if t<s.end)
                        image = compose(readers[span.view].get(span.pts(t)),c,t,span.view)
                        proc.stdin.write(image.constBits())
                        done += 1
                    proc.stdin.close()
                    while proc.poll() is None:
                        poll()
                        try:
                            proc.wait(.05)
                        except subprocess.TimeoutExpired:
                            pass
                    check(proc.returncode==0,'FFmpeg出力失敗')
                finally:
                    if proc.poll() is None:
                        proc.kill()
        finally:
            readers.close()
        stage = '全編検証'
        with av.open(str(temp)) as movie:
            frames = samples = 0
            for frame in movie.decode():
                poll()
                if isinstance(frame,av.VideoFrame):
                    frames += 1
                else:
                    samples += frame.samples
            check(frames==total and abs(movie.duration/1000-spans[-1].end)<=1000/fps+1,'動画長異常')
            check(not audio or abs(samples-round(spans[-1].end*48))<=1024,'音声長異常')
        poll()
        if os.name=='nt':
            os.rename(temp,dest)  # Windows refuses an existing destination.
        else:
            os.link(temp,dest)
        return frames,samples
