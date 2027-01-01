"""Queue orchestration stays on the GUI thread. Each worker receives a deep copy."""
from copy import deepcopy
from pathlib import Path
from datetime import datetime
from PySide6.QtCore import Qt,QUrl,QTimer,QObject,QItemSelectionModel
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QApplication,QCheckBox,QFileDialog,QInputDialog,QLabel,QLineEdit,
    QListWidget,QPlainTextEdit,QAbstractItemView,QMessageBox)
from studio7 import row,btn,combo,edit,yes,ask,selected,add_row,run
from queue7 import Worker,enqueue,restore,lookup,RETRY
from library7 import CONFIG,revision
from review7 import Program
from deliver7 import limit_rate
from sharing7 import clean,documents,names
from project import clock_text,check


class Delivery(QObject):
    def __init__(self,w,page,share):
        super().__init__(w)
        self.w = w
        self.page = page.parentWidget()
        self.queue = w.lib['queue']
        restore(self.queue)
        self.paused = True
        self.configs = w.lib.setdefault('outputs',{'画質優先':CONFIG.copy(),
            '標準':dict(CONFIG,height=720),'軽量':dict(CONFIG,height=480,fps=30,crf=24),
            '目標容量指定':dict(CONFIG,height=720,fps=30,limit=10),'カスタム':CONFIG.copy()})
        top = row(page)
        self.preset = combo(top,list(self.configs))
        self.preset.setCurrentText(w.lib.get('selected','画質優先'))
        btn(top,'設定・保存',self.settings)
        btn(top,'振り返りを複数追加',self.batch)
        btn(w.actions,'選択をキューへ',lambda:self.add(w.chosen()))
        btn(w.reviews.actions,'キューへ追加',lambda:self.add([w.reviews.current()]))
        bar = row(page)
        self.folder = QLineEdit(w.lib.get('folder',str(Path(__file__).resolve().parents[1]/'exports'/clean(w.w.name)/datetime.now().strftime('%Y%m%d-%H%M%S'))))
        bar.addWidget(self.folder,1)
        btn(bar,'セッション先',self.browse)
        self.policy = combo(bar,['連番','スキップ','上書き'])
        self.keep = QCheckBox('容量超過版も別名で保持')
        bar.addWidget(self.keep)
        self.list = QListWidget()
        self.list.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.list.currentRowChanged.connect(self.details)
        page.addWidget(self.list,1)
        self.detail = QPlainTextEdit()
        self.detail.setReadOnly(True)
        self.detail.setMaximumHeight(115)
        page.addWidget(self.detail)
        line = row(page)
        btn(line,'上へ',lambda:self.move(-1))
        btn(line,'下へ',lambda:self.move(1))
        btn(line,'待機から削除',self.remove)
        btn(line,'別名・出力先',self.rename)
        btn(line,'再生',lambda:self.open(False))
        btn(line,'フォルダー',lambda:self.open(True))
        bar = row(page)
        btn(bar,'開始',self.start)
        btn(bar,'現在を取消',self.cancel)
        btn(bar,'残りを停止',self.stop)
        btn(bar,'失敗のみ再試行',lambda:self.retry(True))
        btn(bar,'選択を再試行',lambda:self.retry(False))
        self.failstop = QCheckBox('個別失敗でも停止')
        bar.addWidget(self.failstop)
        self.build_share(share)
        self.refresh()
        w.tabs.currentChanged.connect(lambda:self.refresh() if w.tabs.currentWidget()==self.page else None)

    def settings(self):
        current = self.preset.currentText()
        d = self.configs[current]
        fields = [('name','保存名（変更で新規）',current),
            ('height','解像度 p',d['height'],[480,720,1080]),('fps','fps',d['fps'],[30,60]),
            ('crf','画質 CRF',d['crf']),('aac','音声 kbps',d['aac'],[64,96,128,160,192,256]),
            ('limit','目標容量（0はCRF）',d['limit'],[0,10,25,50,100],True),
            ('unit','単位  MB=10⁶ / MiB=2²⁰',d['unit'],['MB','MiB'])]
        a = edit(self.w,'出力設定・登録済みジョブには影響しません',fields)
        if a:
            name = a.pop('name').strip()
            check(name and 0<=a['crf']<=51 and 0<=a['limit']<=100000,'設定値が不正です')
            self.configs[name] = a
            self.preset.clear()
            self.preset.addItems(list(self.configs))
            self.preset.setCurrentText(name)
            self.w.lib['selected'] = name
            self.w.changed()

    def browse(self):
        path = QFileDialog.getExistingDirectory(self.w,'出力先',self.folder.text())
        if path:
            self.folder.setText(path)

    def batch(self):
        rows = self.w.reviews.items
        check(rows,'構成案を作成してください')
        a = edit(self.w,'キューへ追加',[(r['id'],r['name'],False) for r in rows])
        if a:
            self.add([r for r in rows if a[r['id']]])

    def add(self,items):
        check(items and self.folder.text().strip(),'対象とセッション先を指定してください')
        p = self.w.w.snapshot()
        cfg = self.configs[self.preset.currentText()]
        pending = []
        warnings = []
        for obj in items:
            plan = Program(p,obj,cfg)
            msg = limit_rate(plan)[2]
            if msg:
                warnings.append(obj['name']+'  '+msg)
            pending.append(enqueue(p,obj,self.folder.text(),cfg,policy=self.policy.currentText(),keep=self.keep.isChecked()))
        if not yes(self.w,'\n'.join(warnings+[f"{len(pending)}件を「{self.preset.currentText()}」で登録しますか？ 設定変更は出力キューで行い、再登録してください。"])):
            return
        self.queue.extend(pending)
        self.w.lib.update(folder=self.folder.text(),selected=self.preset.currentText())
        for obj in items:
            if 'items' in obj:
                obj['config'] = deepcopy(cfg)
                item = next(j for j in pending if j['ref']==obj['id'])
                item['revision'] = revision(p,obj)
        self.w.changed()
        self.w.tabs.setCurrentWidget(self.page)
        self.refresh()

    def details(self,*args):
        if not hasattr(self,'detail'):
            return
        i = self.list.currentRow()
        if i<0 or i>=len(self.queue):
            self.detail.clear()
            return
        j = self.queue[i]
        c = j['config']
        path = j.get('path',str(Path(j['root'])/j['kind']/j['file']))
        self.detail.setPlainText(f"{path}\n{names(self.w.w.snapshot(),j['targets'])}  {clock_text(j['duration'])}  {c['height']}p{c['fps']}  "
            f"CRF {c['crf']} / 目標 {c['limit'] or 'なし'} {c['unit']} / AAC {c['aac']}k\n経過 {j['elapsed']}秒  残り約 {j.get('eta') or '—'}秒\n{j['error']}")

    def refresh(self):
        focus = self.list.currentItem()
        current = focus.data(Qt.UserRole) if focus else None
        ids = selected(self.list)
        p = self.w.w.snapshot()
        self.list.blockSignals(True)
        self.list.clear()
        for j in self.queue:
            try:
                suffix = '　旧版' if revision(p,lookup(p,j))!=j['revision'] else ''
            except ValueError:
                suffix = '　参照なし'
            item = add_row(self.list,f"{j.get('stage') or j['status']}  {j['progress']}%    {j['name']}   {j['file']}"+suffix,j['id'])
            item.setSelected(j['id'] in ids)
        self.list.blockSignals(False)
        if self.queue:
            index = next((i for i,j in enumerate(self.queue) if j['id']==current),0)
            self.list.setCurrentRow(index,QItemSelectionModel.NoUpdate if ids else QItemSelectionModel.ClearAndSelect)
        self.details()

    def current(self):
        i = self.list.currentRow()
        check(0<=i<len(self.queue),'ジョブを選択してください')
        return self.queue[i]

    def move(self,step):
        check(not self.w.job,'停止後に変更してください')
        i = self.queue.index(self.current())
        k = max(0,min(len(self.queue)-1,i+step))
        check(self.queue[i]['status']=='待機中','待機中のジョブを選択してください')
        self.queue.insert(k,self.queue.pop(i))
        self.refresh()
        self.w.changed()

    def remove(self):
        check(not self.w.job,'停止後に変更してください')
        ids = selected(self.list)
        self.queue[:] = [j for j in self.queue if j['id'] not in ids or j['status'] not in ('待機中',*RETRY)]
        self.refresh()
        self.w.changed()

    def rename(self):
        check(not self.w.job,'停止後に変更してください')
        j = self.current()
        check(j['status'] in ('待機中',*RETRY),'待機中のジョブを選択してください')
        a = edit(self.w,'出力先',[('name','ファイル名',j['file'][:-4]),('root','セッション',j['root']),
             ('policy','競合時',j['policy'],['連番','スキップ','上書き'])])
        if a:
            check(a['root'].strip(),'出力先が必要です')
            j.update(file=clean(a['name'])+'.mp4',root=a['root'],policy=a['policy'])
            self.w.changed()
            self.refresh()

    def open(self,folder):
        j = self.current()
        path = Path(j.get('path',''))
        check(j['status']=='完了' and path.is_file() and path.suffix.lower()=='.mp4','完成動画が見つかりません')
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path.parent if folder else path)))

    def start(self):
        check(not self.w.job,'生成中です')
        check(any(j['status']=='待機中' for j in self.queue),'待機中のジョブがありません')
        self.paused = False
        self.next()

    def stop(self):
        self.paused = True
        self.w.status.setText('現在のジョブの後で停止します')

    def cancel(self):
        if self.w.job:
            self.w.job.requestInterruption()

    def retry(self,failed):
        check(not self.w.job,'停止後に再試行してください')
        p = self.w.w.snapshot()
        candidates = [j for j in self.queue if (j['status']=='失敗' if failed else
                      j['id'] in selected(self.list) and j['status'] in RETRY)]
        check(candidates,'再試行できるジョブがありません')
        if not yes(self.w,'選択したジョブを現在の内容で最初から再生成しますか？'):
            return
        for j in candidates:
            try:
                obj = lookup(p,j)
                new = enqueue(p,obj,j['root'],j['config'],j['file'],j['policy'],j['keep'])
                j.clear()
                j.update(new)
            except Exception as exc:
                j['error'] = str(exc)
        self.refresh()
        self.w.changed()
        if any(j['status']=='待機中' for j in self.queue):
            self.start()
        else:
            self.w.status.setText('再登録できません。ジョブのエラーを確認してください')

    def next(self):
        w = self.w
        j = next((v for v in self.queue if v['status']=='待機中'),None)
        if not j or self.paused:
            w.status.setText('キュー停止' if self.paused else '処理終了。各結果を確認してください')
            return
        approved = False
        if j['policy']=='上書き':
            approved = yes(w,str(Path(j['root'])/j['kind']/j['file'])+' を検証成功後に上書きしますか？')
            if not approved:
                self.stop()
                return
        self.active = j
        j.update(status="事前検査中",stage="事前検査中")
        w.w.changed()
        w.job = Worker(w,w.w.snapshot(),j,approved)
        w.job.update.connect(self.update)
        w.job.finished.connect(self.finished)
        w.job.start()

    def update(self,data):
        changed = self.active['status']!=data['status']
        self.active.update(data)
        if changed:
            self.w.w.changed()
        self.refresh()

    def finished(self):
        worker = self.w.job
        self.update(worker.item)
        self.w.job = None
        worker.deleteLater()
        j = self.active
        if j['status']=='完了':
            self.w.lib['history'][j['ref']] = dict(revision=j['revision'],path=j['path'],finished=j['finished'])
        self.w.changed()
        self.paused |= worker.halt or (j['status']=='失敗' and self.failstop.isChecked())
        self.next()

    def build_share(self,page):
        bar = row(page)
        self.kind = combo(bar,['Discord.txt','YouTubeチャプター.txt','YouTube説明.txt','振り返りレポート.md','振り返りレポート.txt'])
        self.url = QLineEdit()
        self.url.setPlaceholderText('共有URL（任意・Discordのみ）')
        bar.addWidget(self.url)
        btn(bar,'構成から生成',lambda:self.generate(self.w.reviews.current()))
        btn(bar,'選択クリップ',lambda:self.generate(self.w.chosen()[0]))
        self.text = QPlainTextEdit()
        page.addWidget(self.text)
        bar = row(page)
        btn(bar,'コピー',lambda:QApplication.clipboard().setText(self.text.toPlainText()))
        btn(bar,'UTF-8保存',self.save_text)

    def generate(self,obj):
        if not self.confirm_text():
            return
        docs,warnings = documents(Program(self.w.w.snapshot(),obj),self.url.text())
        self.text.setPlainText(docs[self.kind.currentText()])
        self.text.document().setModified(False)
        self.w.status.setText(' / '.join(warnings) or '共有前に内容を確認してください')

    def save_text(self):
        path = QFileDialog.getSaveFileName(self.w,'共有文を保存',self.kind.currentText(),'Text (*.txt);;Markdown (*.md)')[0]
        if path:
            check(Path(path).suffix.lower() in ('.md','.txt'),'txt または md を指定してください')
            with open(path,'x',encoding='utf8') as f:
                f.write(self.text.toPlainText())
            self.text.document().setModified(False)
            return True

    def confirm_text(self):
        if not self.text.document().isModified():
            return True
        answer = QMessageBox.question(self.w,'編集した共有文','ファイルに保存しますか？',
            QMessageBox.Save|QMessageBox.Discard|QMessageBox.Cancel,QMessageBox.Save)
        return answer==QMessageBox.Discard or (answer==QMessageBox.Save and self.save_text())

