"""The painted pieces of the 形状 card (2026-12-10, motion workbench M1, redesign step 1).

The user chose a merged design (``tmp/motion-m1-drafts/merged.html`` / ``merged.png``): a row of the
layer's shapes as pill tags, three pages (形状 / 样式 / 动画) on a segmented track, colour chips that open
a small popover, one-piece number fields (``label | value unit``), and one diamond per value that can
have keyframes, drawn in three states. The first build looked far from the draft (user: "跟草稿的差很多"),
so every piece here follows the draft's CSS (``shape.css``, the ``<style>`` of ``merged.html``) at the
panel's scale (``mask_draft_kit.px``): the draft's colours are the 炭灰 / 灰绿 theme's own tokens, and
``Look`` takes the same roles from whichever theme is active. Everything is painted at paint time, so a
theme change needs only a repaint; the number boxes restyle in ``refresh_theme_palette``.
"""
from __future__ import annotations

import re

from PySide6.QtCore import QByteArray, QEvent, QPointF, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFontMetricsF, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QAbstractButton, QButtonGroup, QComboBox, QHBoxLayout, QSizePolicy, QSlider, QWidget

from ..i18n import TranslatedText, bind_text, tr
from .mask_draft_kit import MONO, font_px, px
from .studio_widgets import ScrubDoubleSpinBox


# ---------------------------------------------------------------- names
_GIVEN = re.compile(r'(矩形|椭圆|多角星|路径|形状|画稿|逐字动画|背景框)((?: \d+)*)')


def shown_name(name):
    """A name the app gave and the document keeps (矩形 1, 画稿 2, 淡入（退场）), in the user's language; any other
    name stays as it is."""
    if name.endswith('（退场）'):
        return tr('{name}（退场）', name=tr(name[:-4]))
    given = _GIVEN.fullmatch(name)
    return name if given is None else as_label(given[1]) + given[2]


# Words that mean something else elsewhere in the app (高 is an effort there, 透明 a colour, 段 a batch, 下 an edge,
# 混合 a mixture, 擦除 a transition) or are longer there: as a label on these cards they have a catalog entry of
# their own, the word with ``{label}`` after it.
_OWN = {'透明', '高', '段', '圆', '摆动', '下', '背景框', '渐变', '混合', '擦除', '字号', '前', '后', '逐词出现'}


def as_label(word):
    if isinstance(word, TranslatedText):
        return word
    return tr(word + '{label}', label='') if word in _OWN else tr(word)


# ---------------------------------------------------------------- colours
class Look:
    """The draft's colour roles (``common.css`` / ``shape.css``) from a theme: in 炭灰 / 灰绿 they are the
    draft's own values (``--input`` is ``input_surface``, ``--selected`` is ``selected`` and so on)."""

    def __init__(self, theme):
        from ..design.ui_theme import blend_hex as mix
        light = bool(theme.is_light)
        self.light = light
        self.input, self.surface, self.raised = theme.input_surface, theme.surface, theme.surface_elevated
        self.selected = theme.selected
        self.bd, self.bd2 = theme.border, theme.border_strong
        self.tx, self.tx2, self.mu = theme.text, theme.text_secondary, theme.text_muted
        self.g = theme.accent
        self.gh = theme.accent_text if light else theme.accent_hover
        self.on_g = theme.text_on_accent
        self.sel_edge = mix(theme.selected, theme.accent, .3)             # #56664c
        self.label = mix(theme.input_surface, theme.surface, .35)         # #262320: the label part of a number field
        self.chip_edge = mix(theme.border, theme.border_strong, .4)       # #4f493f
        self.key = '#c48a1c' if light else '#f0c35a'
        self.key_dim = mix(theme.border_strong, theme.text_muted, .25)    # #6f685b
        self.key_edge = mix(theme.input_surface, self.key, .37)           # #6d5c33
        self.badge, self.badge_ink = (theme.text, theme.surface) if light else ('#e9e2d0', '#2a2622')
        self.knob = '#ffffff' if light else '#e9e2d0'
        self.none = mix(theme.input_surface, theme.surface_elevated, .3)  # #2a2622: an empty colour chip
        self.danger = theme.danger
        self.switch_on, self.switch_ring, self.switch_knob = (
            (theme.accent, theme.accent_pressed, '#ffffff') if light else ('#5d7f5c', '#7aa178', '#d7e8d4'))


_LOOKS = {}


def look(theme=None):
    if theme is None:
        from ..design.studio_theme import _active_theme
        theme = _active_theme(None)
    found = _LOOKS.get(theme.key)
    if found is None:
        found = _LOOKS[theme.key] = Look(theme)
    return found


def _hover(painter, rect, radius, c):
    painter.setPen(Qt.NoPen)
    painter.setBrush(QColor(0, 0, 0, 14) if c.light else QColor(255, 255, 255, 13))
    painter.drawRoundedRect(rect, radius, radius)


def _alpha(colour, alpha):
    tint = QColor(colour)
    tint.setAlphaF(alpha)
    return tint


