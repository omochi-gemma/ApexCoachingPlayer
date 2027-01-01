"""Small H.264 fixture with a burnt-in clock and machine-readable time strip."""
from pathlib import Path
import av
from PySide6.QtGui import QImage, QPainter, QColor, QGuiApplication
from PySide6.QtCore import Qt

ROOT = Path('samples/phase2')


def truth(i, local):
    if i==1:
        # 2% longer recording. Common [6000,8000) was cut from B.
        return round((local-7000)/1.02)+(2000 if local>=13120 else 0)
    return round(local)-(0 if i==0 else 13000)


def generate(i):
    name = 'ABC'[i]
    path = ROOT/f'{name}.mp4'
    if path.exists():
        raise FileExistsError(path)
    with av.open(str(path),'w') as out:
        stream = out.add_stream('libx264',rate=60)
        stream.cctx.width,stream.cctx.height = 480,270
        stream.cctx.pix_fmt = 'yuv420p'
        stream.cctx.options = {'preset':'ultrafast','g':'60'}
        img = QImage(480,270,QImage.Format_RGB32)
        for n in range([16,22,29][i]*60):
            t = truth(i,n*1000/60)
            img.fill(QColor('#1b2e43'))
            p = QPainter(img)
            for j in range(16):
                p.fillRect(16+j*28,16,24,24,Qt.white if (t+20000)>>j&1 else Qt.black)
            p.setPen(Qt.white)
            f = p.font()
            f.setPixelSize(28)
            p.setFont(f)
            p.drawText(img.rect(),Qt.AlignCenter,f'{name}    {t} ms    #{n}')
            p.end()
            frame = av.VideoFrame(480,270,'bgra')
            frame.planes[0].update(img.bits())
            frame.pts = n
            for packet in stream.encode(frame):
                out.mux(packet)
        for packet in stream.encode():
            out.mux(packet)


def read_strip(frame):
    y = frame.planes[0]
    data = memoryview(y)
    return sum(1<<j for j in range(16) if data[28*y.line_size+28+j*28]>128)-20000


if __name__=='__main__':
    app = QGuiApplication([])
    ROOT.mkdir(exist_ok=True,parents=True)
    for i in range(3):
        generate(i)
