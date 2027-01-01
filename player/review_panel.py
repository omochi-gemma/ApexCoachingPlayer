"""Collapsible bookmark and coaching notes panel."""
from dataclasses import replace
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QWidget,QVBoxLayout,QHBoxLayout,QComboBox,QLineEdit,
    QPlainTextEdit,QListWidget,QListWidgetItem,QPushButton,QLabel,QDialog,
    QDialogButtonBox,QFormLayout,QMessageBox,QCheckBox)
from project import Bookmark,filtered,valid_mark,context,clock_text


class Editor(QDialog):
    def __init__(self,parent,b,categories):
        super().__init__(parent)
        self.setWindowTitle('ブックマークの編集')
        self.resize(440,330)
        form = QFormLayout(self)
        form.addRow(QLabel(f'{b.view}   {clock_text(b.t)}'))
        self.title = QLineEdit(b.title)
        self.title.setMaxLength(500)
        self.category = QComboBox()
        self.category.setEditable(True)
        self.category.lineEdit().setMaxLength(100)
        self.category.addItems(categories)
        self.category.setCurrentText(b.category)
        self.memo = QPlainTextEdit()
        self.memo.setPlainText(b.memo)
        form.addRow('タイトル',self.title)
        form.addRow('分類（入力可）',self.category)
        form.addRow('メモ',self.memo)
        self.rebind = QCheckBox('現在の映像・時刻・視点に再設定')
        form.addRow(self.rebind)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok|QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText('更新')
        buttons.button(QDialogButtonBox.Cancel).setText('キャンセル')
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)

    def accept(self):
        if self.title.text().strip() and self.category.currentText().strip():
            super().accept()
        else:
            QMessageBox.warning(self,'入力確認','タイトルと分類を入力してください')