# ---------------------------------------------------------------- icons
STROKED = {
    'rect': '<rect x="4.5" y="6" width="15" height="12" rx="1.5"/>',
    'ellipse': '<ellipse cx="12" cy="12" rx="8" ry="6"/>',
    'polygon': '<path d="M12 3.8l7.8 5.7-3 9.2H7.2l-3-9.2z"/>',
    'star': '<path d="M12 3.5l2.6 5.6 6 .7-4.5 4.1 1.2 6-5.3-3-5.3 3 1.2-6L3.4 9.8l6-.7z"/>',
    'path': '<path d="M4 18C7 6 12 6 13.5 12S19 17 20 6"/><rect x="2.6" y="16.6" width="2.8" height="2.8"/><rect x="18.6" y="4.6" width="2.8" height="2.8"/>',
    'plus': '<path d="M12 5v14M5 12h14"/>',
    'eye': '<path d="M2.5 12S6 5.8 12 5.8 21.5 12 21.5 12 18 18.2 12 18.2 2.5 12 2.5 12z"/><circle cx="12" cy="12" r="2.7"/>',
    'eyeoff': '<path d="M4 4l16 16"/><path d="M9.5 6.2A9.5 9.5 0 0 1 12 5.8c6 0 9.5 6.2 9.5 6.2a16 16 0 0 1-3 3.6M6.3 7.7A15.5 15.5 0 0 0 2.5 12S6 18.2 12 18.2a9 9 0 0 0 3.3-.6"/>',
    'link': '<path d="M10 14a4 4 0 0 0 5.7 0l3-3a4 4 0 0 0-5.7-5.7l-1 1"/><path d="M14 10a4 4 0 0 0-5.7 0l-3 3a4 4 0 0 0 5.7 5.7l1-1"/>',
    'reverse': '<path d="M4 8h14l-3.5-3.5M20 16H6l3.5 3.5"/>',
    'first': '<circle cx="7" cy="12" r="2.6"/><path d="M10 12h10M16 8l4 4-4 4"/>',
    'convert': '<path d="M5 19l3.5-1 9-9-2.5-2.5-9 9z"/><path d="M13.5 6.5l2.5-2.5 2.5 2.5-2.5 2.5"/>',
    'closed': '<path d="M6 17.5A7.5 7.5 0 1 1 17.5 18"/><path d="M14 18h4v-4"/>',
    'down': '<path d="M6 9l6 6 6-6"/>',
    'right': '<path d="M9 6l6 6-6 6"/>',
    'more': '<circle cx="6" cy="12" r=".9"/><circle cx="12" cy="12" r=".9"/><circle cx="18" cy="12" r=".9"/>',
    'brush': '<path d="M14.5 4.5l5 5-7.2 7.2-5-5z"/><path d="M7.3 11.7c-2.4.3-3.8 2-3.8 4.3 0 1.2-.5 2.2-1.5 2.8 3.9.8 7.9-.8 8.3-4.1"/>',
    'x': '<path d="M7 7l10 10M17 7L7 17"/>',
    'pointer': '<path d="M5 4l14 7-6 2-2 6z"/>',
}
FILLED = {      # the draft's solid icons (Font Awesome in the HTML)
    'rect': '<rect x="4" y="4" width="16" height="16" rx="2.5"/>',
    'ellipse': '<circle cx="12" cy="12" r="8.6"/>',
    'polygon': '<path d="M12 2.8l9.2 6.7-3.5 10.8H6.3L2.8 9.5z"/>',
    'star': '<path d="M12 2.6l2.9 6 6.5.8-4.8 4.5 1.2 6.5L12 17.2l-5.8 3.2 1.2-6.5-4.8-4.5 6.5-.8z"/>',
    'path': '<path fill-rule="evenodd" d="M12 2.2l5.6 7.6-2.2 7.7H8.6L6.4 9.8z M12 9.3a1.7 1.7 0 1 0 0 3.4 1.7 1.7 0 0 0 0-3.4z"/><rect x="8.4" y="18.6" width="7.2" height="3" rx="1"/>',
    'shapes': '<path d="M7.2 2.8l5 8.6h-10z"/><circle cx="17.2" cy="7.3" r="4.4"/><rect x="2.8" y="13.4" width="8.6" height="8" rx="1.4"/><rect x="13" y="13.4" width="8.4" height="8" rx="4"/>',
    'palette': '<path fill-rule="evenodd" d="M12 2.8a9.2 9.2 0 1 0 0 18.4c1.5 0 2.1-1 2.1-2 0-1.4-1-1.7-1-2.9 0-1 .8-1.8 1.9-1.8h2.2a4.1 4.1 0 0 0 4-4.1C21.2 6.2 17.2 2.8 12 2.8z M7.4 13.1a1.6 1.6 0 1 0 0-3.2 1.6 1.6 0 0 0 0 3.2z M9.8 8.4a1.6 1.6 0 1 0 0-3.2 1.6 1.6 0 0 0 0 3.2z M14.8 8.4a1.6 1.6 0 1 0 0-3.2 1.6 1.6 0 0 0 0 3.2z"/>',
    'play': '<path fill-rule="evenodd" d="M12 2.4a9.6 9.6 0 1 1 0 19.2 9.6 9.6 0 0 1 0-19.2z M9.8 7.6v8.8l6.8-4.4z"/>',
}
_CACHE = {}


def shape_icon(name, size, colour, ratio=1., width=1.8, filled=False):
    """One of this card's icons, ``size`` logical pixels, in ``colour``; ``filled``: the solid set."""
    tint = QColor(colour)
    key = (name, round(size*ratio), tint.name(QColor.HexArgb), width, filled)
    found = _CACHE.get(key)
    if found is None:
        from PySide6.QtSvg import QSvgRenderer
        hex_colour = tint.name(QColor.HexRgb)
        if filled:
            head, body = f'fill="{hex_colour}" stroke="none"', FILLED[name]
        else:
            head = f'fill="none" stroke="{hex_colour}" stroke-width="{width}" stroke-linecap="round" stroke-linejoin="round"'
            body = STROKED[name]
        svg = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" opacity="{tint.alphaF():.3f}" {head}>{body}</svg>'
        found = QPixmap(max(1, round(size*ratio)), max(1, round(size*ratio)))
        found.fill(Qt.transparent)
        painter = QPainter(found)
        painter.setRenderHint(QPainter.Antialiasing)
        QSvgRenderer(QByteArray(svg.encode('utf8'))).render(painter, QRectF(0, 0, found.width(), found.height()))
        painter.end()
        found.setDevicePixelRatio(ratio)
        if len(_CACHE) > 400:
            _CACHE.clear()
        _CACHE[key] = found
    return found


