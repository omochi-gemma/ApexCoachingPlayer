import sys
from pathlib import Path
from PySide6.QtCore import Qt, QTimer, QEvent
from PySide6.QtWidgets import (
    QApplication, QWidget, QVBoxLayout, QHBoxLayout, QPushButton, QLabel,
    QSlider, QFileDialog, QLineEdit, QSpinBox, QCheckBox, QSizePolicy, QStyle, QStyleOptionSlider)
from controller import Controller
from manager import Manager
from sync_core import Mapping
from PySide6.QtWidgets import QMessageBox
from PySide6.QtWidgets import QComboBox
from PySide6.QtGui import QPainter, QColor, QFontDatabase
import os
from output import Canvas, Sound
from drawing import Drawing

RATES = [.5,.75,1.,1.25,1.5,2.]


def stamp(t):
    sec, ms = divmod(abs(t),1000)
    return f"{'-' if t<0 else ''}{sec//3600:02}:{sec//60%60:02}:{sec%60:02}.{ms:03}"


class Timeline(QSlider):
    """Use the same preview and single commit for clicks and drags."""
    bands = ()

    def paintEvent(self,event):
        super().paintEvent(event)
        if self.bands:
            painter = QPainter(self)
            scale = (self.width()-14)/max(1,self.maximum()+1-self.minimum())
            for a,b,color in self.bands:
                x = 7+round((a-self.minimum())*scale)
                painter.fillRect(x,0,max(2,round((b-a)*scale)),4,QColor(color))
            painter.end()

    def preview(self,event):
        option = QStyleOptionSlider()
        self.initStyleOption(option)
        handle = self.style().subControlRect(
            QStyle.CC_Slider,option,QStyle.SC_SliderHandle,self)
        span = max(1,self.width()-handle.width())
        x = round(event.position().x())-handle.width()//2
        self.setSliderPosition(QStyle.sliderValueFromPosition(
            self.minimum(),self.maximum(),x,span,option.upsideDown))

    def mousePressEvent(self,event):
        if event.button()==Qt.LeftButton:
            self.setSliderDown(True)
            self.preview(event)

    def mouseMoveEvent(self,event):
        if self.isSliderDown():
            self.preview(event)

    def mouseReleaseEvent(self,event):
        if self.isSliderDown() and event.button()==Qt.LeftButton:
            self.preview(event)
            self.setSliderDown(False)


