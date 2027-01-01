"""Modal clip editor. All writes back to the project replace a complete snapshot."""
import re
from copy import deepcopy
from pathlib import Path
from time import monotonic
from math import ceil
from PySide6.QtCore import QEvent,Qt,QRect,QTimer,QThread,Signal,QUrl
from PySide6.QtGui import QColor,QPainter,QPixmap
from PySide6.QtMultimedia import QMediaPlayer,QAudioOutput
from PySide6.QtWidgets import (QDialog,QWidget,QVBoxLayout,QHBoxLayout,QFormLayout,
    QComboBox,QCheckBox,QDoubleSpinBox,QSpinBox,QPushButton,QLineEdit,QPlainTextEdit,
    QLabel,QScrollArea,QTabWidget,QFileDialog,QMessageBox,QColorDialog,QInputDialog,QSizePolicy)
from sequence import (TRACKS,MODES,bind,prepare,resolve,split,shot,recalc,History,uid,locate,common,effects,ranges,check)
from clips import caption,reading,signature,timeline,validate_output,RATES
from clip_canvas import Canvas,TOOLS
from effects import apply_styles,styles
from PySide6.QtWidgets import QApplication,QTextEdit,QAbstractSpinBox
from PySide6.QtGui import QTextCharFormat,QFont
from clip_render import compose,Readers,render,output_path,audio_view


def button(row,title,fn):
    b = QPushButton(title)
    b.setAutoDefault(False)
    b.clicked.connect(lambda:fn())
    row.addWidget(b)
    return b


from clip_tracks import Tracks


class Export(QThread):
    status = Signal(str)

    def run(self):
        last = -1
        def report(stage,n,total,elapsed):
            nonlocal last
            if elapsed-last>.2:
                speed = n/max(.001,elapsed)
                last = elapsed
                eta = f'{(total-n)/speed:.1f}' if speed else '—'
                self.status.emit(f'{stage}  {n}/{total} ({100*n/total:.1f}%)  経過 {elapsed:.1f}s  残り約 {eta}s  {speed:.1f} fps')
        try:
            render(*self.args,report,self.isInterruptionRequested)
            self.result = '検証完了'
        except Exception as exc:
            self.result = str(exc)


