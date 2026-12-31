"""The painted pieces around the sentences of the proofread page (2026-12-22): the strip of choices, the
tools at the bottom, the short message, what can be done with the words just selected.

Frames, buttons and fields are the term library's (``glossary_plates``); all sizes follow the interface zoom.
"""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFontMetricsF, QPainter, QPen
from PySide6.QtWidgets import (QAbstractButton, QButtonGroup, QFrame, QHBoxLayout, QLabel, QLineEdit, QSizePolicy,
                               QStackedWidget, QStyledItemDelegate, QWidget)

from ..design import page_paint as paint
from ..design.home_colours import home_colours, mix
from ..design.interface_zoom import px
from ..design.page_paint import body_font, draw_glyph
from ..i18n import bind_text, tr
from .glossary_plates import PlateButton, SearchField, field_colour
from .proofread_blocks import page_look


class StripTab(QAbstractButton):
    """One choice of a ``Strip``: its words and, behind them, how many. ``text()`` is the whole sentence."""

    def __init__(self, text="", *, height=36, size=15.0, parent=None):
        super().__init__(parent)
        self.label, self.count, self.high, self.size_px = text, None, height, size
        self.setText(text)
        self.setCheckable(True)
        self.setProperty("uiZoomOwnSize", True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)

    def set_parts(self, label, count):
        if (label, count) != (self.label, self.count):
            self.label, self.count = label, count
            self.updateGeometry()
            self.update()

    def _widths(self):
        label = QFontMetricsF(body_font(self.size_px, heavy=True)).horizontalAdvance(self.label)
        count = "" if self.count is None else str(self.count)
        return label, count, QFontMetricsF(body_font(self.size_px - .5)).horizontalAdvance(count) + px(8) if count else 0

    def sizeHint(self):  # noqa: N802 - Qt override
        label, _count, tail = self._widths()
        return QSize(round(label + tail) + px(30), px(self.high))

    minimumSizeHint = sizeHint  # noqa: N815

    def apply_ui_zoom(self, _factor):
        self.updateGeometry()

    def paintEvent(self, _event):  # noqa: N802 - Qt override
        home = home_colours()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect())
        chosen = self.isChecked()
        if chosen or self.underMouse():
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(home.chosen.face if chosen else home.calm.cell))
            painter.drawRoundedRect(rect, px(12), px(12))
        ink = home.chosen.ink if chosen else home.ink
        if self.hasFocus():
            paint.paint_focus(painter, rect, ink, px(12))
        label, count, tail = self._widths()
        x = (rect.width() - label - tail) / 2
        painter.setFont(body_font(self.size_px, heavy=True))
        painter.setPen(QColor(ink))
        painter.drawText(QRectF(x, 0, label + 2, rect.height()), int(Qt.AlignmentFlag.AlignVCenter), self.label)
        if count:
            painter.setFont(body_font(self.size_px - .5))
            painter.setPen(QColor(ink if chosen else home.calm.soft))
            painter.drawText(QRectF(x + label + px(8), 0, tail, rect.height()), int(Qt.AlignmentFlag.AlignVCenter), count)
        painter.end()


