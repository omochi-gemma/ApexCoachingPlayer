"""Output-time timeline. A drag commits one snapshot including dependent items."""
from copy import deepcopy
from PySide6.QtCore import Qt,QRect
from PySide6.QtWidgets import QWidget
from PySide6.QtGui import QPainter,QColor
from sequence import TRACKS,ranges,effects,bind

COLORS = dict(A='#21669a',B='#067965',C='#7751a1')


def snap(c,t,playhead,tolerance,excluded):
    points = [playhead,0]
    for s,a,b in ranges(c):
        points.extend((round(a),round(b)))
    for item in effects(c):
        if item['id'] not in excluded:
            points.extend((item['start'],item['end']))
    near = min(points,key=lambda x:abs(x-t))
    return near if abs(near-t)<=tolerance else round(round(t*c['fps']/1000)*1000/c['fps'])


class Tracks(QWidget):
    def __init__(self,e):
        super().__init__()
        self.e = e
        self.drag = None
        self.boxes = []
        self.selected = set()
        self.scale = 1
        self.setMinimumHeight(135)

    def paintEvent(self,event):
        e = self.e
        q = QPainter(self)
        q.fillRect(self.rect(),QColor('#152031'))
        self.boxes = []
        self.scale = (self.width()-70)/max(1,e.length)
        def x(t):
            return 66+round(t*self.scale)
        q.setPen(Qt.white)
        step = max(1,round(75/self.scale/1000))
        for t in range(0,e.length,step*1000):
            q.drawText(x(t),15,f'{t//1000}s')
        names = dict(shots='映像',speed='速度',subs='字幕',ink='描画',zooms='ズーム',lasers='レーザー',audio='音声')
        rows = [k for k in names if k not in ('zooms','lasers') or e.c[k] or not e.fold.isChecked()]
        h = max(14,(self.height()-19)//len(rows))
        for i,k in enumerate(rows):
            q.drawText(QRect(3,18+i*h,60,h),Qt.AlignVCenter,names[k])
        def bar(k,a,b,text,color,i,selected=False):
            r = QRect(x(a),18+rows.index(k)*h,max(2,x(b)-x(a)),h-2)
            q.fillRect(r,QColor(color))
            q.drawText(r,Qt.AlignCenter,text)
            if selected:
                q.setPen(Qt.yellow)
                q.drawRect(r.adjusted(0,0,-1,-1))
                q.setPen(Qt.white)
            self.boxes.append((r,k,i))
        for i,(s,a,b) in enumerate(ranges(e.c)):
            v = s['view']
            error = not e.spans or s['id'] in e.missing
            bar('shots',a,b,('! ' if error else '')+v,'#bd2942' if error else COLORS[v],i,i==e.index('shots'))
            bar('speed',a,b,f"{s['rate']:g}×" if s['rate'] else '停止',
                '#345469' if s['rate'] else '#a64e26',i)
            sound = v if e.c['sound']=='追従' else e.c['sound']
            mute = not e.c['audio'] or not s['rate'] or s['rate']!=1 and not e.c['pitch']
            bar('audio',a,b,'無音' if mute else sound,'#465061' if mute else COLORS[sound],i)
        for k,color in zip(TRACKS,['#5268a1','#784d96','#08766b','#ac4c50']):
            for i,d in enumerate(e.c[k]):
                bad = d['id'] in e.errors
                text = ('⚠' if bad else '')+str(i+1)+' '+d['mode']
                bar(k,d['start'],d['end'],text,'#c82741' if bad else color,i,d['id'] in self.selected)
        q.setPen(Qt.yellow)
        q.drawLine(x(e.t),0,x(e.t),self.height())
        q.end()

    def mousePressEvent(self,event):
        e = self.e
        x = event.position().toPoint().x()
        e.stop()
        old = e.t
        e.seek(round((x-66)/self.scale))
        for r,k,i in reversed(self.boxes):
            if not r.contains(event.position().toPoint()):
                continue
            if k not in TRACKS:
                e.select('shots',i)
                break
            d = e.c[k][i]
            if event.modifiers() & Qt.ControlModifier:
                self.selected.symmetric_difference_update([d['id']])
            elif d['id'] not in self.selected:
                self.selected = {d['id']}
            e.select(k,i)
            if d['id'] not in self.selected:
                break
            mode = 'start' if x-r.left()<5 else 'end' if r.right()-x<5 else 'move'
            group = [(item,deepcopy(item)) for item in effects(e.c)
                     if item is d or mode=='move' and item['id'] in self.selected]
            self.drag = (d,x,d['start'],d['end'],mode,group,old)
            break
        else:
            self.selected.clear()
        self.update()

    def mouseMoveEvent(self,event):
        if not self.drag:
            return
        e = self.e
        d,x,a,b,mode,group,old = self.drag
        delta = round((event.position().toPoint().x()-x)/self.scale)
        if e.snap.isChecked():
            base = b if mode=='end' else a
            delta = snap(e.c,base+delta,old,6/self.scale,self.selected)-base
        if mode=='move':
            delta = max(-min(o['start'] for _,o in group),min(delta,e.length-max(o['end'] for _,o in group)))
        for item,orig in group:
            item.update(start=orig['start'],end=orig['end'])
            if mode=='start':
                item['start'] = max(0,min(b-1,a+delta))
            elif mode=='end':
                item['end'] = max(a+1,min(e.length,b+delta))
            else:
                item['start'] += delta
                item['end'] += delta
            if item.get('subtitle'):
                if item['subtitle'] not in self.selected:
                    item['delay'] = orig['delay']+item['start']-orig['start']
            else:
                bind(e.c,item,item['mode'])
        e.refresh(False)

    def mouseReleaseEvent(self,event):
        if self.drag:
            self.drag = None
            self.e.refresh()
            self.e.rebuild_effects()

