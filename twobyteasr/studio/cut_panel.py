"""「剪掉多余的」 in the edit assistant: pick what to look for, go down one list, cut once (2026-12-22).

User: 文稿粗剪 and 压缩口播停顿 should be one, and both were hard to understand. Their pick 甲 一张清单 has three
pages: what to look for → everything found, one row each → done. This widget shows them and says what was
pressed; ``studio_cut_flow`` searches, plays, cuts and takes back.
"""
from __future__ import annotations

from PySide6.QtCore import QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import (
    QApplication, QComboBox, QFrame, QHBoxLayout, QLabel, QScrollArea, QSizePolicy, QStackedWidget, QVBoxLayout, QWidget,
)

from ..design.bunny_mascot import bunny_head_pixmap
from ..design.interface_zoom import px
from ..design.studio_theme import create_studio_menu
from ..design.soft_widgets import WrapLayout, flexible_combo
from ..i18n import bind_text, tr
from .cut_list import (
    DULL, FILLER, FIRST_CHOICE, HAND, PAUSE, REDO, VOICE, kind_counts, left_waiting,
)
from .cut_list_view import CutList
from .cut_parts import (
    KIND_LOOK, ChipRow, KindRow, PanelButton, ThreeWay, Words, Working, begin, clock, cut_look, spoken,
)
from .cut_tune import CutTune

ASK, TUNE, FINDING, LIST, DONE = range(5)
LEVEL_NAMES = (("less", "少剪点"), ("even", "刚刚好"), ("more", "多剪点"))
LEVEL_NOTES = {
    "less": ("停 {n} 秒以上才剪。长段要每样证据都说没人，只剪中间", "拿不准的都留着"),
    "even": ("停 {n} 秒以上就剪短。长段留头尾，拿不准的等你看", "拿不准的先留着"),
    "more": ("停 {n} 秒以上就剪短。长段只留 2 秒，像笑声和说话的等你看", "拿不准的也剪"),
}
TAKE, SUGGESTED, INVERT, LEAVE = "take", "suggested", "invert", "leave"
BATCH = ((TAKE, "全部剪掉"), (SUGGESTED, "选中建议"), (INVERT, "反选建议"), (LEAVE, "全部保留"))
FEW = 2                                 # captions of no more people than this: the rest of the film is most likely not wanted


class Notice(QWidget):
    """What the person should know now, with the one thing to do about it."""

    pressed = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        row = QHBoxLayout(self)
        row.setContentsMargins(px(12), px(5), px(8), px(5))
        row.setSpacing(px(8))
        self.words = QLabel()
        self.words.setObjectName("softLabel")
        self.words.setWordWrap(True)
        self.button = PanelButton("", height=28, size=13.5, pad=11)
        self.button.clicked.connect(lambda: self.pressed.emit(self.action))
        row.addWidget(self.words, 1)
        row.addWidget(self.button)
        self.setMinimumHeight(px(40))
        self.action = ""
        self.hide()

    def say(self, text="", button="", action="", **arguments):
        self.action = action
        self.button.setToolTip("")
        if text:
            bind_text(self.words, text, **arguments)
        if button:
            bind_text(self.button, button)
        self.button.setVisible(bool(button))
        self.setVisible(bool(text))

    def paintEvent(self, _event):  # noqa: N802 - Qt override
        painter = begin(self)
        try:
            painter.setBrush(QColor(cut_look().fill))
            painter.drawRoundedRect(QRectF(self.rect()), px(12), px(12))
        finally:
            painter.end()


class Her(QWidget):
    """兔白 herself, standing on the last page."""

    def __init__(self, height=150, parent=None):
        super().__init__(parent)
        self.tall = height
        self.setProperty("uiZoomOwnSize", True)
        self.apply_ui_zoom(1)

    def apply_ui_zoom(self, _factor):
        self.setFixedSize(px(self.tall), px(self.tall))

    def paintEvent(self, _event):  # noqa: N802 - Qt override
        art = bunny_head_pixmap(px(self.tall), self.devicePixelRatioF())
        if art.isNull():
            return
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            size = art.deviceIndependentSize()
            painter.drawPixmap(QRectF((self.width() - size.width()) / 2, self.height() - size.height(),
                                      size.width(), size.height()), art, QRectF(art.rect()))
        finally:
            painter.end()


