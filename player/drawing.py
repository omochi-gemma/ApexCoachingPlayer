"""Annotation toolbar, pointer input and painting inside the video widget."""
from collections import OrderedDict
from math import atan2, cos, sin, hypot, ceil
from time import monotonic

from PySide6.QtCore import QEvent, QPointF, QRectF, Qt
from PySide6.QtGui import (QColor, QPainter, QPainterPath, QPainterPathStroker,
                           QPen, QPixmap, QPolygonF, QInputDevice, QIcon)
from PySide6.QtWidgets import (QWidget, QHBoxLayout, QPushButton, QCheckBox,
                               QColorDialog, QComboBox, QMenu)
from project import valid_ink
from annotations import Target, Stroke, Notebook, normalize, restore


TOOLS = {'pen':'ペン','marker':'蛍光','line':'直線','arrow':'矢印','circle':'円','ellipse':'楕円',
         'rect':'矩形','eraser':'消しゴム','laser':'レーザー'}
COLORS = ('#ff495f','#ffdf35','#48adff','#ffffff','#3ef1ac')
TABLET = {QEvent.TabletPress:'start', QEvent.TabletMove:'move', QEvent.TabletRelease:'end'}
MOUSE = {QEvent.MouseButtonPress:'start',QEvent.MouseButtonDblClick:'start',
         QEvent.MouseMove:'move', QEvent.MouseButtonRelease:'end'}


def geometry(s,rect):
    coords = [QPointF(*restore(rect,p)) for p in s.points]
    a,b = coords[0],coords[-1]
    path = QPainterPath()
    width = max(1.,s.width*rect[2])
    if s.tool=='rect':
        path.addRect(QRectF(a,b).normalized())
    elif s.tool=='circle':
        box = QRectF(a,b).normalized()
        radius = min(box.width(),box.height())/2
        path.addEllipse(box.center(),radius,radius)
    elif s.tool=='ellipse':
        path.addEllipse(QRectF(a,b).normalized())
    elif s.tool in ('line','arrow'):
        path.moveTo(a)
        path.lineTo(b)
        if s.tool=='arrow':
            angle = atan2(b.y()-a.y(),b.x()-a.x())
            length = min(hypot(b.x()-a.x(),b.y()-a.y())*.45,max(12,width*4))
            for delta in (-.52,.52):
                path.moveTo(b)
                path.lineTo(b.x()-length*cos(angle+delta),b.y()-length*sin(angle+delta))
    else:
        path.addPolygon(QPolygonF(coords))
    return path,coords,width


def paint_stroke(painter,s,rect):
    color = QColor(s.color)
    color.setAlphaF(s.opacity/100)
    width = max(1.,s.width*rect[2])
    pen = QPen(color,width,Qt.SolidLine,Qt.RoundCap,Qt.RoundJoin)
    if len(s.points)>1 and s.tool=='pen' and any(p[2]!=1 for p in s.points):
        # Connected paths avoid painting two round caps at every tablet sample.
        x,y,w,h = rect
        u,v,pressure = s.points[0]
        prev = None
        for a,b,p in s.points[1:]:
            bucket = max(1,round((pressure+p)*width*2))
            if prev!=bucket:
                if prev is not None:
                    painter.drawPath(path)
                pen.setWidthF(bucket/4)
                painter.setPen(pen)
                path = QPainterPath()
                path.moveTo(x+u*w,y+v*h)
                prev = bucket
            path.lineTo(x+a*w,y+b*h)
            u,v,pressure = a,b,p
        painter.drawPath(path)
        return
    path,coords,width = geometry(s,rect)
    painter.setPen(pen)
    if len(coords)==1 or path.isEmpty():
        pen.setWidthF(width*s.points[0][2])
        painter.setPen(pen)
        painter.drawPoint(coords[0])
    else:
        painter.drawPath(path)


def hits(s,rect,pos):
    path,coords,width = geometry(s,rect)
    radius = 7+width*.75
    if (coords[0]-pos).manhattanLength()<=radius:
        return True
    stroke = QPainterPathStroker()
    stroke.setWidth(2*radius)
    return stroke.createStroke(path).contains(pos)


