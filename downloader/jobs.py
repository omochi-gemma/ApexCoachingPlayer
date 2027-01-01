import ctypes
import os
import re
import subprocess as sp
import sys
from dataclasses import dataclass
from pathlib import Path
from tempfile import mkdtemp
from urllib.parse import urlsplit, parse_qs

from PySide6.QtCore import QThread, Signal

APP = Path(__file__).resolve().parent
ROOT = APP.parent / 'recordings'
RUNTIME = APP.parent / '.runtime'
TOOLS = RUNTIME / 'tools'
BIN = TOOLS / 'Scripts'
FF = RUNTIME / 'ffmpeg-8.0.1-essentials_build/bin'
PY = str(TOOLS / 'python.exe')
ACTIVE = RUNTIME / 'active.txt'


def youtube(url):
    u = urlsplit(url)
    if u.scheme != 'https':
        raise ValueError('https の YouTube URL を入力してください')
    if u.hostname == 'youtu.be':
        key = u.path[1:]
    elif u.hostname in ('youtube.com','www.youtube.com','m.youtube.com','music.youtube.com'):
        key = (parse_qs(u.query).get('v',[''])[0] if u.path == '/watch'
               else re.sub(r'^/(live|shorts|embed)/','',u.path))
    else:
        raise ValueError('YouTube のみ対応しています')
    if not re.fullmatch('[a-zA-Z0-9_-]{11}',key):
        raise ValueError('動画IDを確認してください')
    return 'https://www.youtube.com/watch?v=' + key


def create(base, name):
    if not base.strip() or not name or name.endswith('.') or re.search(r'[<>:"/\\|?*\x00-\x1f]',name) or Path(name).is_reserved():
        raise ValueError('保存先・セッション名を確認してください')
    folder = Path(base).resolve() / name
    folder.mkdir(parents=True, exist_ok=False)
    (folder/'logs').mkdir()
    return folder


@dataclass
class Job:
    slot: str
    url: str
    folder: Path
    height: int
    fps: int
    full: bool
    work: Path = None
    duration: float = None
    state: str = '待機'


def command(j):
    v = f'bv[ext=mp4][vcodec^=avc1][height<={j.height}][width<=1920][fps<={j.fps}]'
    a = 'ba[ext=m4a][acodec^=mp4a]'
    fmt = f'{v}[protocol=https]+{a}[protocol=https]/{v}+{a}'
    return [PY,'-m','yt_dlp','--ignore-config','--no-playlist','--no-overwrites',
            '--continue','--part','--abort-on-unavailable-fragments','-N','1',
            '--retries','10','--fragment-retries','10','--retry-sleep','5',
            '--socket-timeout','30','--merge-output-format','mp4','--newline',
            '--progress','--progress-delta','1','--no-quiet','--no-colors','--no-simulate','--match-filter',
            '!is_live & !is_upcoming','--print','before_dl:INFO|%(duration)s|%(format_id)s|%(resolution)s|%(fps)s',
            '--progress-template','download:PROG|%(progress._percent_str)s|%(progress._speed_str)s|%(progress._eta_str)s|%(info.vcodec)s',
            '-f',fmt,'-o','work.%(ext)s',j.url]


def environment():
    env = os.environ.copy()
    env.update(PATH=os.pathsep.join([str(BIN),str(FF),env['PATH']]),
               PYTHONUTF8='1', PYTHONNOUSERSITE='1', PYTHONIOENCODING='utf-8', PYTHONPATH='')
    if ACTIVE.exists():
        name = ACTIVE.read_text(encoding='utf8').strip()
        if re.fullmatch(r'yt-[a-zA-Z0-9_-]+', name) and (ACTIVE.parent/name/'yt_dlp/__main__.py').is_file():
            env['PYTHONPATH'] = str(ACTIVE.parent/name)
    return env


kernel = ctypes.WinDLL('kernel32')
kernel.CreateJobObjectW.restype = ctypes.c_void_p


