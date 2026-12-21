"""The row 推荐搭配 over the model cards, and the short model list under a card (2026-12-20).

The row: 中文 / 日语 / 英语和其他语言, then one's own sets (as many as fit, the others in a menu), and at
the right 存成我的 while something differs, the way into the pairing book and 高级设置. Trying out the sets
moves nothing (user, 2026-12-21): the places come from the names and the width alone, never from which set
is in use or what was changed in it. The list: a few models that
suit this role and language, as wide as its card; every model stays one step away (看全部模型).
What a press does is ``pairing_desk.PairingDesk``'s business.
"""
from __future__ import annotations

from PySide6.QtCore import QEvent, QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFontMetricsF, QPainter, QPen
from PySide6.QtWidgets import QAbstractButton, QFrame, QMenu, QScrollArea, QSizePolicy, QVBoxLayout, QWidget

from ..design.home_colours import home_colours, mix
from ..design.themed_icons import install_themed_icon
from ..i18n import bind_text, tr
from . import ui_zoom
from .home_paint import (InkLabel, LinkButton, ThickButton, body_font, draw_glyph, fitted_size, name_font, paint_chosen,
                         paint_focus, paint_plate)
from .pairing_sets import ModelSet, catalog_model, line_of, name_of
from .ui_zoom import logical, px

ROLE_HEADS = {"primary": ("换主力转写模型", "把说话写成文字"), "timeline": ("换字幕时间轴模型", "给每个字标时间"),
              "review": ("换文字复核模型", "另一个模型再听一遍")}


class PressRow(QAbstractButton):
    """A painted button without a frame of its own."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.setProperty("uiZoomOwnSize", True)
        self.setProperty("pressMotion", False)
        self.setProperty("flexibleWidth", True)

    def enterEvent(self, event):  # noqa: N802 - Qt override
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):  # noqa: N802 - Qt override
        self.update()
        super().leaveEvent(event)

    def keyPressEvent(self, event):  # noqa: N802 - Qt override
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.click()
            return
        super().keyPressEvent(event)


class StripButton(ThickButton):
    """A button at the right end of the row; its icon alone when the row has no room for its words."""

    def __init__(self, text: str, icon: str, parent=None):
        super().__init__(text, parent, role="script", height=32, depth=3, size=14.5, pad=13, radius=11, ground="work")
        self.brief = False
        bind_text(self, text)
        bind_text(self, text, property="accessibleName")
        install_themed_icon(self, icon)

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt override
        whole = super().sizeHint()
        return QSize(px(40), whole.height()) if self.brief else whole

    def _paint_words(self, painter, rect, face) -> None:
        if not self.brief:
            super()._paint_words(painter, rect, face)
            return
        painter.save()
        painter.translate(rect.center())
        painter.rotate(self.icon_turn)
        if not self.icon().isNull():
            draw_glyph(painter, self.icon_name(), face.icon or face.ink, QPointF(0, 0), px(self.text_size + 1))
        painter.restore()

    def icon_spot(self) -> QPointF:
        return self.face_rect().center() if self.brief else super().icon_spot()


class SetChip(PressRow):
    """One set of the row. ``target`` is (kind, key); the menu of the sets that do not fit has none.

    ``note`` (改了 N 处) is a dot on the chip and words for a screen reader: words on it would push the
    sets behind it aside.
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("homePairingChip")
        self.target: tuple[str, str] | None = None
        self.in_use, self.note, self.text_size, self.menu = False, "", 15.0, False

    def show_set(self, target, text: str, in_use: bool = False, note: str = "", menu: bool = False) -> None:
        self.target, self.in_use, self.note, self.menu = target, in_use, note, menu
        self.setText(text)
        self.setToolTip(" · ".join(filter(None, (text, note))))
        self.setAccessibleName(f"{text} {note}".strip())
        self.update()

    def width_at(self, size: float) -> int:
        width = QFontMetricsF(body_font(size, heavy=True)).horizontalAdvance(self.text()) + 2 * px(self.padding(size))
        return round(width) + (px(15) if self.menu else 0)

    @staticmethod
    def padding(size: float) -> int:
        return 15 if size > 14 else 10

    def paintEvent(self, _event):  # noqa: N802 - Qt override
        home, rect = home_colours(), QRectF(self.rect())
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        radius, ink = px(11), home.ink
        body = rect
        if self.in_use:
            paint_chosen(painter, rect, home.chosen, radius)
            body, ink = rect.adjusted(0, 0, 0, -px(3)), home.chosen.ink
        elif self.underMouse() or self.isDown():
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(mix(home.work.ground, home.ink, 0.16 if self.isDown() else 0.1)))
            painter.drawRoundedRect(rect.adjusted(0, 0, 0, -px(3)), radius, radius)
        body = QRectF(rect.left(), rect.top(), rect.width(), rect.height() - px(3))
        font, pad = body_font(self.text_size, heavy=True), px(self.padding(self.text_size))
        metrics = QFontMetricsF(font)
        room = body.width() - 2 * pad - (px(15) if self.menu else 0)
        text = metrics.elidedText(self.text(), Qt.TextElideMode.ElideRight, room + 1)
        painter.setFont(font)
        painter.setPen(QColor(ink))
        middle = Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft
        painter.drawText(QRectF(body.left() + pad, body.top(), room + 3, body.height()), middle, text)
        left = body.left() + pad + metrics.horizontalAdvance(text)
        if self.note:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(home.main.face if home.main.face != home.chosen.face else ink))
            painter.drawEllipse(QPointF(body.right() - pad * 0.5, body.top() + pad * 0.62), px(35) / 10, px(35) / 10)
        if self.menu:
            draw_glyph(painter, "fa5s.chevron-down", ink, QPointF(left + px(10), body.center().y() + 1), px(10))
        if self.hasFocus():
            paint_focus(painter, body, ink, radius)
        painter.end()