class Strip(QFrame):
    """Choices beside each other in one field."""

    def __init__(self, *, wide=False, parent=None):
        super().__init__(parent)
        self.setProperty("uiZoomOwnSize", True)
        self.setSizePolicy(QSizePolicy.Policy.Expanding if wide else QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.row = QHBoxLayout(self)
        self.row.setSpacing(2)
        self.wide = wide
        self.apply_ui_zoom(1)

    def add(self, tab):
        self.row.addWidget(tab, 1 if self.wide else 0)
        return tab

    def apply_ui_zoom(self, _factor):
        side = px(4)
        self.row.setContentsMargins(side, side, side, side)

    def paintEvent(self, _event):  # noqa: N802 - Qt override
        home = home_colours()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        paint.paint_plate(painter, QRectF(self.rect()), field_colour(home), home.calm.line, 16)
        painter.end()


class ToolButton(QAbstractButton):
    """A tool at the bottom: icon, name, key. The one in use is raised."""

    def __init__(self, icon, text, key, *, choice=False, parent=None):
        super().__init__(parent)
        self.icon_name, self.key, self.bare = icon, key, False
        self.setCheckable(choice)
        self.setProperty("uiZoomOwnSize", True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)         # the keys stay with the sentences
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.say(text)

    def say(self, text, **values):
        bind_text(self, text, **values)
        self.updateGeometry()
        self.update()

    def set_bare(self, bare):
        """Without the key: the page has become narrow."""
        if bare != self.bare:
            self.bare = bare
            self.updateGeometry()

    def _widths(self):
        text = QFontMetricsF(body_font(17, heavy=True)).horizontalAdvance(self.text())
        key = 0 if self.bare else QFontMetricsF(body_font(14, heavy=True)).horizontalAdvance(tr(self.key)) + px(14)
        return text, key

    def sizeHint(self):  # noqa: N802 - Qt override
        text, key = self._widths()
        return QSize(round(px(14) + px(18) + px(9) + text + (px(10) + key if key else 0) + px(14)), px(51))

    minimumSizeHint = sizeHint  # noqa: N815

    def apply_ui_zoom(self, _factor):
        self.updateGeometry()

    def paintEvent(self, _event):  # noqa: N802 - Qt override
        home = home_colours()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        face = QRectF(0, 0, self.width(), px(48))
        used = self.isCheckable() and self.isChecked()
        ink = home.ink
        painter.setPen(Qt.PenStyle.NoPen)
        if used:
            ink = home.main.ink
            painter.setBrush(QColor(home.main.side or home.main.face))
            painter.drawRoundedRect(face.translated(0, px(3)), px(16), px(16))
            painter.setBrush(QColor(home.main.face))
            painter.drawRoundedRect(face, px(16), px(16))
        elif self.isEnabled() and (self.underMouse() or self.isDown()):
            painter.setBrush(QColor(home.calm.cell))
            painter.drawRoundedRect(face, px(16), px(16))
        if not self.isEnabled():
            painter.setOpacity(0.45)
        text, key = self._widths()
        x = px(14)
        draw_glyph(painter, self.icon_name, ink, QPointF(x + px(9), face.center().y()), px(17))
        x += px(18) + px(9)
        painter.setFont(body_font(17, heavy=True))
        painter.setPen(QColor(ink))
        painter.drawText(QRectF(x, 0, text + 2, face.height()), int(Qt.AlignmentFlag.AlignVCenter), self.text())
        if key:
            cap = QRectF(x + text + px(10), face.center().y() - px(12), key, px(24))
            ground = home.main.face if used else home.calm.ground
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(mix(ground, ink, 0.2 if used else 0.12)))
            painter.drawRoundedRect(cap, px(7), px(7))
            painter.setFont(body_font(14, heavy=True))
            painter.setPen(QColor(ink))
            painter.drawText(cap, int(Qt.AlignmentFlag.AlignCenter), tr(self.key))
        painter.end()


