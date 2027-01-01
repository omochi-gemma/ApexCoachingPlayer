"""Project-scoped library, composition and delivery UI."""
from collections import OrderedDict
from copy import deepcopy
from pathlib import Path
import json
from PySide6.QtCore import Qt,QTimer
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (QDialog,QVBoxLayout,QHBoxLayout,QFormLayout,QWidget,QLabel,
    QPushButton,QLineEdit,QComboBox,QCheckBox,QDialogButtonBox,QScrollArea,QListWidget,QListWidgetItem,
    QAbstractItemView,QMessageBox,QInputDialog,QPlainTextEdit,QFileDialog,QTabWidget,QSpinBox,
    QSplitter,QApplication)
from library7 import (styles,filtered,views,revision,state,dependencies,duplicate,apply_style,
    import_style,validate_style,ORDER,TARGETS,LEVELS,CATEGORIES,GROUPS,capture,touch)
from project import check,clock_text,atomic
from clips import timeline
from clip_editor import ClipEditor
from clip_render import Readers,compose


def run(parent,fn):
    try:
        return fn()
    except Exception as exc:
        QMessageBox.warning(parent,'確認してください',str(exc))


def row(parent):
    layout = QHBoxLayout()
    parent.addLayout(layout)
    return layout


def btn(layout,label,fn):
    b = QPushButton(label)
    b.setAutoDefault(False)
    b.clicked.connect(lambda:run(b,fn))
    layout.addWidget(b)
    return b


def combo(layout,values,fn=None):
    box = QComboBox()
    box.addItems(values)
    box.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
    box.setMinimumContentsLength(6)
    if fn:
        box.currentIndexChanged.connect(lambda:fn())
    layout.addWidget(box)
    return box


def ask(w,title,text=''):
    v,ok = QInputDialog.getText(w,title,'名前',text=text)
    return v.strip() if ok else ''


def yes(w,msg):
    return QMessageBox.question(w,'確認',msg,QMessageBox.Yes|QMessageBox.No,QMessageBox.No)==QMessageBox.Yes


def edit(w,title,fields):
    """An isolated scrollable form. Each tuple contains key, caption, value and optional choices."""
    dialog = QDialog(w)
    dialog.setWindowTitle(title)
    root = QVBoxLayout(dialog)
    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    body = QWidget()
    form = QFormLayout(body)
    form.setRowWrapPolicy(QFormLayout.WrapLongRows)
    scroll.setWidget(body)
    root.addWidget(scroll)
    values = {}
    for key,label,value,*opts in fields:
        if opts and opts[0]=='text':
            ctl = QPlainTextEdit(value)
            ctl.setMinimumHeight(80)
            values[key] = ctl.toPlainText
        elif opts:
            ctl = QComboBox()
            ctl.addItems([str(v) for v in opts[0]])
            ctl.setEditable(len(opts)>1)
            ctl.setCurrentText(str(value))
            values[key] = lambda c=ctl,t=type(value):t(c.currentText())
        elif type(value)==bool:
            ctl = QCheckBox()
            ctl.setChecked(value)
            values[key] = ctl.isChecked
        elif type(value)==int:
            ctl = QSpinBox()
            ctl.setRange(0,2147483647)
            ctl.setValue(value)
            values[key] = ctl.value
        else:
            ctl = QLineEdit(value)
            values[key] = ctl.text
        form.addRow(label,ctl)
    buttons = QDialogButtonBox(QDialogButtonBox.Ok|QDialogButtonBox.Cancel)
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    root.addWidget(buttons)
    dialog.resize(520,min(530,dialog.screen().availableGeometry().height()-40))
    try:
        if dialog.exec():
            return {k:fn() for k,fn in values.items()}
    finally:
        dialog.deleteLater()


def selected(box):
    return [box.item(i).data(Qt.UserRole) for i in range(box.count()) if box.item(i).isSelected()]


def add_row(box,text,value):
    item = QListWidgetItem(text)
    item.setData(Qt.UserRole,value)
    box.addItem(item)
    return item


def matches(p):
    return {m.id:m.name for m in p.matches} or {'base':'共通'}


def people(p):
    return {**{s.view:s.name or s.view for s in p.sources},'team':'チーム全体'}


