"""Build local, editable text only. Do not infer advice or publish."""
from pathlib import Path
import re
import json
from project import clock_text,check,atomic,timestamp
from library7 import revision,digest

PRIVATE = re.compile(r'(?i)(?:https?://|file:/+|[a-z]:[\\/]|\\\\|/(?:users|home|mnt)/)[^\r\n]*')


def safe(s):
    return PRIVATE.sub('［非公開情報を省略］',str(s))


def clean(s):
    s = re.sub(r'[<>:"/\\|?*\x00-\x1f]','_',safe(s)).strip('. ')[:100].rstrip('. ') or '動画'
    return '_'+s if re.match(r'(?i)^(con|prn|aux|nul|com[1-9¹²³]|lpt[1-9¹²³])\s*(\.|$)',s) else s


def names(p,targets):
    labels = {s.view:s.name for s in p.sources}
    labels['team']='チーム全体'
    return '、'.join(labels[v] for v in targets) or '未設定'


def chapter_time(ms):
    s = int(ms//1000)
    return (f'{s//3600:02}:' if s>=3600 else '')+f'{s//60%60:02}:{s%60:02}'


def chapters(plan):
    times = [int(t//1000) for t in plan.starts]+[int(plan.end//1000)]
    warn = []
    if times[0]!=0 or len(times)<4 or any(b-a<10 for a,b in zip(times,times[1:])):
        warn.append('チャプターは00:00開始、3項目以上、昇順・各10秒以上が目安です')
    return '\n'.join(chapter_time(part.start)+' '+safe(part.name).replace('\n',' ') for part in plan.parts),warn


def documents(plan,url=''):
    p,r = plan.p,plan.obj
    chapter,warn = chapters(plan)
    matches = {m.id:m.name for m in p.matches}
    clips = [part for part in plan.parts if part.clip]
    games = [r.get('match')] if r.get('match') else list(dict.fromkeys(part.clip['match'] for part in clips))
    header = f"【{r['name']}】\n対象　{names(p,r.get('targets',[]))}\n試合　"+'、'.join(matches.get(i,'共通') for i in games)
    header += '\n長さ　'+clock_text(round(plan.end))
    topics = '\n'.join('・'+item.name for item in clips)
    notes = '\n\n'.join(title+'\n'+r[k] for k,title in
        [('good','良かった点'),('improve','改善点'),('goal','次回の練習目標'),('extra','補足')] if r.get(k))
    body = safe('\n\n'.join(x for x in (header,r.get('description'),'主な内容\n'+topics,'チャプター\n'+chapter,notes) if x))
    check(not url.strip() or re.fullmatch(r'https?://[^\s\\]+',url.strip(),re.I),'共有URLには http または https のリンクを入力してください')
    discord = body+'\n\n動画　'+(url.strip() or '添付動画')
    if len(discord)>1900:
        warn.append('Discord向け分割案　'+str((len(discord)+1899)//1900)+'通に分けてください（目安1900文字）')
    report = '# '+p.name+'\n\n'+header+'\n\n'+r.get('description','')+'\n'
    for part in clips:
        c = part.clip
        report += f"\n## {clock_text(round(part.start))}　{part.name}\n\n"
        report += ' / '.join([matches.get(c['match'],'共通'),names(p,c.get('targets',[])),c['category'],
                              ', '.join(c.get('tags',[])),c.get('level','中')])+'\n\n'
        memo = next((m.memo for m in p.marks if m.id==c['bookmark']),None)
        texts = [s['text'] for s in c['subs']]
        if memo and memo not in texts:
            texts.insert(0,memo)
        report += '\n\n'.join(texts)+'\n'
    report = safe(report+'\n'+notes)
    return {'Discord.txt':discord,'YouTubeチャプター.txt':chapter,'YouTube説明.txt':body,
            '振り返りレポート.md':report,'振り返りレポート.txt':report},warn


def manifest(plan,root,path,info):
    obj = plan.obj
    entries = [dict(id=s.clip['id'],revision=digest(s.clip),start_ms=round(s.start)) for s in plan.parts if s.clip]
    return dict(title=safe(obj['name']),targets=obj.get('targets',[]),clips=entries,
                revision=revision(plan.p,obj),created=timestamp(),duration_ms=round(plan.end),
                height=plan.height,fps=plan.fps,codecs=['H.264','AAC'],bytes=info['bytes'],
                file=path.relative_to(root).as_posix(),verified=True)


def write_package(plan,root,path,info):
    entry = manifest(plan,root,path,info)
    file = root/'manifest.json'
    history = []
    if file.exists():
        data = json.loads(file.read_text('utf8'))
        check(data.get('format')=='apexcoach-manifest-1','既存のmanifest.jsonを保護しました。別のセッションを選択してください')
        history = data['outputs']
    atomic(file,lambda f:json.dump(dict(format='apexcoach-manifest-1',outputs=history+[entry]),f,ensure_ascii=False,indent=2))
    folder = root/'share'/path.stem
    n = 1
    while folder.exists():
        n += 1
        folder = root/'share'/(path.stem+'-'+str(n))
    folder.mkdir(parents=True)
    docs,_ = documents(plan)
    for name,text in docs.items():
        with (folder/name).open('x',encoding='utf8') as f:
            f.write(text)