def draw_shape_icon(painter, name, left, top, size, colour, width=1.8, filled=False):
    device = painter.device()
    ratio = max(1., device.devicePixelRatioF()) if device is not None else 1.
    painter.drawPixmap(QPointF(left, top), shape_icon(name, size, colour, ratio, width, filled))


KIND_ICON = dict(rect='rect', ellipse='ellipse', star='star', polygon='polygon', path='path')


def kind_of(item):
    """The icon kind of a shape: its first source's type (a star with no inner corners is a polygon)."""
    source = item['paths'][0] if item and item['paths'] else None
    if source is None:
        return 'path'
    if source['type'] == 'star' and source.get('polygon'):
        return 'polygon'
    return source['type']


def diamond_path(centre, half):
    shape = QPainterPath()
    shape.moveTo(centre.x(), centre.y()-half)
    shape.lineTo(centre.x()+half, centre.y())
    shape.lineTo(centre.x(), centre.y()+half)
    shape.lineTo(centre.x()-half, centre.y())
    shape.closeSubpath()
    return shape


def paint_diamond(painter, centre, state, c, scale=1.):
    """The draft's ``.key``: a 9 px square turned 45°; grey outline · key-yellow outline · filled with a halo."""
    half = px(9)*.7071*scale
    if state == 'on':
        painter.setPen(Qt.NoPen)
        painter.setBrush(_alpha(c.key, .18))
        painter.drawPath(diamond_path(centre, half+px(3.2)*scale))
        painter.setPen(QPen(QColor(c.key), 1.6))
        painter.setBrush(QColor(c.key))
    else:
        painter.setPen(QPen(QColor(c.key if state == 'anim' else c.key_dim), 1.6))
        painter.setBrush(Qt.NoBrush)
    painter.drawPath(diamond_path(centre, half))


# ---------------------------------------------------------------- the keyframe diamond
class KeyDiamond(QAbstractButton):
    """◇ grey: no keyframes · ◇ key-yellow: keyframes, none at the playhead · ◆ filled: one here.

    A click adds or removes the key at the playhead (the card does it); ``text()`` stays ◆ / ◇ for
    tests and the audit, the shape itself is painted.
    """

    STATES = ('none', 'anim', 'on')

    def __init__(self, parent=None, tip='在播放头处加或删这个值的关键帧'):
        super().__init__(parent)
        self.state = 'none'
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setAttribute(Qt.WA_Hover)
        self.setFocusPolicy(Qt.TabFocus)
        self.setFixedSize(px(18), px(26))
        self.setText('◇')
        if tip:
            bind_text(self, tip, property='toolTip')

    def set_state(self, state):
        state = state if state in self.STATES else 'none'
        blocked = self.blockSignals(True)
        self.setChecked(state == 'on')
        self.blockSignals(blocked)
        self.setText('◆' if state == 'on' else '◇')
        self.setProperty('keyed', state != 'none')
        if state != self.state:
            self.state = state
            self.update()

    def paintEvent(self, event):
        c = look()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        if not self.isEnabled():
            painter.setOpacity(.4)
        if self.underMouse() and self.isEnabled():
            _hover(painter, QRectF(self.rect()).adjusted(0, 3, 0, -3), px(5), c)
        paint_diamond(painter, QPointF(self.width()/2, self.height()/2), self.state, c)
        painter.end()