class ClipEditor(QDialog):
    def __init__(self,w,p,c,fresh=False):
        super().__init__(w)
        prepare(p,c,fresh)
        self.errors = recalc(c)
        self.history = History(c)
        self.w,self.p,self.c = w,p,c
        self.setWindowTitle('解説クリップ  /  '+c['view']+'  '+c['category'])
        self.t,self.length,self.spans = 0,1,[]
        self.job = None
        if any(item["id"]==c["id"] for item in p.clips):
            self.saved = deepcopy(c)
        self.pages = {}
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.players = {}
        self.media = None
        self.readers = Readers(p)
        self.missing = set()
        self.override = None
        self.sound_view = None
        self.current_view = c['view']
        root = QVBoxLayout(self)
        top = QHBoxLayout()
        root.addLayout(top,1)
        self.stroke_index = 0
        self.screen = Canvas(self)
        for attr in ('color','pen_width','opacity'):
            if 'style' in c:
                setattr(self.screen,attr,c['style']['ink'][attr])
        self.screen.setMinimumSize(100,80)
        self.screen.setAlignment(Qt.AlignCenter)
        self.screen.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Ignored)
        top.addWidget(self.screen,3)
        self.tabs = QTabWidget()
        self.tabs.setStyleSheet('QTabBar::tab {padding: 5px 6px;}')
        top.addWidget(self.tabs,2)
        for k,title in [('video','映像'),('subs','字幕'),('shots','区間'),('ink','描画'),('zooms','拡大'),('lasers','光点'),('output','出力')]:
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            self.tabs.addTab(scroll,title)
            self.pages[k] = scroll
            self.rebuild(k,0)
        viewrow = QHBoxLayout()
        root.addLayout(viewrow)
        self.preview_view = QComboBox()
        self.preview_view.addItems(['完成映像','確認 A (1)','確認 B (2)','確認 C (3)'])
        self.preview_view.currentIndexChanged.connect(self.preview_only)
        viewrow.addWidget(self.preview_view)
        button(viewrow,'ここで分割',lambda:self.cut(None))
        for view in 'ABC':
            button(viewrow,'ここから '+view,lambda v=view:self.cut(v))
        self.snap = QCheckBox('スナップ')
        self.snap.setChecked(True)
        viewrow.addWidget(self.snap)
        self.fold = QCheckBox('空段を隠す')
        self.fold.setChecked(True)
        viewrow.addWidget(self.fold)
        button(viewrow,'現在位置',lambda:self.scroll.ensureVisible(int(66+self.t*self.tracks.scale),10))
        for n in range(viewrow.count()):
            control = viewrow.itemAt(n).widget()
            if isinstance(control,QPushButton):
                control.setMinimumWidth(58)
                control.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Fixed)
        self.message = QLabel()
        self.message.setTextFormat(Qt.PlainText)
        self.message.setWordWrap(True)
        self.message.setMaximumHeight(44)
        self.message.setMinimumWidth(10)
        root.addWidget(self.message)
        row = QHBoxLayout()
        root.addLayout(row)
        button(row,'再生 / 一時停止',self.toggle)
        button(row,'元に戻す',lambda:self.undo(-1))
        button(row,'やり直す',lambda:self.undo(1))
        self.clock = QLabel()
        self.clock.setMinimumWidth(145)
        row.addWidget(self.clock)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setMinimumHeight(158)
        self.scroll.setMaximumHeight(205)
        self.scroll.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Preferred)
        self.tracks = Tracks(self)
        self.tracks.setToolTip('クリックで移動、Ctrl＋クリックで複数選択。バー中央で移動、左右端で伸縮')
        self.scroll.setWidget(self.tracks)
        self.fold.toggled.connect(self.tracks.update)
        root.addWidget(self.scroll)
        row = QHBoxLayout()
        root.addLayout(row)
        for z in (.5,2):
            button(row,'縮小' if z<1 else '拡大',lambda z=z:self.tracks.setMinimumWidth(
                min(32000,int(self.tracks.width()*z))))
        button(row,'編集を反映',self.commit)
        self.go = button(row,'MP4生成',self.export)
        button(row,'閉じる',self.reject)
        self.progress = QLabel()
        self.progress.setWordWrap(True)
        self.progress.setMaximumHeight(48)
        self.progress.setMinimumWidth(10)
        self.progress.setTextFormat(Qt.PlainText)
        root.addWidget(self.progress)
        area = self.w.screen().availableGeometry()
        self.resize(min(area.width()-24,1120),min(area.height()-48,720))
        self.refresh()
        QApplication.instance().installEventFilter(self)
        self.seek(next((int(s.out) for s in self.spans if not s.rate),0))

    def index(self,k):
        return self.pages[k].current

    def select(self,k,i):
        self.tabs.setCurrentWidget(self.pages[k])
        self.rebuild(k,i)

    def rebuild(self,k,i=None):
        page = self.pages[k]
        i = self.index(k) if i is None else i
        body = QWidget()
        form = QFormLayout(body)
        form.setRowWrapPolicy(QFormLayout.WrapLongRows)
        old = page.takeWidget()
        if old:
            old.deleteLater()
        page.setWidget(body)
        d = self.c
        page.current = i
        if k in TRACKS or k=='shots':
            items = self.c[k]
            i = page.current = max(0,min(i,len(items)-1))
            pick = QComboBox()
            for j,item in enumerate(items):
                if k=='shots':
                    label = item['view']+' '+('停止' if not item['rate'] else str(item['rate'])+'×')
                else:
                    label = ('⚠ ' if item['id'] in self.errors else '')+item['mode']+' '+item.get('text','')[:12]
                pick.addItem(f'{j+1}  {label}')
            pick.setCurrentIndex(i)
            pick.activated.connect(lambda j:self.select(k,j))
            pick.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
            pick.setMinimumContentsLength(8)
            form.addRow('項目',pick)
            row = QHBoxLayout()
            form.addRow(row)
            if k=='shots':
                button(row,'映像追加',lambda:self.insert(False))
                button(row,'停止追加',lambda:self.insert(True))
            elif k=='ink':
                button(row,'取込',self.import_scene)
                button(row,'新規',self.blank_scene)
                self.pen_controls(form)
            else:
                button(row,'追加',lambda:self.add_item(k))
            if k=='lasers':
                tools = QHBoxLayout()
                form.addRow('プレビューを順にクリック',tools)
                button(tools,'経路入力',lambda:self.set_tool('laser'))
                button(tools,'終了',lambda:self.set_tool(''))
            if not items:
                self.refresh_if_ready()
                return
            d = items[i]
            button(row,'複製',lambda:self.duplicate(k,i))
            button(row,'削除',lambda:self.remove_item(k,i))

        def field(title,key,options=None,limits=None):
            def update(v):
                if k=='shots' and key=='a' and not d['rate']:
                    old = d['a']
                    seq = self.c['shots']
                    if i and seq[i-1]['rate'] and seq[i-1]['b']==old:
                        seq[i-1]['b'] = v
                    if i+1<len(seq) and seq[i+1]['rate'] and seq[i+1]['a']==old:
                        seq[i+1]['a'] = v
                    d['b'] = v
                d[key] = v
                if key in ('start','end','mode'):
                    if d.get('subtitle'):
                        d.pop('subtitle')
                    bind(self.c,d,d['mode'])
                self.refresh()
                if k=='shots':
                    self.rebuild_effects()
                    if key=='view':
                        self.preview_view.setCurrentIndex(0)
                        self.rebuild('shots')
                elif k=='subs' and key in ('start','end','mode'):
                    self.rebuild('ink')
            v = d[key]
            if options:
                box = QComboBox()
                box.addItems(list(map(str,options)))
                box.setCurrentIndex(options.index(v))
                box.activated.connect(lambda j:update(options[j]))
            elif isinstance(v,bool):
                box = QCheckBox()
                box.setChecked(v)
                box.toggled.connect(update)
            elif limits:
                box = QSpinBox()
                box.setRange(*limits)
                box.setValue(v)
                box.valueChanged.connect(update)
            elif key in ('color','background','tint'):
                box = QPushButton(v)
                box.setAutoDefault(False)
                def choose():
                    color = QColorDialog.getColor(QColor(d[key]),self)
                    if color.isValid():
                        box.setText(color.name())
                        update(color.name())
                box.clicked.connect(choose)
            elif key=='text':
                box = QTextEdit()
                box.setAcceptRichText(False)
                box.setPlainText(v)
                apply_styles(box.document(),d.get('styles',[]))
                box.setMinimumHeight(85)
                def sync():
                    d['styles'] = styles(box.document())
                    update(box.toPlainText())
                box.textChanged.connect(sync)
            elif key=='name':
                box = QLineEdit(v)
                box.textChanged.connect(update)
            else:
                box = QDoubleSpinBox()
                box.setDecimals(3)
                minimum = {'enter':0,'exit':0,'duration':.001,'length':.001}.get(key,-2147483.647)
                box.setRange(minimum,2147483.647)
                box.setKeyboardTracking(False)
                box.setValue(v/1000)
                box.valueChanged.connect(lambda x:update(round(x*1000)))
            form.addRow(title,box)
            return box

        if k=='video':
            field('名前','name')
            form.addRow(QLabel('開始・終了と再生速度は「区間」で設定します'))
            form.addRow(QLabel('1・2・3　視点の確認のみ\n「ここから」で区間を分割して切替\nCtrl＋クリック　複数選択\nCtrl＋Z / Ctrl＋Shift＋Z　戻す / やり直す\n区間タブで速度・停止位置を編集'))
            row = QHBoxLayout()
            form.addRow('同期・素材',row)
            button(row,'現在の設定を採用',self.confirm_sync)
        if k=='shots':
            field('視点','view',list('ABC'))
            field('共通開始 秒' if d['rate'] else '停止位置 秒','a')
            if d['rate']:
                field('共通終了 秒','b')
                field('倍率','rate',RATES)
            else:
                field('停止 秒','length')
                if self.c['subs']:
                    row = QHBoxLayout()
                    form.addRow(row)
                    button(row,'選択字幕の長さに合わせる',lambda:self.match_length(d))
        if k in TRACKS:
            begin = field('出力開始 秒','start')
            end = field('出力終了 秒','end')
            field('紐づけ','mode',MODES)
            if d.get('link',{}).get('first'):
                n = next((str(j+1) for j,s in enumerate(self.c['shots']) if s['id']==d['link']['first']),'要確認')
                form.addRow('紐づけ先',QLabel('区間 '+n))
            row = QHBoxLayout()
            form.addRow('範囲の調整',row)
            for action in ('延長','短縮','移動','出力固定'):
                button(row,action,lambda a=action:self.fix(d,a))
        if k=='subs':
            duration = QDoubleSpinBox()
            duration.setDecimals(3)
            duration.setRange(.001,2147483)
            duration.setValue((d['end']-d['start'])/1000)
            duration.valueChanged.connect(lambda x:end.setValue(d['start']/1000+x))
            def sync_length():
                duration.blockSignals(True)
                duration.setValue((d['end']-d['start'])/1000)
                duration.blockSignals(False)
            begin.valueChanged.connect(sync_length)
            end.valueChanged.connect(sync_length)
            form.addRow('長さ 秒',duration)
            text = field('字幕','text')
            row = QHBoxLayout()
            form.addRow(row)
            for label in ('太字','下線','色','解除'):
                button(row,label,lambda name=label:self.decorate(text,name))
            field('文字/秒','speed',[4,5,7])
            row = QHBoxLayout()
            form.addRow(row)
            button(row,'推奨時間を適用',lambda:end.setValue((d['start']+reading(d['text'],d['speed']))/1000))
            def memo():
                names = [f'{j+1} {m.title}' for j,m in enumerate(self.p.marks)]
                if names:
                    name,ok = QInputDialog.getItem(self,'メモ','ブックマーク',names,0,False)
                    if ok:
                        text.setPlainText(self.p.marks[names.index(name)].memo)
            button(row,'メモ取込',memo)
            field('位置','position',['上部','下部','映像外'])
            field('揃え','align',['左','中央','右'])
            field('サイズ','size',limits=(8,160))
            field('文字色','color')
            field('縁取り','outline')
            field('背景色','background')
            field('不透明度 %','opacity',limits=(0,100))
            field('残り時間バー','bar')
            field('バー色','tint')
        elif k=='ink':
            field('表示','visible')
            d.setdefault('animation','即時')
            d.setdefault('duration',1000)
            d.setdefault('delay',0)
            field('演出','animation',['即時','描く','フェードイン','フェードアウト'])
            field('演出 秒','duration')
            link = QComboBox()
            identifiers = [None]+[s['id'] for s in self.c['subs']]
            link.addItems(['連動なし']+[str(i+1) for i in range(len(identifiers)-1)])
            if d.get('subtitle') in identifiers:
                link.setCurrentIndex(identifiers.index(d.get('subtitle')))
            def follow(j):
                if j:
                    d['subtitle'] = identifiers[j]
                else:
                    d.pop('subtitle',None)
                    bind(self.c,d,d['mode'])
                self.refresh()
                self.rebuild('ink')
            link.activated.connect(follow)
            form.addRow('連動字幕',link)
            field('字幕から 秒','delay')
            if d['strokes']:
                strokes = QComboBox()
                strokes.addItems([f"{i+1}  {s['tool']}" for i,s in enumerate(d['strokes'])])
                self.stroke_index = min(self.stroke_index,len(d['strokes'])-1)
                strokes.setCurrentIndex(self.stroke_index)
                strokes.activated.connect(lambda v:setattr(self,'stroke_index',v))
                form.addRow('線',strokes)
                row = QHBoxLayout()
                form.addRow(row)
                for op in ('前へ','後へ','ペン設定適用','線削除'):
                    button(row,op,lambda name=op:self.change_line(d,name))
        elif k in ('zooms','lasers'):
            field('対象視点','view',list('ABC'))
            if k=='zooms':
                field('中心 X %','x',limits=(0,100))
                field('中心 Y %','y',limits=(0,100))
                field('倍率 %','factor',limits=(100,400))
                field('ズームイン 秒','enter')
                field('ズームアウト 秒','exit')
            else:
                field('光点色','color')
                field('半径','size',limits=(1,100))
                field('軌跡','trail')
                row = QHBoxLayout()
                form.addRow(f"{len(d['points'])} 点",row)
                button(row,'末尾の点を削除',lambda:(d['points'].pop(),self.refresh(),self.rebuild(k)) if len(d['points'])>1 else None)
        elif k=='output':
            preset = QComboBox()
            preset.addItems(['カスタム','高画質','標準','軽量'])
            form.addRow('プリセット',preset)
            height = field('解像度 p','height',[480,720,1080])
            fps = field('fps','fps',[30,60])
            def apply(j):
                if j:
                    d.update(height=[0,1080,720,480][j],fps=30 if j==3 else 60)
                    height.setCurrentText(str(d['height']))
                    fps.setCurrentText(str(d['fps']))
                    self.refresh()
            preset.activated.connect(apply)
            for box in (height,fps):
                box.activated.connect(lambda:preset.setCurrentIndex(0))
            field('CRF','crf',limits=(0,51))
            field('ゲーム音声','audio')
            field('音声視点','sound',['追従','A','B','C'])
            field('変速も音程維持で再生','pitch')
            field('音量 %','volume',limits=(0,100))
        self.refresh_if_ready()

    def import_scene(self):
        from dataclasses import asdict
        from project import valid_ink
        mapping = self.p.mapping()
        choices = {f'{t/1000:.3f} 秒 / PTS {key.pts_ms}':(key,lines)
                   for key,t,lines in self.p.drawings
                   if key.view==self.current_view and key.match_id==self.c['match']
                   and any(s['a']<=t<max(s['b'],s['a']+1) for s in self.c['shots']) and valid_ink(mapping,key,t)}
        if not choices:
            self.message.setText('この区間に一致する保存描画がありません')
            return
        name,ok = QInputDialog.getItem(self,'描画','共通時刻',list(choices),0,False)
        if ok:
            key,lines = choices[name]
            self.add_item('ink',dict(target=asdict(key),strokes=[asdict(s) for s in lines],visible=True))

    def refresh_if_ready(self):
        if hasattr(self,'tracks'):
            self.tracks.update()

    def refresh(self,record=True):
        self.stop()
        try:
            self.errors = recalc(self.c)
            self.spans = timeline(self.p,self.c)
            self.length = ceil(self.spans[-1].end)
            self.seek(self.t)
        except Exception as exc:
            self.spans = []
            self.length = max(1,ceil(sum(max(0,b-a) for _,a,b in ranges(self.c))))
            self.message.setText('要確認  '+str(exc))
            self.screen.clear()
            self.tracks.update()
        if record:
            self.history.record(self.c)

    def resizeEvent(self,event):
        super().resizeEvent(event)
        if hasattr(self,'tracks'):
            self.seek(self.t)

    def seek(self,t):
        if not self.spans:
            return
        self.t = t = max(0,min(self.length-1,t))
        self.clock.setText(f'{t/1000:.3f} / {self.length/1000:.3f} 秒')
        self.tracks.update()
        try:
            s = next(x for x in self.spans if t<x.end)
            view = self.override or s.view
            self.current_view = view
            pts = s.pts(t,view)
            try:
                frame = self.readers[view].get(pts)
            except Exception:
                self.missing.add(s.shot_id)
                raise
            self.missing.discard(s.shot_id)
            image = compose(frame,self.c,t,view,self.screen.geometry_data)
            self.screen.setPixmap(QPixmap.fromImage(image).scaled(self.screen.size(),Qt.KeepAspectRatio,Qt.SmoothTransformation))
            self.clock.setText(f'{view}   {t/1000:.3f} / {self.length/1000:.3f} 秒')
            if self.timer.isActive() and self.c['audio'] and s.rate and (s.rate==1 or self.c['pitch']):
                v = audio_view(self.c,view)
                if v!=self.sound_view:
                    if self.media:
                        self.media.pause()
                    if v not in self.players:
                        player = QMediaPlayer(self)
                        player.setAudioOutput(QAudioOutput(player))
                        if hasattr(player,'setPitchCompensation'):
                            player.setPitchCompensation(True)
                        player.setSource(QUrl.fromLocalFile(self.readers.paths[v]))
                        self.players[v] = player
                    self.media = self.players[v]
                    self.sound_view = v
                pts = s.pts(t,v)
                self.media.audioOutput().setVolume(self.c['volume']/100)
                ratio = s.segment.rates(s.common)['ABC'.index(v)] if hasattr(s.segment,'rates') else 1
                self.media.setPlaybackRate(float(s.rate)*ratio)
                if not self.media.isPlaying() or abs(self.media.position()-pts)>120:
                    self.media.setPosition(pts)
                    self.media.play()
            elif self.media:
                self.media.pause()
            self.message.setText(self.warning())
            self.message.setToolTip(self.message.text())
        except Exception as exc:
            self.stop()
            self.screen.clear()
            self.message.setText(str(exc))

    def stop(self):
        self.timer.stop()
        if self.media:
            self.media.pause()

    def toggle(self):
        if self.timer.isActive():
            self.stop()
        elif self.spans:
            self.start = monotonic()-(self.t if self.t<self.length-1 else 0)/1000
            self.timer.start(16)

    def tick(self):
        t = int((monotonic()-self.start)*1000)
        if t>=self.length:
            self.stop()
        self.seek(t)

    def commit(self):
        try:
            from dataclasses import replace
            from project import parse
            check(all(x['start']<x['end'] for x in effects(self.c)),'表示開始・終了を確認してください')
            parse(replace(self.p,clips=(self.c,)).document(Path.cwd()))
        except Exception as exc:
            QMessageBox.warning(self,'要確認',str(exc))
            return False
        from library7 import touch
        if getattr(self,'saved',None)!=self.c or not any(c['id']==self.c['id'] for c in self.w.clips):
            self.c['stage'] = '編集済み'
            if 'style' in self.c:
                self.c['style']['ink'].update(color=self.screen.color,pen_width=self.screen.pen_width,opacity=self.screen.opacity)
            touch(self.c)
        clips = self.w.clips
        j = next((i for i,c in enumerate(clips) if c['id']==self.c['id']),len(clips))
        clips[j:j+1] = [deepcopy(self.c)]
        self.w.changed()
        self.saved = deepcopy(self.c)
        self.message.setText('反映しました。閉じた後にプロジェクトを保存してください')
        return True

    def export(self):
        if self.job:
            self.job.requestInterruption()
            return
        self.stop()
        if not self.commit():
            return
        try:
            validate_output(self.p,self.c)
        except Exception as exc:
            QMessageBox.warning(self,'出力中止',str(exc))
            return
        def clean(s):
            return re.sub(r'[<>:"/\\|?*\x00-\x1f]','_',s).strip('. ')[:100] or 'clip'
        dest = Path(__file__).resolve().parents[1]/'exports'/clean(self.p.name)/(clean(self.c['name'])+'.mp4')
        try:
            output_path(dest.parent).mkdir(parents=True,exist_ok=True)
        except OSError as exc:
            self.message.setText(str(exc))
            return
        path = QFileDialog.getSaveFileName(self,'MP4生成',str(dest),'MP4 (*.mp4)')[0]
        if path:
            self.job = Export(self)
            self.job.args = self.p,deepcopy(self.c),path
            self.go.setText('キャンセル')
            self.job.status.connect(lambda text:self.progress.setText(path+'  '+text))
            self.job.finished.connect(self.finished_export)
            self.job.start()

    def finished_export(self):
        self.progress.setText(self.job.args[-1]+'  '+self.job.result)
        if self.job.result=='検証完了':
            from library7 import revision
            p,c,path = self.job.args
            self.w.library.setdefault('history',{})[c['id']] = dict(revision=revision(p,c),path=path)
            self.w.changed()
        self.job.deleteLater()
        self.job = None
        self.go.setText('MP4生成')

    def accept(self):
        self.reject()

    def reject(self):
        if self.job:
            self.message.setText('生成中です。終了するにはキャンセルしてください')
            return
        if getattr(self,'saved',None)!=self.c:
            answer = QMessageBox.question(self,'解説','編集をプロジェクトに反映しますか？',
                QMessageBox.Yes|QMessageBox.No|QMessageBox.Cancel)
            if answer==QMessageBox.Cancel or (answer==QMessageBox.Yes and not self.commit()):
                return
        self.stop()
        QApplication.instance().removeEventFilter(self)
        for player in self.players.values():
            player.setSource(QUrl())
        self.readers.close()
        self.players.clear()
        self.media = None
        self.screen.clear()
        self.screen.e = self.tracks.e = None
        self.history.states.clear()
        super().reject()

    def warning(self):
        c = self.c
        if self.errors:
            return '要確認  '+', '.join(f'{name}{i+1} {self.errors[d["id"]]}'
                    for k,name in zip(TRACKS,['字幕','描画','ズーム','レーザー'])
                    for i,d in enumerate(c[k]) if d['id'] in self.errors)
        if signature(self.p,c)!=c['signature'] or any(
                signature(self.p,dict(c,view=v))!=c['identities'][i] for i,v in enumerate('ABC')):
            return '素材・同期要確認'
        ordered = sorted(c['subs'],key=lambda d:d['start'])
        if any(a['end']>b['start'] for a,b in zip(ordered,ordered[1:])):
            return '字幕の重複があります'
        for d in c['ink']:
            found = locate(c,d['start'])
            if found:
                s,a,b = found
                if s['view']!=d['target']['view'] or abs(common(s,d['start']-a)-d['target']['common_ms'])>50:
                    return '描画の視点または共通時刻を確認してください'
        if any(d['end']-d['start']<reading(d['text'],d['speed']) for d in c['subs']):
            return '字幕が推奨時間より短くなっています'
        return ''

    def confirm_sync(self):
        c = self.c
        c['signature'] = signature(self.p,c)
        c['identities'] = [signature(self.p,dict(c,view=v)) for v in 'ABC']
        self.refresh()

    def rebuild_effects(self):
        for k in TRACKS:
            if k in self.pages:
                self.rebuild(k)

    def undo(self,step):
        if self.history.step(self.c,step):
            self.refresh(False)
            for k in self.pages:
                self.rebuild(k)

    def eventFilter(self,obj,event):
        if event.type()==QEvent.KeyPress and isinstance(obj,QWidget) and obj.window() is self:
            if event.key()==Qt.Key_Z and event.modifiers() & Qt.ControlModifier:
                self.undo(1 if event.modifiers() & Qt.ShiftModifier else -1)
                return True
            if event.key() in (Qt.Key_1,Qt.Key_2,Qt.Key_3) and not isinstance(obj,(QLineEdit,QPlainTextEdit,QTextEdit,QAbstractSpinBox)):
                self.preview_view.setCurrentIndex(event.key()-Qt.Key_0)
                return True
        return False

    def fix(self,d,action):
        i = 0
        if action=='移動':
            names = [f'{j+1}  {s["view"]}  {float(a/1000):.3f} 秒' for j,(s,a,b) in enumerate(ranges(self.c))]
            if not names:
                return
            name,ok = QInputDialog.getItem(self,'紐づけ先','区間',names,0,False)
            if not ok:
                return
            i = names.index(name)
        try:
            resolve(self.c,d,action,i)
            self.changed_items()
        except ValueError as exc:
            self.message.setText(str(exc))

    def changed_items(self):
        self.refresh()
        self.rebuild_effects()
        self.rebuild('shots')

    def match_length(self,d):
        sub = self.c['subs'][self.index('subs')]
        d['length'] = sub['end']-sub['start']
        self.changed_items()

    def insert(self,hold):
        pos = locate(self.c,self.t)
        if pos:
            s,a,b = pos
            point = common(s,self.t-a)
            try:
                i = split(self.c,self.t)
            except ValueError as exc:
                self.message.setText(str(exc))
                return
            view = s['view']
        else:
            point,view,i = self.c['start'],self.c['view'],0
        self.c['shots'].insert(i,shot(view,point,point if hold else point+1000,
                                     0 if hold else 1,2000 if hold else 0))
        self.changed_items()
        self.select('shots',i)

    def add_item(self,k,data=None):
        pos = locate(self.c,self.t)
        if not pos:
            return
        s,a,b = pos
        if data is None:
            if k=='zooms':
                data = dict(view=self.current_view,x=50,y=50,factor=200,enter=300,exit=300)
            elif k=='lasers':
                data = dict(view=self.current_view,color='#ff4050',size=14,trail=True,points=[(.5,.5)])
            else:
                data = caption('',self.t)
        data.update(start=self.t,end=max(self.t+1,min(self.t+2000,round(b))))
        style = self.c.get('style',{})
        mode = style.get('creation',{}).get('mode','自動')
        bind(self.c,data,None if mode=='自動' else mode)
        if k=='ink':
            pen = style.get('ink',{})
            data.update(animation=pen.get('animation','即時'),duration=pen.get('duration',1000),delay=0)
        else:
            data.update(style.get(k,{}))
        self.c[k].append(data)
        self.refresh()
        self.select(k,len(self.c[k])-1)

    def duplicate(self,k,i):
        d = deepcopy(self.c[k][i])
        d['id'] = uid()
        if k=='ink':
            for stroke in d['strokes']:
                stroke['id'] = uid()
        self.c[k].insert(i+1,d)
        self.changed_items()
        self.select(k,i+1)

    def remove_item(self,k,i):
        if k=='shots' and len(self.c[k])==1:
            self.message.setText('映像区間を1つ以上残してください')
            return
        self.c[k].pop(i)
        self.changed_items()


    def preview_only(self,index):
        self.override = 'ABC'[index-1] if index else None
        self.seek(self.t)

    def cut(self,view):
        try:
            i = split(self.c,self.t)
            if view:
                self.c['shots'][i]['view'] = view
            self.preview_view.setCurrentIndex(0)
            self.changed_items()
            self.select('shots',i)
        except ValueError as exc:
            self.message.setText(str(exc))


    def set_tool(self,tool):
        self.screen.tool = tool
        self.screen.points = []
        self.screen.setCursor(Qt.CrossCursor if tool else Qt.ArrowCursor)
        if hasattr(self,'tools'):
            self.tools.setCurrentIndex(list(TOOLS.values()).index(tool))

    def pen_controls(self,form):
        self.tools = QComboBox()
        self.tools.addItems(list(TOOLS))
        self.tools.setCurrentIndex(list(TOOLS.values()).index(self.screen.tool))
        self.tools.activated.connect(lambda i:self.set_tool(list(TOOLS.values())[i]))
        form.addRow('描画ツール',self.tools)
        row = QHBoxLayout()
        form.addRow(row)
        def choose():
            col = QColorDialog.getColor(QColor(self.screen.color),self)
            if col.isValid():
                self.screen.color = col.name()
                color.setText(col.name())
        color = button(row,self.screen.color,choose)
        for key,label in [('pen_width','幅 '),('opacity','濃度 ')]:
            box = QSpinBox()
            box.setRange(1,100)
            box.setPrefix(label)
            box.setValue(getattr(self.screen,key))
            box.valueChanged.connect(lambda v,k=key:setattr(self.screen,k,v))
            row.addWidget(box)

    def blank_scene(self):
        if not self.spans:
            return
        s,a,b = locate(self.c,self.t)
        span = next(r for r in self.spans if self.t<r.end)
        target = dict(match_id=self.c['match'],view=self.current_view,common_ms=common(s,self.t-a),
                      pts_ms=span.pts(self.t,self.current_view))
        self.add_item('ink',dict(target=target,visible=True,strokes=[]))
        self.set_tool('pen')

    def change_line(self,d,op):
        i = self.stroke_index
        lines = d['strokes']
        if op=='線削除':
            lines.pop(i)
        elif op=='ペン設定適用':
            lines[i].update(color=self.screen.color,width=self.screen.pen_width/1080,opacity=self.screen.opacity)
        else:
            j = max(0,min(len(lines)-1,i+(1 if op=='後へ' else -1)))
            lines.insert(j,lines.pop(i))
            self.stroke_index = j
        self.refresh()
        self.rebuild('ink')

    def decorate(self,box,name):
        cursor = box.textCursor()
        if not cursor.hasSelection():
            self.message.setText('字幕の文字を選択してください')
            return
        fmt = QTextCharFormat()
        if name=='解除':
            cursor.setCharFormat(fmt)
            return
        if name=='太字':
            fmt.setFontWeight(QFont.Bold)
        elif name=='下線':
            fmt.setFontUnderline(True)
        else:
            col = QColorDialog.getColor(QColor(self.c.get('style',{}).get('subs',{}).get('accent','#ffdb30')),self)
            if not col.isValid():
                return
            fmt.setForeground(col)
        cursor.mergeCharFormat(fmt)