class Dock(QFrame):
    """The tools under the sentences: pick, cut, join, then delete and listen."""

    tool_picked = Signal(str)
    HINTS = {"c": "点要切开的地方", "b": "按住一句，往左或往右滑"}

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setProperty("uiZoomOwnSize", True)
        self.row = QHBoxLayout(self)
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        self.tools = {}
        for tool, icon, text, key in (("v", "fa5s.mouse-pointer", "选择", "V"), ("c", "fa5s.cut", "切开", "C"),
                                      ("b", "fa5s.link", "合并", "B")):
            button = self.tools[tool] = ToolButton(icon, text, key, choice=True)
            button.clicked.connect(lambda _checked=False, tool=tool: self.tool_picked.emit(tool))
            self.group.addButton(button)
            self.row.addWidget(button)
        self.tools["v"].setChecked(True)
        self.hint = QLabel()
        self.hint.setObjectName("proofreadDockHint")
        self.hint.hide()
        self.row.addWidget(self.hint)
        self.line = QFrame()
        self.line.setObjectName("proofreadDivider")
        self.row.addWidget(self.line)
        self.delete = ToolButton("fa5s.trash-alt", "删除", "Del")
        self.listen = ToolButton("fa5s.play", "听", "空格")
        self.row.addWidget(self.delete)
        self.row.addWidget(self.listen)
        self.apply_ui_zoom(1)

    def apply_ui_zoom(self, _factor):
        self.row.setContentsMargins(px(10), px(8), px(10), px(10))
        self.row.setSpacing(px(6))
        self.line.setFixedSize(1, px(28))

    def show_tool(self, tool):
        self.tools[tool].setChecked(True)
        hint = self.HINTS.get(tool, "")
        if hint:
            bind_text(self.hint, hint)
        self.hint.setVisible(bool(hint))

    def fit(self, room):
        """The largest shape that fits ``room``: with keys and hint, without the hint, without the keys."""
        buttons = (*self.tools.values(), self.delete, self.listen)
        tool = next(tool for tool, button in self.tools.items() if button.isChecked())
        for bare, hint in ((False, True), (False, False), (True, False)):
            for button in buttons:
                button.set_bare(bare)
            self.hint.setVisible(hint and tool in self.HINTS)
            self.row.invalidate()
            if self.row.sizeHint().width() <= room:
                break
        return QSize(min(room, self.row.sizeHint().width()), px(66) + px(5))

    def paintEvent(self, _event):  # noqa: N802 - Qt override
        home = home_colours()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect()).adjusted(0, 0, 0, -px(5))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(home.script.side or home.calm.line))
        painter.drawRoundedRect(rect.translated(0, px(5)), px(24), px(24))
        paint.paint_plate(painter, rect, home.calm.ground, home.calm.line, 24)
        painter.end()


class Toast(QFrame):
    """What just happened, for a moment, with a way back."""

    undo_requested = Signal()

    def __init__(self, label, parent=None):
        super().__init__(parent)
        self.setObjectName("proofreadToast")
        self.setProperty("uiZoomOwnSize", True)
        self.label = label
        row = QHBoxLayout(self)
        row.setContentsMargins(px(20), px(9), px(16), px(9))
        row.setSpacing(px(14))
        row.addWidget(label, 1)
        self.undo = QLabel()
        self.undo.setObjectName("proofreadToastUndo")
        self.undo.setCursor(Qt.CursorShape.PointingHandCursor)
        bind_text(self.undo, "撤销")
        self.undo.mousePressEvent = lambda _event: (self.hide(), self.undo_requested.emit())
        row.addWidget(self.undo)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self._leave)
        self.hide()

    def say(self, *, undo=False, stay=False):
        """``stay``: until the next message (a check that is running)."""
        text = self.label.text()
        if not text:
            self.timer.stop()
            self.hide()
            return
        self.undo.setVisible(undo)
        self.show()
        self.raise_()
        self.timer.stop()
        if not stay:
            self.timer.start(min(9000, max(2800, 90 * len(text))))

    def _leave(self):
        if self.underMouse():
            self.timer.start(600)
        else:
            self.hide()

    def fit(self, room):
        words = QFontMetricsF(self.label.font()).horizontalAdvance(self.label.text())
        extra = px(38) + (self.undo.sizeHint().width() + px(14) if not self.undo.isHidden() else 0)
        wide = min(room, px(860), round(words + extra) + px(8))
        self.label.setWordWrap(words + extra + px(8) > wide)
        high = self.label.heightForWidth(wide - extra) if self.label.wordWrap() else self.label.sizeHint().height()
        return QSize(wide, max(px(42), high + px(18)))

    def paintEvent(self, _event):  # noqa: N802 - Qt override
        look = page_look()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(look.ink))
        radius = min(px(21), self.height() / 2)
        painter.drawRoundedRect(QRectF(self.rect()), radius, radius)
        painter.end()


class _SlipButton(QAbstractButton):
    def __init__(self, icon, text, parent=None):
        super().__init__(parent)
        self.icon_name = icon
        self.setProperty("uiZoomOwnSize", True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        bind_text(self, text)

    def sizeHint(self):  # noqa: N802 - Qt override
        return QSize(round(QFontMetricsF(body_font(16, heavy=True)).horizontalAdvance(self.text())) + px(48), px(36))

    minimumSizeHint = sizeHint  # noqa: N815

    def paintEvent(self, _event):  # noqa: N802 - Qt override
        home = home_colours()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect())
        if self.underMouse():
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(home.calm.cell))
            painter.drawRoundedRect(rect, rect.height() / 2, rect.height() / 2)
        draw_glyph(painter, self.icon_name, home.calm.link, QPointF(px(20), rect.center().y()), px(15))
        painter.setFont(body_font(16, heavy=True))
        painter.setPen(QColor(home.ink))
        painter.drawText(rect.adjusted(px(34), 0, 0, 0), int(Qt.AlignmentFlag.AlignVCenter), self.text())
        painter.end()