class PairingStrip(QWidget):
    chosen = Signal(str, str)       # kind, key
    save_requested = Signal()
    book_requested = Signal()

    def __init__(self, advanced: QWidget | None = None, parent=None):
        super().__init__(parent)
        self.setObjectName("homePairingStrip")
        self.setProperty("uiZoomOwnSize", True)
        self.title = InkLabel("", 19, heavy=True, parent=self)
        bind_text(self.title, "推荐搭配")
        self.mine_label = InkLabel("", 14, lambda home: home.work.soft, parent=self)
        bind_text(self.mine_label, "我的")
        # What differs from the set in use, or that the models are nobody's set: it stands before 存成我的.
        self.own_label = InkLabel("", 14, lambda home: home.work.soft, parent=self)
        self.save = LinkButton("", self, ink=lambda home: home.work.link)
        bind_text(self.save, "存成我的")
        bind_text(self.save, "把现在这三个模型存成一套，以后一下就能换回来", property="toolTip")
        install_themed_icon(self.save, "fa5s.plus")
        self.save.clicked.connect(self.save_requested.emit)
        self.book = StripButton("搭配本", "fa5s.book-open", self)
        self.book.setObjectName("homePairingBook")
        bind_text(self.book, "看每种素材用哪三个模型、为什么，也能在里面直接换", property="toolTip")
        self.book.clicked.connect(self.book_requested.emit)
        self.advanced = advanced
        if advanced is not None:
            advanced.setParent(self)
        self.chips: list[SetChip] = []
        self.more = SetChip(self)
        self.more.clicked.connect(self._open_menu)
        self._plans: list[tuple[str, str]] = []
        self._mine: list[tuple[str, str]] = []
        self._in_use, self._changes, self._own = ("", ""), 0, False
        self._hidden: list[tuple[tuple[str, str], str]] = []     # the sets in the menu
        self._line, self._chip_size = 0, 15.0
        self.grow = 1.0             # larger words on a big page (home_page.fit_home)

    def show_sets(self, plans, mine, in_use: tuple[str, str], changes: int = 0, own: bool = False) -> None:
        """``plans`` / ``mine``: (key, name). ``changes``: models that differ from the set in use."""
        wanted = (list(plans), list(mine), in_use, changes, own)
        if wanted == (self._plans, self._mine, self._in_use, self._changes, self._own) and self.chips:
            return
        self._plans, self._mine, self._in_use, self._changes, self._own = wanted
        if own:
            bind_text(self.own_label, "现在是自己搭配的")
        else:
            bind_text(self.own_label, "改了 {count} 处", count=changes)
        self._arrange()

    def chip(self, kind: str, key: str) -> SetChip | None:
        return next((chip for chip in self.chips if chip.target == (kind, key) and not chip.isHidden()), None)

    def _press(self, chip: SetChip) -> None:
        if chip.target is not None:
            self.chosen.emit(*chip.target)

    def _open_menu(self) -> None:
        menu = QMenu(self)
        for target, name in self._hidden:
            action = menu.addAction(name)
            action.triggered.connect(lambda _checked=False, wanted=target: self.chosen.emit(*wanted))
        menu.exec(self.more.mapToGlobal(self.more.rect().bottomLeft()))

    # ---- places -------------------------------------------------------------------------
    def _arrange(self) -> None:
        if self.width() < px(200):
            return
        left, gap = px(16), px(4)
        title = self.title.text_width()
        self.title.setGeometry(left, 0, title, self.height())
        left += title + px(14)
        sets = [(("plan", key), name) for key, name in self._plans]
        mine = [(("mine", key), name) for key, name in self._mine]
        while len(self.chips) < len(sets) + len(mine):
            chip = SetChip(self)
            chip.clicked.connect(lambda _checked=False, source=chip: self._press(source))
            self.chips.append(chip)
        note = tr("改了 {count} 处", count=self._changes) if self._changes else ""
        for chip, (target, name) in zip(self.chips, sets + mine):
            chip.show_set(target, name, target == self._in_use, note if target == self._in_use else "")
        for chip in self.chips[len(sets) + len(mine):]:
            chip.target = None
            chip.hide()
        plans, own = self.chips[:len(sets)], self.chips[len(sets):len(sets) + len(mine)]
        label = self.mine_label.text_width() + px(26) if own else 0
        right = self._place_buttons(left + self._widths(plans, 14.0, gap) + (label + px(90) if own else 0))
        room = right - left
        # The names get smaller before anything goes into the menu (other interface languages are longer).
        size = 15.0 * self.grow
        while size > 12.5 and self._widths(plans, size, gap) + (label + px(90) if own else 0) > room:
            size -= 0.5
        widths = [chip.width_at(size) for chip in plans]
        over = sum(widths) + gap * len(widths) - room
        if over > 0 and widths:
            widest = widths.index(max(widths))
            widths[widest] = max(px(64), widths[widest] - over)
        self._chip_size = size
        for chip, width in zip(plans, widths):
            self._place(chip, left, width)
            left += width + gap
        self._place_state(self._place_mine(own, left, label, right, gap))
        self.update()

    def _place_buttons(self, wanted: int) -> int:
        """搭配本 and 高级设置 at the right end, 存成我的 before them; where the sets have to end.

        The place of 存成我的 is kept free while there is nothing to save."""
        buttons = [button for button in (self.advanced, self.book) if button is not None]
        for button in buttons:
            button.face_height = min(32 * self.grow, logical(self.height()) - 11)
            button.text_size = 14.5 * self.grow
            button.brief = False
        keep = self.save.sizeHint().width() + px(12)
        free = self.width() - px(12) - keep - wanted
        for button in buttons:              # 高级设置 gives its words up first
            if sum(one.sizeHint().width() + px(8) for one in buttons) > free:
                button.brief = True
        right = self.width() - px(12)
        for button in buttons:
            size = button.sizeHint()
            button.setGeometry(right - size.width(), (self.height() - size.height()) // 2, size.width(), size.height())
            right -= size.width() + px(8)
        size = self.save.sizeHint()
        self.save.setGeometry(right - px(4) - size.width(), (self.height() - size.height()) // 2, size.width(), size.height())
        self.save.setVisible(bool(self._changes or self._own))
        return self.save.x() - px(8)

    def _place_state(self, left: int) -> None:
        """改了 N 处 / 现在是自己搭配的 between the sets and 存成我的, if there is room for all of it."""
        width = self.own_label.text_width()
        self.own_label.setGeometry(self.save.x() - px(6) - width, 0, width, self.height())
        shown = bool(self._changes or self._own) and self.own_label.x() >= left + px(8)
        self.own_label.setVisible(shown)
        tip = "把现在这三个模型存成一套，以后一下就能换回来"
        self.save.setToolTip(tr(tip) if shown or not self.own_label.text() else f"{self.own_label.text()} · {tr(tip)}")

    def _place(self, chip: SetChip, left: int, width: int) -> None:
        tall = min(px(37), self.height() - px(6))
        chip.text_size = self._chip_size
        chip.setGeometry(left, (self.height() - tall) // 2 + px(1), width, tall)
        chip.show()

    @staticmethod
    def _widths(chips, size: float, gap: int) -> int:
        return sum(chip.width_at(size) + gap for chip in chips)

    def _place_mine(self, own, start: int, label: int, right: int, gap: int) -> int:
        """One's own sets in their own order; where they end. The one in use may stand in the menu: the menu
        then says its name, and nothing before it moves."""
        self._hidden, self._line = [], 0
        self.more.show_set(None, f"+{len(own)}", menu=True)
        more = self.more.width_at(self._chip_size)
        left, fits = start + label, 0
        for index, chip in enumerate(own):
            width = min(chip.width_at(self._chip_size), px(190))
            if left + width + (0 if index == len(own) - 1 else gap + more) > right:
                break
            self._place(chip, left, width)
            left += width + gap
            fits += 1
        rest = own[fits:]
        for chip in rest:
            chip.hide()
        self.mine_label.setVisible(bool(own) and (fits > 0 or left + more <= right))
        self.more.setVisible(bool(rest) and not self.mine_label.isHidden())
        if self.mine_label.isHidden():
            return start
        self._line = start + px(10)
        self.mine_label.setGeometry(start + px(21), 0, self.mine_label.text_width(), self.height())
        if rest:
            self._hidden = [(chip.target, chip.text()) for chip in rest]
            used = next((chip for chip in rest if chip.in_use), None)
            self.more.show_set(None, f"+{len(rest)}", menu=True)
            if used is not None:
                self.more.show_set(None, used.text(), True, used.note, menu=True)
                # It is the last one of the row, so it may reach over the free place of 存成我的.
                end = right if not self.save.isHidden() else self.book.x() - px(12)
                more = max(more, min(self.more.width_at(self._chip_size), px(190), end - left))
            self._place(self.more, left, more)
            left += more + gap
        return left

    def event(self, event):
        if event.type() == QEvent.Type.LayoutRequest:
            self._arrange()
        return super().event(event)

    def resizeEvent(self, event):  # noqa: N802 - Qt override
        super().resizeEvent(event)
        self._arrange()

    def apply_ui_zoom(self, _factor) -> None:
        self._arrange()

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt override
        return QSize(px(900), px(46))

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt override
        return QSize(px(300), px(36))

    def paintEvent(self, _event):  # noqa: N802 - Qt override
        if not self._line:
            return
        home = home_colours()
        painter = QPainter(self)
        painter.setPen(QPen(QColor(mix(home.work.ground, home.ink, 0.22)), 1))
        painter.drawLine(QPointF(self._line, self.height() / 2 - px(9)), QPointF(self._line, self.height() / 2 + px(9)))
        painter.end()


class ModelRow(PressRow):
    """One model of the short list: logo, name, what it is for."""

    def __init__(self, role: str, value: str, models: ModelSet, *, current: bool, recommended: bool, limit: str = "",
                 parent=None):
        super().__init__(parent)
        self.setObjectName("homeModelRow")
        self.role, self.value, self.current, self.recommended, self.limit = role, value, current, recommended, limit
        self.model = catalog_model(role, value, models.provider)
        self.setText(tr(name_of(role, value, models)))
        self.line = tr(limit or line_of(role, value))
        self.setToolTip(self.line)
        self.setAccessibleName(f"{self.text()} {self.line}")
        self.setEnabled(not limit)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setFixedHeight(px(58))

    def paintEvent(self, _event):  # noqa: N802 - Qt override
        home, rect = home_colours(), QRectF(self.rect())
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        ink, soft, ground = home.ink, home.ink_soft, home.card
        if self.current:
            ground, ink, soft = home.chosen.face, home.chosen.ink, home.chosen_soft
        elif self.underMouse() or self.hasFocus():
            ground = home.raised
        painter.setBrush(QColor(ground))
        if ground != home.card:
            painter.drawRoundedRect(rect, px(11), px(11))
        if not self.isEnabled():
            painter.setOpacity(0.55)
        side = px(36)
        logo = QRectF(px(10), (rect.height() - side) / 2, side, side)
        paint_logo(painter, self.model, logo, ground, ink, off=self.value == "off")
        left, right = logo.right() + px(12), rect.right() - px(34 if self.current else 12)
        small = body_font(13)
        tag = tr("推荐") if self.recommended else ""
        tag_font = body_font(12, heavy=True)
        tag_wide = QFontMetricsF(tag_font).horizontalAdvance(tag) + px(14) if tag else 0
        name = name_font(fitted_size(self.text(), 15.5, 12.5, right - left - tag_wide - px(9)))
        metrics = QFontMetricsF(name)
        text = metrics.elidedText(self.text(), Qt.TextElideMode.ElideRight, right - left - tag_wide - (px(8) if tag else 0))
        high, low = metrics.height(), QFontMetricsF(small).height()
        top = (rect.height() - high - low) / 2
        painter.setFont(name)
        painter.setPen(QColor(ink))
        where = Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft
        painter.drawText(QRectF(left, top, right - left, high), where, text)
        if tag:
            box = QRectF(left + metrics.horizontalAdvance(text) + px(8), top + (high - px(19)) / 2, tag_wide, px(19))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(home.main.face))
            painter.drawRoundedRect(box, px(6), px(6))
            painter.setFont(tag_font)
            painter.setPen(QColor(home.main.ink))
            painter.drawText(box, Qt.AlignmentFlag.AlignCenter, tag)
        painter.setFont(small)
        painter.setPen(QColor(soft))
        painter.drawText(QRectF(left, top + high, right - left, low), where,
                         QFontMetricsF(small).elidedText(self.line, Qt.TextElideMode.ElideRight, right - left))
        if self.current:
            draw_glyph(painter, "fa5s.check", ink, QPointF(rect.right() - px(19), rect.center().y()), px(13))
        painter.end()


def paint_logo(painter: QPainter, model, rect: QRectF, ground: str, ink: str, *, off: bool = False) -> None:
    """A model's logo, or a quiet dash where no model runs."""
    if model is not None and not off:
        from .ui_recognition import model_tile_pixmap
        ratio = painter.device().devicePixelRatioF()
        painter.drawPixmap(rect.topLeft(), model_tile_pixmap(model, round(rect.width()), ratio))
        if QColor(ground).lightnessF() > 0.9:           # a white logo tile needs an edge on a pale ground
            painter.setPen(QPen(QColor(mix(ground, ink, 0.16)), 1))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(rect.adjusted(0.5, 0.5, -0.5, -0.5), rect.width() * 0.24, rect.width() * 0.24)
        return
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(mix(ground, ink, 0.12)))
    painter.drawRoundedRect(rect, rect.width() * 0.24, rect.width() * 0.24)
    draw_glyph(painter, "fa5s.minus", mix(ground, ink, 0.6), rect.center(), rect.width() * 0.4)


class _AllRow(PressRow):
    """看全部模型: the foot of the short list."""

    def __init__(self, text: str, parent=None):
        super().__init__(parent)
        self.setText(text)
        self.setFixedHeight(px(38))

    def paintEvent(self, _event):  # noqa: N802 - Qt override
        home, rect = home_colours(), QRectF(self.rect())
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self.underMouse() or self.hasFocus():
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(home.raised))
            painter.drawRoundedRect(rect, px(11), px(11))
        font = body_font(14, heavy=True)
        painter.setFont(font)
        painter.setPen(QColor(home.accent_text))
        painter.drawText(rect.adjusted(px(12), 0, -px(30), 0), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                         QFontMetricsF(font).elidedText(self.text(), Qt.TextElideMode.ElideRight, rect.width() - px(42)))
        draw_glyph(painter, "fa5s.chevron-right", home.accent_text, QPointF(rect.right() - px(18), rect.center().y()), px(11))
        painter.end()