class EaseBox(QComboBox):
    """The ease of the key at the playhead, as the draft's small raised chip (``缓出 ⌄``)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(px(26))
        self.setCursor(Qt.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self.setSizeAdjustPolicy(QComboBox.AdjustToContents)
        self.refresh_theme_palette()

    def sizeHint(self):
        metrics = QFontMetricsF(font_px(self.font(), 12.5*.9, True))
        widest = max([metrics.horizontalAdvance(self.itemText(index)) for index in range(self.count())] or [0])
        return QSize(round(px(9) + widest + px(26)), px(26))

    def minimumSizeHint(self):
        return self.sizeHint()

    def refresh_theme_palette(self):    # the theme manager calls this on a theme change
        c = look()
        self.setStyleSheet(
            f'QComboBox {{ background: {c.raised}; color: {c.tx}; border: 1px solid {c.bd}; border-radius: {px(7)}px;'
            f' padding: 0 {px(6)}px 0 {px(9)}px; font-weight: 700; font-size: {round(12.5*.9)}px; min-width: 0px; min-height: 0px; }}'
            f' QComboBox:hover {{ border-color: {c.g}; }} QComboBox:disabled {{ color: {c.mu}; }}'
            f' QComboBox::drop-down {{ border: none; width: {px(16)}px; }}'
            f' QComboBox::down-arrow {{ image: none; width: 0px; }}')

    def paintEvent(self, event):
        super().paintEvent(event)
        c = look()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        if not self.isEnabled():
            painter.setOpacity(.45)
        size = px(10)
        draw_shape_icon(painter, 'down', self.width()-px(8)-size, (self.height()-size)/2, size, c.tx2, 2.8)
        painter.end()


# ---------------------------------------------------------------- number fields
class CleanSpin(ScrubDoubleSpinBox):
    """A number box that writes 255, not 255.0 (the draft's fields); drag sideways, double click to type."""

    def textFromValue(self, value):
        text = f'{value:.{self.decimals()}f}'
        if '.' in text:
            text = text.rstrip('0').rstrip('.')
        return '0' if text in ('-0', '') else text


class _FieldLabel(QWidget):
    """The label part of a number field: dragging it sideways scrubs the value, as dragging the number does."""

    def __init__(self, field):
        super().__init__(field)
        self.field = field
        self.setCursor(Qt.SizeHorCursor)

    def mousePressEvent(self, event):
        spin = self.field.spin
        if event.button() == Qt.LeftButton and spin.isEnabled() and hasattr(spin, '_begin_scrub_pointer'):
            spin._begin_scrub_pointer(event.globalPosition().toPoint())
        event.accept()

    def mouseMoveEvent(self, event):
        spin = self.field.spin
        if hasattr(spin, '_move_scrub_pointer'):
            spin._move_scrub_pointer(event.globalPosition().toPoint(), event.modifiers())
        event.accept()

    def mouseReleaseEvent(self, event):
        spin = self.field.spin
        if event.button() == Qt.LeftButton and hasattr(spin, '_end_scrub_pointer'):
            spin._end_scrub_pointer()
        event.accept()

    def mouseDoubleClickEvent(self, event):
        spin = self.field.spin
        spin.setFocus(Qt.MouseFocusReason)
        spin.selectAll()
        if hasattr(spin, '_set_typing'):
            spin._set_typing(True)


def bare_spin_qss(c, height, size=12.5*.9):
    """A frameless, transparent number box (the value part of a field). The window's sheet gives every
    spin box and line edit ``min-height: 32px; padding: 0 8px`` (and a panel's sheet a least width); all are undone here, for the box and
    for the line edit inside it, or the number is pushed out of a small field."""
    return (f'QDoubleSpinBox, QSpinBox {{ background: transparent; border: none; padding: 0px; margin: 0px;'
            f' min-height: 0px; max-height: {height}px; min-width: 0px;'
            f' color: {c.tx}; font-family: {MONO}; font-size: {round(size)}px; font-weight: 600;'
            f' selection-background-color: {c.sel_edge}; }}'
            f' QDoubleSpinBox:disabled, QSpinBox:disabled {{ color: {c.mu}; }}'
            f' QDoubleSpinBox::up-button, QDoubleSpinBox::down-button, QSpinBox::up-button, QSpinBox::down-button'
            f' {{ width: 0px; height: 0px; border: none; }}'
            f' QLineEdit {{ background: transparent; border: none; padding: 0px; margin: 0px; min-height: 0px;'
            f' color: {c.tx}; selection-background-color: {c.sel_edge}; }}')


class NumberField(QWidget):
    """The draft's ``.nf``: one rounded box, ``label | value unit``; its edge tells the keyframe state
    (``set_state``: none / anim: keyed, not here / on: a key here)."""

    def __init__(self, parent, label, spin, unit='', *, value_width=34, expanding=False):
        super().__init__(parent)
        self.spin, self.unit, self.state, self.label = spin, unit, 'none', ''
        self.value_px = px(value_width)     # the number's least width (the window's sheet may not touch it)
        self.label_part = _FieldLabel(self)
        spin.setParent(self)
        spin.installEventFilter(self)       # the number stays inside the field (see eventFilter)
        spin.setButtonSymbols(spin.ButtonSymbols.NoButtons)
        spin.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        spin.setFrame(False)
        spin.setFixedHeight(px(28))
        spin.setMinimumWidth(px(value_width))
        if not expanding:
            spin.setFixedWidth(px(value_width))
        self.setFixedHeight(px(30))
        self.setSizePolicy(QSizePolicy.Expanding if expanding else QSizePolicy.Fixed, QSizePolicy.Fixed)
        bind_text(self, as_label(label), property='labelText')
        self.refresh_theme_palette()

    def setLabelText(self, text):
        self.label = text
        self.updateGeometry()
        self._lay()
        self.update()

    def text(self):
        return self.label

    def label_width(self):
        if not self.label:
            return px(6)
        metrics = QFontMetricsF(font_px(self.font(), 12.5*.9, True))
        return round(px(9) + metrics.horizontalAdvance(self.label) + px(7))

    def unit_width(self):
        if not self.unit:
            return px(5)
        metrics = QFontMetricsF(font_px(self.font(), 11.5*.9, mono=True))
        return round(metrics.horizontalAdvance(self.unit) + px(11))

    def sizeHint(self):
        return QSize(self.label_width() + self.value_px + px(3) + self.unit_width(), px(30))

    def minimumSizeHint(self):
        return self.sizeHint()

    def _spin_rect(self):
        left = self.label_width()
        width = max(self.value_px, self.width() - left - self.unit_width() - px(3))
        return QRect(left + px(3), (self.height() - px(28)) // 2, width, px(28))

    def _lay(self):
        if not hasattr(self, 'label_part'):
            return
        self.label_part.setGeometry(0, 0, self.label_width(), self.height())
        self.spin.setGeometry(self._spin_rect())

    def eventFilter(self, watched, event):
        # The box is not in a layout; polishing it with a style sheet resizes it to its own size hint
        # (80 px), which pushed the right-aligned number past the field's edge. Put it back each time.
        if watched is self.spin and event.type() in (QEvent.Resize, QEvent.Move) and hasattr(self, 'label_part'):
            wanted = self._spin_rect()
            if self.spin.geometry() != wanted:
                self.spin.setGeometry(wanted)
        return False

    def resizeEvent(self, event):
        self._lay()
        super().resizeEvent(event)

    def showEvent(self, event):
        self._lay()
        super().showEvent(event)

    def set_state(self, state):
        if state != self.state:
            self.state = state
            self.update()

    def refresh_theme_palette(self):    # the theme manager calls this on a theme change
        self.spin.setStyleSheet(bare_spin_qss(look(), px(28)))
        self.update()

    def paintEvent(self, event):
        c = look()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        if not self.isEnabled():
            painter.setOpacity(.5)
        box = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        radius = px(8)
        outline = QPainterPath()
        outline.addRoundedRect(box, radius, radius)
        if self.state == 'on':
            painter.setPen(QPen(_alpha(c.key, .2), 3))
            painter.setBrush(Qt.NoBrush)
            painter.drawRoundedRect(box.adjusted(-.5, -.5, .5, .5), radius+1, radius+1)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(c.input))
        painter.drawPath(outline)
        left = self.label_width()
        if self.label:
            painter.save()
            painter.setClipPath(outline)
            painter.setBrush(QColor(c.label))
            painter.drawRect(QRectF(box.left(), box.top(), left - box.left(), box.height()))
            painter.restore()
            painter.setPen(QPen(QColor(c.bd), 1))
            painter.drawLine(QPointF(left - .5, box.top()), QPointF(left - .5, box.bottom()))
            painter.setFont(font_px(self.font(), 12.5*.9, True))
            painter.setPen(QColor(c.mu))
            painter.drawText(QRectF(px(9), 0, left - px(9), self.height()), Qt.AlignVCenter | Qt.AlignLeft, self.label)
        if self.unit:
            painter.setFont(font_px(self.font(), 11.5*.9, mono=True))
            painter.setPen(QColor(c.mu))
            painter.drawText(QRectF(self.width() - self.unit_width(), 0, self.unit_width() - px(8), self.height()),
                             Qt.AlignVCenter | Qt.AlignRight, self.unit)
        edge = {'on': c.key, 'anim': c.key_edge}.get(self.state, c.bd)
        painter.setPen(QPen(QColor(edge), 1))
        painter.setBrush(Qt.NoBrush)
        painter.drawPath(outline)
        painter.end()


# ---------------------------------------------------------------- buttons
class IconButton(QAbstractButton):
    """A small square button with one of this card's icons; ``eye``: on shows the eye, off a dim crossed eye."""

    def __init__(self, parent, icon, tip, *, size=26, checkable=False, eye=False):
        super().__init__(parent)
        self.icon_name, self.eye = icon, eye
        self.setCheckable(checkable or eye)
        self.setCursor(Qt.PointingHandCursor)
        self.setAttribute(Qt.WA_Hover)
        self.setFixedSize(px(size), px(size))
        bind_text(self, tip, property='toolTip')

    def set_icon(self, icon):
        if icon != self.icon_name:
            self.icon_name = icon
            self.update()

    def paintEvent(self, event):
        c = look()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        if not self.isEnabled():
            painter.setOpacity(.4)
        lit = self.isCheckable() and self.isChecked() and not self.eye
        if lit:
            painter.setPen(QPen(QColor(c.sel_edge), 1))
            painter.setBrush(QColor(c.selected))
            painter.drawRoundedRect(QRectF(self.rect()).adjusted(.5, .5, -.5, -.5), px(7), px(7))
        elif (self.underMouse() and self.isEnabled()) or self.isDown():
            _hover(painter, QRectF(self.rect()), px(7), c)
        name, ink = self.icon_name, (c.gh if lit else c.tx2)
        if self.eye:
            name, ink = ('eye', c.tx2) if self.isChecked() else ('eyeoff', c.key_dim)
        size = min(self.width(), self.height())*.6
        draw_shape_icon(painter, name, (self.width()-size)/2, (self.height()-size)/2, size, ink)
        painter.end()


class PillButton(QAbstractButton):
    """The draft's round ``+`` after the shape tags (``.schips .plus``)."""

    def __init__(self, parent, icon, tip):
        super().__init__(parent)
        self.icon_name = icon
        self.setCursor(Qt.PointingHandCursor)
        self.setAttribute(Qt.WA_Hover)
        self.setFixedSize(px(30), px(30))
        bind_text(self, tip, property='toolTip')

    def paintEvent(self, event):
        c = look()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        if not self.isEnabled():
            painter.setOpacity(.45)
        box = QRectF(self.rect()).adjusted(.5, .5, -.5, -.5)
        painter.setPen(QPen(QColor(c.g if (self.underMouse() and self.isEnabled()) or self.isDown() else c.chip_edge), 1))
        painter.setBrush(QColor(c.raised))
        painter.drawEllipse(box)
        size = px(13)
        draw_shape_icon(painter, self.icon_name, (self.width()-size)/2, (self.height()-size)/2, size, c.tx2, 2.4)
        painter.end()


class PageTab(QAbstractButton):
    """One page of the card on the segmented track (``.tabs3 span``): a solid icon, the name, and for
    动画 a count of the values that move (``.dotc``)."""

    def __init__(self, parent, text, icon):
        super().__init__(parent)
        self.icon_name, self.count = icon, 0
        bind_text(self, text)
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setAttribute(Qt.WA_Hover)
        self.setFixedHeight(31)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def set_count(self, count):
        if count != self.count:
            self.count = count
            self.update()

    def sizeHint(self):
        metrics = QFontMetricsF(font_px(self.font(), 13, True))
        return QSize(round(px(15)+px(6)+metrics.horizontalAdvance(self.text())+px(30)), 31)

    def minimumSizeHint(self):
        return QSize(px(60), 31)

    def paintEvent(self, event):
        c = look()
        on = self.isChecked()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        box = QRectF(self.rect()).adjusted(.5, .5, -.5, -.5)
        if on:
            painter.setPen(QPen(QColor(c.sel_edge), 1))
            painter.setBrush(QColor(c.selected))
            painter.drawRoundedRect(box, px(8), px(8))
        elif self.underMouse():
            _hover(painter, box, px(8), c)
        ink = c.gh if on else c.tx2
        font = font_px(self.font(), 13, True)
        words = QFontMetricsF(font).horizontalAdvance(self.text())
        icon, gap = 15, 7
        badge_font = font_px(self.font(), 11*.9, True)
        badge = str(self.count) if self.count else ''
        badge_w = max(px(18), QFontMetricsF(badge_font).horizontalAdvance(badge)+px(10)) if badge else 0.
        total = icon + gap + words + (gap + badge_w if badge else 0)
        x = (self.width() - total)/2
        draw_shape_icon(painter, self.icon_name, x, (self.height()-icon)/2, icon, ink, filled=True)
        painter.setFont(font)
        painter.setPen(QColor(ink))
        painter.drawText(QRectF(x+icon+gap, 0, words+2, self.height()), Qt.AlignVCenter | Qt.AlignLeft, self.text())
        if badge:
            spot = QRectF(x+icon+gap+words+gap, (self.height()-px(18))/2, badge_w, px(18))
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(c.badge))
            painter.drawRoundedRect(spot, spot.height()/2, spot.height()/2)
            painter.setFont(badge_font)
            painter.setPen(QColor(c.badge_ink))
            painter.drawText(spot, Qt.AlignCenter, badge)
        painter.end()