class WordSlip(QFrame):
    """Under the sentence whose words are selected: into the term library, look for them, delete them.
    「加进词库」 asks for the right spelling in the same place."""

    learn_requested = Signal(str, str)      # as heard, right spelling ("" = these words are right)
    find_requested = Signal()
    cut_out_requested = Signal()
    closed = Signal()
    resized = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setProperty("uiZoomOwnSize", True)
        self.words = ""
        self.setCursor(Qt.CursorShape.ArrowCursor)
        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self.pages = QStackedWidget()
        self.pages.setObjectName("proofreadSlipPages")
        outer.addWidget(self.pages)
        first = QWidget()
        self.first_row = QHBoxLayout(first)
        self.add = _SlipButton("fa5s.book", "加进词库")
        self.find = _SlipButton("fa5s.search", "找一样的")
        self.drop = _SlipButton("fa5s.trash-alt", "删掉这几个字")
        for button in (self.add, self.find, self.drop):
            self.first_row.addWidget(button)
        self.pages.addWidget(first)
        second = QWidget()
        self.second_row = QHBoxLayout(second)
        self.heard = QLabel()
        self.heard.setObjectName("proofreadSlipWords")
        self.right = SearchField("正确写法", icon="", height=36, size=16)
        self.into = QLabel()
        self.into.setObjectName("proofreadSlipSmall")
        bind_text(self.into, "加到")
        self.library = PlateButton("", role="quiet", height=32, size=15, radius=11, depth=2, pad=12)
        self.ok = PlateButton("加入", role="main", height=34, size=15, radius=12, depth=2, pad=14)
        self.close_button = PlateButton("", "fa5s.times", role="quiet", height=30, size=13, radius=15, depth=0, pad=9)
        self.close_button.setAccessibleName(tr("关闭"))
        for widget in (self.heard, self.right, self.into, self.library, self.ok, self.close_button):
            self.second_row.addWidget(widget)
        self.pages.addWidget(second)
        self.add.clicked.connect(self.ask)
        self.find.clicked.connect(self.find_requested)
        self.drop.clicked.connect(self.cut_out_requested)
        self.ok.clicked.connect(self._learn)
        self.right.returnPressed.connect(self._learn)
        self.close_button.clicked.connect(self.closed)
        self.apply_ui_zoom(1)
        self.hide()

    def apply_ui_zoom(self, _factor):
        self.first_row.setContentsMargins(px(6), px(5), px(6), px(5))
        self.first_row.setSpacing(px(4))
        self.second_row.setContentsMargins(px(18), px(5), px(8), px(5))
        self.second_row.setSpacing(px(9))
        self.right.setFixedWidth(px(170))

    def set_words(self, words):
        self.words = words
        self.pages.setCurrentIndex(0)
        self.resized.emit()

    def ask(self):
        bind_text(self.heard, "{words} →", words=self.words if len(self.words) <= 12 else self.words[:11] + "…")
        self.right.clear()
        self.pages.setCurrentIndex(1)
        self.resized.emit()
        self.right.setFocus(Qt.FocusReason.OtherFocusReason)

    @property
    def asking(self):
        return self.pages.currentIndex() == 1

    def _learn(self):
        self.learn_requested.emit(self.words, self.right.text().strip())

    def sizeHint(self):  # noqa: N802 - Qt override
        row = self.second_row if self.asking else self.first_row
        row.invalidate()        # the words are set while this page is still out of sight, where Qt keeps the old measure
        return QSize(row.sizeHint().width(), px(46))

    def keyPressEvent(self, event):  # noqa: N802 - Qt override
        if event.key() == Qt.Key.Key_Escape:
            self.closed.emit()
            event.accept()
        else:
            super().keyPressEvent(event)

    def mousePressEvent(self, event):  # noqa: N802 - Qt override
        event.accept()

    def paintEvent(self, _event):  # noqa: N802 - Qt override
        home = home_colours()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        half = px(8) / 10
        painter.setPen(QPen(QColor(home.chosen.face), px(16) / 10))
        painter.setBrush(QColor(home.calm.ground))
        rect = QRectF(self.rect()).adjusted(half, half, -half, -half)
        painter.drawRoundedRect(rect, rect.height() / 2, rect.height() / 2)
        painter.end()


