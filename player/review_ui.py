from copy import deepcopy
from math import ceil
from time import monotonic
from PySide6.QtWidgets import (QDialog,QVBoxLayout,QLabel,QSlider,QComboBox,QListWidget,QSizePolicy,
                               QAbstractItemView,QMessageBox)
from PySide6.QtCore import Qt,QTimer,QUrl
from PySide6.QtGui import QPixmap
from PySide6.QtMultimedia import QMediaPlayer,QAudioOutput
from clip_render import Readers,audio_view
from project import clock_text,check
from library7 import touch,revision,state
from sequence import uid
from clips import reading
from review7 import Program,card,card_text,review,card_image
from studio7 import row,btn,edit,ask,yes,add_row,people,matches,combo,selected,run


class Preview(QDialog):
    def __init__(self,w,plan):
        super().__init__(w)
        self.plan = plan
        self.readers = Readers(plan.p)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.player = QMediaPlayer(self)
        self.player.setAudioOutput(QAudioOutput(self.player))
        self.view = None
        root = QVBoxLayout(self)
        self.screen = QLabel()
        self.screen.setAlignment(Qt.AlignCenter)
        self.screen.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Ignored)
        root.addWidget(self.screen,1)
        self.title = QLabel()
        self.title.setTextFormat(Qt.PlainText)
        root.addWidget(self.title)
        self.slider = QSlider(Qt.Horizontal)
        self.slider.setRange(0,ceil(plan.end)-1)
        self.slider.sliderPressed.connect(self.stop)
        self.slider.valueChanged.connect(self.seek)
        root.addWidget(self.slider)
        bar = row(root)
        btn(bar,'前へ',lambda:self.jump(self.pick.currentIndex()-1))
        btn(bar,'再生 / 一時停止',self.toggle)
        btn(bar,'次へ',lambda:self.jump(self.pick.currentIndex()+1))
        self.pick = combo(bar,[f'{i+1}  {p.name}' for i,p in enumerate(plan.parts)])
        self.pick.activated.connect(self.jump)
        self.resize(900,560)
        self.seek(0)

    def stop(self):
        self.timer.stop()
        self.player.pause()

    def jump(self,index):
        self.stop()
        self.seek(ceil(self.plan.starts[max(0,min(len(self.plan.starts)-1,index))]))

    def toggle(self):
        if self.timer.isActive():
            self.stop()
        else:
            self.base = monotonic()-(0 if self.t>=self.slider.maximum() else self.t/1000)
            self.timer.start(16)

    def tick(self):
        t = round((monotonic()-self.base)*1000)
        if t>=self.plan.end:
            self.stop()
        self.seek(min(t,self.slider.maximum()))

    def seek(self,t):
        self.t = t
        self.slider.blockSignals(True)
        self.slider.setValue(t)
        self.slider.blockSignals(False)
        self.pick.setCurrentIndex(self.plan.index(t))
        part,local,s = self.plan.at(t)
        self.title.setText(f'{part.name}    {clock_text(t)} / {clock_text(round(self.plan.end))}')
        try:
            img = self.plan.image(self.readers,t)
            self.screen.setPixmap(QPixmap.fromImage(img).scaled(self.screen.size(),Qt.KeepAspectRatio,Qt.SmoothTransformation))
            c = part.clip
            if self.timer.isActive() and c and c['audio'] and s.rate and (s.rate==1 or c.get('pitch')):
                v = audio_view(c,s.view)
                if v!=self.view:
                    self.player.stop()
                    self.player.setSource(QUrl.fromLocalFile(self.readers.paths[v]))
                    self.view = v
                self.player.audioOutput().setVolume(c['volume']/100)
                rate = s.segment.rates(s.common)['ABC'.index(v)] if hasattr(s.segment,'rates') else 1
                self.player.setPlaybackRate(float(s.rate)*rate)
                pts = s.pts(local,v)
                if not self.player.isPlaying() or abs(self.player.position()-pts)>120:
                    self.player.setPosition(pts)
                    self.player.play()
            else:
                self.player.pause()
        except Exception as exc:
            self.stop()
            self.screen.clear()
            self.title.setText(str(exc))

    def resizeEvent(self,event):
        super().resizeEvent(event)
        if hasattr(self,'t'):
            self.seek(self.t)

    def done(self,result):
        self.stop()
        self.player.setSource(QUrl())
        self.readers.close()
        super().done(result)


