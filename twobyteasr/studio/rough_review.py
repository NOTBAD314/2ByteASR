"""Virtual review list. Analysis records stay read-only, decisions are undoable overrides."""
from PySide6.QtCore import QAbstractListModel, QModelIndex, Qt, Signal
from PySide6.QtWidgets import (QLabel, QComboBox, QDoubleSpinBox, QHBoxLayout, QListView,
                               QPushButton, QVBoxLayout, QWidget, QStyledItemDelegate)
from .ai_rough_cut import _lookup_mark, get_rough_cut_marks, normalize_reason, selectable, change_selection

FILTERS = ("全部", "建议删除", "待确认", "已保留", "无字幕区间", "重录废稿", "口癖水话", "冷场过渡", "背景人声", "疑似 Reaction", "已勾选", "长空白 ≥ 5 秒")


def matches(row, index, selected):
    if index == 0:
        return True
    if index <= 3:
        return row["decision"] == ("", "remove", "review", "keep")[index]
    if index == 4:
        return not row.get("cue_id")
    if index == 9:
        return row.get("reaction", False)
    if index == 11:
        return not row.get("cue_id") and row["end_ms"] - row["start_ms"] >= 5000
    if index == 10:
        return row["id"] in selected
    return FILTERS[index] in row["reason"] or normalize_reason(row["reason"], default="") == FILTERS[index]


def stamp(ms):
    return f"{ms//60000:02}:{ms%60000/1000:04.1f}"


def review_summary(data):
    from .ai_rough_cut import _merge_intervals
    rows = data.get("records",())
    if not rows:
        return ""
    summary=[]
    for label,key in (("建议剪","remove"),("待确认","review"),("保留","keep")):
        ranges=[(r["start_ms"],r["end_ms"]) for r in rows if r["decision"]==key]
        duration=sum(b-a for a,b in _merge_intervals(ranges))
        summary.append(f"{label} {len(ranges)} 项 {duration/1000:.1f}s")
    return "\n"+" · ".join(summary)


def group_rows(rows):
    """Coalesce only adjacent, equal decisions. Never bridge a protected island."""
    result=[]
    for row in rows:
        last=result[-1] if result else None
        if (row.get("paragraph") and last and row["paragraph"]==last.get("paragraph")
                and not last.get("source_spans") and not row.get("source_spans")
                and last["end_ms"]==row["start_ms"] and last["decision"]==row["decision"]
                and selectable(last)==selectable(row) and last["reason"]==row["reason"]):
            last["members"].append(row)
            last["end_ms"]=row["end_ms"]
            last["text"]=(last["text"]+" "+row["text"]).strip()
        else:
            result.append(dict(row,members=[row]))
    return result


class ReviewModel(QAbstractListModel):
    changed = Signal(object)

    def __init__(self, parent):
        super().__init__(parent)
        self.rows = []
        self.selected = set()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def flags(self, index):
        flags = super().flags(index)
        if index.isValid() and selectable(self.rows[index.row()]):
            flags |= Qt.ItemFlag.ItemIsUserCheckable
        return flags

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        row = self.rows[index.row()]
        if role == Qt.ItemDataRole.CheckStateRole and selectable(row):
            states={r["id"] in self.selected for r in row.get("members",[row])}
            if len(states)>1:
                return Qt.CheckState.PartiallyChecked
            return Qt.CheckState.Checked if True in states else Qt.CheckState.Unchecked
        if role in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.ToolTipRole):
            a, b = row["start_ms"], row["end_ms"]
            text = row.get("text") or row.get("audio_type") or "无字幕 · 声音未知"
            state = {"keep": "保留", "remove": "建议剪", "review": "待确认"}[row["decision"]]
            return f"{stamp(a)}–{stamp(b)}   {(b-a)/1000:.1f} 秒   {state} · {row['reason']}\n{text}"

    def setData(self, index, value, role):
        if role != Qt.ItemDataRole.CheckStateRole or not self.flags(index) & Qt.ItemFlag.ItemIsUserCheckable:
            return False
        row=self.rows[index.row()]
        self.changed.emit({r["id"]:Qt.CheckState(value)==Qt.CheckState.Checked
                           for r in row.get("members",[row]) if selectable(r)})
        return True