class PageTrack(QWidget):
    """The track the page tabs sit on (``.tabs3``)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.row = QHBoxLayout(self)
        self.row.setContentsMargins(px(3), px(3), px(3), px(3))
        self.row.setSpacing(px(3))

    def paintEvent(self, event):
        c = look()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(c.input))
        painter.drawRoundedRect(QRectF(self.rect()), 10, 10)
        painter.end()


class FoldBar(QAbstractButton):
    """A part of a page that can fold (``.adv``): a chevron, its name, a muted note at the right."""

    def __init__(self, parent, text, note=''):
        super().__init__(parent)
        self.note = ''
        bind_text(self, text)
        if note:
            bind_text(self, note, property='noteText')
        self.setCheckable(True)
        self.setChecked(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setAttribute(Qt.WA_Hover)
        self.setFixedHeight(px(34))
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def setNoteText(self, note):
        self.note = note
        self.update()

    def paintEvent(self, event):
        c = look()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        box = QRectF(self.rect())
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(c.raised))
        painter.drawRoundedRect(box, px(9), px(9))
        if self.underMouse():
            _hover(painter, box, px(9), c)
        size = px(12)
        draw_shape_icon(painter, 'down' if self.isChecked() else 'right', px(10), (self.height()-size)/2, size, c.tx2, 2.6)
        painter.setFont(font_px(self.font(), 12.5*.9, True))
        painter.setPen(QColor(c.tx))
        painter.drawText(QRectF(px(10)+size+px(8), 0, self.width(), self.height()), Qt.AlignVCenter | Qt.AlignLeft, self.text())
        if self.note:
            painter.setFont(font_px(self.font(), 12*.9))
            painter.setPen(QColor(c.mu))
            painter.drawText(QRectF(0, 0, self.width()-px(10), self.height()), Qt.AlignVCenter | Qt.AlignRight, self.note)
        painter.end()


class GhostButton(QAbstractButton):
    """The draft's ``.btn.sm.ghost``: an outlined small button with an icon (or a keyframe diamond, ``diamond``)
    before its words; a checkable one is lit when on (闭合)."""

    def __init__(self, parent, text, icon=None, *, diamond=False, checkable=False):
        super().__init__(parent)
        self.icon_name, self.diamond, self.state = icon, diamond, 'none'
        bind_text(self, text)
        self.setCheckable(checkable)
        self.setCursor(Qt.PointingHandCursor)
        self.setAttribute(Qt.WA_Hover)
        self.setFixedHeight(px(28))
        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)

    def set_state(self, state):
        """The diamond's state (none / anim / on)."""
        if state != self.state:
            self.state = state
            self.update()

    def sizeHint(self):
        metrics = QFontMetricsF(font_px(self.font(), 12.5*.9, True))
        lead = px(14)+px(6) if (self.icon_name or self.diamond) else 0
        return QSize(round(px(10)+lead+metrics.horizontalAdvance(self.text())+px(11)), px(28))

    def minimumSizeHint(self):
        return self.sizeHint()

    def paintEvent(self, event):
        c = look()
        on = self.isCheckable() and self.isChecked()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        if not self.isEnabled():
            painter.setOpacity(.4)
        box = QRectF(self.rect()).adjusted(.5, .5, -.5, -.5)
        hot = self.underMouse() and self.isEnabled()
        painter.setPen(QPen(QColor(c.sel_edge if on else (c.g if hot else c.bd2)), 1))
        painter.setBrush(QColor(c.selected) if on else Qt.NoBrush)
        painter.drawRoundedRect(box, px(8), px(8))
        if self.isDown() and not on:
            _hover(painter, box, px(8), c)
        ink = c.gh if on else c.tx
        x = px(10)
        if self.diamond:
            paint_diamond(painter, QPointF(x+px(7), self.height()/2), self.state, c, .9)
            x += px(14)+px(6)
        elif self.icon_name:
            size = px(14)
            draw_shape_icon(painter, self.icon_name, x, (self.height()-size)/2, size, ink, 2.)
            x += size+px(6)
        painter.setFont(font_px(self.font(), 12.5*.9, True))
        painter.setPen(QColor(ink))
        painter.drawText(QRectF(x, 0, self.width()-x, self.height()), Qt.AlignVCenter | Qt.AlignLeft, self.text())
        painter.end()