class ReviewPanel(QWidget):
    def __init__(self,w):
        super().__init__(w)
        self.w = w
        self.cursor_id = None
        self.setFixedWidth(330)
        box = QVBoxLayout(self)
        box.setContentsMargins(6,0,0,0)
        self.search = QLineEdit()
        self.search.setPlaceholderText('タイトル・メモを検索')
        self.search.setClearButtonEnabled(True)
        box.addWidget(self.search)
        row = QHBoxLayout()
        box.addLayout(row)
        self.match,self.view,self.category = QComboBox(),QComboBox(),QComboBox()
        for control in (self.match,self.view,self.category):
            control.setMinimumWidth(70)
            control.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
            row.addWidget(control,1)
            control.currentIndexChanged.connect(self.list_marks)
        self.search.textChanged.connect(self.list_marks)
        self.items = QListWidget()
        self.items.setMinimumHeight(64)
        box.addWidget(self.items,3)
        self.items.itemClicked.connect(lambda item:self.jump(self.selected()))
        self.items.itemActivated.connect(lambda item:self.jump(self.selected()))
        row = QHBoxLayout()
        box.addLayout(row)
        w.button(row,'＋ 追加',self.add)
        w.button(row,'編集',self.edit)
        w.button(row,'削除',self.delete)
        button = QPushButton('解説クリップを作成')
        button.clicked.connect(lambda:w.edit_clip(self.selected()) if self.selected() else None)
        box.addWidget(button)
        self.scope = QComboBox()
        box.addWidget(self.scope)
        self.note = QPlainTextEdit()
        self.note.setMinimumHeight(48)
        self.note.setPlaceholderText('コーチングメモを入力')
        box.addWidget(self.note,2)
        self.scope.currentIndexChanged.connect(self.switch_note)
        self.note.textChanged.connect(self.record)
        self.hide()

    def record(self):
        key = self.scope.currentData()
        if key:
            self.w.notes[key] = self.note.toPlainText()
            self.w.changed()

    def switch_note(self):
        self.note.blockSignals(True)
        self.note.setPlainText(self.w.notes.get(self.scope.currentData(),''))
        self.note.blockSignals(False)

    @staticmethod
    def choices(control,rows,reset=False):
        previous = None if reset else control.currentData()
        control.blockSignals(True)
        control.clear()
        for value,label in rows:
            control.addItem(label,value)
        control.setCurrentIndex(max(0,control.findData(previous)))
        control.blockSignals(False)

    def rebuild(self,reset=False):
        w = self.w
        players = [(v,f'{v}　{f.text()}') for v,f in zip('ABC',w.names)]
        matches = [(m.id,m.name) for m in w.matches]
        known = {'base','project','A','B','C',*(m.id for m in w.matches)}
        lost = sorted((set(w.notes)|{b.match_id for b in w.marks})-known)
        matches += [(k,'要確認 '+k[:8]) for k in lost]
        self.choices(self.match,[('','全試合'),('base','共通')]+matches,reset)
        self.choices(self.view,[('','全視点')]+players,reset)
        self.choices(self.category,[('','全分類')]+[(x,x) for x in w.categories],reset)
        self.choices(self.scope,[('project','全体メモ')]+players+matches,reset)
        if reset:
            self.search.clear()
        self.switch_note()
        self.list_marks()

    def results(self):
        return filtered(self.w.marks,self.match.currentData(),self.view.currentData(),
                        self.category.currentData(),self.search.text())

    def list_marks(self):
        if not hasattr(self,'items'):
            return
        old = self.selected()
        self.items.clear()
        for b in self.results():
            flag = '' if valid_mark(self.w.model,b) else '要確認  '
            item = QListWidgetItem(f'{flag}{clock_text(b.t)}  {b.view}  {b.category}\n{b.title}')
            item.setData(Qt.UserRole,b.id)
            item.setToolTip(b.memo)
            self.items.addItem(item)
            if old and old.id==b.id:
                self.items.setCurrentItem(item)

    def selected(self):
        item = self.items.currentItem()
        if item:
            return next((b for b in self.w.marks if b.id==item.data(Qt.UserRole)),None)

    def captured(self,title,category,memo):
        w,c = self.w,self.w.c
        if not w.reviewing() or not c.frames or c.state not in ('PLAYING','PAUSED'):
            return None
        mid,_ = context(c.mapping,c.t)
        return Bookmark.create(mid,c.t,'ABC'[c.active],title,category,memo,
                               c.frames[c.active][1],c.targets())

    def add(self,title='',category='',memo='',show=True):
        b = self.captured(title or f'場面 {len(self.w.marks)+1}',
                          category or self.w.categories[0],memo)
        if not b:
            return
        self.w.marks.append(b)
        if b.category not in self.w.categories:
            self.w.categories.append(b.category)
        self.w.changed()
        if show:
            self.w.toggle_notes(True)
            self.rebuild(True)
            for i in range(self.items.count()):
                if self.items.item(i).data(Qt.UserRole)==b.id:
                    self.items.setCurrentRow(i)
                    break
            self.w.setFocus()
        return b

    def edit(self):
        b = self.selected()
        if not b:
            return
        self.w.pause()
        dialog = Editor(self,b,self.w.categories)
        if dialog.exec():
            updated = b.edit(dialog.title.text().strip(),dialog.category.currentText().strip(),
                             dialog.memo.toPlainText())
            if dialog.rebind.isChecked():
                place = self.captured(updated.title,updated.category,updated.memo)
                if not place:
                    self.w.info('同期済みの位置で再設定してください')
                    return
                updated = replace(place,id=b.id,created=b.created)
            self.update_mark(b,updated)
        dialog.deleteLater()

    def update_mark(self,old,new):
        i = self.w.marks.index(old)
        if new is None:
            self.w.marks.pop(i)
        else:
            self.w.marks[i] = new
            if new.category not in self.w.categories:
                self.w.categories.append(new.category)
        self.w.changed()
        self.rebuild()

    def delete(self):
        b = self.selected()
        if b and QMessageBox.question(self,'削除','このブックマークとメモを削除しますか？')==QMessageBox.Yes:
            self.update_mark(b,None)

    def jump(self,b):
        if not b or not self.w.reviewing():
            return
        if not valid_mark(self.w.model,b):
            self.w.info('同期設定が変わりました。編集から現在位置に再設定してください')
            return
        self.cursor_id = b.id
        self.w.sound.stop()
        c = self.w.c
        c.select('ABC'.index(b.view))
        c.seek(b.t,False)
        self.w.refresh()
        self.w.setFocus()

    def adjacent(self,forward):
        w = self.w
        if not w.reviewing():
            return
        choices = [b for b in self.results() if valid_mark(w.model,b)]
        if not forward:
            choices.reverse()
        for i,b in enumerate(choices):
            if b.id==self.cursor_id and b.t==w.c.t and b.view=='ABC'[w.c.active] and i+1<len(choices):
                self.jump(choices[i+1])
                return
            if (b.t>w.c.t if forward else b.t<w.c.t):
                self.jump(b)
                return
        w.info('移動先がありません')
