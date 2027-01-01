"""Review source-time picture evidence on the current Studio timeline."""
from __future__ import annotations

from html import escape

from PySide6.QtCore import QSignalBlocker, Qt
from PySide6.QtWidgets import (
    QComboBox, QHBoxLayout, QHeaderView, QLabel, QPushButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget,
)

from ..i18n import tr, user_text
from ..projects.series_store import SeriesStore
from ..recognition.nextgen_delivery import bound_series, enabled
from ..subtitle_rules.chinese_script import fold
from ..timeline.studio_caption_timeline import locked_caption_speakers
from .director_picture_actions import OverlapError, apply_choices, choices
from .director_guard import editor_idle, generation
from .director_scan import project_key


def _clock(ms):
    minutes, tail = divmod(ms, 60000)
    return f"{minutes:02d}:{tail//1000:02d}.{tail%1000:03d}"


def _value(kind, value):
    if kind == "timing":
        return " – ".join(_clock(t) for t in value)
    if kind == "position":
        return f"Y  {value} px"
    return value


class PicturePanel(QWidget):
    def __init__(self, page, parent=None):
        super().__init__(parent)
        self.page = page
        self.scan = self.project = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 10, 8, 4)
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        self.summary.setTextFormat(Qt.PlainText)
        layout.addWidget(self.summary)
        self.table = QTreeWidget()
        self.table.setRootIsDecorated(False)
        self.table.setUniformRowHeights(True)
        self.table.setHeaderLabels([tr("建议类型"), tr("所在时间"), tr("调整前"), tr("采纳后"), tr("画面词或原句")])
        self.table.header().setStretchLastSection(False)
        for index in range(5):
            self.table.header().setSectionResizeMode(index, QHeaderView.ResizeToContents if index < 2
                                                     else QHeaderView.Stretch)
        self.table.itemDoubleClicked.connect(self._locate)
        self.table.itemChanged.connect(self._buttons)
        layout.addWidget(self.table, 1)
        row = QHBoxLayout()
        layout.addLayout(row)
        self.terms = QComboBox()
        self.terms.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.terms.setMinimumContentsLength(8)
        user_text(self.table)
        user_text(self.terms)
        row.addWidget(self.terms, 1)
        self.save_term = QPushButton(tr("收入系列词库"))
        self.save_term.clicked.connect(self._save)
        row.addWidget(self.save_term)
        self.undo_button = QPushButton(tr("撤销本次应用"))
        self.undo_button.clicked.connect(self._undo)
        row.addWidget(self.undo_button)
        self.apply_button = QPushButton(tr("采纳勾选项"))
        self.apply_button.setProperty("primary", True)
        self.apply_button.clicked.connect(self._apply)
        row.addWidget(self.apply_button)
        for button in (self.save_term, self.undo_button, self.apply_button):
            button.setAutoDefault(False)
        self.status = QLabel()
        self.status.setTextFormat(Qt.PlainText)
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.set_scan(None)
        self.page.undo_stack.indexChanged.connect(self._buttons)

    def set_scan(self, scan):
        self.receipt = None
        self.scan = scan
        self.project = self.page.project
        self.generation = generation(self.page)
        self.series_id = self.library_id = ""
        self.table.clear()
        self.terms.clear()
        self.save_term.setToolTip("")
        self.status.clear()
        self.summary.setText(tr("分析后可逐项核对切点、字幕位置和画面专名。"))
        self._buttons()
        if scan is None:
            return
        try:
            rows = choices(self.page, scan)
        except (KeyError, ValueError, RuntimeError, OSError):
            self._stale()
            return
        labels = {"timing": tr("吸附切点"), "position": tr("避让底栏"), "text": tr("画面校对")}
        self.table.header().setSectionResizeMode(0, QHeaderView.Fixed)
        self.table.setColumnWidth(0, max(self.table.fontMetrics().horizontalAdvance(t)
                                         for t in labels.values()) + 54)
        with QSignalBlocker(self.table):
            for item in rows:
                details = "、".join(item.terms) if item.kind == "text" else item.text
                row = QTreeWidgetItem([labels[item.kind], _clock(item.at_ms), _value(item.kind, item.before),
                                       _value(item.kind, item.after), details])
                row.setData(0, Qt.UserRole, item)
                row.setCheckState(0, Qt.Unchecked)
                for i in (2, 3, 4):
                    row.setToolTip(i, f"<p>{escape(row.text(i))}</p>")
                self.table.addTopLevelItem(row)
        names = {word for item in scan.picture for word in item.terms}
        seen = set()
        for term in scan.glossary.terms:
            key = fold(term.text).casefold()
            if term.text in names and key not in seen:
                self.terms.addItem(f"{term.text}  ·  {_clock(term.start_ms)}", term)
                seen.add(key)
        self.summary.setText(tr("{cuts} 个切点  ·  {zones} 处底栏  ·  {terms} 个画面词",
                                cuts=len(scan.context.cuts_ms), zones=len(scan.context.safe_zones), terms=len(seen)))
        if not seen:
            self.terms.addItem(tr("没有可收录的画面词"))
        else:
            self.series_id = bound_series(self.project)
            series = SeriesStore().get(self.series_id)
            if series and series.glossary_ids:
                self.library_id = series.glossary_ids[0]
                self.save_term.setToolTip(tr("只收录拼写到系列「{name}」，不修改字幕。", name=series.name))
            else:
                self.save_term.setToolTip(tr("请先为工程绑定带专属词库的系列。"))
        note = tr("双击可定位。勾选并采纳才会修改字幕。收词只保存拼写。") if rows else tr("没有可采纳的画面建议。")
        if scan.glossary.status == "unavailable":
            note = tr("OCR 不可用，仍可核对字幕时间和位置。")
        elif scan.glossary.status == "off":
            note = tr("未启用 OCR，仅核对字幕时间和位置。")
        self.status.setText(note)
        self._buttons()

    def _checked(self):
        for i in range(self.table.topLevelItemCount()):
            row = self.table.topLevelItem(i)
            if row.checkState(0) == Qt.Checked:
                yield row.data(0, Qt.UserRole)

    def _owns_top(self):
        stack = self.page.undo_stack
        return bool(self.receipt and self.project is self.page.project and stack is self.receipt[0]
                    and self.generation == generation(self.page) and editor_idle(self.page)
                    and stack.index() == self.receipt[1] and stack.canUndo()
                    and stack.command(stack.index()-1) is self.receipt[2])

    def _buttons(self):
        self.undo_button.setVisible(self.receipt is not None)
        self.undo_button.setEnabled(self._owns_top())
        self.table.setEnabled(self.scan is not None)
        self.apply_button.setEnabled(bool(self.scan and next(self._checked(), None)))
        self.terms.setEnabled(bool(self.scan and self.terms.currentData()))
        self.save_term.setEnabled(self.terms.isEnabled() and bool(self.series_id and self.library_id))

    def _stale(self):
        self.scan = self.receipt = None
        self.status.setText(tr("工程或保护状态已变化，请重新分析后再采纳。"))
        self._buttons()

    def _current(self):
        if (not enabled() or self.scan is None or not editor_idle(self.page)
                or self.generation != generation(self.page) or self.page.project is not self.project
                or project_key(self.project) != self.scan.revision):
            self._stale()
            return False
        return True

    def _locate(self, item, column):
        if self._current():
            change = item.data(0, Qt.UserRole)
            self.page.select_cue(change.cue_id)
            self.page._seek(change.at_ms / 1000.)

    def _apply(self):
        try:
            if not self._current():
                return
            count = apply_choices(self.page, self.scan, self._checked())
        except OverlapError:
            self.status.setText(tr("只移动这一侧会让同轨字幕重叠。请同时勾选相邻切点，或取消这项调整。"))
            return
        except (RuntimeError, KeyError, ValueError, OSError):
            self._stale()
            return
        stack = self.page.undo_stack
        self.receipt = (stack, stack.index(), stack.command(stack.index()-1), project_key(self.project),
                        locked_caption_speakers(self.project, self.page), self.scan)
        self.scan = None
        self._buttons()
        self.status.setText(tr("已采纳 {count} 项，可一次撤销。继续调整前请重新分析。", count=count))

    def _undo(self):
        if (not enabled() or not self._owns_top() or project_key(self.project) != self.receipt[3]
                or locked_caption_speakers(self.project, self.page) != self.receipt[4]):
            self._stale()
            return
        stack, index, _, _, _, scan = self.receipt
        stack.undo()
        if stack.index() == index-1:
            self.set_scan(scan)
        else:
            self._stale()

    def _save(self):
        term = self.terms.currentData()
        try:
            if not term or not self._current():
                return
            added = self.scan.glossary.accept(term, self.series_id, confirmed=True,
                                              expected_library_id=self.library_id)
        except (ValueError, RuntimeError, OSError):
            self.status.setText(tr("未收词。请检查系列词库和已有拼写，再重新分析。"))
            return
        self.status.setText(tr("已将「{name}」收入系列词库，字幕未改动。", name=term.text) if added
                            else tr("该系列词库已收录「{name}」。", name=term.text))

    def spelling_review(self):
        from .director_proofread import spelling_request
        if not self._current():
            return None
        return spelling_request(self.scan, choices(self.page, self.scan))

    def show_votes(self, votes):
        """Annotate the preview only. Votes never change a checkbox or an adoption target."""
        if not self._current():
            return
        labels = {"screen": tr("支持画面词"), "original": tr("建议保留原文"), "uncertain": tr("需要听校")}
        for n in range(self.table.topLevelItemCount()):
            item = self.table.topLevelItem(n)
            choice = item.data(0, Qt.UserRole)
            if choice.kind == "text" and choice.cue_id in votes:
                value, reason = votes[choice.cue_id]
                text = "、".join(choice.terms) + " · AI " + labels[value]
                item.setText(4, text)
                item.setToolTip(4, f"<p>{escape(text)}</p><p>{escape(reason)}</p>")
        self.status.setText(tr("已核对 {count} 处拼写。悬停查看理由，勾选并采纳后才会修改。", count=len(votes)))