class SwatchButton(QAbstractButton):
    """A colour chip (``.sw``); an empty chip with a red slash when its part (fill or stroke) is off."""

    def __init__(self, parent, tip):
        super().__init__(parent)
        self.colour, self.lit = '#ffffff', True
        self.setCursor(Qt.PointingHandCursor)
        self.setAttribute(Qt.WA_Hover)
        self.setFixedSize(px(26), px(26))
        bind_text(self, tip, property='toolTip')

    def set_colour(self, colour, lit):
        if (colour, lit) != (self.colour, self.lit):
            self.colour, self.lit = colour, lit
            self.update()

    def paintEvent(self, event):
        c = look()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        if not self.isEnabled():
            painter.setOpacity(.45)
        box = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        radius = px(7)
        painter.setPen(QPen(QColor(0, 0, 0, 120), 1))
        painter.setBrush(QColor(self.colour) if self.lit else QColor(c.none))
        painter.drawRoundedRect(box, radius, radius)
        if not self.lit:
            painter.save()
            clip = QPainterPath()
            clip.addRoundedRect(box, radius, radius)
            painter.setClipPath(clip)
            painter.setPen(QPen(QColor(c.danger), max(2., box.width()*.09)))
            painter.drawLine(box.bottomLeft(), box.topRight())
            painter.restore()
        hot = self.underMouse() and self.isEnabled()
        painter.setPen(QPen(QColor(c.g) if hot else QColor(255, 255, 255, 72), 1.5))
        painter.setBrush(Qt.NoBrush)
        painter.drawRoundedRect(box.adjusted(.75, .75, -.75, -.75), radius-1, radius-1)
        painter.end()


