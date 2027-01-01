import sys
from datetime import datetime
from PySide6.QtWidgets import (QApplication,QWidget,QGridLayout,QLabel,QLineEdit,
    QPushButton,QComboBox,QCheckBox,QProgressBar,QPlainTextEdit,QFileDialog,QMessageBox)
from PySide6.QtGui import QDesktopServices
from PySide6.QtCore import QUrl
from jobs import Job, Worker, ROOT, create, youtube


class Window(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle('Apex Coaching Player  |  アーカイブ取得')
        self.resize(900,610)
        self.worker = self.folder = None
        self.jobs = []
        self.closing = False
        g = QGridLayout(self)
        g.setContentsMargins(20,18,20,18)
        g.setSpacing(10)
        self.name = QLineEdit(datetime.now().strftime('%Y-%m-%d_%H%M%S'))
        self.base = QLineEdit(str(ROOT))
        self.height,self.fps = QComboBox(), QComboBox()
        self.height.addItems(['1080','720','480'])
        self.fps.addItems(['60','30'])
        self.full = QCheckBox('全編デコード検証')
        self.full.setChecked(True)
        self.version = QLabel('yt-dlp 確認中')
        self.updateBtn = QPushButton('更新')
        self.updateBtn.clicked.connect(lambda: self.start([],True))
        browse = QPushButton('参照')
        browse.clicked.connect(self.browse)
        self.openBtn = QPushButton('保存先を開く')
        self.openBtn.clicked.connect(self.open_dir)
        g.addWidget(QLabel('セッション名'),0,0)
        g.addWidget(self.name,0,1,1,4)
        g.addWidget(self.version,0,5)
        g.addWidget(self.updateBtn,0,6)
        g.addWidget(QLabel('保存先'),1,0)
        g.addWidget(self.base,1,1,1,4)
        g.addWidget(browse,1,5)
        g.addWidget(self.openBtn,1,6)
        for i,w in enumerate([QLabel('最大画質 (p)'),self.height,QLabel('最大 fps'),self.fps,self.full]):
            g.addWidget(w,2,i)
        self.settings = [self.name,self.base,browse,self.height,self.fps,self.full]
        self.rows = {}
        for i,k in enumerate('ABC'):
            r = 3+2*i
            url, bar, state, info = QLineEdit(),QProgressBar(),QLabel('未指定'),QLabel()
            url.setPlaceholderText('YouTube URL（空欄はスキップ）')
            self.settings.append(url)
            self.rows[k] = url,bar,state,info
            g.addWidget(QLabel(k+' 視点'),r,0)
            g.addWidget(url,r,1,1,6)
            g.addWidget(bar,r+1,1,1,3)
            g.addWidget(state,r+1,4)
            g.addWidget(info,r+1,5,1,2)
            info.setMaximumWidth(285)
            info.setWordWrap(True)
        self.go,self.stop,self.resume,self.retry = [QPushButton(t) for t in
            ['ダウンロード開始','中断','再開','失敗分を再試行']]
        for w,c,n in [(self.go,0,2),(self.stop,2,2),(self.resume,4,1),(self.retry,5,2)]:
            g.addWidget(w,9,c,1,n)
        self.go.clicked.connect(self.new)
        self.stop.clicked.connect(self.cancel)
        self.resume.clicked.connect(lambda: self.start(self.pending()))
        self.retry.clicked.connect(lambda: self.start(self.failed()))
        self.details = QPlainTextEdit()
        self.details.setReadOnly(True)
        self.details.setMaximumBlockCount(1200)
        g.addWidget(QLabel('詳細ログ'),10,0)
        g.addWidget(self.details,11,0,1,7)
        g.setColumnStretch(3,1)
        self.start([])

    def browse(self):
        path = QFileDialog.getExistingDirectory(self,'保存先',self.base.text())
        if path:
            self.base.setText(path)

    def open_dir(self):
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.folder or self.base.text())))

    def pending(self):
        return [j for j in self.jobs if j.state in ('中断','待機')]

    def failed(self):
        return [j for j in self.jobs if j.state == '失敗']

    def new(self):
        try:
            urls = {k:youtube(row[0].text().strip()) for k,row in self.rows.items()
                    if row[0].text().strip()}
            if not urls:
                raise ValueError('URLを1本以上入力してください')
            if (self.pending() or self.failed()) and QMessageBox.question(self,'新規取得',
                    '前回の再開・再試行を終了しますか？ 作業ファイルは残ります。') != QMessageBox.Yes:
                return
            self.folder = create(self.base.text(),self.name.text().strip())
        except FileExistsError:
            QMessageBox.warning(self,'保存先','同名のフォルダーがあります。別の名前を指定してください。')
            return
        except (OSError,ValueError) as e:
            QMessageBox.warning(self,'入力確認',str(e))
            return
        self.jobs = [Job(k,u,self.folder,int(self.height.currentText()),
                        int(self.fps.currentText()),self.full.isChecked()) for k,u in urls.items()]
        for k in self.rows:
            self.show_status(k,'待機' if k in urls else '未指定',0,'')
        self.details.appendPlainText(str(self.folder))
        self.start(self.jobs)

    def show_status(self,k,state,value,info):
        _,bar,label,extra = self.rows[k]
        if value >= 0:
            bar.setValue(value)
        label.setText(state)
        extra.setText(info)

    def start(self,jobs,update=False):
        self.worker = Worker(jobs,update)
        for w in self.settings+[self.go,self.resume,self.retry,self.updateBtn]:
            w.setEnabled(False)
        self.stop.setEnabled(bool(jobs))
        self.worker.status.connect(self.show_status)
        self.worker.log.connect(self.details.appendPlainText)
        self.worker.version.connect(self.set_version)
        self.worker.finished.connect(self.finish)
        self.worker.start()

    def set_version(self,v):
        self.version.setText('yt-dlp '+v)

    def finish(self):
        self.worker = None
        for w in self.settings+[self.go,self.updateBtn]:
            w.setEnabled(True)
        self.stop.setEnabled(False)
        self.resume.setEnabled(bool(self.pending()))
        self.retry.setEnabled(bool(self.failed()))
        if self.closing:
            self.close()

    def cancel(self):
        self.stop.setEnabled(False)
        if self.worker:
            self.worker.requestInterruption()

    def closeEvent(self,event):
        if self.worker:
            event.ignore()
            self.closing = True
            self.cancel()
        else:
            event.accept()


if __name__ == '__main__':
    app = QApplication(sys.argv)
    window = Window()
    window.show()
    sys.exit(app.exec())