class ModelPopup(QFrame):
    """The short list. ``picked(role, value)``; ``all_requested(role)`` opens the full list."""

    picked = Signal(str, str)
    all_requested = Signal(str)

    def __init__(self, parent):
        super().__init__(parent, Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.NoDropShadowWindowHint)
        self.setObjectName("homeModelPopup")
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setProperty("uiZoomOwnSize", True)
        self.role, self.anchor, self.rows = "", None, []
        self._column = QVBoxLayout(self)
        self._holder: QWidget | None = None

    def open_at(self, anchor: QWidget, role: str, values: list[str], current: str, recommended: str, models: ModelSet,
                host, *, width: int = 0, everything: bool = True) -> None:
        """``everything``: the last row opens the full list (the pairing book shows it in place instead)."""
        from ..design.combo_popup import below_rect
        from ..recognition.recognition_choices import unavailable_on_host
        self.role, self.anchor = role, anchor
        if self._holder is not None:
            self._column.removeWidget(self._holder)
            self._holder.setParent(None)
            self._holder.deleteLater()
        self._holder = holder = QWidget(self)
        ui_zoom.set_layout(self._column, (9, 9, 9, 9), 0)
        self._column.addWidget(holder)
        column = QVBoxLayout(holder)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(px(3))
        head, about = ROLE_HEADS[role]
        title = InkLabel(tr(head), 15.5, heavy=True)
        hint = InkLabel(tr(about), 13, lambda home: mix(home.card, home.ink, 0.7))
        for label, (above, below) in ((title, (4, 0)), (hint, (0, 6))):
            label.setIndent(px(10))
            label.setFixedHeight(label.sizeHint().height() + px(above) + px(below))
            label.setAlignment(Qt.AlignmentFlag.AlignLeft | (Qt.AlignmentFlag.AlignBottom if above else Qt.AlignmentFlag.AlignTop))
            column.addWidget(label)
        self.rows = []
        listing = QWidget()
        rows = QVBoxLayout(listing)
        rows.setContentsMargins(0, 0, 0, 0)
        rows.setSpacing(px(3))
        for value in values:
            backend = "api" if value.startswith("cloud:") else value
            row = ModelRow(role, value, models, current=value == current, recommended=value == recommended,
                           limit=unavailable_on_host(role, backend, host) if value != current else "")
            row.clicked.connect(lambda _checked=False, wanted=value: self._pick(wanted))
            rows.addWidget(row)
            self.rows.append(row)
        listed = len(values) * (px(58) + px(3)) - px(3)
        if len(values) > 5:
            area = QScrollArea()
            area.setObjectName("homeModelList")
            area.setWidgetResizable(True)
            area.setFrameShape(QFrame.Shape.NoFrame)
            area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            area.setStyleSheet("QScrollArea#homeModelList, QScrollArea#homeModelList > QWidget > QWidget "
                               "{ background: transparent; border: 0; }")
            area.setWidget(listing)
            listed = 5 * (px(58) + px(3)) + px(24)
            area.setFixedHeight(listed)
            column.addWidget(area)
        else:
            column.addWidget(listing)
        if role == "review":
            for text, size, heavy in (("适合 10 分钟左右的素材", 13.5, True), ("长素材也能开，只是在本机要跑很久", 13, False)):
                label = InkLabel(tr(text), size, None if heavy else (lambda home: mix(home.card, home.ink, 0.7)), heavy=heavy)
                label.setIndent(px(10))
                label.setFixedHeight(label.sizeHint().height() + px(7 if heavy else 3))
                column.addWidget(label)
        if everything:
            foot = _AllRow(tr("看全部模型，比准确度和价格"))
            foot.clicked.connect(self._ask_for_all)
            column.addWidget(foot)
        width = width or max(anchor.width(), px(240))
        self.setGeometry(below_rect(anchor, width, holder.sizeHint().height() + 2 * px(9), px(200)))
        self.show()
        chosen = next((row for row in self.rows if row.current), self.rows[0] if self.rows else None)
        if chosen is not None:
            chosen.setFocus(Qt.FocusReason.PopupFocusReason)

    def _pick(self, value: str) -> None:
        self.hide()
        self.picked.emit(self.role, value)

    def _ask_for_all(self) -> None:
        self.hide()
        self.all_requested.emit(self.role)

    def mousePressEvent(self, event):  # noqa: N802 - Qt override
        # A press on the card that opened it only closes it (Qt would give the card the press too).
        if self.anchor is not None and not self.rect().contains(event.position().toPoint()):
            on_anchor = self.anchor.rect().contains(self.anchor.mapFromGlobal(event.globalPosition().toPoint()))
            self.setAttribute(Qt.WidgetAttribute.WA_NoMouseReplay, on_anchor)
        super().mousePressEvent(event)

    def keyPressEvent(self, event):  # noqa: N802 - Qt override
        if event.key() == Qt.Key.Key_Escape:
            self.hide()
            return
        if event.key() in (Qt.Key.Key_Down, Qt.Key.Key_Up) and self.rows:
            step = 1 if event.key() == Qt.Key.Key_Down else -1
            at = next((index for index, row in enumerate(self.rows) if row.hasFocus()), 0)
            self.rows[max(0, min(len(self.rows) - 1, at + step))].setFocus(Qt.FocusReason.TabFocusReason)
            return
        super().keyPressEvent(event)

    def paintEvent(self, _event):  # noqa: N802 - Qt override
        home = home_colours()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        paint_plate(painter, QRectF(self.rect()), home.card, home.line, 16)
        painter.end()


__all__ = ["ModelPopup", "ModelRow", "PairingStrip", "PressRow", "SetChip", "paint_logo"]