class Stage(QWidget):
    """The sentences with what floats over them."""

    def __init__(self, caption_list, parent=None):
        super().__init__(parent)
        self.setProperty("uiZoomOwnSize", True)
        self.list = caption_list
        caption_list.setParent(self)
        self.find_bar = self.dock = self.toast = self.slip = self.batch = self.picture = None
        caption_list.places_changed.connect(self.place_floating)
        self.setMinimumSize(320, 260)

    def resizeEvent(self, event):  # noqa: N802 - Qt override
        super().resizeEvent(event)
        self.lay_out()

    def lay_out(self):
        wide, high = self.width(), self.height()
        inset = 0
        if self.find_bar is not None and not self.find_bar.isHidden():
            room = wide - px(16)
            bar_high = self.find_bar.layout().totalHeightForWidth(room) if self.find_bar.layout().hasHeightForWidth() \
                else self.find_bar.layout().sizeHint().height()
            self.find_bar.setGeometry(px(8), px(8), room, bar_high)
            self.find_bar.raise_()
            inset = bar_high + px(8)
        self.list.setGeometry(0, 0, wide, high)
        self.list.set_inset(inset)
        low = high - px(18)
        if self.dock is not None:
            size = self.dock.fit(wide - px(24))
            self.dock.setGeometry((wide - size.width()) // 2, high - px(18) - px(66), size.width(), size.height())
            self.dock.raise_()
            low = self.dock.y() - px(20)
        if self.batch is not None and not self.batch.isHidden():
            size = self.batch.sizeHint()
            shown = min(size.width(), wide - px(24))
            self.batch.setGeometry((wide - shown) // 2, low - size.height(), shown, size.height())
            self.batch.raise_()
            low = self.batch.y() - px(10)
        if self.toast is not None and not self.toast.isHidden():
            size = self.toast.fit(wide - px(48))
            self.toast.setGeometry((wide - size.width()) // 2, low - size.height(), size.width(), size.height())
            self.toast.raise_()
        self.place_floating()

    def place_floating(self):
        """The slip stands under its sentence and goes with it."""
        slip = self.slip
        if slip is not None and self.list.slip is slip:
            place = self.list.under_rect()
            seen = place is not None and place.top() > self.list.inset - px(4) and place.bottom() < self.height() - px(60)
            if place is not None:
                slip.setGeometry(round(place.left()), round(place.top()), round(place.width()), round(place.height()))
            slip.setVisible(seen or slip.asking)
        elif slip is not None and not slip.isHidden():
            slip.hide()
        if self.picture is not None:
            self.picture.follow()


class TermDelegate(QStyledItemDelegate):
    """The library's words: the right spelling, what is heard instead, how often in this film."""

    def __init__(self, page):
        super().__init__(page)
        self.page = page

    def sizeHint(self, option, index):  # noqa: N802 - Qt override
        return QSize(max(80, option.rect.width()), px(46))

    def paint(self, painter, option, index):
        from PySide6.QtWidgets import QStyle
        home = home_colours()
        item = self.page.term_list.item_at(index)
        if item is None:
            return
        record = item.record
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(option.rect).adjusted(0, 0, -px(2), -px(2))
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        if selected or option.state & QStyle.StateFlag.State_MouseOver:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(home.calm.cell if selected else mix(home.calm.ground, home.calm.cell, 0.5)))
            painter.drawRoundedRect(rect, px(14), px(14))
        enabled = getattr(record, "enabled", True)
        if not enabled:
            painter.setOpacity(0.55)
        left, right = rect.left() + px(14), rect.right() - px(14)
        hits = getattr(self.page, "_term_hits", {}).get(record.canonical, 0)
        tag = tr("已停用") if not enabled else tr("可疑") if item.marked else tr("{count} 次", count=hits) if hits else ""
        small = body_font(15)
        if tag:
            painter.setFont(small)
            painter.setPen(QColor(home.calm.link if enabled and item.marked else home.calm.soft))
            wide = QFontMetricsF(small).horizontalAdvance(tag)
            painter.drawText(QRectF(right - wide, rect.top(), wide + 2, rect.height()), int(Qt.AlignmentFlag.AlignVCenter), tag)
            right -= wide + px(12)
        name = body_font(18, heavy=True)
        metrics = QFontMetricsF(name)
        shown = metrics.elidedText(record.canonical, Qt.TextElideMode.ElideRight, right - left)
        painter.setFont(name)
        painter.setPen(QColor(home.calm.link if item.fresh else home.ink))
        painter.drawText(QRectF(left, rect.top(), right - left + 2, rect.height()), int(Qt.AlignmentFlag.AlignVCenter), shown)
        left += metrics.horizontalAdvance(shown) + px(12)
        aliases = "、".join(getattr(record, "aliases", ()) or ())
        if aliases and right - left > px(24):
            painter.setFont(small)
            painter.setPen(QColor(home.calm.soft))
            painter.drawText(QRectF(left, rect.top(), right - left, rect.height()), int(Qt.AlignmentFlag.AlignVCenter),
                             QFontMetricsF(small).elidedText(aliases, Qt.TextElideMode.ElideRight, right - left))
        painter.restore()


class SpeakerName(QAbstractButton):
    """A speaker in the list of speakers: pressing the name shows only them."""

    def __init__(self, name, count, colour, parent=None):
        super().__init__(parent)
        self.count, self.colour, self.hollow = count, colour, False
        self.setText(name)
        self.setProperty("uiZoomOwnSize", True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def sizeHint(self):  # noqa: N802 - Qt override
        name = QFontMetricsF(body_font(16, heavy=True)).horizontalAdvance(self.text())
        count = QFontMetricsF(body_font(14.5)).horizontalAdvance(tr("{count} 句", count=self.count))
        return QSize(round(px(36) + name + px(16) + count + px(12)), px(40))

    def minimumSizeHint(self):  # noqa: N802 - Qt override
        return QSize(px(150), px(40))

    def paintEvent(self, _event):  # noqa: N802 - Qt override
        home = home_colours()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect())
        if self.underMouse() or self.hasFocus():
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(home.calm.cell))
            painter.drawRoundedRect(rect, px(12), px(12))
        dot = QRectF(px(14), rect.center().y() - px(5), px(10), px(10))
        painter.setPen(QPen(QColor(self.colour), px(2)))
        painter.setBrush(Qt.BrushStyle.NoBrush if self.hollow else QColor(self.colour))
        painter.drawEllipse(dot)
        count = tr("{count} 句", count=self.count)
        small = body_font(14.5)
        wide = QFontMetricsF(small).horizontalAdvance(count)
        painter.setFont(small)
        painter.setPen(QColor(home.calm.soft))
        painter.drawText(QRectF(rect.right() - wide - px(12), 0, wide + 2, rect.height()), int(Qt.AlignmentFlag.AlignVCenter), count)
        font = body_font(16, heavy=True)
        painter.setFont(font)
        painter.setPen(QColor(home.calm.soft if self.hollow else home.ink))
        room = rect.width() - px(36) - wide - px(26)
        painter.drawText(QRectF(px(36), 0, room, rect.height()), int(Qt.AlignmentFlag.AlignVCenter),
                         QFontMetricsF(font).elidedText(self.text(), Qt.TextElideMode.ElideRight, room))
        painter.end()


def plain_field(edit: QLineEdit, name: str) -> QLineEdit:
    """A field inside a painted frame: no ground and no line of its own."""
    edit.setObjectName(name)
    edit.setFrame(False)
    return edit


__all__ = ['Dock', 'SpeakerName', 'Stage', 'Strip', 'StripTab', 'TermDelegate', 'Toast', 'ToolButton', 'WordSlip', 'plain_field']