class Worker(QThread):
    status = Signal(str,str,int,str)
    log = Signal(str)
    version = Signal(str)

    def __init__(self, jobs=(), update=False):
        super().__init__()
        self.jobs, self.update = jobs, update

    def execute(self, args, cwd, line, env=None):
        flags = getattr(sp,'CREATE_NO_WINDOW',0)
        with sp.Popen(args, cwd=cwd, env=env or environment(), stdout=sp.PIPE,
                      stderr=sp.STDOUT, stdin=sp.DEVNULL, creationflags=flags,
                      text=True, encoding='utf8', errors='replace') as proc:
            # Watch independently of stdout, including stalled network reads.
            import threading
            done = threading.Event()
            group = ctypes.c_void_p(kernel.CreateJobObjectW(None,None))
            assigned = group and kernel.AssignProcessToJobObject(group,ctypes.c_void_p(int(proc._handle)))
            def watch():
                while not done.wait(.2):
                    if self.isInterruptionRequested() and proc.poll() is None:
                        if not assigned or not kernel.TerminateJobObject(group,1):
                            proc.kill()
                        return
            thread = threading.Thread(target=watch)
            thread.start()
            try:
                for raw in proc.stdout:
                    line(raw.rstrip())
                code = proc.wait()
            finally:
                done.set()
                thread.join()
                if group:
                    kernel.CloseHandle(group)
            if self.isInterruptionRequested():
                raise InterruptedError()
            if code:
                raise RuntimeError(f'終了コード {code}。詳細ログを確認してください')

    def tools(self):
        env = environment()
        if self.update:
            dest = Path(mkdtemp(prefix='yt-',dir=ACTIVE.parent))
            self.execute([PY,'-I','-m','pip','--isolated','install','--target',str(dest),'-U','yt-dlp[default]'],
                         APP,self.log.emit)
            env['PYTHONPATH'] = str(dest)
        result = []
        self.execute([PY,'-m','yt_dlp','--version'],APP,result.append,env)
        if self.update:
            temp = dest/'active.tmp'
            temp.write_text(dest.name)
            temp.replace(ACTIVE)
        self.version.emit(result[-1])

    def run(self):
        if not self.jobs:
            try:
                self.tools()
            except Exception as e:
                self.log.emit('ツール確認・更新失敗 '+str(e))
            return
        for j in self.jobs:
            if self.isInterruptionRequested():
                break
            try:
                self.process(j)
                j.state = '検証完了' if j.full else '簡易検証完了（全編未検査）'
                self.status.emit(j.slot,j.state,100,'')
            except InterruptedError:
                j.state = '中断'
                self.status.emit(j.slot,j.state,-1,'')
                break
            except Exception as e:
                j.state = '失敗'
                self.log.emit(f'{j.slot} 失敗 {e}')
                self.status.emit(j.slot,j.state,0,str(e))

    def process(self,j):
        target = j.folder/f'Player_{j.slot}.mp4'
        if target.exists():
            raise FileExistsError(target)
        if j.work is None or j.state == '失敗':
            j.work = Path(mkdtemp(prefix=j.slot+'-', dir=j.folder/'logs'))
            j.duration = None
        j.state = '処理中'
        video = j.work/'work.mp4'
        seconds = j.duration
        issue = ''
        with (j.work/'run.log').open('a',encoding='utf8',buffering=1) as out:
            def line(msg):
                nonlocal seconds, issue
                print(msg,file=out)
                if msg.startswith('PROG|'):
                    _, percent, speed, eta, codec = msg.split('|')
                    audio = codec == 'none'
                    value = float(percent.strip().rstrip('%')) if '%' in percent and 'Unknown' not in percent else 0
                    self.status.emit(j.slot,'音声取得' if audio else '映像取得',
                                     min(98,int(value*.5)+50*audio),f'{speed}  残り {eta}')
                    return
                self.log.emit(j.slot+' '+msg)
                if msg.startswith('INFO|'):
                    seconds = float(msg.split('|')[1])
                if '[Merger]' in msg:
                    self.status.emit(j.slot,'結合中',99,'')
                if '全編デコード中' in msg:
                    self.status.emit(j.slot,'取得済・全編デコード中',100,'')
                if re.search('sign in|login|private video|age.restricted|403 forbidden|not available in your country|members.only',msg,re.I):
                    issue = 'アクセス制限。ブラウザーで公開範囲・ログイン要否を確認してください'
                if re.search('skipping fragment|fragment .*not found|missing fragment',msg,re.I):
                    issue = 'フラグメント欠落の疑い'
            self.status.emit(j.slot,'形式確認中',0,'')
            try:
                if not seconds or not video.exists():
                    self.execute(command(j),j.work,line)
            except RuntimeError:
                if issue:
                    raise ValueError(issue)
                raise
            if issue or not seconds or not video.is_file():
                raise ValueError(issue or 'アーカイブの取得未完了')
            self.status.emit(j.slot,'取得済・時刻検証中',100,'')
            j.duration = seconds
            self.execute([sys.executable,'-u',str(APP/'verify.py'),str(video),
                          str(seconds),str(j.height),str(j.fps),str(int(j.full))],j.work,line)
            if self.isInterruptionRequested():
                raise InterruptedError()
            # Same volume, fails if destination already exists on Windows.
            video.rename(target)

