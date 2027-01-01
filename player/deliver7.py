"""Stream review frames and PCM to FFmpeg, verify locally, then publish."""
import os
import shutil
from pathlib import Path
import tempfile
from time import monotonic
from fractions import Fraction
import subprocess
import av
from clip_render import command,output_path,Readers
from project import check


class EnvironmentFailure(RuntimeError):
    pass


def encode(program,readers,work,pcm,out,poll,rate=0,passno=0,intermediate=None):
    h = program.height
    source = ['-f','rawvideo','-pix_fmt','bgra','-s',f'{854 if h==480 else h*16//9}x{h}',
              '-r',program.fps,'-i','-']
    if intermediate:
        source = ['-i',intermediate]
    config = program.config
    quality = ['-b:v',str(rate)] if rate else ['-crf',config['crf']]
    options = ['-pass',passno,'-passlogfile','stats'] if passno else []
    audio = [] if passno==1 else ['-f','s16le','-ar',48000,'-ac',2,'-i',pcm,'-c:a','aac','-b:a',str(config['aac'])+'k']
    dest = ['-an','-f','null','-'] if passno==1 else ['-movflags','+faststart',out]
    args = command('-y',*source,*audio,'-c:v','libx264','-preset','veryfast',*quality,
                   '-pix_fmt','yuv420p',*options,*dest)
    label = '生成中'+(f' {passno}/2' if passno else '')
    poll(label,0)
    with open(work/'encoder.log','wb') as log,subprocess.Popen(args,stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,stderr=log,cwd=work,creationflags=subprocess.CREATE_NO_WINDOW) as proc:
        try:
            if not intermediate:
                for n in range(program.total):
                    poll(label,n)
                    img = program.image(readers,Fraction(n*1000,program.fps))
                    proc.stdin.write(img.constBits())
            proc.stdin.close()
            while proc.poll() is None:
                poll(label,program.total)
                try:
                    proc.wait(.05)
                except subprocess.TimeoutExpired:
                    pass
        except BrokenPipeError:
            proc.wait()
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
    if proc.returncode:
        reason = (work/'encoder.log').read_text('utf8',errors='replace')[-500:]
        raise EnvironmentFailure('FFmpeg エラー。空き容量と実行環境を確認してください '+reason)


def verify(program,path,poll):
    n = samples = 0
    with av.open(str(path)) as movie:
        stream = movie.streams.video[0]
        check(stream.codec_context.name=='h264' and stream.codec_context.format.name=='yuv420p'
              and movie.streams.audio[0].codec_context.name=='aac','コーデック異常')
        priming = None
        for packet in movie.demux():
            if packet.stream.type=='audio' and priming is None:
                priming = packet.pts
            for f in packet.decode():
                if isinstance(f,av.VideoFrame):
                    n += 1
                    poll('検証中',n)
                else:
                    samples += f.samples
        check(n==program.total and abs(movie.duration/1000-program.end)<=1000/program.fps+1,'動画長異常')
        check(abs(samples-round(program.end*48))<=1024,'音声長異常')
    return dict(frames=n,samples=samples,priming=priming,bytes=path.stat().st_size)


def produce(program,destination,progress=lambda *args:None,cancel=lambda:False,overwrite=False,keep=False):
    limit_rate(program)
    dest = output_path(destination)
    check(dest.suffix.lower()=='.mp4','MP4を指定してください')
    check(overwrite or not dest.exists(),'同名ファイルがあります')
    check(all(dest.resolve()!=Path(s.path).resolve() for s in program.p.sources),'素材を保護しました')
    started = monotonic()
    def poll(label='事前検査中',n=0):
        if cancel():
            raise InterruptedError('キャンセル')
        progress(label,n,program.total,monotonic()-started)
    poll()
    dest.parent.mkdir(parents=True,exist_ok=True)
    if shutil.disk_usage(dest.parent).free<estimate(program):
        raise EnvironmentFailure('空き容量不足。出力先を変更してください')
    with tempfile.TemporaryDirectory(dir=dest.parent,prefix='.apex-') as tmp:
        work = Path(tmp)
        out,pcm = work/'render.mp4',work/'game.pcm'
        readers = Readers(program.p)
        try:
            program.preflight(readers,poll)
            program.pcm(readers,pcm,lambda:poll('音声生成中'))
            try:
                result = passes(program,readers,work,pcm,out,poll)
            except OverLimit as exc:
                if keep:
                    alt = dest.with_name(dest.stem+'-容量超過-'+work.name[-8:]+'.mp4')
                    os.rename(out,alt)
                    raise OverLimit(str(exc)+' 保存先 '+str(alt)) from exc
                raise
        finally:
            readers.close()
        poll('検証中',program.total)
        if overwrite:
            os.replace(out,dest)
        elif os.name=='nt':
            os.rename(out,dest)
        else:
            os.link(out,dest)
        return result



class OverLimit(ValueError):
    pass


ADVICE = '解像度・fps・音声ビットレートを下げる、目標容量を増やす、構成を分ける、または高画質で動画サービスを利用してください。'


def limit_rate(program):
    c = program.config
    check(c['unit'] in ('MB','MiB') and 0<=c['limit']<=100000,'目標容量が不正です')
    check(c['aac'] in (64,96,128,160,192,256) and 0<=c['crf']<=51,'音声・画質を確認してください')
    size = int(c['limit']*(1000000 if c['unit']=='MB' else 1048576))
    if not size:
        return 0,0,''
    rate = int(size*8*.95*program.fps/program.total)-c['aac']*1000
    factor = program.height**2*16/9*program.fps
    check(rate>=max(150000,factor*.006),'容量が小さすぎます。'+ADVICE)
    warning = f'映像 {rate//1000} kbps。細線・文字が不鮮明になる可能性があります。'+ADVICE if rate<factor*.04 else ''
    return size,rate,warning


def estimate(program):
    size,_,_ = limit_rate(program)
    return 8_000_000+int(program.end*200)+(size or int(program.end*3000))


def passes(program,readers,work,pcm,out,poll):
    target,rate,_ = limit_rate(program)
    times = []
    for attempt in range(3):
        for n in ((1,2) if target else (0,)):
            start = monotonic()
            encode(program,readers,work,pcm,out,poll,rate,n)
            times.append(round(monotonic()-start,3))
        info = verify(program,out,poll)
        if not target or info['bytes']<=target:
            return dict(info,attempts=attempt,rate=rate,passes=times)
        rate = int(rate*target/info['bytes']*.93)
        if rate<150000:
            break
    raise OverLimit(f"容量超過 {info['bytes']} / {target} bytes。"+ADVICE)

