"""Project lifecycle around the existing synchronized review window."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import uuid4
import csv
from copy import deepcopy

from PySide6.QtCore import Qt,QTimer,QEvent,QSettings,QStandardPaths
from PySide6.QtWidgets import (QApplication,QMessageBox,QFileDialog,QInputDialog,
    QMenu,QPushButton,QLabel,QWidget,QHBoxLayout,QLineEdit,QPlainTextEdit,
    QTextEdit,QAbstractSpinBox,QDialog,QFormLayout,QCheckBox,QSpinBox,
    QDialogButtonBox,QProgressDialog)

from main import Window
from controller import Controller
from sync_core import Mapping
from project import (Source,Project,DEFAULT_CATEGORIES,valid_ink,valid_mark,check,
                     resolve_sources,read,save,atomic,filtered,report,clock_text)
from review_panel import ReviewPanel


class DesktopWindow(Window):
    active = False

    def __init__(self,folder=None):
        super().__init__()
        self.folder = Path(folder or QStandardPaths.writableLocation(
            QStandardPaths.AppLocalDataLocation))/'ApexCoach'
        self.folder.mkdir(parents=True,exist_ok=True)
        self.settings = QSettings(str(self.folder/'preferences.ini'),QSettings.IniFormat)
        self.writer = ThreadPoolExecutor(max_workers=1,thread_name_prefix='project-save')
        self.job = None
        self.confirming = False
        self.replacing = False
        self.reset_data()
        row = QHBoxLayout()
        self.layout_.insertLayout(0,row)
        menu_button = QPushButton('プロジェクト')
        row.addWidget(menu_button)
        menu = QMenu(menu_button)
        menu_button.setMenu(menu)
        menu.addAction('新規    Ctrl+N',self.new)
        menu.addAction('開く…    Ctrl+O',self.choose_project)
        menu.addAction('現在位置から解説クリップを作成',lambda:self.edit_clip())
        menu.addAction('解説クリップを再編集…',lambda:self.edit_clip(existing=True))
        menu.addAction('解説クリップ管理・振り返り…',self.manage_clips)
        self.recent = menu.addMenu('最近開いたプロジェクト')
        self.recent.aboutToShow.connect(self.recent_list)
        menu.addAction('保存    Ctrl+S',lambda:self.write())
        menu.addAction('名前を付けて保存…    Ctrl+Shift+S',lambda:self.write(as_new=True))
        menu.addAction('プロジェクト名を変更…',self.rename)
        menu.addAction('自動保存の設定…',self.options)
        menu.addAction('復旧データを確認…',self.recover)
        menu.addAction('閉じる',self.new)
        self.label = QLabel()
        self.label.setTextFormat(Qt.PlainText)
        self.label.setMinimumWidth(110)
        row.addWidget(self.label,1)
        self.save_button = self.button(row,'保存',lambda:self.write())
        self.back = self.button(row,'前の印',lambda:self.notes_ui.adjacent(False))
        self.add = self.button(row,'＋ ブックマーク M',lambda:self.notes_ui.add())
        self.forward = self.button(row,'次の印',lambda:self.notes_ui.adjacent(True))
        self.show_notes = self.button(row,'一覧・メモ',lambda:self.toggle_notes())
        self.show_notes.setCheckable(True)
        self.output = QPushButton('出力')
        row.addWidget(self.output)
        self.exports = QMenu(self.output)
        self.output.setMenu(self.exports)
        self.exports.aboutToShow.connect(self.export_menu)
        holder = QWidget()
        area = QHBoxLayout(holder)
        area.setContentsMargins(0,0,0,0)
        self.layout_.replaceWidget(self.canvas,holder)
        area.addWidget(self.canvas,1)
        self.notes_ui = ReviewPanel(self)
        area.addWidget(self.notes_ui)
        self.autosave_timer = QTimer(self)
        self.autosave_timer.setTimerType(Qt.PreciseTimer)
        self.autosave_timer.timeout.connect(self.autosave)
        self.set_autosave(self.settings.value('enabled',True,type=bool),
                          self.settings.value('seconds',60,type=int))
        self.active = True
        self.refresh()

    def reset_data(self):
        self.path = None
        self.name = '新しい分析'
        self.anchor_id = uuid4().hex
        self.notes = {}
        self.marks = []
        self.clips = []
        self.library = {}
        self.categories = list(DEFAULT_CATEGORIES)
        self.model = None
        self.version = self.written = self.backed = 0
        self.recovery = self.folder/(uuid4().hex+'.autosave.apexcoach')
        self.message = ''
        self.last = None
        self.token = None
        self.auto_count = 0

    def reviewing(self):
        return bool(self.model and self.c and self.c.mapping is self.model and
                    not self.preview and not self.picking and not self.adjustment and not self.c.error)

    def changed(self):
        if self.model:
            self.version += 1

    @property
    def dirty(self):
        return self.version!=self.written

    def info(self,message):
        self.message = message
        self.label.setToolTip(message)

    def observe(self):
        if not self.model:
            return
        c = self.c
        if self.reviewing():
            self.last = (c.t,'ABC'[c.active],c.rate,self.automatic.isChecked(),
                         self.mute.isChecked(),self.volume.value())
        token = (self.last,self.drawing.book.revision,tuple(f.text() for f in self.names))
        if token!=self.token:
            self.token = token
            self.changed()

    def refresh(self):
        super().refresh()
        if not self.active:
            return
        self.observe()
        if self.job and self.job[0].done():
            self.finish()
        ready = self.reviewing()
        for b in (self.add,self.back,self.forward,self.show_notes,self.output):
            b.setEnabled(ready)
        self.save_button.setEnabled(bool(self.model and not self.job))
        if not ready and not self.notes_ui.isHidden():
            self.toggle_notes(False)
        state = ('保存処理中' if self.job else '未保存' if self.dirty else
                 '保存済み' if self.path else '未設定')
        text = f'{self.name}　{state}　{self.message}'
        if self.drawing.book.near_limit():
            text = '描画容量残り15%以下　'+text
        self.label.setText(self.label.fontMetrics().elidedText(text,Qt.ElideRight,max(100,self.label.width())))
        self.label.setToolTip(text)

    def toggle_notes(self,on=None):
        if on is None:
            on = self.notes_ui.isHidden()
        if on:
            self.notes_ui.rebuild()
        self.notes_ui.setVisible(on)
        self.show_notes.setChecked(on)
        self.setFocus()

    def pause(self):
        self.sound.stop()
        if self.c and self.c.want:
            if self.c.state=='PLAYING':
                self.c.hold()
            else:
                self.c.seek(self.c.t,False)

    def commit(self):
        editing = self.adjustment or self.picking
        super().commit()
        if not editing and self.base and self.c.mapping is self.base:
            self.model = self.base
            self.changed()
            self.check_links()

    def install(self,mapping,ranges):
        super().install(mapping,ranges)
        self.model = mapping
        self.changed()
        self.check_links()

    def check_links(self):
        self.notes_ui.rebuild()
        bad = sum(not valid_mark(self.model,b) for b in self.marks)
        drawings = sum(not valid_ink(self.model,k,t) for k,(t,_) in self.drawing.book.saved.items())
        self.info(f'要確認：印 {bad} / 描画 {drawings}' if bad or drawings else '')

    def snapshot(self):
        self.observe()
        check(self.model and self.last,'3本の同期設定を適用してください')
        sources = tuple(Source('ABC'[i],self.names[i].text(),str(s.path.resolve()),
                               s.length,*s.identity) for i,s in enumerate(self.c.slots))
        state = dict(zip(('t','view','rate','auto','mute','volume'),self.last))
        drawings = tuple((k,t,lines) for k,(t,lines) in self.drawing.book.saved.items())
        return Project(self.name,sources,tuple(self.saved),tuple(self.matches),tuple(self.ranges),
                       self.notes.copy(),tuple(self.marks),drawings,tuple(self.categories),
                       state,self.anchor_id,tuple(self.clips),deepcopy(self.library))

    def manage_clips(self):
        if not self.reviewing():
            QMessageBox.information(self,'解説','同期設定を適用してください')
            return
        from studio7 import Studio
        self.pause()
        dialog = Studio(self)
        dialog.exec()
        dialog.deleteLater()

    def edit_clip(self,mark=None,existing=False):
        from copy import deepcopy
        from clips import create
        from clip_editor import ClipEditor
        try:
            check(self.reviewing(),'同期設定を適用してください')
            self.pause()
            p = self.snapshot()
            if existing:
                check(self.clips,'解説クリップがありません')
                choices = [f"{i+1}  {c['view']}  {c['name']}" for i,c in enumerate(self.clips)]
                choice,ok = QInputDialog.getItem(self,'解説クリップ','再編集',choices,0,False)
                if not ok:
                    return
                c = deepcopy(self.clips[choices.index(choice)])
            else:
                c,trim = create(p,mark)
                if trim:
                    QMessageBox.information(self,'範囲調整','試合・同期区間・スキップの境界に合わせて範囲を調整しました')
            editor = ClipEditor(self,p,c,fresh=not existing)
            editor.exec()
            editor.deleteLater()
        except Exception as exc:
            QMessageBox.warning(self,'解説クリップ',str(exc))

    def rename(self):
        name,ok = QInputDialog.getText(self,'プロジェクト名','名前（120文字以内）',text=self.name)
        if ok and name.strip():
            self.name = name.strip()[:120]
            self.changed()

    def set_autosave(self,enabled,seconds):
        seconds = min(3600,max(10,seconds))
        self.settings.setValue('enabled',enabled)
        self.settings.setValue('seconds',seconds)
        self.autosave_timer.setInterval(seconds*1000)
        if enabled:
            self.autosave_timer.start()
        else:
            self.autosave_timer.stop()

    def options(self):
        d = QDialog(self)
        d.setWindowTitle('自動保存')
        box = QFormLayout(d)
        enabled = QCheckBox('未保存の変更を復旧用に保存')
        enabled.setChecked(self.autosave_timer.isActive())
        seconds = QSpinBox()
        seconds.setRange(10,3600)
        seconds.setValue(self.autosave_timer.interval()//1000)
        box.addRow(enabled)
        box.addRow('間隔（秒）',seconds)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok|QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText('適用')
        buttons.button(QDialogButtonBox.Cancel).setText('キャンセル')
        buttons.accepted.connect(d.accept)
        buttons.rejected.connect(d.reject)
        box.addRow(buttons)
        if d.exec():
            self.set_autosave(enabled.isChecked(),seconds.value())
        d.deleteLater()

    def autosave(self):
        self.observe()
        if self.model and self.dirty and self.version!=self.backed and not self.job and not self.replacing and not self.confirming:
            self.write(auto=True)

    def write(self,path=None,as_new=False,auto=False):
        if not self.model:
            self.info('同期設定を適用してください')
            return False
        if self.job:
            self.info('保存処理中です。完了後に再度保存してください')
            return False
        dest = self.recovery if auto else path or (None if as_new else self.path)
        if not dest:
            dest = QFileDialog.getSaveFileName(self,'プロジェクト保存',self.name+'.apexcoach',
                                                'プロジェクト (*.apexcoach)')[0]
            if not dest:
                return False
        dest = Path(dest).absolute()
        if dest.suffix.lower()!='.apexcoach':
            dest = Path(str(dest)+'.apexcoach')
            if dest.exists() and QMessageBox.question(self,'上書きの確認',f'{dest.name} を上書きしますか？')!=QMessageBox.Yes:
                return False
        if not auto and dest.name.endswith('.autosave.apexcoach'):
            self.info('復旧用ファイルとは別の名前を指定してください')
            return False
        from dataclasses import replace
        snapshot = replace(self.snapshot(),clips=deepcopy(tuple(self.clips)))
        self.job = (self.writer.submit(save,snapshot,dest),self.version,dest,auto)
        self.info('自動保存中' if auto else '保存中')
        return True

    def finish(self):
        if not self.job:
            return True
        job,version,dest,auto = self.job
        self.job = None
        try:
            job.result()
        except Exception as e:
            self.info('保存失敗 '+str(e))
            return False
        self.observe()
        if auto:
            self.auto_count += 1
            self.backed = version
            self.info('復旧データを更新')
        else:
            self.path = dest
            self.written = version
            self.remember(dest)
            self.info('保存後に変更あり' if self.dirty else '保存完了')
            if not self.dirty:
                self.cleanup_backup()
        return True

    def cleanup_backup(self):
        try:
            self.recovery.unlink(missing_ok=True)
        except OSError:
            self.info('復旧ファイルが残っています')

    def confirm(self):
        self.confirming = True
        try:
            return self.confirm_changes()
        finally:
            self.confirming = False

    def confirm_changes(self):
        self.pause()
        self.observe()
        self.finish()
        if not self.dirty:
            return True
        answer = QMessageBox.question(self,'変更の確認','変更を保存しますか？',
            QMessageBox.Save|QMessageBox.Discard|QMessageBox.Cancel,QMessageBox.Cancel)
        if answer==QMessageBox.Save:
            return self.write() and self.finish() and not self.dirty
        return answer==QMessageBox.Discard

    def clear_session(self):
        self.finish()
        self.cleanup_backup()
        self.shutdown()
        if self.c is not None:
            # Release cyclic native codec objects after retiring the old session.
            import gc
            from PySide6.QtCore import QTimer
            QTimer.singleShot(100, lambda: gc.collect())
        self.c = None
        self.toggle_notes(False)
        self.drawing.reset()
        self.matches,self.ranges,self.saved,self.base = (),[],None,None
        self.adjustment = self.picking = None
        self.preview = False
        self.listing.clear()
        self.slider.bands = ()
        self.automatic.setChecked(False)
        self.reset_data()
        self.notes_ui.rebuild(True)
        self.autosave_timer.setInterval(self.autosave_timer.interval())

    def new(self):
        if self.confirm():
            self.clear_session()
            self.paths = ['']*3
            for i,f in enumerate(self.names):
                f.setText('ABC'[i])
                self.files[i].setText('未選択')
                self.files[i].setToolTip('')
            self.panel.show()
            self.refresh()

    def load(self):
        if not all(self.paths) or not self.confirm():
            return
        title = self.name
        self.clear_session()
        self.name = title
        super().load()

    def remember(self,path):
        items = self.settings.value('recent',[],type=list)
        self.settings.setValue('recent',([str(path)]+[p for p in items if p!=str(path)])[:10])

    def recent_list(self):
        self.recent.clear()
        for name in self.settings.value('recent',[],type=list):
            self.recent.addAction(name,lambda checked=False,p=name:self.open_project(p))
        if self.recent.isEmpty():
            self.recent.addAction('履歴なし').setEnabled(False)

    def choose_project(self):
        path = QFileDialog.getOpenFileName(self,'プロジェクトを開く','','プロジェクト (*.apexcoach)')[0]
        if path:
            self.open_project(path)

    def ask_source(self,source,warning,folder):
        if warning:
            QMessageBox.warning(self,'素材不一致',f'{source.view} のサイズまたは内容が異なります。元の動画を指定してください。')
        return QFileDialog.getOpenFileName(self,source.view+' の素材を再指定：'+Path(source.relative or source.path).name,
            str(folder),'動画 (*.mp4 *.mov *.webm *.mkv);;すべて (*)')[0]

    def prepare(self,p,paths):
        # Keep the current project alive until the replacement has synchronized.
        candidate = Controller(paths)
        progress = QProgressDialog('素材と同期位置を確認中…','キャンセル',0,0,self)
        progress.setWindowTitle('読み込み')
        progress.setMinimumDuration(0)
        timer = QTimer(progress)
        mapping = p.mapping()
        def poll():
            candidate.tick()
            if candidate.error:
                progress.reject()
            elif candidate.state=='PAUSED' and candidate.mapping is None:
                for s,src in zip(candidate.slots,p.sources):
                    if s.length!=src.duration or s.identity!=(src.size,src.digest):
                        candidate.fail('動画の長さまたは内容が異なります')
                        progress.reject()
                        return
                candidate.rate = p.state['rate']
                candidate.use(mapping,p.state['t'],False,p.skips)
                candidate.select('ABC'.index(p.state['view']))
            elif candidate.state in ('PAUSED','GAP'):
                progress.accept()
        timer.timeout.connect(poll)
        timer.start(12)
        ok = progress.exec()
        timer.stop()
        progress.deleteLater()
        if not ok:
            candidate.close()
            if candidate.error:
                raise ValueError(candidate.error)
            return None
        return candidate

    def open_project(self,path,recovery=False):
        path = Path(path).absolute()
        recovery = recovery or path.name.endswith('.autosave.apexcoach')
        self.replacing = True
        try:
            if not self.confirm():
                return False
            p = read(path)
            paths = resolve_sources(p.sources,path.parent,self.ask_source)
            if not paths:
                self.info('素材未指定のためプロジェクトの切り替えを中止しました')
                return False
            candidate = self.prepare(p,paths)
            if candidate is None:
                return False
            self.clear_session()
            self.c = candidate
            self.model = candidate.mapping
            self.paths = paths
            self.name,self.anchor_id = p.name,p.anchor_id
            self.clips = list(p.clips)
            self.library = deepcopy(p.library)
            self.notes,self.marks,self.categories = p.notes.copy(),list(p.marks),list(p.categories)
            self.saved = list(p.offsets)
            self.base = Mapping([s.duration for s in p.sources],self.saved) if p.matches else self.model
            for i,s in enumerate(p.sources):
                self.names[i].setText(s.name)
                self.points[i].setMaximum(s.duration-1)
                self.points[i].setValue(self.saved[i])
                self.files[i].setText(Path(paths[i]).name)
                self.files[i].setToolTip(paths[i])
            self.panel.hide()
            self.volume.setValue(p.state['volume'])
            self.mute.setChecked(p.state['mute'])
            self.automatic.setChecked(p.state['auto'])
            for k,t,lines in p.drawings:
                self.drawing.book.confirm(k,t,lines)
            super().install(self.model,list(p.skips),prepared=True)
            self.check_links()
            if recovery:
                if path.parent==self.folder and path.name.endswith('.autosave.apexcoach'):
                    self.recovery = path
                self.info('復旧済み。正式保存してください')
            else:
                self.path = path
                self.remember(path)
            self.refresh()
            if not recovery and all(not s.path or Path(s.path)==Path(v) for s,v in zip(p.sources,paths)):
                self.written = self.version
            return True
        except (ValueError,OSError) as e:
            self.info('読込失敗 '+str(e))
            QMessageBox.warning(self,'プロジェクトを開けません',str(e))
            return False
        finally:
            self.replacing = False

    def recover(self):
        files = sorted(self.folder.glob('*.autosave.apexcoach'),key=lambda p:p.stat().st_mtime,reverse=True)
        if not files:
            self.info('復旧データはありません')
        for path in files:
            if path==self.recovery:
                continue
            try:
                name = read(path).name
            except (ValueError,OSError):
                self.info('読めない復旧データがあります')
                continue
            if QMessageBox.question(self,'復旧','未保存の「'+name+'」を復旧しますか？')==QMessageBox.Yes:
                self.open_project(path,True)
                break

    def export_menu(self):
        self.exports.clear()
        self.exports.addAction('Markdown：全体',lambda:self.export('md'))
        self.exports.addAction('Markdown：全体と現在の画像',lambda:self.export('md',picture=True))
        for m in self.matches:
            self.exports.addAction('試合：'+m.name,lambda checked=False,k=m.id:self.export('md',match=k))
        for v in 'ABC':
            self.exports.addAction('プレイヤー：'+v,lambda checked=False,v=v:self.export('md',view=v))
        self.exports.addAction('ブックマーク CSV',lambda:self.export('csv'))
        self.exports.addAction('表示映像と描画 PNG',lambda:self.export('png'))

    def export(self,kind,path=None,match='',view='',picture=False):
        if not self.reviewing():
            return
        if kind=='png' or picture:
            self.pause()
            self.refresh()
            if not self.c.frames:
                return
            image = self.canvas.grab(self.canvas.video_rect())
        snapshot = self.snapshot()
        if not path:
            path = QFileDialog.getSaveFileName(self,'出力',self.name+'.'+kind,f'*.{kind}')[0]
            if not path:
                return
        dest = Path(path)
        if dest.suffix.lower()!='.'+kind:
            dest = Path(str(dest)+'.'+kind)
        try:
            check(all(dest.resolve()!=Path(s.path).resolve() for s in snapshot.sources),'素材に上書きできません')
            if kind=='png':
                check(image.save(str(dest),'PNG'),'画像の保存に失敗しました')
            elif kind=='csv':
                def dump(f):
                    f.write('\ufeff')
                    out = csv.writer(f)
                    out.writerow(['試合','時刻','視点','タイトル','分類','メモ'])
                    names = {m.id:m.name for m in snapshot.matches}
                    for b in filtered(snapshot.marks):
                        row = [names.get(b.match_id,'共通'),clock_text(b.t),b.view,b.title,b.category,b.memo]
                        out.writerow(["'"+x if x.lstrip().startswith(('=','+','-','@')) else x for x in row])
                atomic(dest,dump)
            else:
                text = report(snapshot,match,view)
                if picture:
                    companion = dest.with_name('frame-'+uuid4().hex+'.png')
                    check(image.save(str(companion),'PNG'),'画像の保存に失敗しました')
                    state = snapshot.state
                    text += f"\n## {state['view']}　{clock_text(state['t'])}\n\n![表示フレーム]({companion.name})\n"
                atomic(dest,lambda f:f.write(text))
            self.info('出力完了')
        except (ValueError,OSError) as e:
            self.info('出力失敗 '+str(e))

    def eventFilter(self,obj,e):
        if e.type()==QEvent.KeyPress and (QApplication.activeModalWidget() or QApplication.activePopupWidget()):
            return False
        if self.active and e.type()==QEvent.KeyPress and self.isActiveWindow():
            focus = self.focusWidget()
            if isinstance(focus,(QLineEdit,QPlainTextEdit,QTextEdit,QAbstractSpinBox)):
                if e.key()==Qt.Key_Escape:
                    self.setFocus()
                    return True
                return False
            if not e.isAutoRepeat():
                mods = e.modifiers()
                if mods & Qt.ControlModifier:
                    if e.key()==Qt.Key_S:
                        self.write(as_new=bool(mods & Qt.ShiftModifier))
                        return True
                    if e.key()==Qt.Key_N:
                        self.new()
                        return True
                    if e.key()==Qt.Key_O:
                        self.choose_project()
                        return True
                if e.key()==Qt.Key_M and mods==Qt.NoModifier and self.reviewing():
                    self.notes_ui.add()
                    return True
        return super().eventFilter(obj,e)

    def closeEvent(self,event):
        if not self.confirm():
            event.ignore()
            return
        self.cleanup_backup()
        self.writer.shutdown()
        super().closeEvent(event)
