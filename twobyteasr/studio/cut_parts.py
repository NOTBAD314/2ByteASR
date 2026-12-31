"""The painted pieces of 「剪掉多余的」 (2026-12-22, the user's pick 甲 一张清单): its colours, the things to tick,
the choice of three, the chips, the buttons with a side. Sizes follow the interface zoom.
"""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFontMetricsF, QPainter, QPen
from PySide6.QtWidgets import QAbstractButton, QHBoxLayout, QSizePolicy, QWidget

from ..design.home_colours import Face
from ..design.interface_zoom import px
from ..design.page_paint import InkLabel, ThickButton, body_font, draw_glyph, paint_focus
from ..design.soft_qss import soft_tokens, tile_tokens
from ..design.themed_icons import install_themed_icon
from ..design.theme_manager import theme_key
from ..design.ui_theme import blend_hex, contrast_ratio, theme_definition
from ..i18n import bind_text, tr
from .cut_list import ASK, BLANK, DULL, EMPTY, FILLER, HAND, IDLE, MUSIC, PAUSE, REDO, REPEAT, VOICE, WAIT

# name, what it means, icon, colour on a pale and on a dark theme
KIND_LOOK = {
    BLANK: ("没有字幕", "", "fa5s.comment-slash", "#4d6a5c", "#a9cdbb"),
    MUSIC: ("纯音乐", "", "fa5s.music", "#2c7a86", "#8fd3dd"),
    EMPTY: ("无人声区间", "", "fa5s.volume-mute", "#5b6b7a", "#b5c4d4"),
    WAIT: ("等待与操作", "", "fa5s.mouse-pointer", "#7a5a2f", "#dcbf8f"),
    REPEAT: ("重复介绍", "", "fa5s.clone", "#a34a6a", "#f0a9c2"),
    ASK: ("需要确认", "", "fa5s.question-circle", "#8a5a00", "#f0c56a"),
    PAUSE: ("停顿", "没人说话的空档，长段配乐和等待也找", "fa5s.pause", "#3e6fae", "#9dbcf5"),
    REDO: ("说错重来", "前面说坏的那一遍", "fa5s.redo-alt", "#b8452c", "#f7a18c"),
    FILLER: ("口头禅", "嗯、那个、然后然后", "fa5s.comment-dots", "#8f6a00", "#ecc873"),
    IDLE: ("过场话", "等一下、我找找这种", "fa5s.hourglass-half", "#7a4fa3", "#cda9f3"),
    VOICE: ("背景人声", "不是你在说话的句子", "fa5s.microphone", "#2f7d4f", "#93d9b2"),
    DULL: ("只留高光", "离标好的高光太远的，都剪掉", "fa5s.star", "#96601c", "#f1c27d"),
    HAND: ("自己划的", "", "fa5s.pen", "#a03a5c", "#eba0b7"),
}


def legible(colour: str, ground: str, ink: str, ratio: float) -> str:
    """``colour``, moved towards ``ink`` until it can be read on ``ground``."""
    for step in range(11):
        moved = blend_hex(colour, ink, step / 10)
        if contrast_ratio(moved, ground) >= ratio:
            return moved
    return ink


@dataclass(frozen=True)
class CutLook:
    panel: str
    ink: str
    soft: str           # the second line
    mute: str
    fill: str           # what stays
    fill_hover: str
    track: str
    cut: str            # what goes
    cut_hover: str
    cut_track: str
    accent: str
    accent_side: str
    on_accent: str
    link: str
    up: str             # what can be pressed
    up_side: str
    knob: str           # the chosen half of a switch
    line: str
    warn: str
    kinds: dict

    def kind(self, name: str) -> str:
        return self.kinds.get(name, self.link)