class Window(QWidget):
    def __init__(self):
        super().__init__()
        if QApplication.platformName()=='offscreen' and not QFontDatabase.families():
            font = Path(os.environ.get('WINDIR','C:/Windows'))/'Fonts'/'YuGothM.ttc'
            if font.exists():
                QFontDatabase.addApplicationFont(str(font))
        self.setWindowTitle('Apex Coaching Player')
        self.resize(1160,680)
        self.setStyleSheet("""
        QWidget { background:#141a23; color:#edf4ff; font: 10pt "Yu Gothic UI" }
        QPushButton,QSpinBox,QLineEdit {background:#263344; padding:5px; border-radius:4px}
        QPushButton:hover {background:#365172}
        QPushButton:checked {background:#08685f}
        QPushButton:disabled {color:#8491a0}
        """)
        self.c = None
        self.sound = Sound()
        self.layout_ = QVBoxLayout(self)
        self.paths = ['']*3
        self.names,self.files,self.views,self.points = [],[],[],[]
        self.saved = None
        self.preview = False
        row = self.row()
        self.source = self.button(row,'素材選択',self.sources)
        self.edit = self.button(row,'同期設定',self.begin)
        self.status = QLabel('未設定')
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.PlainText)
        row.addWidget(self.status,1)
        self.retry = self.button(row,'再試行',self.load)
        self.diag = QCheckBox('診断')
        row.addWidget(self.diag)
        self.button(row,'全画面 F11',self.full)
        self.panel = QWidget()
        form = QVBoxLayout(self.panel)
        self.layout_.addWidget(self.panel)
        for i,name in enumerate('ABC'):
            r = QHBoxLayout()
            form.addLayout(r)
            field = QLineEdit(name)
            field.setMaxLength(16)
            field.setMaximumWidth(160)
            self.names.append(field)
            r.addWidget(field)
            self.button(r,name+' 動画を選択',lambda i=i:self.choose(i))
            label = QLabel('未選択')
            label.setTextFormat(Qt.PlainText)
            label.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Preferred)
            self.files.append(label)
            r.addWidget(label,1)
        self.open = self.button(form,'3本を読み込む（現在の同期設定をリセット）',self.load)
        self.matches = ()
        self.ranges = []
        self.adjustment = None
        self.picking = None
        self.base = None
        self.tools = QWidget()
        row = QHBoxLayout(self.tools)
        row.setContentsMargins(0,0,0,0)
        self.manage = self.button(row,'試合・区間管理',self.manage_dialog)
        self.prev = self.button(row,'前の試合',lambda:self.move_match(-1))
        self.listing = QComboBox()
        self.listing.setFocusPolicy(Qt.NoFocus)
        self.listing.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Fixed)
        self.listing.activated.connect(self.go)
        row.addWidget(self.listing,1)
        self.next = self.button(row,'次の試合',lambda:self.move_match(1))
        self.elapsed = QLabel()
        row.addWidget(self.elapsed)
        self.more = self.button(row,'次の有効区間へ',self.resume_segment)
        self.automatic = QCheckBox('自動スキップ')
        self.automatic.toggled.connect(self.auto)
        row.addWidget(self.automatic)
        self.draw_button = self.button(row,'描画 D',lambda:self.drawing.shortcut(Qt.Key_D,Qt.NoModifier))
        self.draw_button.setCheckable(True)
        self.layout_.addWidget(self.tools)
        self.canvas = Canvas()
        self.drawing = Drawing(self)
        self.layout_.addWidget(self.drawing)
        self.layout_.addWidget(self.canvas,1)
        row = self.row()
        for i,name in enumerate('ABC'):
            b = self.button(row,name,lambda i=i:self.select(i))
            b.setCheckable(True)
            self.views.append(b)
        self.mark = self.button(row,'この時刻を同期点に設定',self.register)
        self.tryout = self.button(row,'試聴',self.listen)
        self.apply = self.button(row,'適用',self.commit)
        self.cancel = self.button(row,'キャンセル',self.cancel_edit)
        row = self.row()
        self.point_label = QLabel('同期点 (ms)')
        row.addWidget(self.point_label)
        for i in range(3):
            field = QSpinBox()
            field.setRange(-1,2147483647)
            field.setSpecialValueText('未登録')
            field.setValue(-1)
            field.setPrefix('ABC'[i]+'  ')
            self.points.append(field)
            row.addWidget(field)
        self.diff = QLabel()
        row.addWidget(self.diff)
        row = self.row()
        self.slider = Timeline(Qt.Horizontal)
        row.addWidget(self.slider,1)
        self.time = QLabel()
        row.addWidget(self.time)
        self.slider.sliderReleased.connect(self.release)
        self.slider.sliderPressed.connect(self.drag)
        row = self.row()
        self.jumps = []
        for n in [-30000,-5000,-1000,-100,-1,0,1,100,1000,5000,30000]:
            if not n:
                self.play = self.button(row,'再生',self.toggle)
                continue
            label = ('−' if n<0 else '+')+('1F' if abs(n)==1 else f'{abs(n)/1000:g}秒')
            self.jumps.append((n,self.button(row,label,lambda n=n:self.jump(n))))
        self.down = self.button(row,'▼',lambda:self.speed(-1))
        self.rate = QLabel('1.0×')
        row.addWidget(self.rate)
        self.up = self.button(row,'▲',lambda:self.speed(1))
        self.mute = QCheckBox('消音')
        row.addWidget(self.mute)
        self.volume = QSlider(Qt.Horizontal)
        self.volume.setRange(0,100)
        self.volume.setValue(60)
        self.volume.setMaximumWidth(100)
        row.addWidget(self.volume)
        self.details = QLabel()
        self.details.setTextFormat(Qt.PlainText)
        self.details.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Preferred)
        self.layout_.addWidget(self.details)
        self.timer = QTimer(self)
        self.timer.setTimerType(Qt.PreciseTimer)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(12)
        QApplication.instance().installEventFilter(self)
        self.refresh()

    def row(self):
        r = QHBoxLayout()
        self.layout_.addLayout(r)
        return r

    def button(self,row,label,fn):
        b = QPushButton(label)
        b.setFocusPolicy(Qt.NoFocus)
        b.clicked.connect(lambda checked=False:fn())
        row.addWidget(b)
        return b

    def choose(self,i):
        path = QFileDialog.getOpenFileName(self,'動画選択','','動画 (*.mp4 *.mkv *.mov *.webm);;すべて (*)')[0]
        if path:
            self.paths[i] = path
            self.files[i].setText(Path(path).name[:65])
            self.files[i].setToolTip(path)

    def sources(self):
        if self.c and self.c.state in ['LOADING','CHECK']:
            self.shutdown()
            self.c = None
            self.saved = None
            self.panel.show()
            return
        if self.c and self.c.want:
            self.toggle()
        self.panel.setVisible(not self.panel.isVisible())

    def shutdown(self):
        self.sound.stop()
        if self.c:
            self.c.close()

    def load(self):
        if not all(self.paths):
            return
        self.shutdown()
        self.saved = None
        self.preview = False
        self.matches,self.ranges,self.base,self.adjustment = (),[],None,None
        self.listing.clear()
        self.picking = None
        self.automatic.setChecked(False)
        self.slider.bands = ()
        self.drawing.reset()
        self.c = Controller(self.paths)
        for f in self.points:
            f.setValue(-1)
        self.panel.hide()
        self.setFocus()
        self.refresh()

    def estimate(self,t):
        if self.c.state=='GAP':
            return self.base.local(t)
        return self.c.mapping.local(t)

    def auto(self,value):
        if self.c:
            self.c.auto = value

    def go(self,index):
        if index>=0:
            self.sound.stop()
            self.c.seek(self.matches[index].start)
            self.setFocus()

    def move_match(self,direction):
        self.sound.stop()
        self.c.jump_match(direction)

    def can_skip_gap(self):
        return self.c.auto and any(r.start<=self.c.t<r.end for r in self.c.skips)

    def resume_segment(self):
        for s in self.c.mapping.segments:
            if s.start>self.c.t:
                self.c.seek(s.start,False)
                break

    def pick(self,dialog,kind):
        dialog.hide()
        self.sound.stop()
        c = self.c
        self.pick_restore = (dialog,c.mapping,c.t,c.active,self.slider.bands)
        self.picking = kind
        self.pick_start = None
        c.auto = False
        if kind=='match':
            c.select(0)
            c.calibrate()
            self.slider.bands = ()
        self.setFocus()
        self.refresh()

    def pick_time(self):
        if self.picking=='match':
            return self.c.frames[0][1]-self.saved[0]
        return self.c.t

    def finish_pick(self,save):
        dialog,mapping,t,i,bands = self.pick_restore
        if save:
            a,b = self.pick_start,self.pick_time()
            if a is None or b<=a:
                return
            if self.picking=='match':
                from uuid import uuid4
                name = f'試合 {len(set(dialog.ids))+1}'
                dialog.insert(uuid4().hex,name,a,b,[[a,*self.base.local(a)]])
            else:
                dialog.append(dialog.ranges,['待機',a,b])
        self.picking = None
        self.sound.stop()
        self.slider.bands = bands
        self.c.auto = self.automatic.isChecked()
        self.c.use(mapping,t,False,self.ranges)
        self.c.select(i)
        dialog.open()

    def manage_dialog(self):
        self.sound.stop()
        if self.c.want:
            self.c.seek(self.c.t,False)
        if hasattr(self,'manager'):
            self.manager.deleteLater()
        self.manager = Manager(self)
        self.manager.open()

    def install(self,mapping,ranges,prepared=False):
        self.sound.stop()
        self.ranges = ranges
        self.matches = getattr(mapping,'matches',())
        self.listing.clear()
        self.listing.addItems([m.name for m in self.matches])
        if not prepared:
            self.c.use(mapping,self.c.t,False,ranges)
        self.slider.bands = []
        if self.matches:
            parts = mapping.segments
            self.slider.bands += [(a.end,b.start,'#8591ad') for a,b in zip(parts,parts[1:])
                                  if a.end<b.start]
        self.slider.bands += [(s.start,s.end,'#ef706e') for s in self.c.skips]
        self.slider.update()
        self.setFocus()

    def adjust(self,dialog,row,times):
        self.adjustment = dialog,row,self.c.mapping,self.c.t
        self.adjust_bands,self.slider.bands = self.slider.bands,()
        self.c.positions[:] = times
        for f,t in zip(self.points,times):
            f.setValue(t)
        self.c.calibrate()
        self.setFocus()

    def finish_adjust(self,save):
        dialog,row,mapping,t = self.adjustment
        self.slider.bands = self.adjust_bands
        if save:
            for j,v in enumerate(self.offsets()):
                dialog.points.item(row,j+1).setText(str(v))
        self.adjustment = None
        for f,v in zip(self.points,self.saved):
            f.setValue(v)
        self.c.use(mapping,t,False,self.ranges)
        dialog.open()

    def begin(self):
        self.sound.stop()
        self.before = self.c.t
        self.c.skips = ()
        self.slider.bands = ()
        self.preview = False
        self.c.calibrate()

    def register(self):
        if self.picking:
            self.pick_start = self.pick_time()
            return
        self.points[self.c.active].setValue(self.c.frames[self.c.active][1])
        self.setFocus()

    def offsets(self):
        return [f.value() for f in self.points]

    def listen(self):
        self.sound.stop()
        self.preview = not self.preview
        if self.preview:
            self.c.review(self.offsets(),-2000)
        else:
            self.c.calibrate()

    def commit(self):
        if self.picking:
            return self.finish_pick(True)
        self.sound.stop()
        if self.adjustment:
            return self.finish_adjust(True)
        base = Mapping([s.length for s in self.c.slots],self.offsets())
        if any(r.start<base.low or r.end>base.high for r in self.ranges):
            QMessageBox.warning(self,'範囲外のスキップ',
                '新しい同期設定で範囲外になるスキップがあります。キャンセルして先に区間を修正してください。')
            return
        self.saved = self.offsets()
        self.preview = False
        self.base = base
        self.c.use(base,0,False,self.ranges)
        self.slider.bands = [(s.start,s.end,'#ef706e') for s in self.c.skips]

    def cancel_edit(self):
        if self.picking:
            return self.finish_pick(False)
        if self.adjustment:
            return self.finish_adjust(False)
        self.sound.stop()
        self.preview = False
        for f,t in zip(self.points,self.saved):
            f.setValue(t)
        self.c.use(self.base,self.before,False,self.ranges)
        self.slider.bands = [(s.start,s.end,'#ef706e') for s in self.c.skips]

    def select(self,i):
        if self.picking=='match':
            return
        if self.c.active!=i:
            self.sound.stop()
            self.c.select(i)
            self.refresh()

    def drag(self):
        self.resume = self.c.want
        if self.resume:
            self.toggle()

    def release(self):
        if not self.c or not self.play.isEnabled():
            return
        self.sound.stop()
        self.c.seek(self.slider.sliderPosition(),self.resume)

    def jump(self,n):
        self.sound.stop()
        if abs(n)==1:
            if not self.c.frames:
                return
            slot = self.c.slots[self.c.active]
            with slot.cv:
                pts = self.c.frames[self.c.active][1]
                if n<0:
                    target = slot.previous if slot.previous is not None else max(0,pts-1)
                else:
                    target = slot.video[1][0] if len(slot.video)>1 else pts
            self.c.seek(target,False)
            return
        self.c.seek(self.c.t+n)

    def toggle(self):
        if self.c.state=='GAP' and not self.can_skip_gap():
            return self.resume_segment()
        self.sound.stop()
        self.c.toggle()

    def speed(self,d):
        self.sound.stop()
        idx = RATES.index(self.c.rate)+d
        self.c.seek(self.c.t,rate=RATES[max(0,min(len(RATES)-1,idx))])

    def full(self):
        self.showNormal() if self.isFullScreen() else self.showFullScreen()

    def eventFilter(self,obj,e):
        if e.type()!=QEvent.KeyPress or not self.isActiveWindow():
            return False
        k = e.key()
        if k==Qt.Key_F11:
            self.full()
            return True
        if k==Qt.Key_Escape:
            if self.drawing.tool:
                self.drawing.choose(None)
                return True
            if self.isFullScreen():
                self.showNormal()
            self.setFocus()
            return True
        if isinstance(self.focusWidget(),(QSpinBox,QLineEdit)):
            if k in (Qt.Key_Return,Qt.Key_Enter):
                self.setFocus()
            return False
        if not self.play.isEnabled() or self.slider.isSliderDown():
            return False
        if QApplication.activePopupWidget() or QApplication.activeModalWidget():
            return False
        if not e.isAutoRepeat() and self.drawing.shortcut(k,e.modifiers()):
            return True
        step = 30000 if e.modifiers() & Qt.ShiftModifier else 5000
        if k in (49,50,51):
            self.select(k-49)
        elif k==Qt.Key_Space:
            if not e.isAutoRepeat():
                self.toggle()
        elif k in (Qt.Key_Left,Qt.Key_Right):
            self.jump(step if k==Qt.Key_Right else -step)
        elif k in (Qt.Key_Up,Qt.Key_Down):
            self.speed(1 if k==Qt.Key_Up else -1)
        else:
            return False
        return True

    def refresh(self):
        c = self.c
        if c:
            c.tick()
            self.sound.pump(c,0 if self.mute.isChecked() else self.volume.value()/100)
        loading = bool(c and c.state in ('LOADING','CHECK'))
        enabled = bool(c and not loading and not c.error)
        editing = enabled and not c.mapping
        self.source.setText('読込中止' if loading else '素材選択')
        self.open.setEnabled(all(self.paths))
        if c and self.panel.isVisible():
            for i,s in enumerate(c.slots):
                label = Path(self.paths[i]).name
                if Path(self.paths[i]) == s.path:
                    info = 'エラー' if s.error else (stamp(s.length) if s.length else '読込中')
                    label = f'{info}    {label}'
                self.files[i].setText(label)
        self.retry.setVisible(bool(c and c.error))
        review = enabled and not editing and not self.preview and not self.picking
        self.edit.setEnabled(review and not self.matches)
        self.tools.setVisible(review)
        self.source.setEnabled(not enabled or not (self.adjustment or self.picking))
        self.tryout.setEnabled(not self.adjustment)
        self.apply.setText('更新して戻る' if self.adjustment else '適用')
        if review:
            i = next((j for j,m in enumerate(self.matches) if m.start<=c.t<m.end),-1)
            self.listing.setCurrentIndex(i)
            self.listing.setPlaceholderText('試合未登録' if not self.matches else '試合の間')
            self.elapsed.setText(stamp(c.t-self.matches[i].start) if i>=0 else '')
            self.more.setVisible(c.state=='GAP')
            self.prev.setEnabled(any(m.end<=c.t for m in self.matches))
            self.next.setEnabled(any(m.start>c.t for m in self.matches))
        match = self.matches[i].id if review and i>=0 else 'base'
        self.drawing.sync(review,match)
        self.details.setVisible(bool(c and self.diag.isChecked()))
        for item in [*self.views,self.play,self.slider,self.up,self.down]:
            item.setEnabled(enabled)
        for n,b in self.jumps:
            b.setEnabled(enabled)
            b.setVisible(editing or abs(n)>=5000)
        for item in [self.mark,self.point_label,*self.points,self.diff]:
            item.setVisible(editing)
        for item in [self.tryout,self.apply,self.cancel]:
            item.setVisible(editing or (enabled and self.preview))
        self.mark.setText('この時刻を同期点に設定')
        if self.picking and enabled:
            for item in [self.tryout,self.point_label,*self.points,self.diff]:
                item.hide()
            self.mark.show()
            self.apply.show()
            self.cancel.show()
            self.mark.setText('開始を指定' if self.pick_start is None else '開始 '+stamp(self.pick_start))
            self.apply.setText('ここまでを追加')
            if self.picking=='match':
                for button in self.views:
                    button.setEnabled(False)
        if not c:
            self.status.setText('未設定')
            self.canvas.present(None,'3本の動画を指定してください')
            return
        lines = []
        for i,s in enumerate(c.slots):
            pts = c.frames[i][1] if i in c.frames else None
            goal = c.targets()[i] if i in c.indices else None
            delta = pts-goal if pts is not None and goal is not None else None
            if c.segment and pts is not None:
                delta = c.segment.common(i,pts)-c.t
            lines.append(f"{'ABC'[i]}  {s.path.name[:24]}  {stamp(s.length)}  位置 {c.positions[i]}  目標 {goal}  PTS {pts}  時間差 {delta} ms  間隔 約{s.step} ms")
        self.details.setText('\n'.join(lines)+f'    シーク {c.last_seek_ms} ms   待機 {c.waits} 回 / {c.wait_time:.3f} 秒')
        if not enabled:
            self.status.setText(('エラー  '+c.error) if c.error else '読み込み・シーク確認中')
            self.canvas.present(None,'映像なし' if c.error else '準備中')
            return
        for i,b in enumerate(self.views):
            b.setChecked(i==c.active)
            b.setText(f"{i+1}  {self.names[i].text()[:10]}"+('  • 表示中' if i==c.active else ''))
            self.points[i].setMaximum(c.slots[i].length-1)
        offsets = self.offsets()
        self.diff.setText('Aとの差  B {:+} / C {:+} ms'.format(offsets[1]-offsets[0],offsets[2]-offsets[0]) if min(offsets)>=0 else '')
        self.tryout.setText('個別調整へ' if self.preview else '試聴')
        self.tryout.setEnabled(min(offsets)>=0 and not self.adjustment)
        self.apply.setEnabled(min(offsets)>=0)
        self.mark.setEnabled(c.state=='PAUSED')
        self.cancel.setEnabled(bool(self.saved))
        if self.picking:
            self.apply.setEnabled(c.state=='PAUSED' and self.pick_start is not None and self.pick_time()>self.pick_start)
        self.rate.setText(f'{c.rate}×')
        self.play.setText('停止' if c.want else '再生')
        if c.state=='GAP' and not self.can_skip_gap():
            self.play.setText('次の区間')
        self.slider.setRange(c.low,c.high-1)
        if not self.slider.isSliderDown():
            self.slider.setValue(c.t)
        self.time.setText(f'{stamp(self.slider.sliderPosition())}  [{stamp(c.low)} ～ {stamp(c.high-1)}]')
        mode = '個別調整' if editing else ('試聴' if self.preview else '共通時間')
        state = '補正中' if c.state=='SYNC_WAIT' else '同期中'
        if c.frames:
            state = ('未設定' if editing else '同期OK')+('  再生中' if c.want else '  停止中')
        if c.state=='GAP':
            state = '映像なし • 未定義区間'
        elif c.frames and c.segment and c.segment.extrapolated(c.t):
            state = '外挿・精度未確認' + (' 再生中' if c.want else ' 停止中')
        if self.adjustment:
            dialog,row,_,_ = self.adjustment
            mode = '同期点調整  '+dialog.points.item(row,0).text()+' ms'
        if self.picking:
            mode = 'A単独 • 試合の範囲指定' if self.picking=='match' else 'スキップ範囲指定'
        audio = '' if c.slots[c.active].sound else '   音声なし'
        if not self.sound.available:
            audio = '   音声出力なし'
        self.status.setText(f"{mode}   /   {'ABC'[c.active]}   {state}{audio}")
        self.canvas.present(c.frames[c.active][2] if c.frames else None,state)

    def closeEvent(self,event):
        self.timer.stop()
        QApplication.instance().removeEventFilter(self)
        self.shutdown()
        if self.c:
            for slot in self.c.slots:
                slot.thread.join(.3)
        super().closeEvent(event)


if __name__=='__main__':
    app = QApplication(sys.argv)
    from desktop import DesktopWindow
    app.setApplicationName('Apex Coaching Player')
    from PySide6.QtCore import QTranslator, QLibraryInfo
    translator = QTranslator(app)
    if translator.load('qtbase_ja',QLibraryInfo.path(QLibraryInfo.TranslationsPath)):
        app.installTranslator(translator)
    w = DesktopWindow()
    w.show()
    QTimer.singleShot(0,w.recover)
    sys.exit(app.exec())