class Studio(QDialog):
    def __init__(self,w):
        super().__init__(w)
        self.w = w
        self.setWindowTitle('解説クリップ管理・振り返り')
        self.cache = OrderedDict()
        self.job = None
        self.lib = w.library
        self.lib.setdefault('styles',styles())
        self.lib.setdefault('reviews',[])
        self.lib.setdefault('queue',[])
        self.lib.setdefault('history',{})
        root = QVBoxLayout(self)
        self.tabs = QTabWidget()
        self.tabs.setStyleSheet("""
            QTabBar::tab { padding: 8px 14px; }
            QTabBar::tab:selected { border-bottom: 3px solid #209d99; }
            QListWidget::item { padding: 5px; }
            QLabel#presetSummary { padding: 14px; border-left: 4px solid #209d99; }
        """)
        root.addWidget(self.tabs)
        self.build_library(self.tab('解説クリップ管理'))
        self.build_styles(self.tab('プリセット'))
        self.extra()
        self.saved = self.backup()
        bar = row(root)
        self.status = QLabel()
        self.status.setTextFormat(Qt.PlainText)
        self.status.setWordWrap(True)
        self.status.setMinimumWidth(20)
        bar.addWidget(self.status,1)
        btn(bar,'プロジェクト保存',self.persist)
        btn(bar,'閉じる',self.reject)
        area = self.screen().availableGeometry()
        self.resize(min(1060,area.width()-28),min(650,area.height()-54))
        self.refresh()

    def tab(self,title):
        body = QWidget()
        self.tabs.addTab(body,title)
        return QVBoxLayout(body)

    def extra(self):
        from review_ui import Reviews
        self.reviews = Reviews(self,self.tab('振り返り'))
        from delivery_ui import Delivery
        self.delivery = Delivery(self,self.tab('出力キュー'),self.tab('共有支援'))
        self.tabs.currentChanged.connect(lambda:self.reviews.show() if self.tabs.currentWidget()==self.reviews.page else None)

    def backup(self):
        return deepcopy((self.w.clips,self.lib,self.w.categories))

    def persist(self):
        if self.w.job:
            self.w.finish()
        if self.w.write() and self.w.finish():
            self.saved = self.backup()
            self.status.setText('保存しました')
            return True
        return False

    def reject(self):
        if self.job:
            self.status.setText('生成中です。中止または完了を待ってください')
            return
        if not self.delivery.confirm_text():
            return
        if self.backup()!=self.saved:
            choice = QMessageBox.question(self,'未保存の変更','プロジェクトを保存しますか？ 破棄すると前回保存または管理開始時に戻ります。',
                QMessageBox.Save|QMessageBox.Discard|QMessageBox.Cancel,QMessageBox.Save)
            if choice==QMessageBox.Cancel or choice==QMessageBox.Save and not self.persist():
                return
            if choice==QMessageBox.Discard:
                self.w.clips,self.w.library,self.w.categories = self.saved
                self.w.changed()
        self.cache.clear()
        super().reject()

    def accept(self):
        self.reject()

    def build_library(self,page):
        bar = row(page)
        self.search = QLineEdit()
        self.search.setPlaceholderText('名前・字幕・タグを検索')
        bar.addWidget(self.search)
        self.search.textChanged.connect(self.refresh)
        self.person = combo(bar,['全対象',*people(self.w.snapshot()).values(),'未設定'],self.refresh)
        self.team = QCheckBox('チームも含む')
        self.team.setChecked(True)
        self.team.toggled.connect(self.refresh)
        bar.addWidget(self.team)
        self.order = combo(bar,ORDER,self.refresh)
        bar = row(page)
        self.match = combo(bar,['全試合',*matches(self.w.snapshot()).values()],self.refresh)
        self.category = combo(bar,['全カテゴリ'],self.refresh)
        self.tag = combo(bar,['全タグ'],self.refresh)
        self.level = combo(bar,['全重要度',*LEVELS],self.refresh)
        split = QSplitter()
        page.addWidget(split,1)
        self.list = QListWidget()
        self.list.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.list.itemSelectionChanged.connect(self.details)
        self.list.itemDoubleClicked.connect(lambda:run(self,self.open_clip))
        split.addWidget(self.list)
        panel = QWidget()
        side = QVBoxLayout(panel)
        self.thumb = QLabel()
        self.thumb.setAlignment(Qt.AlignCenter)
        side.addWidget(self.thumb)
        self.detail = QPlainTextEdit()
        self.detail.setReadOnly(True)
        side.addWidget(self.detail)
        split.addWidget(panel)
        split.setSizes([520,360])
        bar = row(page)
        for title,fn in [('現在位置から新規',self.new),('編集',self.open_clip),('名前変更',self.rename),
                         ('複製',self.copy_clip),('削除',self.delete),('一括設定',self.metadata)]:
            btn(bar,title,fn)
        self.actions = row(page)
        btn(self.actions,'スタイル適用',self.apply)

    def filtered(self):
        p = self.w.snapshot()
        target = ['',*TARGETS,'未設定'][self.person.currentIndex()]
        mid = ['',*matches(p)][self.match.currentIndex()]
        return filtered(p,self.search.text(),target,self.team.isChecked(),mid,
                        *(box.currentText() if box.currentIndex()>0 else '' for box in (self.category,self.tag,self.level)),self.order.currentText())

    def refresh(self,*args):
        if not hasattr(self,'list'):
            return
        p = self.w.snapshot()
        active = selected(self.list)
        for box,values in [(self.category,[*CATEGORIES,*p.categories,*(c['category'] for c in p.clips)]),
                           (self.tag,[t for c in p.clips for t in c.get('tags',[])])]:
            old = box.currentText()
            box.blockSignals(True)
            first = box.itemText(0)
            box.clear()
            box.addItems([first,*dict.fromkeys(v for v in values if v)])
            box.setCurrentText(old)
            box.blockSignals(False)
        self.list.blockSignals(True)
        self.list.clear()
        for c in self.filtered():
            item = add_row(self.list,f"{c['name']}   [{views(c)}]  {state(p,c)}  {c.get('level','中')}",c['id'])
            item.setSelected(c['id'] in active)
        self.list.blockSignals(False)
        self.details()

    def chosen(self):
        ids = selected(self.list)
        check(ids,'クリップを選択してください')
        items = {c['id']:c for c in self.w.clips}
        return [items[i] for i in ids]

    def details(self):
        self.thumb.clear()
        self.detail.clear()
        if not selected(self.list):
            return
        p = self.w.snapshot()
        c = self.chosen()[0]
        try:
            spans = timeline(p,c)
            duration = clock_text(round(spans[-1].end))
            pts = {}
            for s in spans:
                bounds = pts.setdefault(s.view,[])
                bounds.extend((s.pts(s.out),s.pts(s.end)))
            duration += '\n'+'\n'.join(f'{v} 素材 {clock_text(min(values))} ～ {clock_text(max(values))}'
                                      for v,values in pts.items())
            key = revision(p,c)
            if key not in self.cache:
                readers = Readers(p)
                try:
                    s = spans[0]
                    frame = readers[s.view].get(s.pts(0))
                    self.cache[key] = QPixmap.fromImage(compose(frame,dict(c,height=480),0,s.view)).scaledToWidth(240)
                    if len(self.cache)>16:
                        self.cache.popitem(last=False)
                finally:
                    readers.close()
            self.thumb.setPixmap(self.cache[key])
        except Exception as exc:
            duration = '要確認 '+str(exc)
        shots = c.get('shots') or [dict(a=c['start'],b=c['end'])]
        target = '、'.join(people(p)[v] for v in c.get('targets',[])) or '未設定'
        self.detail.setPlainText('\n'.join([c['name'],matches(p).get(c['match'],'要確認'),
            f"共通 {clock_text(min(s['a'] for s in shots))} ～ {clock_text(max(s['b'] for s in shots))}",
            f"使用視点 {views(c)}　完成 {duration}",f'指摘対象 {target}',c['category']+' / '+' '.join(c.get('tags',[])),
            ' / '.join(dict.fromkeys([c.get('stage','編集済み'),state(p,c)])),c.get('updated','更新日時未記録'),* [s['text'] for s in c['subs']]]))

    def changed(self):
        self.w.changed()
        self.refresh()

    def new(self):
        check(not self.job,'キュー停止後に編集画面を開いてください')
        self.w.edit_clip()
        self.refresh()

    def open_clip(self):
        check(not self.job,'キュー停止後に編集画面を開いてください')
        dialog = ClipEditor(self.w,self.w.snapshot(),deepcopy(self.chosen()[0]))
        dialog.exec()
        dialog.deleteLater()
        self.refresh()

    def rename(self):
        c = self.chosen()[0]
        name = ask(self,'名前変更',c['name'])
        if name:
            c['name'] = name
            touch(c)
            self.changed()

    def copy_clip(self):
        self.w.clips.extend([duplicate(c) for c in self.chosen()])
        self.changed()

    def delete(self):
        ids = {c['id'] for c in self.chosen()}
        affected = dependencies(self.lib,ids)
        msg = f'{len(ids)}件削除しますか？ 動画は残ります。'
        if affected:
            msg += '\n参照切れになる構成\n'+'\n'.join(affected)
        if yes(self,msg):
            self.w.clips[:] = [c for c in self.w.clips if c['id'] not in ids]
            self.changed()

    def metadata(self):
        items = self.chosen()
        one = len(items)==1
        c = items[0]
        p = self.w.snapshot()
        fields = [('target','指摘対象を置換',one)]
        fields += [(v,v+'  '+name,v in c.get('targets',[])) for v,name in people(p).items()]
        values = list(dict.fromkeys([*CATEGORIES,*p.categories]))
        fields.extend([('category','カテゴリ（追加入力可）',c['category'] if one else '',['',*values],True),
                       ('retag','タグを置換',one),('tags','タグ（カンマ区切り）',','.join(c.get('tags',[])) if one else ''),
                       ('level','重要度',c.get('level','中') if one else '',['',*LEVELS]),
                       ('stage','編集状態',c.get('stage','編集済み') if one else '',['','下書き','編集済み','要確認'])])
        a = edit(self,'一括設定（空欄は維持）',fields)
        if a:
            for item in items:
                for k in ('category','level','stage'):
                    if a[k]:
                        item[k] = a[k]
                if a['target'] or any(a[v] for v in TARGETS) and not one:
                    item['targets'] = [v for v in TARGETS if a[v]]
                if a['retag'] or a['tags']:
                    item['tags'] = list(dict.fromkeys(v.strip() for v in a['tags'].replace('、',',').split(',') if v.strip()))
                touch(item)
            if a['category'] and a['category'] not in self.w.categories:
                self.w.categories.append(a['category'])
                self.w.notes_ui.rebuild()
            self.changed()


    def build_styles(self,page):
        self.presets = combo(page,[])
        self.preset_label = QLabel()
        page.addWidget(self.preset_label)
        bar = row(page)
        for title,fn in [('選択クリップから保存',lambda:self.store_style(capture(self.chosen()[0]))),
                         ('設定編集',self.edit_style),('複製',lambda:self.store_style(deepcopy(self.style_data()))),
                         ('名前変更',self.rename_style),('削除',self.remove_style)]:
            btn(bar,title,fn)
        bar = row(page)
        btn(bar,'初期設定にする',self.set_default)
        btn(bar,'JSON読込',self.load_style)
        btn(bar,'JSON書出',self.export_style)
        btn(bar,'選択クリップへ適用',self.apply)
        page.addWidget(QLabel('管理タブでクリップを選択してください。字幕・演出は各先頭の設定を採用します。'))
        self.summary = QLabel()
        self.summary.setTextFormat(Qt.PlainText)
        self.summary.setObjectName('presetSummary')
        self.summary.setWordWrap(True)
        page.addWidget(self.summary)
        page.addStretch()
        self.presets.currentTextChanged.connect(self.describe_style)
        self.style_list()

    def describe_style(self,*args):
        if not self.presets.currentText():
            return
        d = self.style_data()
        s,a,c = d['subs'],d['audio'],d['creation']
        self.summary.setText('\n\n'.join([
            f"字幕　{s['font']}　{s['size']} px　{s['position']}　{s['speed']} 文字/秒",
            f"描画　{d['ink']['color']}　幅 {d['ink']['pen_width']}　{d['ink']['animation']}",
            f"ズーム　{d['zooms']['factor']} %　　 レーザー　{d['lasers']['color']}",
            f"音声　{a['sound'] if a['audio'] else '無音'}　{a['volume']} %",
            f"新規作成　前 {c['before']/1000:g} 秒　後 {c['after']/1000:g} 秒　紐づけ {c['mode']}"]))

    def style_list(self,name=''):
        self.presets.clear()
        self.presets.addItems(list(self.lib['styles']))
        self.presets.setCurrentText(name or self.lib.get('default','標準解説'))
        self.preset_label.setText('新規作成時  '+self.lib.get('default','標準解説'))

    def style_data(self):
        return self.lib['styles'][self.presets.currentText()]

    def store_style(self,data):
        name = ask(self,'プリセット名')
        if name:
            check(name not in self.lib['styles'],'登録済みの名前です')
            self.lib['styles'][name] = validate_style(data)
            self.style_list(name)
            self.changed()

    def remove_style(self):
        name = self.presets.currentText()
        check(len(self.lib['styles'])>1,'1件以上残してください')
        if yes(self,name+' を削除しますか？'):
            del self.lib['styles'][name]
            if self.lib.get('default','標準解説')==name:
                self.lib['default'] = next(iter(self.lib['styles']))
            self.style_list()
            self.changed()

    def rename_style(self):
        old = self.presets.currentText()
        new = ask(self,'名前変更',old)
        if new and new!=old:
            check(new not in self.lib['styles'],'登録済みです')
            self.lib['styles'][new] = self.lib['styles'].pop(old)
            if self.lib.get('default','標準解説')==old:
                self.lib['default'] = new
            self.style_list(new)
            self.changed()

    def set_default(self):
        self.lib['default'] = self.presets.currentText()
        self.style_list()
        self.changed()

    def export_style(self):
        path = QFileDialog.getSaveFileName(self,'保存','style.json','JSON (*.json)')[0]
        if path:
            check(Path(path).suffix.lower()=='.json')
            with open(path,'x',encoding='utf8') as f:
                json.dump(self.style_data(),f,ensure_ascii=False,indent=2)

    def load_style(self):
        path = QFileDialog.getOpenFileName(self,'読込','','JSON (*.json)')[0]
        if path:
            self.store_style(import_style(path))

    def edit_style(self):
        data = deepcopy(self.style_data())
        labels = dict(font='フォント',accent='強調色',size='サイズ',color='色',background='背景色',
            opacity='不透明度',outline='縁取り',align='揃え',position='表示位置',bar='残りバー',tint='バー色',
            speed='文字/秒',pen_width='幅',marker='蛍光ペン濃度',animation='演出',duration='演出 ms',factor='倍率 %',
            enter='イン ms',exit='アウト ms',trail='軌跡',audio='有効',sound='視点',pitch='変速時有効',volume='音量',
            before='前 ms',after='後 ms',hold='停止 ms（0は推奨）',mode='紐づけ')
        options = dict(speed=[4,5,7],mode=['自動','映像','区間','出力'],sound=['追従','A','B','C'],
            position=['上部','下部','映像外'],align=['左','中央','右'],animation=['即時','描く','フェードイン','フェードアウト'])
        fields = [((g,k),GROUPS[g]+' / '+labels[k],v,*([options[k]] if k in options else []))
                  for g,section in data.items() for k,v in section.items()]
        result = edit(self,'編集・色は #rrggbb',fields)
        if result:
            for (g,k),v in result.items():
                data[g][k] = v
            self.lib['styles'][self.presets.currentText()] = validate_style(data)
            self.describe_style()
            self.changed()

    def apply(self):
        rows = self.chosen()
        choices = edit(self,'プリセット適用',[('name','スタイル',self.presets.currentText(),list(self.lib['styles'])),
             *((g,name,True) for g,name in GROUPS.items() if g!='creation'),
             ('overwrite','部分強調を解除して線色も置換',False)])
        if not choices:
            return
        copies = deepcopy(rows)
        for c in copies:
            apply_style(c,self.lib['styles'][choices['name']],[g for g in GROUPS if choices.get(g)],choices['overwrite'])
            from clip_render import subtitle
            from PySide6.QtGui import QImage,QPainter
            from PySide6.QtCore import QRect
            img = QImage(854,480,QImage.Format_RGB32)
            q = QPainter(img)
            try:
                for s in c['subs']:
                    subtitle(q,s,s['start'],QRect(0,0,854,96),480)
            finally:
                q.end()
        for orig,new in zip(rows,copies):
            orig.update(new)
        self.changed()

