"""Source-clock cut list. Values stay integer milliseconds across edits."""
import re
from PySide6.QtGui import QValidator
from PySide6.QtWidgets import (QSpinBox, QWidget, QHBoxLayout, QVBoxLayout,
                               QPushButton, QListWidget, QComboBox, QLabel)


def format_ms(ms):
    minutes, rem = divmod(ms, 60000)
    return f"{minutes:02}:{rem//1000:02}.{rem%1000:03}"


def parse_ms(text):
    match = re.fullmatch(r"(\d+):([0-5]\d)\.(\d{3})", text.strip())
    if not match:
        raise ValueError("请输入 mm:ss.mmm")
    m, s, f = map(int, match.groups())
    return 60000*m + 1000*s + f


class ClockEdit(QSpinBox):
    def __init__(self):
        super().__init__()
        self.setRange(0, 2147483647)
        self.setSingleStep(100)
        self.setMinimumWidth(126)
        self.setKeyboardTracking(False)

    def textFromValue(self, value):
        return format_ms(value)

    def valueFromText(self, text):
        return parse_ms(text)

    def validate(self, text, pos):
        try:
            ok = parse_ms(text) <= self.maximum()
        except ValueError:
            ok = False
        state = QValidator.State.Acceptable if ok else QValidator.State.Intermediate
        return state, text, pos


class Segments(QWidget):
    def __init__(self, panel):
        super().__init__()
        self.panel = panel
        self.rows = []
        self.list = QListWidget()
        self.list.setFixedHeight(94)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0,0,0,0)
        layout.addWidget(self.list)
        bar = QHBoxLayout()
        layout.addLayout(bar)
        self.a, self.b = ClockEdit(), ClockEdit()
        bar.addWidget(QLabel("选段"))
        bar.addWidget(self.a)
        bar.addWidget(self.b)
        self.actions = {}
        for title, fn in (("修改",self.replace),("新增段",self.insert),("上移",lambda:self.move(-1)),
                          ("下移",lambda:self.move(1)),("删除段",self.remove)):
            button = self.actions[title] = QPushButton(title)
            bar.addWidget(button)
            button.clicked.connect(lambda checked=False, f=fn: self.execute(f))
        self.list.currentRowChanged.connect(self.select)
        for key in ("start","end"):
            panel.fields[key].valueChanged.connect(self.first_changed)

    def execute(self, fn):
        try:
            fn()
        except ValueError as exc:
            self.panel.note.setText(str(exc))

    def first_changed(self):
        if self.rows:
            self.rows[0] = [self.panel.fields[k].value() for k in ("start","end")]
            self.list.item(0).setText(self.label(0))
            if self.list.currentRow()==0:
                self.select(0)

    def label(self, i):
        a,b = self.rows[i]
        return f"{i+1:02}    {format_ms(a)}   →   {format_ms(b)}"

    def select(self, i):
        if 0 <= i < len(self.rows):
            self.a.setValue(self.rows[i][0])
            self.b.setValue(self.rows[i][1])

    def load(self, rows, selected=0, order=None):
        self.by_range = False
        self.order = list(range(len(rows))) if order is None else list(order)
        self.rows = [list(pair) for pair in rows]
        self.list.clear()
        self.list.addItems([self.label(i) for i in range(len(rows))])
        a,b = self.rows[0]
        for field,value in (("start",a),("end",b)):
            self.panel.fields[field].setValue(value)
        self.list.setCurrentRow(selected)

    def commit(self, rows, selected, order=None):
        a,b = rows[0]
        cover = self.panel.fields["cover"]
        by_range = self.by_range
        self.load(rows, selected, self.order if order is None else order)
        self.by_range = by_range
        if not a <= cover.value() < b:
            cover.setValue(a)
        self.panel.note.setText("片段已调整，请应用设置")

    def interval(self):
        a,b = self.a.value(), self.b.value()
        if b-a < 50 or b > self.panel.book.duration:
            raise ValueError("片段须在录播内且至少 0.05 秒")
        return [a,b]

    def replace(self):
        i = self.list.currentRow()
        rows = self.rows.copy()
        rows[i] = self.interval()
        self.commit(rows,i)

    def insert(self):
        i = self.list.currentRow()+1
        self.commit(self.rows[:i]+[self.interval()]+self.rows[i:],i,
                    self.order[:i]+[None]+self.order[i:])

    def remove(self):
        if len(self.rows)==1:
            raise ValueError("至少保留一段")
        i = self.list.currentRow()
        self.commit(self.rows[:i]+self.rows[i+1:],min(i,len(self.rows)-2),
                    self.order[:i]+self.order[i+1:])

    def move(self, delta):
        i = self.list.currentRow()
        j = i+delta
        if 0 <= j < len(self.rows):
            rows = self.rows.copy()
            rows[i], rows[j] = rows[j], rows[i]
            order = self.order.copy()
            order[i], order[j] = order[j], order[i]
            self.commit(rows,j,order)

    def text(self):
        return ", ".join(f"{a}-{b}" for a,b in self.rows[1:])

    def setText(self, text):
        # Compatibility for callers setting a legacy cut list programmatically.
        tail = [list(map(int,item.split("-"))) for item in text.split(",") if item.strip()]
        self.load([[self.panel.fields[k].value() for k in ("start","end")], *tail])
        self.by_range = True   # Match by source range for the legacy text API.


def send_ranges(page, pairs, append):
    if not page.project or not pairs:
        return
    page._open_render_dialog()
    workspace = page.export_workspace
    if workspace is not None:
        panel = workspace.open_outputs()
        if panel:
            panel._act(lambda: panel.book.accept_ranges(pairs,append), "加入片段")


def send_story(page, plan):
    """The same Studio multi-output workspace as the bin's 成片＋ action."""
    from ..timeline.studio_edit_sequence import sequence_of
    if (page.project is None or page.project.project_id!=plan.project_id
            or not sequence_of(page.project).is_identity()):
        raise ValueError("另存成片需在原录播上操作。请先返回完整录播，原工程保持不变")
    if not getattr(page,"project_path",None):
        raise ValueError("请先保存原工程，再另存片单")
    page._open_render_dialog()
    workspace = page.export_workspace
    if workspace is None:
        raise ValueError("未能打开成片工作区")
    panel = getattr(workspace,"outputs_panel",None) or workspace.open_outputs()
    if panel is None or panel.worker:
        raise ValueError("请先检查导出设置，或等待本次交付完成")
    result = []
    panel._act(lambda:result.append(panel.book.accept_story(plan)), "加入故事片单")
    if not result:
        raise ValueError(panel.note.text() or "未加入片单")
    panel.note.setText("已另存故事片单。点「章节与封面」可改标题、复制时间戳和挑选画面。")
    return True