@lru_cache(maxsize=4)
def _look(key: str) -> CutLook:
    t = theme_definition(key)
    k, light = soft_tokens(t), t.is_light
    cut = blend_hex(blend_hex(t.panel, "#ffffff", .35), t.accent, .16) if light else blend_hex(t.panel, t.accent, .27)
    # A theme whose accent is as pale or as dark as its panel needs more of it before a row looks different.
    for share in (.24, .34, .46):
        if contrast_ratio(cut, k.fill) >= 1.07:
            break
        cut = blend_hex(t.panel, t.accent, share)
    up = k.raised
    kinds = {name: min((legible(look[3 if light else 4], ground, t.text, 3.2) for ground in (k.fill, cut)),
                       key=lambda colour: contrast_ratio(colour, t.text)) for name, look in KIND_LOOK.items()}
    return CutLook(
        panel=t.panel, ink=t.text, soft=legible(t.text_secondary, cut, t.text, 4.6),
        mute=legible(t.text_muted, k.fill, t.text, 4.5), fill=k.fill, fill_hover=k.fill_hover,
        track=k.fill_strong if light else blend_hex(t.panel, "#000000", .12),
        cut=cut, cut_hover=blend_hex(cut, t.accent, .1),
        cut_track=blend_hex(cut, t.accent, .24) if light else blend_hex(cut, "#000000", .3),
        accent=t.accent, accent_side=blend_hex(t.accent, "#000000", .3), on_accent=t.text_on_accent or "#ffffff",
        link=legible(t.accent_text, up, t.text, 4.5), up=up,
        up_side=blend_hex(k.fill, t.text, .13) if light else blend_hex(up, "#000000", .34),
        knob=up if light else blend_hex(up, t.text, .17), line=t.border, warn=legible(t.warning, t.panel, t.text, 4.5),
        kinds=kinds)


def cut_look() -> CutLook:
    return _look(theme_key())


def begin(widget) -> QPainter:
    painter = QPainter(widget)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    return painter


def words(painter, rect: QRectF, text: str, size: float, ink: str, *, heavy=False, align=Qt.AlignmentFlag.AlignLeft):
    """One line in ``rect``, ending in … where it does not fit."""
    font = body_font(size, heavy=heavy)
    painter.setFont(font)
    painter.setPen(QColor(ink))
    fitted = QFontMetricsF(font).elidedText(text, Qt.TextElideMode.ElideRight, rect.width() + .5)
    painter.drawText(rect, int(align | Qt.AlignmentFlag.AlignVCenter | Qt.TextFlag.TextSingleLine), fitted)
    painter.setPen(Qt.PenStyle.NoPen)


def width_of(text: str, size: float, *, heavy=False) -> float:
    return QFontMetricsF(body_font(size, heavy=heavy)).horizontalAdvance(text)


class Words(InkLabel):
    """One line in an ink of this panel: ``ink``, ``soft`` or ``warn``; ``playful`` is the face of its titles."""

    def __init__(self, text="", size=13.0, ink="soft", *, heavy=False, playful=False, parent=None):
        self.playful = playful
        super().__init__("", size, lambda _home: getattr(cut_look(), ink), heavy=heavy, parent=parent)
        if text:
            bind_text(self, text)

    def text_font(self):
        return body_font(self.text_size, heavy=self.heavy, playful=self.playful)


class PanelButton(ThickButton):
    """A button with a side: the red one that does it (``main``), white ones beside it, quiet words."""

    def __init__(self, text="", icon="", *, kind="up", height=43, size=16.0, pad=16, wide=False, parent=None):
        super().__init__("", parent, height=height, depth=3 if height > 36 else 2, radius=12 if height > 36 else 10,
                         size=size, pad=pad)
        self.kind = kind
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        if wide:
            self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        if icon:
            install_themed_icon(self, icon, "accent")
        if text:
            bind_text(self, text)

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt override
        return QSize(min(self.sizeHint().width(), px(60)), self.sizeHint().height())

    def _ground(self, _home):
        return cut_look().panel

    def base_face(self, _home) -> Face:
        look = cut_look()
        if self.kind == "main":
            return Face(look.accent, look.on_accent, look.accent_side, look.on_accent)
        if self.kind == "quiet":
            return Face(look.panel, look.soft, "", look.soft)
        return Face(look.up, look.ink, look.up_side, look.link)

    def refresh_theme_palette(self):
        self.update()