class Toggle(QAbstractButton):
    """The draft's ``.switch`` (46 × 26, scaled with ``scale``): sage track and knob when on."""

    def __init__(self, parent=None, *, scale=1.):
        super().__init__(parent)
        self.scale = scale
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedSize(px(46*scale), px(26*scale))

    def paintEvent(self, event):
        c = look()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        if not self.isEnabled():
            painter.setOpacity(.45)
        on = self.isChecked()
        track = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        painter.setPen(QPen(QColor(c.switch_ring if on else c.bd2), 1.5))
        painter.setBrush(QColor(c.switch_on if on else c.raised))
        painter.drawRoundedRect(track, track.height()/2, track.height()/2)
        inset = px(3*self.scale)
        knob = track.height() - 2*inset
        x = track.right()-inset-knob if on else track.left()+inset
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(c.switch_knob if on else c.mu))
        painter.drawEllipse(QRectF(x, track.top()+inset, knob, knob))
        painter.end()


class ThinSlider(QSlider):
    """The popover's ``.sl .bar``: a 4 px line, the part up to the value in the accent, a round knob."""

    def __init__(self, parent=None):
        super().__init__(Qt.Horizontal, parent)
        self.setFixedHeight(px(26))
        self.setCursor(Qt.PointingHandCursor)

    def _ends(self):
        return px(8), self.width()-px(8)

    def _x(self, value):
        left, right = self._ends()
        return left + (right-left)*(value-self.minimum())/max(1, self.maximum()-self.minimum())

    def _follow(self, x):
        left, right = self._ends()
        share = min(1., max(0., (x-left)/max(1., right-left)))
        self.setValue(round(self.minimum() + share*(self.maximum()-self.minimum())))

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.setSliderDown(True)
            self._follow(event.position().x())
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self.isSliderDown():
            self._follow(event.position().x())
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and self.isSliderDown():
            self.setSliderDown(False)
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def paintEvent(self, event):
        c = look()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        if not self.isEnabled():
            painter.setOpacity(.45)
        y = self.height()/2
        left, right = self._ends()
        here = self._x(self.value())
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(c.bd2))
        painter.drawRoundedRect(QRectF(left, y-2, right-left, 4), 2, 2)
        painter.setBrush(QColor(c.g))
        painter.drawRoundedRect(QRectF(left, y-2, max(0., here-left), 4), 2, 2)
        knob = px(16)
        painter.setBrush(QColor(0, 0, 0, 60))
        painter.drawEllipse(QRectF(here-knob/2, y-knob/2+1, knob, knob))
        painter.setBrush(QColor(c.knob))
        painter.drawEllipse(QRectF(here-knob/2, y-knob/2, knob, knob))
        painter.end()


class Choice(QWidget):
    """A row of painted choices, one chosen; ``chosen(value)``.

    ``style='tiles'``: the popover's ``.lt`` (equal tiles that fill the row, the chosen one with a 2 px accent
    edge); ``style='seg'``: small segments on one track (``.icseg``), ``expanding``: sharing the row.
    """

    chosen = Signal(object)

    def __init__(self, parent, choices, draw, *, style='tiles', width=34, height=28, expanding=False):
        super().__init__(parent)
        self.style_name, self.tint = style, None
        row = QHBoxLayout(self)
        margin = px(2) if style == 'seg' else 0
        row.setContentsMargins(margin, margin, margin, margin)
        row.setSpacing(px(2) if style == 'seg' else px(5))
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        self.buttons = {}
        for value, tip in choices:
            button = _ChoiceButton(self, value, draw, style, width, height, expanding)
            bind_text(button, tip, property='toolTip')
            self.group.addButton(button)
            self.buttons[value] = button
            row.addWidget(button, 1 if style == 'tiles' or expanding else 0)
            button.clicked.connect(lambda _on=False, value=value: self.chosen.emit(value))
        self.setSizePolicy(QSizePolicy.Expanding if style == 'tiles' or expanding else QSizePolicy.Fixed, QSizePolicy.Fixed)

    def set_tint(self, colour):
        """The line-type glyphs are drawn in the stroke's own colour (as in the draft)."""
        if colour != self.tint:
            self.tint = colour
            for button in self.buttons.values():
                button.update()

    def set_value(self, value):
        for key, button in self.buttons.items():
            if button.isChecked() != (key == value):
                blocked = button.blockSignals(True)
                if key == value:
                    button.setChecked(True)
                else:
                    self.group.setExclusive(False)
                    button.setChecked(False)
                    self.group.setExclusive(True)
                button.blockSignals(blocked)
                button.update()

    def paintEvent(self, event):
        if self.style_name != 'seg':
            return
        c = look()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(QPen(QColor(c.bd), 1))
        painter.setBrush(QColor(c.input))
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(.5, .5, -.5, -.5), px(8), px(8))
        painter.end()