class CutPanel(QWidget):
    find = Signal(object)               # Wanted
    cancel = Signal()
    decided = Signal(object)            # {member: cut}: one row, pressed by a person
    decided_many = Signal(object)       # the same for a whole lot at once
    decided_all = Signal(object)        # 全部剪掉: also what the search was not sure of
    only_lines = Signal()               # 只留主播说话: everything without a caption goes
    kind_set = Signal(str, bool)
    listen = Signal(object, str)        # a Row (None: every cut), "after" or "before"
    stop = Signal()
    looked_at = Signal(object)
    apply = Signal()
    put_back = Signal()
    drop = Signal()
    linked_toggled = Signal(bool)
    host_wanted = Signal()
    key_wanted = Signal()
    ask_again = Signal()                # the sentences that got no answer
    reshaped = Signal(str, str, float)  # a long stretch: its key, how it is to be cut, seconds left
    unlock = Signal()                   # the tracks that are in the way, only ever from a press

    def __init__(self, parent=None):
        super().__init__(parent)
        from .rough_cut_lifetime import install, panel_destroyed
        install()
        self.destroyed.connect(panel_destroyed)
        self.setObjectName("cutPanel")
        self.project = None
        self.has_key = True
        self.can_apply = False
        self.also = set()               # sentences marked by hand and kept again from this list
        self.searched_for = None        # the last ``Wanted``
        self.behind = True              # something changed while the panel was not seen
        self.refresh_from_page = lambda: None
        self.asking = False             # back at the first page although there is a list
        self.notes, self.warning = (), None
        self.playing_all = False
        self.kind_shown = ""            # the list shows only this kind; "" shows all
        self._all_rows = []
        column = QVBoxLayout(self)
        column.setContentsMargins(0, px(7), 0, 0)
        self.pages = QStackedWidget(self)
        self.pages.setObjectName("contextContent")          # the panel's own ground
        column.addWidget(self.pages)
        self.tune = CutTune()
        for page in (self._ask_page(), self.tune, self._finding_page(), self._list_page(), self._done_page()):
            self.pages.addWidget(page)
        self.tune.closed.connect(lambda: self._open(ASK))
        self.tune.changed.connect(self._ask_changed)
        self.tune.linked_toggled.connect(self.linked_toggled)
        self.tune.host_wanted.connect(self.host_wanted)
        self._ask_changed()

    # A standalone panel may lose its last Python owner on an analysis thread.
    # Retain the GUI-thread disposal and close-without-delete semantics here.
    from .rough_cut_lifetime import retire as _dispose

    def closeEvent(self, event):
        super().closeEvent(event)
        if event.isAccepted():
            from .rough_cut_lifetime import panel_closed
            panel_closed(self)

    def __del__(self):
        self._dispose()

    # ---------------------------------------------------------------- the first page
    def _ask_page(self):
        page, rows = _action_page("cutAskArea")
        rows.setSpacing(px(6))
        self.ask_title = Words("想剪掉哪些？", 23, "ink", playful=True)
        rows.addWidget(self.ask_title)
        self.only_notice = Notice()
        self.only_notice.pressed.connect(lambda _action: self.only_lines.emit())
        rows.addWidget(self.only_notice)
        self.kinds = {}
        for kind in (PAUSE, REDO, FILLER, VOICE, DULL):
            row = self.kinds[kind] = KindRow(kind)
            row.setChecked(kind in FIRST_CHOICE)
            row.toggled.connect(self._ask_changed)
            rows.addWidget(row)
        self.kinds[DULL].hide()
        rows.addSpacing(px(4))
        self.level = ThreeWay(LEVEL_NAMES)
        self.level.set_value("even")
        self.level.picked.connect(self._level_picked)
        rows.addWidget(self.level)
        self.level_note = Words("", 13)
        self.level_note.setIndent(px(4))
        rows.addWidget(self.level_note)
        self.ask_notice = Notice()
        self.ask_notice.pressed.connect(self._notice_pressed)
        rows.addWidget(self.ask_notice)
        rows.addStretch(1)
        foot = QHBoxLayout()
        foot.setSpacing(px(8))
        self.tune_button = PanelButton("细调", "fa5s.sliders-h")
        self.tune_button.clicked.connect(lambda: self._open(TUNE))
        self.back_button = PanelButton("回到清单")
        self.back_button.clicked.connect(self._back_to_list)
        self.back_button.hide()
        self.find_button = PanelButton("开始找", kind="main", wide=True)
        self.find_button.clicked.connect(lambda: self.find.emit(self.wanted()))
        foot.addWidget(self.tune_button)
        foot.addWidget(self.back_button)
        foot.addWidget(self.find_button, 1)
        page.layout().addLayout(foot)
        return page

    def wanted(self):
        kinds = {kind for kind, row in self.kinds.items() if row.isChecked() and not row.isHidden()}
        if self.tune.only_good.isChecked() and not self.tune.lines["only_good"].isHidden():
            kinds.add(DULL)
        return self.tune.apply_to(kinds, self.level.value())

    def _level_picked(self, key):
        self.tune.set_level(key)
        self._ask_changed()

    def _ask_changed(self, *_):
        wanted = self.wanted()
        with_pauses, without = LEVEL_NOTES[wanted.level]
        shown = f"{wanted.minimum_s:.1f}".removesuffix(".0")
        bind_text(self.level_note, with_pauses, n=shown) if PAUSE in wanted.kinds else bind_text(self.level_note, without)
        self.find_button.setEnabled(self.project is not None and bool(wanted.kinds))
        self._ask_notice(wanted)

    def _ask_notice(self, wanted):
        if self.has_key or not wanted.kinds & {REDO, FILLER}:
            text, arguments = self.warning or ("", {})
            self.ask_notice.say(text, **arguments)
        else:
            self.ask_notice.say("说错重来和口头禅要用文字 AI 找", "去填密钥", "key")

    def warn(self, text, **arguments):
        """What went wrong with the last search, or why the list is gone: said on the first page."""
        self.warning = (text, arguments)
        self._open(ASK)
        self.ask_notice.say(text, **arguments)

    def show_cutting(self):
        """The cut itself runs in the window's own thread: say so before it starts."""
        bind_text(self.apply_button, "正在剪…")
        self.apply_button.setEnabled(False)
        self.apply_button.repaint()

    def _notice_pressed(self, action):
        {"key": self.key_wanted, "unlock": self.unlock}.get(action, self.ask_again).emit()

    # ---------------------------------------------------------------- while it looks
    def _finding_page(self):
        page, column = _action_page("cutFindingArea", centered=True)
        self.finding_title = Words("正在找", 23, "ink", playful=True)
        self.working = Working()
        self.finding_step = Words("", 14, "ink")
        self.finding_note = Words("找好了会列出来，不会直接剪", 13)
        self.cancel_button = PanelButton("不找了", height=36, size=15)
        self.cancel_button.clicked.connect(self.cancel)
        for widget, space in ((self.finding_title, 14), (self.working, 10), (self.finding_step, 2),
                              (self.finding_note, 0)):
            _centred(column, widget, space)
        column.addStretch(1)
        _centred(page.layout(), self.cancel_button, 0)
        return page

    def show_finding(self, stage="", share=0.0, *, places=0):
        """``places``: how many are being cut, while a cut is made ready and written."""
        preparing = stage in ("prepare_cut", "write_cut")
        bind_text(self.finding_title, "正在准备剪口" if preparing else "正在找")
        bind_text(self.finding_note, "准备完成后一次应用。取消不会修改工程。" if preparing else "找好了会列出来，不会直接剪")
        bind_text(self.cancel_button, "取消剪辑" if preparing else "不找了")
        if self.pages.currentIndex() != FINDING:
            self.working.shown = 0
            self._open(FINDING)
        self.cancel_button.setEnabled(stage != "write_cut")
        if stage == "prepare_cut" and places:
            bind_text(self.finding_step, "第 {done} 处，一共 {n} 处", done=min(places, round(share * places)), n=places)
        elif stage == "write_cut":
            bind_text(self.finding_step, "正在放进时间轴，马上就好")
        else:
            bind_text(self.finding_step, {"sound": "在听声音", "words": "在看字幕"}.get(stage, "在准备"))
        self.working.say(share)
        if stage == "write_cut":            # the window does nothing else until it is written: say so first
            self.pages.currentWidget().repaint()

    # ---------------------------------------------------------------- the list
    def _list_page(self):
        page, column = _action_page("cutListArea")
        head = WrapLayout(spacing=px(8))
        self.list_title = Words("", 23, "ink", playful=True)
        self.list_title.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.again_button = PanelButton("重新找", height=31, size=14, pad=8)       # one line with the title: rows need the room
        self.again_button.clicked.connect(self._ask_anew)
        self.drop_button = PanelButton("不剪了", kind="quiet", height=31, size=14, pad=4)
        bind_text(self.drop_button, "丢掉这张清单，什么都不剪", property="toolTip")
        self.drop_button.clicked.connect(self.drop)
        head.addWidget(self.list_title)
        self.order = flexible_combo(QComboBox())
        self.order.addItems(("按时间", "时长优先", "高置信优先", "低置信优先"))
        self.order.setToolTip(tr("待复核项单独排序，模型置信度不是准确率"))
        self.order.currentIndexChanged.connect(lambda: self._sort_rows())
        head.addWidget(self.order)
        head.addWidget(self.drop_button)
        head.addWidget(self.again_button)
        column.addLayout(head)
        self.chips = ChipRow()
        self.chips.picked.connect(self._chip_pressed)
        column.addWidget(self.chips)
        summary = QHBoxLayout()
        summary.setSpacing(px(6))
        self.duration_note = QLabel()
        self.duration_note.setWordWrap(True)
        self.duration_note.setTextFormat(Qt.TextFormat.PlainText)
        summary.addWidget(self.duration_note, 1)
        self.only_here = PanelButton("", "fa5s.microphone", height=31, size=14, pad=9)
        self.only_here.clicked.connect(self.only_lines)
        self.only_here.hide()
        summary.addWidget(self.only_here)
        self.batch_button = PanelButton("批量", "fa5s.tasks", height=31, size=14, pad=10)
        bind_text(self.batch_button, "建议只含有依据的普通项目，段落和待复核内容需逐项确认", property="toolTip")
        self.batch_button.clicked.connect(self._open_batch)
        summary.addWidget(self.batch_button)
        column.addLayout(summary)
        self.scope = QWidget()                  # one kind is shown: which, and what can be done with all of it
        scope = QHBoxLayout(self.scope)
        scope.setContentsMargins(0, 0, 0, 0)
        scope.setSpacing(px(6))
        self.scope_note = QLabel()
        self.scope_note.setWordWrap(True)
        scope.addWidget(self.scope_note, 1)
        self.scope_buttons = {}
        for action, label in ((TAKE, "全部剪掉"), (LEAVE, "全部保留"), ("", "看全部")):
            button = self.scope_buttons[action] = PanelButton(label, kind="up" if action else "quiet", height=31, size=14, pad=9)
            button.clicked.connect(lambda _on=False, action=action: self.batch(action) if action else self.show_kind(""))
            scope.addWidget(button)
        self.scope.hide()
        column.addWidget(self.scope)
        self.left_note = QLabel()               # what the last bulk action left alone, and what to do about it
        self.left_note.setObjectName("softLabel")
        self.left_note.setWordWrap(True)
        self.left_note.hide()
        column.addWidget(self.left_note)
        self.list = CutList()
        self.list.decided.connect(self._row_decided)
        self.list.listen.connect(self.listen)
        self.list.stop.connect(self.stop)
        self.list.looked_at.connect(self.looked_at)
        self.list.reshaped.connect(self.reshaped)
        column.addWidget(self.list, 1)
        # Keep the list usable on narrow panels. Only a user opening this
        # section starts a local analysis. AI reading has its own consent.
        self.context_button = PanelButton("检查上下文", "fa5s.book-open", kind="quiet", height=31, size=14)
        self.context_button.setCheckable(True)
        self.creator_button = PanelButton("剪辑记忆", kind="quiet", height=31, size=14, pad=8)
        self.creator_button.clicked.connect(self._open_creator)
        more = QHBoxLayout()
        more.addWidget(self.context_button)
        more.addWidget(self.creator_button)
        column.addLayout(more)
        from .rough_cut_reminders import CutReminders
        self.reminders = CutReminders()
        self.context_scroll = QScrollArea()
        self.context_scroll.setWidgetResizable(True)
        self.context_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.context_scroll.setWidget(self.reminders)
        self.context_scroll.setMaximumHeight(px(180))
        self.context_scroll.hide()
        column.addWidget(self.context_scroll, 1)
        self.context_button.toggled.connect(self._context_opened)
        self.list_notice = Notice()
        self.list_notice.pressed.connect(self._notice_pressed)
        column.addWidget(self.list_notice)
        foot = QHBoxLayout()
        foot.setSpacing(px(8))
        self.play_button = PanelButton("连着听", "fa5s.headphones-alt")
        bind_text(self.play_button, "把每一处剪口前后各放一小段，听听顺不顺", property="toolTip")
        self.play_button.clicked.connect(self._play_all)
        self.apply_button = PanelButton("", kind="main", wide=True)
        self.apply_button.clicked.connect(self.apply)
        foot.addWidget(self.play_button)
        foot.addWidget(self.apply_button, 1)
        page.layout().addLayout(foot)
        return page

    def _chip_pressed(self, kind):
        self.show_kind("" if kind == self.kind_shown else kind)

    def show_kind(self, kind):
        """Only this kind in the list, or everything again."""
        self.kind_shown = kind
        self._say_left(0)
        self._show_scope()
        self._sort_rows()
        self.list.verticalScrollBar().setValue(0)
        if kind:                                # a short panel has them below its edge
            QTimer.singleShot(0, self, lambda: self.pages.widget(LIST).findChild(QScrollArea).ensureWidgetVisible(self.list))

    def _show_scope(self):
        counts = kind_counts(self._all_rows)
        count = next((count for kind, count, _cut in counts if kind == self.kind_shown), 0)
        if not count:
            self.kind_shown = ""
        self.chips.show_kinds(counts, self.kind_shown)
        self.scope.setVisible(bool(self.kind_shown))
        if self.kind_shown:
            going = sum(row.cut for row in self._all_rows if row.kind == self.kind_shown)
            bind_text(self.scope_note, "{n} 处，剪 {cut} 处", n=count, cut=going)
            self.scope_buttons[TAKE].setEnabled(going < count)
            self.scope_buttons[LEAVE].setEnabled(bool(going))

    def _open_batch(self):
        """The menu says first which rows it is about: those the list shows now."""
        menu = create_studio_menu(self)
        menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        rows = self.list.rows
        about = menu.addAction(tr("对「{kind}」这 {n} 处", kind=tr(KIND_LOOK[self.kind_shown][0]), n=len(rows)) if self.kind_shown
                               else tr("对全部 {n} 处", n=len(rows)))
        about.setEnabled(False)
        menu.addSeparator()
        for action, label in BATCH:
            menu.addAction(tr(label)).triggered.connect(lambda _on=False, action=action: self.batch(action))
        self.batch_menu = menu
        menu.popup(self.batch_button.mapToGlobal(self.batch_button.rect().bottomLeft()))

    def batch(self, action):
        """One step for every row the list shows. Only 全部剪掉 takes what the search was not sure of, and says so."""
        rows = list(self.list.rows)
        if action == LEAVE and self.kind_shown:
            self.kind_set.emit(self.kind_shown, False)      # a kind held back is free again with the next search
            self._say_left(0)
            return
        waiting, changes = left_waiting(rows), {}
        for row in rows:
            if action in (SUGGESTED, INVERT) and row.waits:
                continue
            value = action in (TAKE, SUGGESTED) or (action == INVERT and not row.cut)
            if row.cut != value:
                changes.update(dict.fromkeys(row.members, value))
        if changes:
            (self.decided_all if action == TAKE else self.decided_many).emit(changes)
        if action == TAKE:              # a protected line stays, whoever asks
            stuck = sum(not row.cut for row in self.list.rows)
            if stuck:
                self.tell("{n} 处受保护，或 AI 没有答上来，没有勾", n=stuck)
                return
        self._say_left(waiting if action != LEAVE else 0, taken=action == TAKE)

    def _say_left(self, count, *, taken=False):
        """What the search was not sure of: how many a bulk action left alone, or how many 全部剪掉 took along."""
        if count:
            bind_text(self.left_note, "里面有 {n} 处拿不准，也一起勾上了。剪之前可以连着听一遍" if taken else
                      "还有 {n} 处拿不准，没有一起勾。听过再一处一处点，或者用「全部剪掉」", n=count)
        self.left_note.setVisible(bool(count))

    def tell(self, text, **words):
        bind_text(self.left_note, text, **words)
        self.left_note.show()

    def offer_only_lines(self, left_ms, length_ms, people, *, cut_ms=0, chosen=False):
        """只留主播说话, with how long the film will be. Said in the list as well when few people are left in the
        captions, unless that is what the list shows already."""
        few = 0 < people <= FEW
        if not people or length_ms - left_ms < max(10_000, length_ms // 10):
            self.only_notice.say()
            self.only_here.hide()
            return
        said = "只剩 {n} 个人的字幕。只留这些话，{before} 变成约 {after}" if few else "只留有字幕的部分，{before} 变成约 {after}"
        words = dict(n=people, before=clock(length_ms), after=clock(left_ms))
        button = "只留主播说话" if few else "只留有字幕的"
        self.only_notice.say(said, button, "lines", **words)
        bind_text(self.only_here, "只留主播说话，剩 {after}", after=words["after"])
        self.only_here.setToolTip(tr("没有字幕的地方全部勾上，每句前后留一点。先列出来，还不剪"))
        self.only_here.setVisible(few and not chosen and length_ms - cut_ms - left_ms > 5000)

    def _sort_rows(self):
        rows = [row for row in self._all_rows if not self.kind_shown or row.kind == self.kind_shown]
        order = self.order.currentIndex()
        if order == 1:
            rows = sorted(rows,key=lambda r:(r.unsure,-r.length_ms))
        elif order in (2,3):
            rows = sorted(rows,key=lambda r:(r.unsure,r.confidence is None,
                          (r.confidence or 0) * (-1 if order==2 else 1)))
        self.list.set_rows(rows)

    def _open_creator(self):
        from .creator_review import open_review
        open_review(self, self.project, kind="cut")

    def _row_decided(self, row, cut):
        self._creator_decision = (row.key, row.kind, bool(cut))
        if row.kind == HAND and not cut:
            self.also.add(row.key)
        self._say_left(0)
        self.decided.emit(dict.fromkeys(row.members, cut))

    def _play_all(self):
        self.stop.emit() if self.playing_all else self.listen.emit(None, "after")

    def set_playing(self, start_ms=None, end_ms=None, *, everything=False):
        """Which cut is being heard now; without times, none."""
        row = self.list.row_of(start_ms, end_ms) if start_ms is not None else None
        self.playing_all = everything and start_ms is not None
        self.list.set_playing(row.key if row else "")
        if row is not None and everything:
            self.list.look_at(self.list.rows.index(row), tell=False)
        bind_text(self.play_button, "停下" if self.playing_all else "连着听")

    # ---------------------------------------------------------------- done
    def _done_page(self):
        page, column = _action_page("cutDoneArea", centered=True)
        self.her = Her()
        self.done_title = Words("", 23, "ink", playful=True)
        self.done_note = Words("", 13.5)
        _centred(column, self.her, 12)
        _centred(column, self.done_title, 4)
        _centred(column, self.done_note, 0)
        row = QHBoxLayout()
        row.setSpacing(px(8))
        self.put_back_button = PanelButton("放回去", "fa5s.undo")
        self.put_back_button.clicked.connect(self.put_back)
        self.once_more_button = PanelButton("再找一次")
        self.once_more_button.clicked.connect(self._ask_anew)
        row.addStretch(1)
        row.addWidget(self.put_back_button)
        row.addWidget(self.once_more_button)
        row.addStretch(1)
        column.addStretch(1)
        page.layout().addLayout(row)
        return page

    def show_done(self, before_ms, after_ms, *, can_put_back=True):
        bind_text(self.done_title, "剪好了，短了 {time}", time=spoken(before_ms - after_ms))
        bind_text(self.done_note, "{before} 变成 {after}，画面、声音、字幕一起剪",
                  before=clock(before_ms), after=clock(after_ms))
        self.put_back_button.setVisible(can_put_back)
        self._let_go()
        self._open(DONE)

    def _let_go(self):
        """The film was cut: its list is over. 「回到清单」 used to bring it back with 「正在剪…」 and dead rows."""
        self._all_rows, self.kind_shown = [], ""
        self.list.set_rows(())
        self._show_scope()
        self._say_left(0)
        self.back_button.hide()
        self.can_apply = False
        self.apply_button.setEnabled(False)
        bind_text(self.apply_button, "还没有要剪的")

    def show_nothing(self):
        """Looked everywhere and nothing has to go."""
        bind_text(self.done_title, "没找到要剪的")
        bind_text(self.done_note, "想剪得更短，可以换成「多剪点」再找")
        self.put_back_button.hide()
        self._open(DONE)

    def shows_done(self):
        return self.pages.currentIndex() == DONE and not self.put_back_button.isHidden()

    # ---------------------------------------------------------------- what the project says
    def offer(self, *, has_highlights, models, fresh, linked):
        """What this project can be asked for."""
        self.kinds[DULL].setVisible(has_highlights)
        self.tune.set_project(self.project, fresh=fresh, linked=linked, highlights=has_highlights, models=models)
        if fresh:
            for kind, row in self.kinds.items():
                row.setChecked(kind in FIRST_CHOICE)
        self._ask_changed()

    def leave_finding(self):
        if self.pages.currentIndex() == FINDING:
            self._open(ASK)

    def showEvent(self, event):  # noqa: N802 - Qt override
        super().showEvent(event)
        if self.behind:
            self.refresh_from_page()

    def _context_opened(self, opened):
        bind_text(self.context_button, "收起上下文" if opened else "检查上下文")
        self.context_scroll.setVisible(opened)
        self._sync_context()

    def _sync_context(self):
        active = (self.isVisible() and self.pages.currentIndex() == LIST
                  and self.context_button.isChecked() and self.context_button.isEnabled())
        self.reminders.rest(not active)
        self.reminders.refresh(self.project if active else None)

    def set_project(self, project):
        if project is self.project:
            return False
        self.context_button.setChecked(False)
        self.reminders.refresh(None)
        if self.reminders._job is not None:
            self.reminders._job.cancel()
        self.project = project
        self.tune.set_host({}, "")
        self._creator_decision = None
        self.also, self.notes, self.warning = set(), (), None
        self._say_left(0)
        self.kind_shown = ""
        self.searched_for, self.asking = None, False
        self.list.current = -1
        self.set_playing()
        self._open(ASK)
        self._ask_changed()
        return True

    def show_rows(self, rows, *, cut_ms, blocked="", failed=0, locked=(), length_ms=0):
        """The list as the project has it now. ``cut_ms`` is what the cuts really take away, ``length_ms`` how long
        the film is, ``locked`` the names of the locked tracks that are in the way."""
        rows = list(rows)
        self._all_rows = rows
        self._show_scope()
        self._sort_rows()
        self.duration_note.setText(
            tr("还没选要剪的") if not cut_ms else
            tr("预计缩短 {estimate}，解锁后才可应用", estimate=spoken(cut_ms)) if locked else
            tr("预计缩短 {estimate}，现在还不可应用", estimate=spoken(cut_ms)) if blocked else
            tr("剪完全片 {left}", left=clock(max(0, length_ms - cut_ms))))       # the button says how much shorter
        self.duration_note.setToolTip(tr("选了「剪」的加起来有这么长，挨着的只算一次"))
        by_hand = bool(rows) and all(row.kind == HAND for row in rows)
        bind_text(self.list_title, "划掉了 {n} 句" if by_hand else "找到 {n} 处", n=len(rows))
        bind_text(self.again_button, "找找别的" if by_hand else "重新找")
        going = sum(row.cut for row in rows)
        self.context_button.setEnabled(bool(going))
        if not going:
            self.context_button.setChecked(False)
        self.can_apply = bool(going and cut_ms > 0 and not blocked)
        self.apply_button.setEnabled(self.can_apply)
        self.play_button.setEnabled(bool(going and cut_ms > 0))
        if self.can_apply:
            bind_text(self.apply_button, "剪掉 {n} 处，短 {time}", n=going, time=spoken(cut_ms))
        else:
            bind_text(self.apply_button, "还没有要剪的" if not going else "解锁后就能剪" if locked else "这样剪不了")
        if locked:
            self.list_notice.say("轨道 {names} 已锁定。剪掉一处，后面的画面和声音都要往前移，锁着就动不了", "解锁再剪", "unlock",
                                 names="、".join(locked))
            bind_text(self.list_notice.button, "只解锁 {names}，别的轨道不动", property="toolTip", names="、".join(locked))
        else:
            self._list_notice(blocked or ("要剪的这几处都太短，剪了也没差别" if going and cut_ms <= 0 else ""), failed, by_hand)
        self.back_button.setVisible(bool(rows))
        if rows and not self.asking and self.pages.currentIndex() in (ASK, LIST, DONE):
            self._open(LIST)
        elif not rows and self.pages.currentIndex() == LIST:
            self._open(ASK)
        self._sync_context()

    def _list_notice(self, blocked, failed, by_hand):
        say = self.list_notice.say
        if blocked:
            say(blocked)
        elif failed:
            say("有 {n} 句 AI 没答上来", "再问一次", "again", n=failed)
        elif by_hand:
            say()
        elif "ai_failed" in self.notes:
            say("文字 AI 没回答，只找了停顿", "再问一次", "again")
        elif "no_key" in self.notes:
            say("没填密钥，只找了停顿", "去填密钥", "key")
        elif "no_voice_check" in self.notes:
            say("人声检测没装好，这次按音量找的停顿")
        elif "no_sound" in self.notes:
            say("这段没有能听的声音，只看了字幕")
        else:
            say()

    def _ask_anew(self):
        self.stop.emit()
        self.asking = True
        self.warning = None
        self._ask_changed()
        self._open(ASK)

    def _back_to_list(self):
        self.asking = False
        self.refresh_from_page()                # as the project has it now, never the list as it was
        if self._all_rows:
            self._open(LIST)

    def _open(self, page):
        if page == self.pages.currentIndex():
            return
        held = QApplication.focusWidget()
        if held is not None and self.isAncestorOf(held):
            # Otherwise Qt hands the focus to some button of the next page, which then looks chosen.
            (self.list if page == LIST else self).setFocus(Qt.FocusReason.OtherFocusReason)
        self.pages.setCurrentIndex(page)
        self._sync_context()

    def refresh_theme_palette(self):
        self.update()


def _page():
    page = QWidget()
    page.setObjectName("contextContent")
    return page


def _action_page(name, *, centered=False):
    """Keep the action row outside the overflow area on short Studio splitters."""
    page = _page()
    outer = QVBoxLayout(page)
    outer.setContentsMargins(0, 0, 0, 0)
    outer.setSpacing(px(8))
    area = QScrollArea()
    area.setObjectName(name)
    area.setWidgetResizable(True)
    area.setFrameShape(QFrame.Shape.NoFrame)
    area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    area.setMinimumHeight(1)
    body = _page()
    column = QVBoxLayout(body)
    column.setContentsMargins(0, 0, 0, 0)
    column.setSpacing(0 if centered else px(9))
    if centered:
        column.addStretch(1)
    area.setWidget(body)
    outer.addWidget(area, 1)
    return page, column


def _centred(column, widget, space):
    if isinstance(widget, Words):
        widget.setAlignment(Qt.AlignmentFlag.AlignCenter)
        widget.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        column.addWidget(widget)
    else:
        column.addWidget(widget, 0, Qt.AlignmentFlag.AlignHCenter)
    if space:
        column.addSpacing(px(space))
