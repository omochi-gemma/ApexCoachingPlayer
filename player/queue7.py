"""Single-job execution, resumable metadata and collision handling."""
from copy import deepcopy
from pathlib import Path
from time import monotonic
import errno
import subprocess
import json
from PySide6.QtCore import QThread,Signal
from project import check,timestamp
from sequence import uid
from library7 import revision
from clip_render import output_path
from deliver7 import produce,EnvironmentFailure,limit_rate
from review7 import Program
from sharing7 import clean,write_package

ACTIVE = ('事前検査中','生成中','検証中')
RETRY = ('中断','失敗','キャンセル','スキップ')


def restore(jobs):
    for j in jobs:
        if j['status'] in ACTIVE:
            j.update(status='中断',stage='中断',error='前回は未完了。再試行してください')


def enqueue(p,obj,root,config,filename='',policy='連番',keep=False):
    plan = Program(p,obj,config)
    limit_rate(plan)
    return dict(id=uid(),ref=obj['id'],name=obj['name'],targets=list(obj.get('targets',[])),
                duration=round(plan.end),kind='reviews' if 'items' in obj else 'clips',
                root=str(root),file=clean(Path(filename).stem if filename else obj['name'])+'.mp4',
                config=deepcopy(config),policy=policy,status='待機中',error='',progress=0,elapsed=0,
                keep=keep,revision=revision(p,obj))


def lookup(p,job):
    obj = next((o for o in (*p.clips,*p.library.get('reviews',[])) if o['id']==job['ref']),None)
    check(obj,'参照先なし。構成またはクリップを確認してください')
    return obj


def next_path(job,approved=False):
    root = output_path(job['root'])
    check(job['kind'] in ('clips','reviews') and job['file'].endswith('.mp4'),'出力先が不正です')
    name = clean(job['file'][:-4])
    path = root/job['kind']/(name+'.mp4')
    if not path.exists():
        return root,path,False
    if job['policy']=='スキップ':
        return root,None,False
    if job['policy']=='上書き':
        check(approved,'上書き確認が必要です')
        return root,path,True
    n = 2
    while path.exists():
        path = root/job['kind']/f'{name} ({n}).mp4'
        n += 1
    return root,path,False


def run_job(p,job,notify=lambda:None,cancel=lambda:False,approved=False):
    started = monotonic()
    job.update(status='事前検査中',error='',progress=0,elapsed=0,eta=None)
    notify()
    last = -1
    def report(stage,n,total,elapsed):
        nonlocal last
        state = '検証中' if stage=='検証中' else '事前検査中' if stage=='事前検査中' else '生成中'
        if state!=job['status'] or stage!=job.get('stage') or elapsed-last>=.25:
            last = elapsed
            frac = n/total
            if '1/2' in stage:
                frac /= 2
            if '2/2' in stage:
                frac = .5+frac/2
            frac = (.95+frac*.05) if state=='検証中' else .95*frac
            job.update(status=state,stage=stage,elapsed=round(elapsed,1),progress=min(99,int(frac*100)),
                       eta=round(elapsed*(1-frac)/frac) if frac else None)
            notify()
    stop = False
    try:
        obj = lookup(p,job)
        check(revision(p,obj)==job['revision'],'登録後に変更されています。再試行で最新版を取り込んでください')
        root,path,overwrite = next_path(job,approved)
        if path is None:
            job.update(status='スキップ')
        else:
            plan = Program(p,obj,job['config'])
            manifest = root/'manifest.json'
            if manifest.exists():
                check(not manifest.is_symlink() and json.loads(manifest.read_text('utf8')).get('format')=='apexcoach-manifest-1',
                      'manifest.jsonが競合しています。別のセッションを選択してください')
            info = produce(plan,path,report,cancel,overwrite,job['keep'])
            job.update(result=info,path=str(Path(job['root'])/job['kind']/path.name),
                       status='完了',progress=100,finished=timestamp())
            try:
                write_package(plan,root,path,info)
            except Exception as exc:
                job['error'] = '動画検証済み。共有資料の保存失敗 '+str(exc)
                stop = True
    except InterruptedError:
        job.update(status='キャンセル')
    except Exception as exc:
        job.update(status='失敗',error=str(exc))
        stop = isinstance(exc,(EnvironmentFailure,PermissionError)) or getattr(exc,'errno',None) in (
            errno.ENOSPC,errno.EACCES,errno.EMFILE) or getattr(exc,'winerror',0) in (112,193)
        if (isinstance(exc,FileNotFoundError) and (not exc.filename or 'ffmpeg' in str(exc).lower())
                or isinstance(exc,RuntimeError) and 'ffmpeg' in str(exc).lower()):
            stop = True
    job.update(elapsed=round(monotonic()-started,2),stage=job['status'],eta=None)
    notify()
    return stop


class Worker(QThread):
    update = Signal(dict)

    def __init__(self,owner,p,item,approved):
        super().__init__(owner)
        self.p,self.item,self.approved = deepcopy(p),deepcopy(item),approved

    def run(self):
        self.halt = run_job(self.p,self.item,lambda:self.update.emit(deepcopy(self.item)),
                            self.isInterruptionRequested,self.approved)