class _ChoiceButton(QAbstractButton):
    def __init__(self, parent, value, draw, style, width, height, expanding=False):
        super().__init__(parent)
        self.value, self.draw, self.style_name = value, draw, style
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setAttribute(Qt.WA_Hover)
        if style == 'seg' and expanding:
            self.setFixedHeight(height)
            self.setMinimumWidth(24)
            self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        elif style == 'seg':
            self.setFixedSize(px(width), px(26))
        else:
            self.setFixedHeight(px(height))
            self.setMinimumWidth(px(width))
            self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def paintEvent(self, event):
        c = look()
        on = self.isChecked()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        if not self.isEnabled():
            painter.setOpacity(.4)
        if self.style_name == 'seg':
            box = QRectF(self.rect()).adjusted(.5, .5, -.5, -.5)
            if on:
                painter.setPen(QPen(QColor(c.sel_edge), 1))
                painter.setBrush(QColor(c.selected))
                painter.drawRoundedRect(box, px(6), px(6))
            elif self.underMouse():
                _hover(painter, box, px(6), c)
        else:
            box = QRectF(self.rect()).adjusted(1, 1, -1, -1)
            painter.setPen(QPen(QColor(c.g if on else (c.bd2 if self.underMouse() else c.bd)), 2 if on else 1))
            painter.setBrush(QColor(c.selected if on else c.input))
            painter.drawRoundedRect(box, px(7), px(7))
        parent = self.parentWidget()
        tint = parent.tint if isinstance(parent, Choice) else None
        self.draw(painter, box, self.value, QColor(tint) if tint else QColor(c.gh if on else c.tx2))
        painter.end()


class StyleRow(QWidget):
    """A row of the 样式 page (``.row``); lit (``set_lit``) while its popover is open."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.lit = False
        self.line = QHBoxLayout(self)
        self.line.setContentsMargins(px(5), 0, px(5), 0)
        self.line.setSpacing(px(7))
        self.setFixedHeight(px(38))

    def set_lit(self, lit):
        if lit != self.lit:
            self.lit = lit
            self.update()

    def paintEvent(self, event):
        if not self.lit:
            return
        c = look()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(QPen(QColor(c.sel_edge), 1))
        painter.setBrush(QColor(c.selected))
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(.5, .5, -.5, -.5), px(9), px(9))
        painter.end()


class Text(QWidget):
    """A painted line of text in one of the draft's roles: ``sec`` (a section title), ``lab`` (a row label),
    ``note`` (muted), ``small`` (muted, smaller), ``head`` (the small bold header of 自己打关键帧)."""

    ROLES = {'sec': (13.5, True, 'tx'), 'lab': (13, True, 'tx2'), 'note': (12, False, 'mu'), 'small': (11, False, 'mu'),
             'head': (12, True, 'tx2'), 'mono': (11.5, False, 'mu')}

    def __init__(self, text='', role='lab', *, width=None, align=Qt.AlignLeft, parent=None):
        super().__init__(parent)
        self.role, self.align, self.label = role, align, ''
        if width:
            self.setFixedWidth(px(width))
        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        if text:
            bind_text(self, as_label(text))

    def text(self):
        return self.label

    def setText(self, text):
        if text != self.label:
            self.label = text
            self.updateGeometry()
            self.update()

    def _font(self):
        size, bold, _ink = self.ROLES[self.role]
        return font_px(self.font(), size*.9, bold, mono=self.role == 'mono')

    def sizeHint(self):
        metrics = QFontMetricsF(self._font())
        return QSize(round(metrics.horizontalAdvance(self.label)+3), round(metrics.height()+px(4)))

    def minimumSizeHint(self):
        return self.sizeHint()

    def paintEvent(self, event):
        c = look()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.TextAntialiasing)
        if not self.isEnabled():
            painter.setOpacity(.5)
        painter.setFont(self._font())
        painter.setPen(QColor(getattr(c, self.ROLES[self.role][2])))
        painter.drawText(QRectF(self.rect()), Qt.AlignVCenter | self.align, self.label)
        painter.end()


# ---------------------------------------------------------------- glyphs for the choices
def draw_dash(painter, box, value, ink):
    pen = QPen(ink, 3)
    pen.setCapStyle(Qt.RoundCap if value == 'dot' else Qt.FlatCap)
    if value == 'dash':
        pen.setDashPattern([2.4, 1.6])
    elif value == 'dot':
        pen.setDashPattern([.01, 2.])
    painter.setPen(pen)
    y = box.center().y()
    width = min(box.width()-px(18), px(40))
    painter.drawLine(QPointF(box.center().x()-width/2, y), QPointF(box.center().x()+width/2, y))


def draw_cap(painter, box, value, ink):
    pen = QPen(ink, px(6))
    pen.setCapStyle(dict(butt=Qt.FlatCap, round=Qt.RoundCap, square=Qt.SquareCap)[value])
    painter.setPen(pen)
    y, middle = box.center().y(), box.center().x()
    inset = px(3) if value == 'butt' else px(6)
    painter.drawLine(QPointF(middle-px(9)+inset/2, y), QPointF(middle+px(9)-inset/2, y))


def draw_join(painter, box, value, ink):
    pen = QPen(ink, px(3.5))
    pen.setJoinStyle(dict(miter=Qt.MiterJoin, round=Qt.RoundJoin, bevel=Qt.BevelJoin)[value])
    pen.setCapStyle(Qt.RoundCap if value == 'round' else Qt.FlatCap)
    painter.setPen(pen)
    middle = box.center()
    shape = QPainterPath(QPointF(middle.x()-px(7), middle.y()+px(5)))
    shape.lineTo(middle.x(), middle.y()-px(5))
    shape.lineTo(middle.x()+px(7), middle.y()+px(5))
    painter.setBrush(Qt.NoBrush)
    painter.drawPath(shape)


def draw_words(painter, box, value, ink):
    painter.setPen(ink)
    painter.setFont(font_px(painter.font(), 12.5*.9, True))
    painter.drawText(box, Qt.AlignCenter, tr(dict(nonzero='非零', evenodd='奇偶', simultaneous='同时', individual='逐个').get(value, value)))
