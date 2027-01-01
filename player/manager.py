from PySide6.QtWidgets import (QDialog,QTableWidget,QTableWidgetItem,QVBoxLayout,
    QHBoxLayout,QLabel,QPushButton,QHeaderView,QTabWidget,QWidget,QAbstractItemView)
from timeline import Anchor, Segment, Match, Archive, Skip, intervals
from uuid import uuid4
from PySide6.QtCore import Qt


class Manager(QDialog):
    """Draft rows survive trips to the full-size calibration canvas."""
    def __init__(self,window):
        super().__init__(window)
        self.w = window
        self.setWindowTitle('試合・同期点・スキップ管理')
        self.resize(880,550)
        layout = QVBoxLayout(self)
        self.tabs = QTabWidget()
        layout.addWidget(self.tabs)
        page = QWidget()
        self.tabs.addTab(page,'試合・同期区間')
        box = QVBoxLayout(page)
        box.addWidget(QLabel('単位はすべて ms。終了時刻は含みません。同じ試合の中断後は「区間を追加」で別に設定します。'))
        self.parts = self.table(box,['試合名','区間開始','区間終了'])
        self.actions(box,[('A映像で試合を追加',lambda:self.w.pick(self,'match')),('数値で新しい試合',self.new),('同じ試合に区間を追加',self.split),
                          ('区間を削除',self.remove_part)])
        box.addWidget(QLabel('選択区間の同期点　｜　セルをダブルクリックで編集。共通時刻は全試合共通です。'))
        self.points = self.table(box,['共通時刻','A 素材','B 素材','C 素材'])
        self.actions(box,[('現在位置を追加',self.add_point),('選択点を映像で調整',self.visual),
                          ('同期点を削除',lambda:self.points.removeRow(self.points.currentRow()))])
        page = QWidget()
        self.tabs.addTab(page,'スキップ')
        box = QVBoxLayout(page)
        box.addWidget(QLabel('共通時刻（ms）。重複・隣接した範囲は再生時にまとめます。'))
        self.ranges = self.table(box,['名前','開始','終了'])
        self.actions(box,[('映像で範囲指定',lambda:self.w.pick(self,'skip')),('現在位置から追加',self.add_skip),
                          ('削除',lambda:self.ranges.removeRow(self.ranges.currentRow()))])
        self.message = QLabel()
        self.message.setWordWrap(True)
        layout.addWidget(self.message)
        self.actions(layout,[('保存せず閉じる',self.reject),('変更を適用',self.apply)])
        self.ids = []
        self.rows = []
        self.current = -1
        self.parts.currentCellChanged.connect(self.change)
        self.parts.cellChanged.connect(self.rename)
        for m in window.matches:
            for s in m.segments:
                self.insert(m.id,m.name,s.start,s.end,[[p.t,*p.media,p.id] for p in s.points])
        for r in window.ranges:
            self.append(self.ranges,[r.name,r.start,r.end])
        if self.ids:
            idx = next((i for i,s in enumerate(window.c.mapping.segments)
                        if s.start<=window.c.t<s.end),0)
            self.parts.setCurrentCell(idx,0)

    def table(self,box,labels):
        table = QTableWidget(0,len(labels))
        table.setHorizontalHeaderLabels(labels)
        table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        table.setSelectionBehavior(QAbstractItemView.SelectRows)
        table.setSelectionMode(QAbstractItemView.SingleSelection)
        box.addWidget(table)
        return table

    def actions(self,box,buttons):
        row = QHBoxLayout()
        box.addLayout(row)
        for text,fn in buttons:
            button = QPushButton(text)
            button.setAutoDefault(False)
            button.clicked.connect(lambda checked=False,fn=fn:fn())
            row.addWidget(button)

    @staticmethod
    def append(table,values):
        i = table.rowCount()
        table.insertRow(i)
        for j,v in enumerate(values[:table.columnCount()]):
            table.setItem(i,j,QTableWidgetItem(str(v)))
        if table.columnCount()==4:
            table.item(i,0).setData(Qt.UserRole,values[4] if len(values)>4 else uuid4().hex)
        table.setCurrentCell(i,0)

    @staticmethod
    def read(table):
        return [[table.item(i,j).text().strip() for j in range(table.columnCount())]
                for i in range(table.rowCount())]

    def rename(self,i,j):
        if j!=0:
            return
        self.parts.blockSignals(True)
        for k,key in enumerate(self.ids):
            if key==self.ids[i] and i!=k:
                self.parts.item(k,0).setText(self.parts.item(i,0).text())
        self.parts.blockSignals(False)

    def flush(self):
        if self.current>=0:
            self.rows[self.current] = [r+[self.points.item(i,0).data(Qt.UserRole)]
                                       for i,r in enumerate(self.read(self.points))]

    def change(self,i,*args):
        if i==self.current:
            return
        self.flush()
        self.current = i
        self.points.setRowCount(0)
        if i>=0:
            for row in self.rows[i]:
                self.append(self.points,row)

    def insert(self,key,name,a,b,rows):
        self.ids.append(key)
        self.rows.append(rows)
        self.parts.blockSignals(True)
        self.append(self.parts,[name,a,b])
        self.parts.blockSignals(False)
        self.change(len(self.ids)-1)

    def new(self,key=None,name=None):
        c = self.w.c
        t = c.t
        self.insert(key or uuid4().hex,name or f'試合 {len(set(self.ids))+1}',
                    t,min(self.w.base.high,t+60000),[[t,*self.w.estimate(t)]])

    def split(self):
        if self.current>=0:
            self.new(self.ids[self.current],self.parts.item(self.current,0).text())

    def remove_part(self):
        i = self.current
        if i<0:
            return
        self.parts.blockSignals(True)
        self.parts.removeRow(i)
        self.ids.pop(i)
        self.rows.pop(i)
        self.current = -1
        self.points.setRowCount(0)
        if self.ids:
            self.parts.setCurrentCell(min(i,len(self.ids)-1),0)
        self.parts.blockSignals(False)
        self.change(self.parts.currentRow())

    def add_point(self):
        if self.current>=0:
            t = self.w.c.t
            self.append(self.points,[t,*self.w.estimate(t)])

    def add_skip(self):
        c = self.w.c
        self.append(self.ranges,['待機',c.t,min(c.high,c.t+5000)])

    def visual(self):
        i = self.points.currentRow()
        if i<0:
            self.message.setText('調整する同期点を選択してください')
            return
        try:
            times = list(map(int,self.read(self.points)[i][1:]))
            if any(not 0<=t<s.length for t,s in zip(times,self.w.c.slots)):
                raise ValueError
        except ValueError:
            self.message.setText('素材時刻は範囲内の整数で入力してください')
            return
        self.hide()
        self.w.adjust(self,i,times)

    def build(self):
        self.flush()
        groups = {}
        for key,(name,a,b),data in zip(self.ids,self.read(self.parts),self.rows):
            points = [Anchor(int(t),tuple(map(int,values)),uid) for t,*values,uid in data]
            seg = Segment(int(a),int(b),tuple(sorted(points,key=lambda p:p.t)))
            title,parts = groups.setdefault(key,(name,[]))
            if name!=title:
                raise ValueError('同じ試合の区間には同じ試合名を指定してください')
            parts.append(seg)
        matches = [Match(title,tuple(sorted(parts,key=lambda s:s.start)),key)
                   for key,(title,parts) in groups.items()]
        mapping = Archive([s.length for s in self.w.c.slots],matches) if matches else self.w.base
        ranges = [Skip(int(a),int(b),name) for name,a,b in self.read(self.ranges)]
        intervals(ranges,mapping.low,mapping.high)
        return mapping, ranges

    def apply(self):
        try:
            mapping,ranges = self.build()
        except ValueError as e:
            self.message.setText('入力エラー　'+str(e))
            return
        self.accept()
        self.w.install(mapping,ranges)