class Reviews:
    def __init__(self,w,page):
        self.w = w
        self.page = page.parentWidget()
        self.items = w.lib['reviews']
        bar = row(page)
        self.pick = combo(bar,[],self.show)
        btn(bar,'新規',lambda:self.create([]))
        btn(bar,'構成情報',self.info)
        btn(bar,'構成複製',self.copy)
        btn(bar,'構成削除',self.remove)
        page.addWidget(QLabel('開始時刻　　　　長さ　　　　　　内容　　（ドラッグで順序変更）'))
        self.list = QListWidget()
        self.list.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.list.setDragDropMode(QAbstractItemView.InternalMove)
        self.list.model().rowsMoved.connect(lambda *args:QTimer.singleShot(0,self.reorder))
        self.list.itemDoubleClicked.connect(lambda:run(w,self.edit_card))
        page.addWidget(self.list,1)
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        self.summary.setTextFormat(Qt.PlainText)
        page.addWidget(self.summary)
        bar = row(page)
        for k in ('タイトル','区切り','まとめ'):
            btn(bar,k+'追加',lambda k=k:self.edit_card(k))
        btn(bar,'画面編集',self.edit_card)
        btn(bar,'配置複製',self.repeat)
        btn(bar,'除外',self.exclude)
        self.actions = row(page)
        btn(self.actions,'クリップ選択へ',lambda:w.tabs.setCurrentIndex(0))
        btn(self.actions,'全体プレビュー',self.preview)
        btn(w.actions,'選択を構成へ追加',self.append)
        btn(w.actions,'絞込結果で構成案',lambda:self.create(w.filtered(),True))
        self.reload()

    def reload(self,index=0):
        self.pick.blockSignals(True)
        self.pick.clear()
        self.pick.addItems([r['name'] for r in self.items])
        self.pick.setCurrentIndex(min(max(0,index),len(self.items)-1))
        self.pick.blockSignals(False)
        self.show()

    def current(self):
        check(self.items,'振り返りを新規作成してください')
        return self.items[self.pick.currentIndex()]

    def show(self):
        self.list.clear()
        self.summary.clear()
        if not self.items:
            return
        p = self.w.w.snapshot()
        r = self.current()
        try:
            plan = Program(p,r)
            for j,x in enumerate(plan.parts):
                add_row(self.list,f'{clock_text(round(x.start))}   {clock_text(round(x.end-x.start))}   {x.name}',j)
            n = sum(x.clip is not None for x in plan.parts)
            mb = float(plan.end)/1000*({480:2,720:5,1080:10}[plan.height])/8
            self.summary.setText(f"{state(p,r)}　{n} クリップ　合計 {clock_text(round(plan.end))}　概算 {mb:.1f} MB（画質設定で変動）")
        except Exception as exc:
            lookup = {c['id']:c['name'] for c in p.clips}
            for i,x in enumerate(r['items']):
                add_row(self.list,x.get('title') or lookup.get(x.get('clip'),'⚠ 参照なし'),i)
            self.summary.setText('要確認  '+str(exc))

    def changed(self):
        touch(self.current())
        self.w.changed()
        self.reload(self.pick.currentIndex())

    def reorder(self):
        if self.items:
            r = self.current()
            r['items'] = [r['items'][self.list.item(n).data(Qt.UserRole)] for n in range(self.list.count())]
            self.changed()

    def create(self,clips,auto=False):
        w = self.w
        check(clips or not auto,'条件に一致するクリップがありません。対象・試合・タグを確認してください')
        target = ['', 'A','B','C','team',''][w.person.currentIndex()] if auto else ''
        match = ['',*matches(w.w.snapshot())][w.match.currentIndex()] if auto else ''
        name = ask(w,'構成案を作成' if auto else '振り返り新規作成',people(w.w.snapshot()).get(target,'')+' 振り返り')
        if name:
            self.items.append(review(name,clips,[target] if target else [],match))
            self.reload(len(self.items)-1)
            w.changed()
            w.tabs.setCurrentWidget(self.page)

    def append(self):
        rows = self.w.chosen()
        if not self.items:
            return self.create(rows)
        r = self.current()
        if yes(self.w,'「'+r['name']+'」に選択したクリップを追加しますか？'):
            r['items'].extend(dict(clip=c['id']) for c in rows)
            self.changed()
            self.w.tabs.setCurrentWidget(self.page)

    def info(self):
        r,p = self.current(),self.w.w.snapshot()
        names = matches(p)
        options = {'':'指定なし',**{i:f'{j+1}  {s}' for j,(i,s) in enumerate(names.items())}}
        res = edit(self.w,'構成情報',[('name','動画名',r['name']),('description','説明',r['description'],'text'),
            ('match','対象試合',options.get(r['match'],'指定なし'),list(options.values())),
            *((v,name,v in r['targets']) for v,name in people(p).items()),
            *((k,label,r[k],'text') for k,label in [('good','良かった点'),('improve','改善点'),('goal','練習目標'),('extra','補足')])])
        if res:
            check(res['name'].strip(),'名前を入力してください')
            res['targets'] = [v for v in people(p) if res.pop(v)]
            res['match'] = next(k for k,v in options.items() if v==res['match'])
            r.update(res)
            self.changed()

    def copy(self):
        r = deepcopy(self.current())
        r.update(id=uid(),name=r['name']+' コピー')
        self.items.append(r)
        self.reload(len(self.items)-1)
        self.changed()

    def remove(self):
        r = self.current()
        if yes(self.w,r['name']+' の構成を削除しますか？ 元クリップと動画は残ります。'):
            self.items.remove(r)
            self.w.changed()
            self.reload()

    def exclude(self):
        r = self.current()
        for i in reversed(selected(self.list)):
            r['items'].pop(i)
        self.changed()

    def repeat(self):
        rows = self.current()['items']
        for i in reversed(selected(self.list)):
            rows.insert(i+1,deepcopy(rows[i]))
        self.changed()

    def edit_card(self,kind=None):
        r,p = self.current(),self.w.w.snapshot()
        rows = r['items']
        index = self.list.currentRow()
        by_id = {c['id']:c for c in p.clips}
        names = [by_id[x['clip']] for x in rows if x.get('clip') in by_id]
        if not kind:
            check(index>=0 and 'clip' not in rows[index],'編集するカードを選択してください')
            d = deepcopy(rows[index])
        else:
            target = by_id.get(rows[index].get('clip'),{}) if index>=0 else {}
            title = {'タイトル':r['name'],'まとめ':'まとめ','区切り':target.get('category') or target.get('name','次の場面')}[kind]
            body = {'まとめ':'\n'.join(v for v in (r['improve'],r['good'],r['goal']) if v),
                    'タイトル':r['description'],'区切り':''}[kind]
            d = card(kind,title,body)
            if kind=='タイトル':
                d.update(players='、'.join(people(p)[v] for v in r['targets']),match=matches(p).get(r['match'],''))
            if kind=='まとめ' and names:
                mode = edit(self.w,'まとめの取り込み',[('names','クリップ名',False),('notes','字幕・メモ',False)])
                if mode is None:
                    return
                for c in names:
                    if mode['names']:
                        d['body']+='\n'+c['name']
                    if mode['notes']:
                        texts = [s['text'] for s in c['subs']]
                        memo = next((m.memo for m in p.marks if m.id==c.get('bookmark')),None)
                        if memo and memo not in texts:
                            texts.insert(0,memo)
                        d['body']+='\n'+'\n'.join(texts)
            d['length'] = reading(card_text(d))
        res = edit(self.w,'画面編集・色は #rrggbb',[(k,label,d[k],*(['text'] if k=='body' else [])) for k,label in
            [('title','タイトル'),('subtitle','副題'),('players','対象'),('match','試合'),('date','日付'),('body','本文'),
             ('length','時間 ms（0で再計算）'),('background','背景色'),('color','文字色'),('size','サイズ'),('bar','残量バー')]])
        if res:
            d.update(res)
            d['length'] = d['length'] or reading(card_text(d))
            card_image(d,0,480)
            if kind:
                rows.insert(0 if kind=='タイトル' else index if index>=0 and kind=='区切り' else len(rows),d)
            else:
                rows[index] = d
            self.changed()

    def preview(self):
        check(not self.w.job,'キュー停止後にプレビューしてください')
        preview = Preview(self.w,Program(self.w.w.snapshot(),self.current()))
        preview.exec()
        preview.deleteLater()

