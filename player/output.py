from av.video.reformatter import VideoReformatter
from PySide6.QtCore import Qt, QRect
from PySide6.QtWidgets import QWidget
from PySide6.QtGui import QPainter, QImage
from PySide6.QtMultimedia import QAudioFormat, QAudioSink, QMediaDevices


class Canvas(QWidget):
    def __init__(self):
        super().__init__()
        self.frame = self.buffer = None
        self.image = QImage()
        self.message = "「素材選択」で3本の動画を指定してください"
        self.convert = VideoReformatter()
        self.on_paint = None
        self.overlay = None

    def present(self, frame, message=''):
        if self.frame is frame and (frame is not None or self.message==message):
            return
        self.frame, self.message = frame, message
        self.image = QImage()
        if frame is not None:
            self.buffer = self.convert.reformat(frame,format='bgra',threads=2).planes[0]
            self.image = QImage(self.buffer,frame.width,frame.height,
                                self.buffer.line_size,QImage.Format_RGB32)
        self.update()

    def video_rect(self):
        r = QRect(self.image.rect())
        if not self.image.isNull():
            r.setSize(r.size().scaled(self.size(),Qt.KeepAspectRatio))
            r.moveCenter(self.rect().center())
        return r

    def paintEvent(self,event):
        painter = QPainter(self)
        painter.fillRect(self.rect(),Qt.black)
        if self.image.isNull():
            painter.setPen(Qt.white)
            painter.drawText(self.rect(),Qt.AlignCenter,self.message)
        else:
            r = self.video_rect()
            painter.drawImage(r,self.image)
            if self.overlay:
                self.overlay.draw(painter,r)
        painter.end()
        if self.on_paint and self.frame is not None:
            self.on_paint(self.frame)


class Sound:
    def __init__(self):
        fmt = QAudioFormat()
        fmt.setChannelCount(2)
        fmt.setSampleRate(48000)
        fmt.setSampleFormat(QAudioFormat.Int16)
        device = QMediaDevices.defaultAudioOutput()
        self.available = not device.isNull() and device.isFormatSupported(fmt)
        self.key = None
        if self.available:
            self.sink = QAudioSink(device,fmt)
            self.sink.setBufferSize(48000*4//15)
            self.io = self.sink.start()
            self.available = bool(self.io)
            self.volume = None

    def stop(self):
        if self.key is not None:
            self.sink.setVolume(0)
            self.volume = 0
            self.key = None

    def pump(self,c,volume):
        if not self.available or not volume or c.state!='PLAYING' or not c.slots[c.active].sound:
            return self.stop()
        key = c.active,c.bar.generation
        start = round(c.targets()[c.active]*48/c.rates[c.active])
        if self.key!=key or abs(self.cursor-start)>4800:
            queued = (self.sink.bufferSize()-self.sink.bytesFree())//4
            self.cursor = start+queued
            self.key = key
        if self.volume!=volume:
            self.sink.setVolume(volume)
            self.volume = volume
        slot = c.slots[c.active]
        limit = min(start+min(1920,c.audio_remaining()),self.cursor+self.sink.bytesFree()//4)
        with slot.cv:
            while slot.audio and self.cursor<limit:
                pts,data = slot.audio[0]
                if pts+len(data)//4<=self.cursor:
                    slot.audio.popleft()
                    continue
                n = limit-self.cursor
                if pts>self.cursor:
                    chunk = bytes(4*min(n,pts-self.cursor))
                else:
                    offset = (self.cursor-pts)*4
                    chunk = data[offset:offset+n*4]
                count = self.io.write(chunk)
                if count<=0:
                    break
                self.cursor += count//4