class _Painted(QAbstractButton):
    """A checkable shape that keeps its words in ``text()`` for the keyboard and screen readers."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setProperty("uiZoomOwnSize", True)

    def apply_ui_zoom(self, _factor):
        self.updateGeometry()
        self.update()

    def refresh_theme_palette(self):
        self.update()


class KindRow(_Painted):
    """One thing to look for: its icon, name, what it means, and a box at the right."""

    def __init__(self, kind, parent=None):
        super().__init__(parent)
        self.kind = kind
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.setMaximumHeight(px(58))
        self.retranslate_ui()

    def apply_ui_zoom(self, factor):
        self.setMaximumHeight(px(58))
        super().apply_ui_zoom(factor)

    def retranslate_ui(self):
        name, note, *_rest = KIND_LOOK[self.kind]
        self.note = tr(note)
        self.setText(tr(name))
        self.setAccessibleDescription(self.note)
        self.setToolTip(self.note if width_of(self.note, 13) > px(260) else "")

    def sizeHint(self):  # noqa: N802 - Qt override
        return QSize(px(300), px(58))

    def minimumSizeHint(self):  # noqa: N802 - Qt override
        return QSize(px(180), px(50))       # a low window takes the room between the lines, not a row

    def paintEvent(self, _event):  # noqa: N802 - Qt override
        look, on = cut_look(), self.isChecked()
        painter = begin(self)
        try:
            if not self.isEnabled():
                painter.setOpacity(.55)
            rect = QRectF(self.rect())
            over = self.underMouse() and self.isEnabled()
            painter.setBrush(QColor((look.cut_hover if over else look.cut) if on else look.fill_hover if over else look.fill))
            painter.drawRoundedRect(rect, px(14), px(14))
            draw_glyph(painter, KIND_LOOK[self.kind][2], look.kind(self.kind), QPointF(px(27), rect.center().y()), px(17))
            left, right = px(50), rect.width() - px(14) - px(24) - px(10)
            top = rect.center().y() - px(22)
            words(painter, QRectF(left, top, right - left, px(24)), self.text(), 16, look.ink, heavy=True)
            words(painter, QRectF(left, top + px(23), right - left, px(20)), self.note, 13, look.soft)
            box = QRectF(rect.width() - px(14) - px(24), rect.center().y() - px(12), px(24), px(24))
            if on:
                painter.setBrush(QColor(look.accent))
                painter.drawRoundedRect(box, px(8), px(8))
                draw_glyph(painter, "fa5s.check", look.on_accent, box.center(), px(12))
            else:
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.setPen(QPen(QColor(look.mute), px(20) / 10))
                painter.drawRoundedRect(box.adjusted(1, 1, -1, -1), px(7), px(7))
            if self.hasFocus():
                paint_focus(painter, rect, look.link, px(14))
        finally:
            painter.end()


class ThreeWay(QWidget):
    """Exactly one of a few words, the chosen one filled."""

    picked = Signal(str)

    def __init__(self, choices, parent=None):
        super().__init__(parent)
        self.setProperty("uiZoomOwnSize", True)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.row = QHBoxLayout(self)
        self.buttons = {}
        for key, label in choices:
            button = _Third(self)
            bind_text(button, label)
            button.setAutoExclusive(True)
            button.clicked.connect(lambda _on=False, key=key: self.picked.emit(key))
            self.row.addWidget(button, 1)
            self.buttons[key] = button
        self.apply_ui_zoom(1)

    def apply_ui_zoom(self, _factor):
        side = px(4)
        self.row.setContentsMargins(side, side, side, side)
        self.row.setSpacing(px(2))
        self.setFixedHeight(px(42))

    def value(self):
        return next((key for key, button in self.buttons.items() if button.isChecked()), "")

    def set_value(self, key):
        self.buttons[key].setChecked(True)

    def refresh_theme_palette(self):
        self.update()

    def paintEvent(self, _event):  # noqa: N802 - Qt override
        painter = begin(self)
        try:
            painter.setBrush(QColor(cut_look().fill))
            painter.drawRoundedRect(QRectF(self.rect()), px(12), px(12))
        finally:
            painter.end()


class _Third(_Painted):
    def __init__(self, parent):
        super().__init__(parent)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

    def sizeHint(self):  # noqa: N802 - Qt override
        return QSize(round(width_of(self.text(), 15, heavy=True)) + px(16), px(34))

    def minimumSizeHint(self):  # noqa: N802 - Qt override
        return QSize(px(40), px(34))

    def paintEvent(self, _event):  # noqa: N802 - Qt override
        look, on = cut_look(), self.isChecked()
        painter = begin(self)
        try:
            rect = QRectF(self.rect())
            if not self.isEnabled():
                painter.setOpacity(.55)
            if on or self.underMouse():
                painter.setBrush(QColor(look.accent if on else look.fill_hover))
                painter.drawRoundedRect(rect, px(9), px(9))
            words(painter, rect.adjusted(px(4), 0, -px(4), 0), self.text(), 15, look.on_accent if on else look.ink,
                  heavy=True, align=Qt.AlignmentFlag.AlignHCenter)
            if self.hasFocus():
                paint_focus(painter, rect, look.on_accent if on else look.link, px(9))
        finally:
            painter.end()


class KindChip(_Painted):
    """A kind that was found and how many, filled when some of it goes. A press shows only this kind, and next to the
    list it can then be taken or left as a whole; the same press again shows everything."""

    def __init__(self, kind, parent=None):
        super().__init__(parent)
        self.kind, self.count = kind, 0
        self.shown = False                       # the list shows only this kind
        self.tight = False                       # without the icon, where the row is too narrow for all
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)

    def say(self, count, cut, shown=False):
        self.count, self.shown = count, shown
        name = tr(KIND_LOOK[self.kind][0])
        self.setText(f"{name} {count}")
        self.setChecked(cut)
        self.setToolTip(tr("再点一下，看全部") if shown else tr("点一下，只看这一类，可以整类剪掉或留下"))
        self.updateGeometry()
        self.update()

    def _parts(self):
        name, number = tr(KIND_LOOK[self.kind][0]), str(self.count)
        return name, width_of(name, 13.5, heavy=True), number, width_of(number, 13.5)

    def sizeHint(self):  # noqa: N802 - Qt override
        _name, name, _number, number = self._parts()
        return QSize(round(name + number) + (px(22) if self.tight else px(38)), px(34))

    minimumSizeHint = sizeHint  # noqa: N815

    def paintEvent(self, _event):  # noqa: N802 - Qt override
        look, on = cut_look(), self.isChecked()
        painter = begin(self)
        try:
            rect, over = QRectF(self.rect()), self.underMouse() and self.isEnabled()
            if not self.isEnabled():
                painter.setOpacity(.55)
            painter.setBrush(QColor((look.cut_hover if over else look.cut) if on else look.fill_hover if over else look.fill))
            painter.drawRoundedRect(rect, px(17), px(17))
            x = float(px(9))
            if not self.tight:
                draw_glyph(painter, KIND_LOOK[self.kind][2], look.kind(self.kind) if on else look.mute,
                           QPointF(x + px(6), rect.center().y()), px(12))
                x += px(16)
            name, name_width, number, number_width = self._parts()
            ink = look.ink if on else look.soft
            words(painter, QRectF(x, 0, name_width + 1, rect.height()), name, 13.5, ink, heavy=True)
            words(painter, QRectF(x + name_width + px(4), 0, number_width + 1, rect.height()), number, 13.5, ink)
            if self.hasFocus() or self.shown:
                paint_focus(painter, rect, look.link, px(17))
        finally:
            painter.end()


class ChipRow(QWidget):
    """The kinds side by side; the icons go first when they do not fit, then a second line."""

    picked = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setProperty("uiZoomOwnSize", True)
        self.chips = {}

    def show_kinds(self, counts, shown=""):
        wanted = [kind for kind, _count, _cut in counts]
        for kind in [kind for kind in self.chips if kind not in wanted]:
            chip = self.chips.pop(kind)
            chip.hide()
            chip.deleteLater()
        for kind, count, cut in counts:
            chip = self.chips.get(kind)
            if chip is None:
                chip = self.chips[kind] = KindChip(kind, self)
                chip.clicked.connect(lambda _on=False, chip=chip: self.picked.emit(chip.kind))
                chip.show()
            chip.say(count, cut, kind == shown)
        self.chips = {kind: self.chips[kind] for kind in wanted}
        self.lay_out()

    def lay_out(self):
        gap, room, chips = px(5), max(1, self.width()), list(self.chips.values())
        for tight in (False, True):
            for chip in chips:
                chip.tight = tight
            if sum(chip.sizeHint().width() + gap for chip in chips) - gap <= room:
                break
        x = y = 0
        for chip in chips:
            size = chip.sizeHint()
            if x and x + size.width() > room:
                x, y = 0, y + size.height() + gap
            chip.setGeometry(x, y, size.width(), size.height())
            x += size.width() + gap
        self.setFixedHeight(y + px(34) if chips else 0)

    def resizeEvent(self, event):  # noqa: N802 - Qt override
        super().resizeEvent(event)
        if event.size().width() != event.oldSize().width():
            self.lay_out()

    def apply_ui_zoom(self, _factor):
        self.lay_out()


class Working(QWidget):
    """How far the search is: a bar that also moves while a step cannot say how far it is."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setProperty("uiZoomOwnSize", True)
        self.share, self.shown, self._phase = 0.0, 0.0, 0
        self.timer = QTimer(self)
        self.timer.setInterval(40)
        self.timer.timeout.connect(self._step)
        self.apply_ui_zoom(1)

    def apply_ui_zoom(self, _factor):
        self.setFixedSize(px(260), px(10))

    def say(self, share):
        self.share = max(0.0, min(1.0, share))
        if self.share < self.shown:
            self.shown = self.share
        self.update()

    def showEvent(self, event):  # noqa: N802 - Qt override
        self.timer.start()
        super().showEvent(event)

    def hideEvent(self, event):  # noqa: N802 - Qt override
        self.timer.stop()
        super().hideEvent(event)

    def _step(self):
        self.shown += (self.share - self.shown) * .18
        self._phase = (self._phase + 1) % 60
        self.update()

    def paintEvent(self, _event):  # noqa: N802 - Qt override
        look, rect = cut_look(), QRectF(self.rect())
        painter = begin(self)
        try:
            painter.setBrush(QColor(look.fill_hover))
            painter.drawRoundedRect(rect, rect.height() / 2, rect.height() / 2)
            done = max(rect.height(), rect.width() * max(.04, self.shown))
            painter.setBrush(QColor(look.accent))
            painter.drawRoundedRect(QRectF(0, 0, done, rect.height()), rect.height() / 2, rect.height() / 2)
            gleam = QColor(look.on_accent)
            gleam.setAlphaF(.28)
            width = min(done, float(px(36)))
            painter.setBrush(gleam)
            painter.drawRoundedRect(QRectF((done - width) * self._phase / 59, 0, width, rect.height()),
                                    rect.height() / 2, rect.height() / 2)
        finally:
            painter.end()


def spoken(ms: int) -> str:
    """41 秒, 2 分 05 秒."""
    seconds = max(0, round(ms / 1000))
    if seconds < 60:
        return tr("{n} 秒", n=seconds if seconds else f"{ms / 1000:.1f}")
    return tr("{m} 分 {s} 秒", m=seconds // 60, s=f"{seconds % 60:02}")


def clock(ms: int) -> str:
    seconds = max(0, round(ms / 1000))
    hours, rest = divmod(seconds, 3600)
    return f"{hours}:{rest // 60:02}:{rest % 60:02}" if hours else f"{rest // 60}:{rest % 60:02}"
