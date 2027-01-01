"""Pointer and pen input in the cropped video rectangle."""
from dataclasses import asdict
from PySide6.QtWidgets import QLabel
from PySide6.QtCore import Qt
from PySide6.QtGui import QPainter
from annotations import Stroke,normalize,Notebook
from drawing import paint_stroke,hits,TABLET,MOUSE
from clips import active
from sequence import locate,common

TOOLS = {'確認':'','ペン':'pen','直線':'line','矢印':'arrow','円':'circle','楕円':'ellipse',
         '四角形':'rect','蛍光ペン':'marker','消しゴム':'erase','選択':'select','レーザー経路':'laser'}


class Canvas(QLabel):
    def __init__(self,editor):
        super().__init__()
        self.e = editor
        self.geometry_data = []
        self.points = []
        self.tool = ''
        self.color = '#ff3045'
        self.pen_width = 6
        self.opacity = 100

    def coords(self):
        pix = self.pixmap()
        w,h = pix.width(),pix.height()
        scale = h/self.e.c['height']
        return [((self.width()-w)/2+r.x()*scale,(self.height()-h)/2+r.y()*scale,
                 r.width()*scale,r.height()*scale) for r in self.geometry_data]


    def event(self,event):
        kind = event.type()
        if (kind in TABLET or kind in MOUSE) and getattr(self,'tool','') and self.geometry_data:
            if self.pixmap() and not self.pixmap().isNull() and self.e.spans:
                self.input(TABLET.get(kind,MOUSE.get(kind)),event.position(),
                           event.pressure() if kind in TABLET else 0)
                event.accept()
                return True
        return super().event(event)

    def stroke(self):
        return Stroke(self.tool,self.color,self.pen_width/1080,
                      min(self.e.c.get('style',{}).get('ink',{}).get('marker',45),self.opacity) if self.tool=='marker' else self.opacity,tuple(self.points))

    def paintEvent(self,event):
        super().paintEvent(event)
        if self.points and self.tool not in ('laser','select','erase',''):
            q = QPainter(self)
            q.setRenderHint(QPainter.Antialiasing)
            paint_stroke(q,self.stroke(),self.coords()[1])
            q.end()

    def input(self,action,pos,pressure):
        e = self.e
        view = e.current_view
        clip,rect = self.coords()
        xy = normalize(rect,pos.x(),pos.y()) if normalize(clip,pos.x(),pos.y()) else None
        if action=='start':
            self.points = []
            e.stop()
            if xy is None:
                return
            if self.tool in ('select','erase'):
                for j in reversed(range(len(e.c['ink']))):
                    scene = e.c['ink'][j]
                    if scene['target']['view']!=view or not active(scene,e.t):
                        continue
                    lines = scene['strokes']
                    for i in reversed(range(len(lines))):
                        if hits(Stroke(**lines[i]),rect,pos):
                            e.stroke_index = i
                            if self.tool=='erase':
                                lines.pop(i)
                            e.select('ink',j)
                            e.refresh()
                            return
                return
            if self.tool=='laser':
                items = e.c['lasers']
                d = items[e.index('lasers')] if items else None
                if d and d['view']==view and active(d,e.t):
                    d['points'].append(xy)
                    e.refresh()
                else:
                    e.add_item('lasers',dict(points=[xy],color=self.color,size=14,view=view,trail=True))
                return
        elif not self.points:
            return
        if xy and len(self.points)<Notebook.MAX_POINTS:
            weight = .25+1.5*min(pressure,1.) if pressure and self.tool=='pen' else 1.
            if not self.points or self.points[-1][:2]!=xy:
                self.points.append((*xy,weight))
        if action=='end' and self.points:
            stroke = asdict(self.stroke())
            self.points = []
            items = e.c['ink']
            current = items[e.index('ink')] if items else None
            if current and current['target']['view']==view and active(current,e.t) and current['visible']:
                current['strokes'].append(stroke)
                e.stroke_index = len(current['strokes'])-1
                e.refresh()
                e.rebuild('ink')
            else:
                s,a,b = locate(e.c,e.t)
                span = next(r for r in e.spans if e.t<r.end)
                target = dict(match_id=e.c['match'],view=view,common_ms=common(s,e.t-a),pts_ms=span.pts(e.t,view))
                e.stroke_index = 0
                e.add_item('ink',dict(target=target,visible=True,strokes=[stroke]))
        self.update()

