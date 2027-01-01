"""Effects shared by preview, hit testing and offline composition."""
from dataclasses import replace
from PySide6.QtCore import Qt,QPointF,QRect
from PySide6.QtGui import (QColor,QPen,QTextCursor,QTextDocument,QTextCharFormat,
                           QTextOption,QFont,QTextFormat)
from annotations import Stroke
from clips import active
from drawing import geometry,paint_stroke


def camera(rect,c,t,view):
    for z in reversed(c.get('zooms',[])):
        if z['view']==view and active(z,t):
            f = min(1,float(t-z['start'])/z['enter'] if z['enter'] else 1,
                    float(z['end']-t)/z['exit'] if z['exit'] else 1)
            scale = 1+(z['factor']/100-1)*f
            def shift(size,center):
                return max(0,min(round(size*(scale-1)),round(size*(center/100*scale-.5))))
            return QRect(rect.x()-shift(rect.width(),z['x']),rect.y()-shift(rect.height(),z['y']),
                         round(rect.width()*scale),round(rect.height()*scale))
    return rect


def partial(q,stroke,rect,f):
    if f<=0:
        return
    if f>=1:
        paint_stroke(q,stroke,rect)
        return
    pts = stroke.points
    if stroke.tool in ('pen','marker','arrow','line'):
        if stroke.tool in ('line','arrow'):
            pts = [pts[0],pts[-1]]
        if len(pts)>1:
            pos = (len(pts)-1)*f
            i = min(len(pts)-2,int(pos))
            point = tuple(a+(b-a)*(pos-i) for a,b in zip(pts[i],pts[i+1]))
            pts = [*pts[:i+1],point]
        paint_stroke(q,replace(stroke,points=pts,tool='line' if stroke.tool=='arrow' else stroke.tool),rect)
    else:
        path,_,width = geometry(stroke,rect)
        color = QColor(stroke.color)
        color.setAlphaF(stroke.opacity/100)
        q.setPen(QPen(color,width,Qt.SolidLine,Qt.RoundCap,Qt.RoundJoin))
        q.drawPath(path.trimmed(0,f))


def paint_scene(q,scene,t,rect):
    mode = scene.get('animation','即時')
    duration = min(scene.get('duration',1000),scene['end']-scene['start'])
    f = min(1,float(t-scene['start'])/max(1,duration))
    q.save()
    try:
        if mode=='フェードイン':
            q.setOpacity(f)
        elif mode=='フェードアウト':
            q.setOpacity(min(1,float(scene['end']-t)/max(1,duration)))
        for i,data in enumerate(scene['strokes']):
            partial(q,Stroke(**data),rect,f*len(scene['strokes'])-i if mode=='描く' else 1)
    finally:
        q.restore()


def laser_position(points,f):
    if len(points)==1:
        return points[0]
    pos = (len(points)-1)*f
    i = min(len(points)-2,int(pos))
    return tuple(a+(b-a)*(pos-i) for a,b in zip(points[i],points[i+1]))


def laser(q,d,t,rect):
    q.save()
    q.setPen(Qt.NoPen)
    radius = d['size']*rect.width()/1920
    color = QColor(d['color'])
    for i in range(12 if d['trail'] else 0,-1,-1):
        elapsed = t-d['start']-i*20
        if elapsed<0:
            continue
        x,y = laser_position(d['points'],float(elapsed/(d['end']-d['start'])))
        point = QPointF(rect.x()+x*rect.width(),rect.y()+y*rect.height())
        color.setAlphaF((13-i)/13)
        q.setBrush(color)
        r = radius*(1-i/16)
        q.drawEllipse(point,r,r)
        if not i:
            q.setBrush(Qt.white)
            q.drawEllipse(point,r*.38,r*.38)
    q.restore()


def apply_styles(doc,styles):
    for style in styles:
        cursor = QTextCursor(doc)
        cursor.setPosition(style['a'])
        cursor.setPosition(style['b'],QTextCursor.KeepAnchor)
        fmt = QTextCharFormat()
        if style.get('bold'):
            fmt.setFontWeight(QFont.Bold)
        if style.get('underline'):
            fmt.setFontUnderline(True)
        if style.get('color'):
            fmt.setForeground(QColor(style['color']))
        cursor.mergeCharFormat(fmt)


def styles(doc):
    result = []
    block = doc.begin()
    while block.isValid():
        it = block.begin()
        while not it.atEnd():
            frag = it.fragment()
            fmt = frag.charFormat()
            row = {}
            if fmt.fontWeight()>=QFont.Bold:
                row['bold'] = True
            if fmt.fontUnderline():
                row['underline'] = True
            if fmt.hasProperty(QTextFormat.ForegroundBrush):
                row['color'] = fmt.foreground().color().name()
            if row:
                result.append(dict(row,a=frag.position(),b=frag.position()+frag.length()))
            it+=1
        block = block.next()
    return result


def rich(q,s,area,scale):
    doc = QTextDocument()
    doc.setDocumentMargin(0)
    opt = QTextOption()
    opt.setWrapMode(QTextOption.WrapAnywhere)
    opt.setAlignment({'左':Qt.AlignLeft,'中央':Qt.AlignHCenter,'右':Qt.AlignRight}[s['align']])
    doc.setDefaultTextOption(opt)
    doc.setTextWidth(area.width())
    doc.setPlainText(s['text'])
    cursor = QTextCursor(doc)
    cursor.select(QTextCursor.Document)
    fmt = QTextCharFormat()
    fmt.setForeground(QColor(s['color']))
    if s['outline']:
        fmt.setTextOutline(QPen(Qt.black,max(.6,scale)))
    cursor.mergeCharFormat(fmt)
    apply_styles(doc,s['styles'])
    font = QFont(s.get('font','Yu Gothic UI'))
    for size in range(round(s['size']*scale),1,-1):
        font.setPixelSize(size)
        doc.setDefaultFont(font)
        if doc.size().height()<=area.height() and doc.size().width()<=area.width()+1:
            break
    else:
        raise ValueError('字幕が長すぎます。分割してください')
    q.save()
    q.translate(area.x(),area.y()+(area.height()-doc.size().height())/2)
    doc.drawContents(q)
    q.restore()