class ListenDelegate(QStyledItemDelegate):
    """Paint the row action only for visible items, without per-row widgets."""
    def paint(self, painter, option, index):
        from PySide6.QtWidgets import QStyleOptionViewItem
        text = QStyleOptionViewItem(option)
        text.rect.adjust(0, 0, -38, 0)
        super().paint(painter, text, index)
        painter.save()
        painter.setPen(option.palette.text().color())
        rect = option.rect.adjusted(option.rect.width()-38, 0, 0, 0)
        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, "▶")
        painter.restore()


class Review(QWidget):
    action = Signal(str)

    def __init__(self, parent):
        super().__init__(parent)
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        top = QHBoxLayout()
        box.addLayout(top)
        self.filter = QComboBox()
        self.filter.addItems(FILTERS)
        self.filter.setCurrentIndex(1)
        top.addWidget(self.filter)
        bulk = QComboBox()
        bulk.addItems(("批量操作", "全选建议删除", "全选当前筛选", "全部取消", "反选当前筛选", "保留当前筛选", "恢复默认推荐"))
        top.addWidget(bulk)
        bulk.activated.connect(self.batch)
        bulk.activated.connect(lambda: bulk.setCurrentIndex(0))
        self.retry = QPushButton("重试失败项")
        self.retry.setStyleSheet("QPushButton { min-width: 0px; padding: 2px 6px; }")
        top.addWidget(self.retry)
        self.list = QListView()
        self.list.setObjectName("roughCutGapList")
        self.model = ReviewModel(self)
        self.list.setModel(self.model)
        self.list.setUniformItemSizes(True)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.setFixedHeight(125)
        self.list.setItemDelegate(ListenDelegate(self.list))
        self.list.clicked.connect(self._row_action)
        self.list.activated.connect(lambda: self.action.emit("one"))
        box.addWidget(self.list)
        self.filter.currentIndexChanged.connect(self.populate)
        self.rows = []
        self.order=QComboBox()
        self.order.addItems(("按时间","时长优先","高置信优先","低置信优先"))
        self.order.currentIndexChanged.connect(self.populate)
        self.expand=QPushButton("段落详情")
        self.expand.setCheckable(True)
        self.expand.toggled.connect(self.describe)
        options=QHBoxLayout()
        options.addWidget(self.order)
        options.addWidget(self.expand)
        box.addLayout(options)
        self.detail=QLabel()
        self.detail.setTextFormat(Qt.PlainText)
        self.detail.setWordWrap(True)
        self.detail.setObjectName("roughCutSeamText")
        self.detail.hide()
        box.addWidget(self.detail)
        self.list.selectionModel().currentChanged.connect(self.describe)
        self.groups={}
        top.setSpacing(4)
        controls = QHBoxLayout()
        box.addLayout(controls)
        controls.setSpacing(3)
        self.mode = QComboBox()
        self.mode.addItems(("剪后衔接", "删除内容", "原片对比"))
        controls.addWidget(self.mode)
        self.pad = QDoubleSpinBox()
        self.pad.setDecimals(1)
        self.pad.setFixedWidth(80)
        self.pad.setRange(.2, 10)
        self.pad.setValue(1.5)
        self.pad.setSuffix(" 秒")
        self.pad.setToolTip("剪口前后各留")
        controls.addWidget(self.pad)
        for title, name in (("◀", "prev"), ("试听", "one"), ("▶", "next"), ("暂停", "pause")):
            button = QPushButton(title)
            button.setStyleSheet("QPushButton { min-width: 0px; padding: 2px 5px; }")
            button.setFixedWidth(28 if name in ("prev","next") else 48)
            button.clicked.connect(lambda _, n=name: self.action.emit(n))
            controls.addWidget(button)
            if name == "pause":
                self.pause = button

    def describe(self,*_):
        current=self.current()
        if not current or not self.expand.isChecked():
            self.detail.hide()
            return
        items=self.groups.get(current.get("paragraph"),[current])
        parts=[]
        for label,items_in in (("原文",items),("保留",[r for r in items if r["decision"]=="keep"]),
                               ("保护",[r for r in items if r.get("protected")])):
            text=" ".join(r.get("text") or f"〔空白 {(r['end_ms']-r['start_ms'])/1000:.1f}s〕" for r in items_in)
            if text:
                parts.append(label+" · "+text)
        score=current.get("confidence")
        confidence=f" · 模型置信 {score:.0%}" if score is not None else ""
        self.detail.setText(f"{stamp(current['start_ms'])}–{stamp(current['end_ms'])}{confidence}\n"
                            +current["reason"]+"\n"+"\n".join(parts))
        self.detail.show()

    def _row_action(self, index):
        from PySide6.QtGui import QCursor
        point = self.list.viewport().mapFromGlobal(QCursor.pos())
        if point.x() >= self.list.visualRect(index).right()-38:
            self.action.emit("one")

    def current(self):
        i = self.list.currentIndex().row()
        return self.model.rows[i] if 0 <= i < len(self.model.rows) else None

    def highlight(self, a, b):
        for i, row in enumerate(self.model.rows):
            if row["start_ms"] < b and row["end_ms"] > a:
                self.list.setCurrentIndex(self.model.index(i))
                break

    def refresh(self, data, project):
        gaps = data.get("gaps", ())
        rows = data.get("records") or gaps
        if rows and self.filter.currentIndex() == 1 and not any(r["decision"] == "remove" for r in rows):
            self.filter.setCurrentIndex(2 if any(r["decision"] == "review" for r in rows) else 0)
        self.rows = rows
        self.groups={}
        for r in rows:
            if r.get("paragraph"):
                self.groups.setdefault(r["paragraph"],[]).append(r)
        marks = get_rough_cut_marks(project)
        selected = {g["id"] for g in gaps if g["decision"] == "remove"}
        selected.update(r["id"] for r in self.rows if r.get("cue_id") and
                        not (_lookup_mark(marks, r["cue_id"]) or {}).get("keep", True))
        self.model.selected = selected
        self.retry.setVisible(bool(data.get("failed")))
        self.populate()

    def populate(self):
        model = self.model
        index = self.filter.currentIndex()
        rows = [r for r in self.rows if matches(r, index, model.selected)]
        if self.groups and index in (0,1,2,3,10):
            rows=group_rows(rows)
        if self.order.currentIndex() in (2,3):
            direction = -1 if self.order.currentIndex()==2 else 1
            rows.sort(key=lambda r:(r.get("confidence") is None,direction*r.get("confidence",0)))
        elif index == 11 or self.order.currentIndex()==1:
            rows.sort(key=lambda r: r["start_ms"]-r["end_ms"])
        if rows == model.rows:
            if rows:
                model.dataChanged.emit(model.index(0), model.index(len(rows)-1))
            return
        current = self.current()
        model.beginResetModel()
        model.rows = rows
        model.endResetModel()
        if rows:
            self.list.setCurrentIndex(model.index(rows.index(current) if current in rows else 0))
        self.describe()

    def batch(self, op):
        if not op:
            return
        rows = self.rows if op in (1, 3, 6) else [
            r for item in self.model.rows for r in item.get("members",[item])]
        changes = {}
        for row in rows:
            if not selectable(row) or (op == 1 and row["decision"] != "remove"):
                continue
            key = row["id"]
            checked = key in self.model.selected
            want = (op in (1, 2) or (op == 4 and not checked) or (op == 6 and row["decision"] == "remove"))
            if want != checked or op == 5:
                changes[key] = want
        if changes:
            self.model.changed.emit(changes)
