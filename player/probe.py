from pathlib import Path
import sys
from PySide6.QtWidgets import QApplication, QLabel
from PySide6.QtCore import QUrl, QTimer
from PySide6.QtGui import QPainter, QPixmap, Qt
from PySide6.QtMultimedia import QMediaPlayer, QAudioOutput, QVideoSink

app = QApplication([])
canvas = QLabel()
slots = []
counts = [0]*3
for i, name in enumerate('ABC'):
    p, a, s = QMediaPlayer(), QAudioOutput(), QVideoSink()
    slots.append((p,a,s))
    p.setAudioOutput(a)
    p.setVideoSink(s)
    s.videoFrameChanged.connect(lambda f,i=i: counts.__setitem__(i,counts[i]+1))
    p.setSource(QUrl.fromLocalFile(str(Path(f'samples/検証 {name}.mp4').resolve())))
    a.setMuted(True)
    p.pause()

def step(k=0):
    print(k, counts, [(p.position(),s.videoFrame().startTime()//1000,a.isMuted()) for p,a,s in slots],flush=True)
    if k == 5:
        app.quit()
        return
    for i,(p,a,s) in enumerate(slots):
        a.setMuted(i != k-1)
        if k == 0 or k == 4:
            p.pause()
            p.setPosition([0,7000,13000][i]+(2345 if not k else 5123))
        else:
            p.setPlaybackRate(1 if '--steady' in sys.argv else [0,.5,1,2][k])
            p.play()
    if k:
        pix = QPixmap.fromImage(slots[(k-1)%3][2].videoFrame().toImage().scaledToWidth(640))
        painter = QPainter(pix)
        painter.setPen(Qt.yellow)
        painter.drawLine(100,220,540,220)
        painter.end()
        canvas.setPixmap(pix)
        canvas.grab().save(f'samples/{k}.png')
    QTimer.singleShot(1000,lambda:step(k+1))

QTimer.singleShot(1800,step)
app.exec()