class Drawing(QWidget):
    def __init__(self,window):
        super().__init__(window)
        self.w = window
        self.canvas = window.canvas
        self.canvas.overlay = self
        self.canvas.setMouseTracking(True)
        self.canvas.setTabletTracking(True)
        self.canvas.setAttribute(Qt.WA_AcceptTouchEvents)
        self.canvas.installEventFilter(self)
        self.tool = None
        self.last = 'pen'
        self.color = COLORS[0]
        self.allowed = False
        self.tablet_until = 0
        self.device = None
        self.pointer = None
        self.draft = []
        self.cache = OrderedDict()
        self.key = None
        self.book = Notebook()
        self.bar = QHBoxLayout(self)
        self.bar.setContentsMargins(0,0,0,0)
        self.bar.setSpacing(3)
        self.buttons = {}
        for key,name in TOOLS.items():
            b = window.button(self.bar,name,lambda key=key:self.choose(key))
            b.setCheckable(True)
            self.buttons[key] = b
        self.colors = window.button(self.bar,'色',self.palette_menu)
        self.set_color(self.color)
        self.line_width = self.combo(['細 2','中 4','太 8','極太 14'],1)
        self.opacity = self.combo(['100%','75%','50%','25%'],0)
        self.pressure = QCheckBox('筆圧')
        self.pressure.setChecked(True)
        self.bar.addWidget(self.pressure)
        self.undo_button = window.button(self.bar,'戻す',lambda:self.history(-1))
        self.redo_button = window.button(self.bar,'やり直す',lambda:self.history(1))
        self.clear_button = window.button(self.bar,'全消去',self.clear)
        self.jump_button = window.button(self.bar,'描画位置',self.locations)
        self.jump_button.setToolTip('確定した描画へ移動')
        self.hide()

    def combo(self,labels,index):
        box = QComboBox()
        box.addItems(labels)
        box.setCurrentIndex(index)
        box.setFocusPolicy(Qt.NoFocus)
        self.bar.addWidget(box)
        return box

    def set_color(self,value):
        self.color = value
        fg = '#111722' if QColor(value).lightness()>155 else '#ffffff'
        self.colors.setStyleSheet(f'background:{value};color:{fg};padding:5px')
        self.colors.setToolTip('描画色 '+value)

    def palette_menu(self):
        menu = QMenu(self)
        for color,name in zip(COLORS,['赤','黄','青','白','緑']):
            swatch = QPixmap(16,16)
            swatch.fill(QColor(color))
            menu.addAction(QIcon(swatch),name,lambda checked=False,c=color:self.set_color(c))
        custom = menu.addAction('カスタムカラー…')
        if menu.exec(self.colors.mapToGlobal(self.colors.rect().bottomLeft()))==custom:
            result = QColorDialog.getColor(QColor(self.color),self,'描画色')
            if result.isValid():
                self.set_color(result.name())

    def locations(self):
        menu = QMenu(self)
        for key,(t,strokes) in reversed(self.book.saved.items()):
            m = next((m for m in self.w.matches if m.id==key.match_id),None)
            if not valid_ink(self.w.c.mapping,key,t):
                menu.addAction(f'要確認　{key.view}  {t} ms').setEnabled(False)
                continue
            name = m.name if m else '共通'
            if m and not any(s.start<=t<s.end for s in m.segments):
                continue
            mapping = self.w.c.mapping
            if not mapping.low<=t<mapping.high:
                continue
            menu.addAction(f'{name}  {key.view}  {t} ms',lambda checked=False,k=key,t=t:self.jump(k,t))
        if not menu.isEmpty():
            menu.exec(self.jump_button.mapToGlobal(self.jump_button.rect().bottomLeft()))

    def jump(self,key,t):
        self.w.sound.stop()
        self.w.c.select('ABC'.index(key.view))
        self.w.c.seek(t,False)
        self.w.refresh()

    def reset(self):
        self.book = Notebook()
        self.key = None
        self.cache.clear()
        self.choose(None)

    def cancel(self):
        self.device = None
        self.draft = []
        self.pointer = None
        self.canvas.update()

    def choose(self,tool):
        if tool and not self.allowed:
            return
        self.cancel()
        self.tool = tool
        if tool and tool!='laser':
            self.last = tool
        self.setVisible(bool(tool))
        for k,b in self.buttons.items():
            b.setChecked(k==tool)
        self.w.draw_button.setChecked(bool(tool))
        self.w.draw_button.setText('描画終了 Esc' if tool else '描画 D')
        self.canvas.setCursor(Qt.CrossCursor if tool else Qt.ArrowCursor)
        self.w.setFocus()
        self.controls()

    def shortcut(self,k,mods):
        if not self.allowed:
            return False
        if mods & Qt.ControlModifier:
            if self.tool and k in (Qt.Key_Z,Qt.Key_Y):
                self.history(1 if k==Qt.Key_Y or mods & Qt.ShiftModifier else -1)
                return True
            return False
        if mods & (Qt.AltModifier | Qt.MetaModifier):
            return False
        if k==Qt.Key_D:
            self.choose(None if self.tool else self.last)
        elif k==Qt.Key_P:
            self.choose(None if self.tool=='laser' else 'laser')
        elif k in (Qt.Key_B,Qt.Key_E):
            self.choose('pen' if k==Qt.Key_B else 'eraser')
        elif k==Qt.Key_C and self.tool:
            self.clear()
        else:
            return False
        return True

    def sync(self,review,match):
        c = self.w.c
        self.allowed = bool(review)
        self.w.draw_button.setVisible(self.allowed)
        if not review and self.tool:
            self.choose(None)
        key = None
        if review and c.state=='PAUSED' and c.frames:
            pts = c.frames[c.active][1]
            t = (c.segment or c.mapping).common(c.active,pts)
            key = Target(match,'ABC'[c.active],t,pts)
        if key!=self.key:
            self.key = key
            if key is None:
                self.cache.clear()
            self.cancel()
            self.controls()
        if self.pointer and (not c or not c.frames):
            self.cancel()

    def controls(self):
        page = self.book.get(self.key)
        self.undo_button.setEnabled(bool(page and page.index))
        self.redo_button.setEnabled(bool(page and page.index+1<len(page.states)))
        self.clear_button.setEnabled(bool(page and page.strokes))
        self.jump_button.setEnabled(bool(self.book.saved))
        self.jump_button.setText('描画位置' if not self.book.near_limit() else '容量注意')
        self.jump_button.setToolTip('描画容量が残り15%以下です。保存してください' if self.book.near_limit() else '確定した描画へ移動')

    def history(self,step):
        if not self.key or self.w.c.state!='PAUSED':
            return
        self.cancel()
        if self.book.undo(self.key,step):
            self.cache.pop(self.key,None)
            self.controls()

    def apply(self,strokes):
        count = sum(len(s.points) for s in strokes)
        if len(strokes)>=240 or count>=14500:
            from PySide6.QtWidgets import QToolTip
            QToolTip.showText(self.canvas.mapToGlobal(self.canvas.rect().center()),
                              '現在の画面の描画上限に近づいています。保存をお勧めします。',self.canvas)
        if not self.book.change(self.key,self.w.c.t,strokes):
            from PySide6.QtWidgets import QToolTip
            QToolTip.showText(self.canvas.mapToGlobal(self.canvas.rect().center()),
                              '描画容量の上限です。新しい線は追加できません。既存の描画は保持します。',self.canvas)
        self.cache.pop(self.key,None)
        self.controls()
        self.canvas.update()

    def clear(self):
        if not self.key or self.w.c.state!='PAUSED':
            return
        self.cancel()
        page = self.book.get(self.key)
        if page and page.strokes:
            self.apply(())

    def draft_stroke(self):
        return Stroke(self.tool,self.color,
                      (2,4,8,14)[self.line_width.currentIndex()]*(4 if self.tool=='marker' else 1)/1000,
                      round((100,75,50,25)[self.opacity.currentIndex()]*(.4 if self.tool=='marker' else 1)),
                      tuple(self.draft))

    def draw(self,painter,r):
        if self.key and self.w.c.state!='PAUSED':
            return
        if not (self.key or self.pointer):
            return
        rect = r.getRect()
        painter.save()
        painter.setClipRect(r)
        painter.setRenderHint(QPainter.Antialiasing)
        page = self.book.get(self.key)
        if page and page.strokes and r.width() and r.height():
            dpr = self.canvas.devicePixelRatioF()
            size = (r.width(),r.height(),dpr)
            if self.key not in self.cache or self.cache[self.key][0]!=size:
                pix = QPixmap(ceil(r.width()*dpr),ceil(r.height()*dpr))
                pix.setDevicePixelRatio(dpr)
                pix.fill(Qt.transparent)
                p = QPainter(pix)
                p.setRenderHint(QPainter.Antialiasing)
                for s in page.strokes:
                    paint_stroke(p,s,(0,0,r.width(),r.height()))
                p.end()
                self.cache[self.key] = size,pix
                self.cache.move_to_end(self.key)
                while len(self.cache)>1 and (len(self.cache)>3 or sum(
                        bitmap.width()*bitmap.height()*4 for _,bitmap in self.cache.values())>64*1024**2):
                    self.cache.popitem(last=False)
            painter.drawPixmap(r.topLeft(),self.cache[self.key][1])
        if self.draft:
            paint_stroke(painter,self.draft_stroke(),rect)
        if self.pointer:
            pos = QPointF(*restore(rect,self.pointer))
            color = QColor(self.color)
            for radius,alpha in [(20,45),(12,110),(7,255)]:
                color.setAlpha(alpha)
                painter.setBrush(color)
                painter.setPen(QPen(Qt.white,2) if radius==7 else Qt.NoPen)
                painter.drawEllipse(pos,radius,radius)
        painter.restore()

    def eventFilter(self,obj,event):
        if not self.tool:
            return False
        kind = event.type()
        if kind in (QEvent.TouchBegin,QEvent.TouchUpdate,QEvent.TouchEnd,QEvent.TouchCancel):
            event.accept()
            return True
        if kind in (QEvent.Leave,QEvent.WindowDeactivate,QEvent.UngrabMouse):
            if self.pointer:
                self.pointer = None
                self.canvas.update()
            if kind!=QEvent.Leave:
                self.cancel()
            return False
        if kind in TABLET:
            source,action = 'pen',TABLET[kind]
            self.tablet_until = monotonic()+.25
            if action=='start' and event.button()!=Qt.LeftButton:
                event.accept()
                return True
            pressure = event.pressure()
            if action=='move' and self.device=='pen' and not event.buttons() and pressure<=0:
                self.cancel()
        elif kind in MOUSE:
            if (event.source()!=Qt.MouseEventNotSynthesized or monotonic()<self.tablet_until
                    or self.device=='pen' or event.pointingDevice().type()==QInputDevice.DeviceType.TouchScreen):
                return True
            source,action,pressure = 'mouse',MOUSE[kind],0
            if action!='move' and event.button()!=Qt.LeftButton:
                return False
        else:
            return False
        event.accept()
        self.input(source,action,event.position(),pressure)
        return True

    def input(self,source,action,pos,pressure=0):
        c = self.w.c
        if (not self.allowed or not self.tool or not c.frames or
                c.state not in ('PLAYING','PAUSED') or
                self.canvas.frame is not c.frames[c.active][2]):
            return
        rect = self.canvas.video_rect().getRect()
        xy = normalize(rect,pos.x(),pos.y())
        if self.tool=='laser':
            for point in (self.pointer,xy):
                if point:
                    x,y = restore(rect,point)
                    self.canvas.update(int(x)-22,int(y)-22,46,46)
            self.pointer = xy
            return
        if action=='start':
            if not xy:
                return
            if c.state=='PLAYING':
                if self.tool=='eraser':
                    return
                self.w.sound.stop()
                c.hold()
                self.w.refresh()
            if not self.key:
                return
            self.draft = []
            self.device = source
        if self.device!=source or not self.key:
            return
        page = self.book.get(self.key)
        strokes = page.strokes if page else ()
        if self.tool=='eraser':
            if xy and action!='end':
                for i in range(len(strokes)-1,-1,-1):
                    if hits(strokes[i],rect,pos):
                        self.apply(strokes[:i]+strokes[i+1:])
                        break
            if action=='end':
                self.device = None
            return
        if xy:
            weight = 1.
            if self.tool=='pen' and self.pressure.isChecked() and pressure>0:
                weight = .25+1.5*min(1.,pressure)
            point = (*xy,weight)
            if self.tool in ('pen','marker'):
                if not self.draft or xy!=self.draft[-1][:2]:
                    self.draft.append(point)
            else:
                self.draft[1:] = [point] if self.draft else []
                if not self.draft:
                    self.draft.append(point)
        if action=='end' or not xy or len(self.draft)>=Notebook.MAX_POINTS:
            if self.draft:
                self.apply(strokes+(self.draft_stroke(),))
            self.device = None
            self.draft = []
        self.canvas.update()
