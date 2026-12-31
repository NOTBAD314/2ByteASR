"""The painted pieces of draft C (2026-12-08): buttons, chips, tabs, stops, sliders, switches.

The draft was drawn with exact sizes, corner radii and colours; ordinary styled widgets came out
visibly different (user, 2026-12-08: 「跟草稿的差距也太大了」). So each piece here is painted from the
draft's own numbers. Sizes are the draft's pixels times ``S`` (the draft's panel is 500 px wide, the
real one is narrower); colours come from the active theme, so the cream / green theme gives the
draft's own colours and every other theme keeps the same relations between them.
"""
from __future__ import annotations

from PySide6.QtCore import QByteArray, QEvent, QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QFontMetricsF, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (QAbstractButton, QHBoxLayout, QLabel, QSizePolicy, QSlider, QSpinBox, QWidget)

S = .9
MONO = 'Cascadia Mono, Consolas, Microsoft YaHei UI'


def px(value, scale=S):
    """A length of the draft, in this panel's pixels."""
    return max(1, round(value*scale))


# ---------------------------------------------------------------- colours
class Pal:
    """The draft's colour roles, taken from a theme."""

    def __init__(self, theme):
        from ..design.ui_theme import blend_hex as mix
        light = theme.is_light
        self.light = light
        self.card = theme.surface_elevated if not light else theme.surface
        self.white = theme.surface_elevated if light else mix(theme.surface_elevated, theme.text, .07)
        self.mute = mix(self.card, theme.text, .07) if light else mix(self.card, '#000000', .34)
        self.tone = mix(mix(self.card, theme.accent_soft, .34), theme.text, .035) if light else mix(self.card, theme.text, .09)
        self.tone_lip = mix(self.tone, theme.border_strong, .55)
        self.groove = mix(self.card, theme.text, .13)
        self.bd, self.bd2 = theme.border, theme.border_strong
        self.tx, self.tx2, self.tx3 = theme.text, theme.text_secondary, theme.text_muted
        self.g, self.g_hover, self.gd, self.gs = theme.accent, theme.accent_hover, theme.accent_text, theme.accent_soft
        self.g_edge = theme.accent_pressed
        self.gs_edge = mix(theme.accent_soft, theme.accent, .34)
        self.gs_wash = mix(self.white, theme.accent_soft, .5)
        self.on_g = theme.text_on_accent
        self.good = theme.success
        self.good_text = mix(theme.success, theme.text, .25) if light else theme.success
        self.good_soft = mix(self.card, theme.success, .18)
        self.y, self.ys = theme.warning, theme.warning_soft
        self.y_edge = mix(theme.warning_soft, theme.warning, .42)
        self.y_text = mix(theme.warning, theme.text, .45) if light else mix(theme.warning, theme.text, .55)
        self.b = '#4E7798' if light else '#6aa9ff'
        self.bs = mix(self.card, self.b, .16)
        self.b_edge = mix(self.card, self.b, .42)
        self.b_text = '#2f556f' if light else '#a9ccff'
        self.r = theme.danger
        self.dark = '#30332F' if light else mix(theme.app_background, '#000000', .25)


_PALS = {}


def pal(theme=None):
    if theme is None:
        from ..design.studio_theme import _active_theme
        theme = _active_theme(None)
    found = _PALS.get(theme.key)
    if found is None:
        found = _PALS[theme.key] = Pal(theme)
    return found


class DarkPal:
    """The pieces that sit on the picture itself (the top bar, the strip): the same in every theme."""
    bar = QColor(26, 28, 26, 219)
    text, dim = '#dcd9d2', '#f1eee8'
    white, ink = '#ffffff', '#1f211e'


# ---------------------------------------------------------------- icons (the draft's own)
_F = 'fill="{c}" stroke="none"'
ICONS = {
    'target': '<circle cx="12" cy="12" r="6"/><path d="M12 2v5M12 17v5M2 12h5M17 12h5"/>',
    'eye': '<path d="M2.5 12S6 5.8 12 5.8 21.5 12 21.5 12 18 18.2 12 18.2 2.5 12 2.5 12z"/><circle cx="12" cy="12" r="2.7"/>',
    'eyeoff': '<path d="M4 4l16 16"/><path d="M9.5 6.2A9.5 9.5 0 0 1 12 5.8c6 0 9.5 6.2 9.5 6.2a16 16 0 0 1-3 3.6M6.3 7.7A15.5 15.5 0 0 0 2.5 12S6 18.2 12 18.2a9 9 0 0 0 3.3-.6"/>',
    'trash': '<path d="M5 7h14M10 7V4.8h4V7M7 7l.9 12.2h8.2L17 7"/>',
    'undo': '<path d="M9 14L4 9l5-5"/><path d="M4 9h10a6 6 0 0 1 0 12h-3"/>',
    'check': '<path d="M5 12.5l4.5 4.5L19 7.5"/>',
    'plus': '<path d="M12 5v14M5 12h14"/>',
    'pause': f'<rect x="6" y="5" width="4.2" height="14" rx="1" {_F}/><rect x="13.8" y="5" width="4.2" height="14" rx="1" {_F}/>',
    'play': f'<path d="M7 5v14l12-7z" {_F}/>',
    'tb': f'<path d="M17 5.5v13L6 12z" {_F}/>',
    'tf': f'<path d="M7 5.5v13l11-6.5z" {_F}/>',
    'down': '<path d="M6 9l6 6 6-6"/>',
    'up': '<path d="M6 15l6-6 6 6"/>',
    'right': '<path d="M9 6l6 6-6 6"/>',
    'left': '<path d="M15 6l-6 6 6 6"/>',
    'ai': f'<path d="M4 9V6a2 2 0 0 1 2-2h3M15 4h3a2 2 0 0 1 2 2v3M20 15v3a2 2 0 0 1-2 2h-3M9 20H6a2 2 0 0 1-2-2v-3"/><path d="M12 7.8l1.3 2.9 2.9 1.3-2.9 1.3L12 16.2l-1.3-2.9L7.8 12l2.9-1.3z" {_F}/>',
    'rect': '<rect x="4.5" y="6" width="15" height="12" rx="1.5"/>',
    'ellipse': '<ellipse cx="12" cy="12" rx="8" ry="6"/>',
    'pen': '<path d="M4 20l1.2-4.6L15.8 4.800a2 2 0 0 1 2.8 0l.6.6a2 2 0 0 1 0 2.8L8.600 18.800z"/><path d="M13.5 7l3.5 3.5"/>',
    'pipette': '<path d="M16.5 3.5a2.1 2.1 0 0 1 3 3L17 9l-3-3z"/><path d="M13 8l-8 8v3h3l8-8"/>',
    'refresh': '<path d="M20 11a8 8 0 0 0-14.3-4.3L4 8.5"/><path d="M4 4v4.5h4.5"/><path d="M4 13a8 8 0 0 0 14.3 4.3L20 15.5"/><path d="M20 20v-4.5h-4.5"/>',
    'search': '<circle cx="11" cy="11" r="6"/><path d="M20 20l-4.5-4.5"/>',
    'spin': '<path d="M12 3a9 9 0 1 0 9 9"/>',
    'mosaic': '<rect x="4" y="4" width="16" height="16" rx="2"/><path d="M4 9.3h16M4 14.6h16M9.3 4v16M14.6 4v16"/>',
    'cutout': '<path d="M12 3.5l8.5 4.6L12 12.7 3.5 8.1z"/><path d="M3.5 12.4l8.5 4.6 8.5-4.6"/><path d="M3.5 16.4l8.5 4.6 8.5-4.6"/>',
    'cpu': '<rect x="6" y="6" width="12" height="12" rx="2"/><path d="M9.5 3v3M14.5 3v3M9.5 18v3M14.5 18v3M3 9.5h3M3 14.5h3M18 9.5h3M18 14.5h3"/>',
    'sliders': '<path d="M5 7h8M17 7h2M5 17h2M11 17h8M15 4.5v5M9 14.5v5"/>',
    'snow': '<path d="M12 3v18M4.2 7.5l15.6 9M19.8 7.500l-15.600 9M9.500 4.500L12 7l2.500-2.500M9.500 19.500L12 17l2.500 2.500"/>',
    'download': '<path d="M12 4v11M7.5 11l4.5 4.5 4.5-4.5M5 19.5h14"/>',
    'key': '<path d="M12 4l6.500 8-6.500 8-6.500-8z"/>',
    'edge': '<path d="M12 4a8 8 0 0 0 0 16"/><path d="M12 4a8 8 0 0 1 0 16" stroke-dasharray="2.200 3.200"/>',
    'scope': f'<rect x="3.500" y="5.500" width="17" height="13" rx="2.200"/><circle cx="12" cy="12" r="3.200" {_F}/>',
    # what a mask is used for, on the picture's panel
    'blur': '<path d="M12 3.600s6 6.500 6 10.700a6 6 0 0 1-12 0c0-4.200 6-10.700 6-10.700z"/><path d="M9.300 14.300a2.800 2.800 0 0 0 2.200 2.700"/>',
    'grade': f'<circle cx="12" cy="12" r="8"/><path d="M12 4a8 8 0 0 1 0 16z" {_F}/>',
    'cover': f'<rect x="4" y="7.500" width="16" height="9" rx="2" {_F}/>',
    'palette': f'<path d="M12 4a8 8 0 1 0 0 16c1.500 0 1.900-1 1.500-2-.6-1.300.1-2.500 1.600-2.500h2.200A2.700 2.700 0 0 0 20 12.800C20 7.700 16.400 4 12 4z"/><circle cx="8" cy="11" r="1.200" {_F}/><circle cx="11" cy="7.800" r="1.200" {_F}/><circle cx="15.200" cy="9" r="1.200" {_F}/>',
    'behind': f'<path d="M5 8V5.500h14V8M12 5.500V11"/><circle cx="12" cy="14" r="2.500" {_F}/><path d="M6.500 20.500a5.500 5.500 0 0 1 11 0z" {_F}/>',
    'clock': '<circle cx="12" cy="12" r="8.200"/><path d="M12 7.500V12l3.200 2"/>',
}
_ICON_CACHE = {}


def icon_pixmap(name, size, colour, ratio=1., width=1.9):
    """One of the draft's stroke icons, ``size`` logical pixels, in ``colour``."""
    colour = QColor(colour).name(QColor.HexArgb if QColor(colour).alpha() < 255 else QColor.HexRgb)
    key = (name, round(size*ratio), colour, width)
    found = _ICON_CACHE.get(key)
    if found is None:
        from PySide6.QtSvg import QSvgRenderer
        tint = QColor(colour)
        rgb, alpha = tint.name(QColor.HexRgb), tint.alphaF()
        body = ICONS[name].replace('{c}', rgb)
        svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="{rgb}" opacity="{alpha:.3f}" '
               f'stroke-width="{width}" stroke-linecap="round" stroke-linejoin="round">{body}</svg>')
        found = QPixmap(round(size*ratio), round(size*ratio))
        found.fill(Qt.transparent)
        painter = QPainter(found)
        painter.setRenderHint(QPainter.Antialiasing)
        QSvgRenderer(QByteArray(svg.encode('utf8'))).render(painter, QRectF(0, 0, found.width(), found.height()))
        painter.end()
        found.setDevicePixelRatio(ratio)
        if len(_ICON_CACHE) > 600:
            _ICON_CACHE.clear()
        _ICON_CACHE[key] = found
    return found


def draw_icon(painter, name, left, top, size, colour, width=1.9):
    ratio = painter.device().devicePixelRatioF() if painter.device() is not None else 1.
    painter.drawPixmap(QPointF(left, top), icon_pixmap(name, size, colour, max(1., ratio), width))


def font_px(widget_font, pixels, bold=False, mono=False):
    font = QFont(widget_font)
    if mono:
        font.setFamilies([name.strip() for name in MONO.split(',')])
    font.setPixelSize(max(9, round(pixels)))
    font.setBold(bold)
    return font


def rounded(rect, radius, corners='all'):
    """A rounded rectangle; ``corners`` 'left' / 'right' leaves the other side square (joined buttons)."""
    path = QPainterPath()
    if corners == 'all':
        path.addRoundedRect(rect, radius, radius)
        return path
    path.setFillRule(Qt.WindingFill)
    path.addRoundedRect(rect, radius, radius)
    half = QRectF(rect)
    if corners == 'left':
        half.setLeft(rect.center().x())
    else:
        half.setRight(rect.center().x())
    path.addRect(half)
    return path.simplified()


# ---------------------------------------------------------------- buttons
class Btn(QAbstractButton):
    """The draft's ``.btn``: one line, an icon before or after the words.

    ``kind``: plain (card with an edge) · pri · soft · warn · ghost · dash · dark · white · bare.
    A checkable button shows ``on_kind`` while it is checked.
    """

    KINDS = ('plain', 'pri', 'soft', 'warn', 'ghost', 'dash', 'dark', 'white', 'bare', 'pill', 'ondark', 'tone')

    def __init__(self, parent=None, text='', kind='plain', *, height=34, size=13.5, radius=9, icon=None, icon_after=None,
                 icon_size=None, bold=None, pad=13, on_kind='pri', corners='all', scale=S, align=Qt.AlignCenter,
                 icon_colour=None, icon_width=1.9, gap=6, fixed_width=None, divider=False, dot=None):
        super().__init__(parent)
        self.divider, self.dot, self.compact = divider, dot, False
        self.kind, self.on_kind, self.corners, self.scale = kind, on_kind, corners, scale
        self.h, self.text_px, self.radius, self.pad, self.gap = height, size, radius, pad, gap
        self.icon_name, self.icon_after = icon, icon_after
        self.icon_size = icon_size or round(size*1.2)
        self.icon_colour, self.icon_width = icon_colour, icon_width
        self.bold, self.align = bold, align
        self.hot = False                           # the picture's dock highlights the button under the pointer
        self.fixed_width = fixed_width
        self.setText(text)
        self.setCursor(Qt.PointingHandCursor)
        self.setAttribute(Qt.WA_Hover)
        self.setFocusPolicy(Qt.TabFocus)
        self.setSizePolicy(QSizePolicy.Minimum, QSizePolicy.Fixed)
        self.setFixedHeight(px(height, scale))
        if fixed_width is not None:
            self.setFixedWidth(px(fixed_width, scale))

    def p(self, value):
        return px(value, self.scale)

    def _is_bold(self, kind):
        return self.bold if self.bold is not None else kind in ('pri', 'soft', 'warn', 'dark', 'white')

    def _font(self, kind=None):
        return font_px(self.font(), self.text_px*self.scale, self._is_bold(kind or self._shown_kind()))

    def _shown_kind(self):
        return self.on_kind if self.isCheckable() and self.isChecked() else self.kind

    def set_compact(self, compact):
        """Icon only (a narrow picture); the words come back when there is room."""
        if compact != self.compact:
            self.compact = compact
            self.updateGeometry()
            self.update()

    def words(self):
        return '' if self.compact and self.icon_name else self.text()

    def sizeHint(self):
        width = 2*self.p(self.pad)
        text = self.words()
        if self.dot:
            width += self.p(9) + self.p(self.gap)
        if text:
            width += QFontMetricsF(font_px(self.font(), self.text_px*self.scale, True)).horizontalAdvance(text)
        icons = [name for name in (self.icon_name, self.icon_after) if name]
        width += len(icons)*self.p(self.icon_size) + (len(icons) if text else max(0, len(icons)-1))*self.p(self.gap)
        return QSize(round(width)+2, self.p(self.h))

    def minimumSizeHint(self):
        return self.sizeHint()

    def setText(self, text):
        super().setText(text)
        self.updateGeometry()
        self.update()

    def set_icon(self, name):
        if name != self.icon_name:
            self.icon_name = name
            self.updateGeometry()
            self.update()

    def set_kind(self, kind):
        if kind != self.kind:
            self.kind = kind
            self.update()

    def colours(self, kind, c):
        """background, edge, ink for ``kind``."""
        if kind == 'pri':
            return c.g, c.g_edge, c.on_g
        if kind == 'soft':
            return c.gs, c.gs_edge, c.gd
        if kind == 'warn':
            return c.ys, c.y_edge, c.y_text
        if kind == 'ghost':
            return None, None, c.tx2
        if kind == 'bare':
            return None, None, c.tx2
        if kind == 'dash':
            return c.gs_wash, c.gs_edge, c.gd
        if kind == 'dark':
            return DarkPal.bar, None, DarkPal.dim
        if kind == 'ondark':
            return None, None, DarkPal.text
        if kind == 'white':
            return DarkPal.white, None, DarkPal.ink
        if kind == 'pill':
            return c.white, c.bd2, c.tx
        if kind == 'tone':                                      # a raised piece of the card itself, no frame
            return c.tone, None, c.tx
        return c.white, c.bd2, c.tx

    def paintEvent(self, event):
        c = pal()
        kind = self._shown_kind()
        ground, edge, ink = self.colours(kind, c)
        painter = QPainter(self)
        painter.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        if not self.isEnabled():
            painter.setOpacity(.42)
        box = QRectF(self.rect()).adjusted(.5, .5, -.5, -.5)
        shape = rounded(box, self.p(self.radius), self.corners)
        hover = (self.underMouse() or self.hot) and self.isEnabled()
        if ground is not None:
            fill = QColor(ground)
            if hover:
                if kind == 'pri':
                    fill = QColor(c.g_hover)
                elif kind == 'dark':
                    fill = QColor(58, 62, 58, 235)
                elif kind == 'white':
                    fill = QColor('#ece8e0')
                else:
                    fill = fill.darker(104) if c.light else fill.lighter(112)
            if self.isDown():
                fill = fill.darker(108)
            painter.fillPath(shape, fill)
            if kind == 'tone' and not self.isDown():            # its lower lip, between the round corners
                round_by = self.p(self.radius)*.7
                painter.setPen(QPen(QColor(c.tone_lip), 1.2, Qt.SolidLine, Qt.RoundCap))
                painter.drawLine(QPointF(box.left()+(0 if self.corners == 'right' else round_by), box.bottom()-.5),
                                 QPointF(box.right()-(0 if self.corners == 'left' else round_by), box.bottom()-.5))
            if kind == 'pri':                                   # the draft's inner highlight
                painter.save()
                painter.setClipPath(shape)
                painter.setPen(QPen(QColor(255, 255, 255, 46), 1))
                painter.drawLine(box.topLeft()+QPointF(self.p(self.radius)/2, 1), box.topRight()+QPointF(-self.p(self.radius)/2, 1))
                painter.restore()
        elif hover:
            painter.fillPath(shape, QColor(255, 255, 255, 34) if (not c.light or kind == 'ondark') else QColor(0, 0, 0, 16))
        if self.divider:                                        # the ▾ part of a split button
            painter.setPen(QPen(QColor(c.tone_lip) if kind == 'tone' else QColor(255, 255, 255, 77), 1))
            inset = self.height()/4 if kind == 'tone' else 1
            painter.drawLine(QPointF(.5, inset), QPointF(.5, self.height()-inset))
        if edge is not None:
            pen = QPen(QColor(c.g if (hover and kind in ('plain', 'pill')) else edge), 1.5 if kind == 'dash' else 1)
            if kind == 'dash':
                pen.setStyle(Qt.CustomDashLine)
                pen.setDashPattern([4, 3])
            painter.setPen(pen)
            painter.setBrush(Qt.NoBrush)
            painter.drawPath(shape)
        if self.hasFocus() and self.focusPolicy() != Qt.NoFocus and kind not in ('dark', 'white'):
            painter.setPen(QPen(QColor(c.g), 1))
            painter.drawPath(shape)
        # ---- the words and the icons, as one centred run
        font = self._font(kind)
        painter.setFont(font)
        metrics = QFontMetricsF(font)
        text = self.words()
        size, gap = self.p(self.icon_size), self.p(self.gap)
        pieces = [('dot', self.dot)] if self.dot else []
        if self.icon_name:
            pieces.append(('icon', self.icon_name))
        if text:
            pieces.append(('text', text))
        if self.icon_after:
            pieces.append(('icon', self.icon_after))
        widths = [size if what == 'icon' else self.p(9) if what == 'dot' else metrics.horizontalAdvance(value)
                  for what, value in pieces]
        total = sum(widths) + gap*max(0, len(pieces)-1)
        room = box.width() - 2*self.p(self.pad)
        if total > room and text:                               # never spill: the words give way
            index = next(i for i, (what, _value) in enumerate(pieces) if what == 'text')
            widths[index] = max(8., widths[index] - (total-room))
            pieces[index] = ('text', metrics.elidedText(text, Qt.ElideRight, int(widths[index])))
            total = sum(widths) + gap*max(0, len(pieces)-1)
        if self.align & Qt.AlignLeft:
            x = box.left() + self.p(self.pad)
        else:
            x = box.left() + (box.width()-total)/2
        tint = QColor(self.icon_colour) if self.icon_colour else QColor(ink)
        for (what, value), width in zip(pieces, widths):
            if what == 'icon':
                draw_icon(painter, value, x, box.center().y()-size/2+.5, size, tint, self.icon_width)
            elif what == 'dot':
                painter.setPen(Qt.NoPen)
                painter.setBrush(QColor(value))
                painter.drawEllipse(QRectF(x, box.center().y()-width/2, width, width))
            else:
                painter.setPen(QColor(ink))
                painter.drawText(QRectF(x, box.top(), width+2, box.height()), Qt.AlignVCenter | Qt.AlignLeft, value)
            x += width + gap
        painter.end()


class Chip(QLabel):
    """The draft's ``.chip``: a small rounded label. ``tone``: plain · g · good · y · b."""

    def __init__(self, parent=None, text='', tone='plain', *, dot=False, icon=None, bold=False, mono=False, scale=S):
        super().__init__(text, parent)
        self.tone_name, self.dot, self.icon_name, self.bold, self.mono, self.scale = tone, dot, icon, bold, mono, scale
        self.short = None                                      # fewer words to paint; text() keeps all of them
        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)

    def set_short(self, words):
        if words != self.short:
            self.short = words
            self.updateGeometry()
            self.update()

    def shown(self):
        return self.short or self.text()

    def set_tone(self, tone, dot=None):
        if dot is not None:
            self.dot = dot
        if tone != self.tone_name:
            self.tone_name = tone
        self.updateGeometry()
        self.update()

    def setText(self, text):
        super().setText(text)
        self.updateGeometry()
        self.update()

    def _font(self):
        return font_px(self.font(), 12*self.scale, self.bold, self.mono)

    def sizeHint(self):
        width = QFontMetricsF(self._font()).horizontalAdvance(self.shown()) + 2*px(9, self.scale)
        if self.dot:
            width += px(8, self.scale) + px(5, self.scale)
        if self.icon_name:
            width += px(13, self.scale) + px(5, self.scale)
        return QSize(round(width)+1, px(24, self.scale))

    def minimumSizeHint(self):
        return self.sizeHint()

    def paintEvent(self, event):
        c = pal()
        ground, ink, mark = {'g': (c.gs, c.gd, c.g), 'use': (c.gs, c.gd, c.g), 'good': (c.good_soft, c.good_text, c.good),
                             'y': (c.ys, c.y_text, c.y), 'wait': (c.ys, c.y_text, c.y),
                             'b': (c.bs, c.b_text, c.b)}.get(self.tone_name, (c.mute, c.tx2, c.tx3))
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        box = QRectF(self.rect())
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(ground))
        painter.drawRoundedRect(box, box.height()/2, box.height()/2)
        x = px(9, self.scale)
        if self.dot:
            size = px(8, self.scale)
            painter.setBrush(QColor(mark))
            painter.drawEllipse(QRectF(x, box.center().y()-size/2, size, size))
            x += size + px(5, self.scale)
        if self.icon_name:
            size = px(13, self.scale)
            draw_icon(painter, self.icon_name, x, box.center().y()-size/2, size, ink)
            x += size + px(5, self.scale)
        painter.setFont(self._font())
        painter.setPen(QColor(ink))
        painter.drawText(QRectF(x, 0, box.width()-x, box.height()), Qt.AlignVCenter | Qt.AlignLeft, self.shown())
        painter.end()


class TabBtn(QAbstractButton):
    """One of the three page tabs: an icon, the page's name, and a few small words after ' · '."""

    def __init__(self, parent, text, icon):
        super().__init__(parent)
        self.icon_name = icon
        self.setText(text)
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setAttribute(Qt.WA_Hover)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setFixedHeight(px(38))
        self.setMinimumWidth(px(60))

    def setText(self, text):
        super().setText(text)
        self.update()

    def paintEvent(self, event):
        c = pal()
        on = self.isChecked()
        painter = QPainter(self)
        painter.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        box = QRectF(self.rect()).adjusted(.5, .5, -.5, -1.5)
        if on:
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(0, 0, 0, 30 if c.light else 70))
            painter.drawRoundedRect(box.translated(0, 1), px(9), px(9))
            painter.setBrush(QColor(c.white))
            painter.drawRoundedRect(box, px(9), px(9))
        elif self.underMouse():
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(255, 255, 255, 18) if not c.light else QColor(0, 0, 0, 10))
            painter.drawRoundedRect(box, px(9), px(9))
        name, _, small = self.text().partition(' · ')
        font = font_px(self.font(), 14.5*S, on)
        tiny = font_px(self.font(), 11.5*S)
        size, gap = px(18), px(6)
        widths = [size, QFontMetricsF(font).horizontalAdvance(name)] + ([QFontMetricsF(tiny).horizontalAdvance(small)] if small else [])
        total = sum(widths) + gap*(len(widths)-1)
        if total > box.width() - 6 and small:
            small, widths = '', widths[:2]
            total = sum(widths) + gap
        x = box.left() + (box.width()-total)/2
        ink = c.gd if on else c.tx2
        draw_icon(painter, self.icon_name, x, box.center().y()-size/2+.5, size, ink)
        x += size + gap
        painter.setFont(font)
        painter.setPen(QColor(ink))
        painter.drawText(QRectF(x, box.top(), widths[1]+2, box.height()), Qt.AlignVCenter | Qt.AlignLeft, name)
        if small:
            x += widths[1] + gap
            painter.setFont(tiny)
            painter.setPen(QColor(c.tx3))
            painter.drawText(QRectF(x, box.top()+1, widths[2]+2, box.height()), Qt.AlignVCenter | Qt.AlignLeft, small)
        painter.end()


class TabTrack(QWidget):
    """The rounded track the three tabs sit in."""

    def __init__(self, parent):
        super().__init__(parent)
        row = QHBoxLayout(self)
        row.setContentsMargins(px(3), px(3), px(3), px(3))
        row.setSpacing(px(3))

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(pal().mute))
        painter.drawRoundedRect(QRectF(self.rect()), px(11), px(11))
        painter.end()


class Stops(QWidget):
    """Three stops on a line with a name and a few words under each (the draft's ``.stops``)."""

    changed = Signal(int)

    def __init__(self, parent, names, hints):
        super().__init__(parent)
        self.names, self.hints, self.index = list(names), list(hints), 1
        self.setFixedHeight(px(58))
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setCursor(Qt.PointingHandCursor)

    def set_index(self, index):
        index = max(0, min(len(self.names)-1, int(index)))
        if index != self.index:
            self.index = index
            self.update()

    def _line(self):
        inset = px(10) + px(17)/2
        return inset, self.width() - inset

    def _x(self, index):
        left, right = self._line()
        return left + (right-left)*index/max(1, len(self.names)-1)

    class _Stop:
        """One stop, for whoever wants to read or press it like a button."""

        def __init__(self, owner, index):
            self.owner, self.index = owner, index

        def text(self):
            return self.owner.names[self.index]

        def click(self):
            self.owner.choose(self.index)

    @property
    def buttons(self):
        return [self._Stop(self, index) for index in range(len(self.names))]

    def choose(self, index):
        if index != self.index and self.isEnabled():
            self.index = index
            self.update()
            self.changed.emit(index)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.choose(min(range(len(self.names)), key=lambda index: abs(self._x(index)-event.position().x())))

    def paintEvent(self, event):
        c = pal()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        if not self.isEnabled():
            painter.setOpacity(.45)
        left, right = self._line()
        knob = px(17)
        middle = px(3) + knob/2
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(c.groove))
        painter.drawRoundedRect(QRectF(left-knob/2, middle-px(5)/2, right-left+knob, px(5)), px(3), px(3))
        bold, plain = font_px(self.font(), 13*S, True), font_px(self.font(), 13*S)
        last = len(self.names)-1
        for index, (name, hint) in enumerate(zip(self.names, self.hints)):
            x, on = self._x(index), index == self.index
            if on:
                painter.setPen(Qt.NoPen)
                painter.setBrush(QColor(c.gs))
                painter.drawEllipse(QPointF(x, middle), knob/2+px(4), knob/2+px(4))
                painter.setBrush(QColor(c.g))
                painter.drawEllipse(QPointF(x, middle), knob/2, knob/2)
            else:
                painter.setPen(QPen(QColor(c.bd2), 2))
                painter.setBrush(QColor(c.white))
                painter.drawEllipse(QPointF(x, middle), knob/2-1, knob/2-1)
            top = px(27)
            for row, (text, font, ink) in enumerate(((name, bold, c.gd if on else c.tx), (hint, plain, c.tx2))):
                painter.setFont(font)
                painter.setPen(QColor(ink))
                width = QFontMetricsF(font).horizontalAdvance(text) + 2
                at = x-knob/2 if index == 0 else x+knob/2-width if index == last else x-width/2
                painter.drawText(QRectF(at, top + row*px(16), width, px(16)), Qt.AlignVCenter | Qt.AlignLeft, text)
        painter.end()


class LineSlider(QSlider):
    """The draft's slider: a thin track, the part before the knob coloured, a white knob with a
    coloured edge. ``mid`` sliders (zero in the middle) show a tick there and no coloured part."""

    def __init__(self, parent=None, mid=False):
        super().__init__(Qt.Horizontal, parent)
        self.mid = mid
        self.setFixedHeight(px(26))
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.StrongFocus)

    def wheelEvent(self, event):
        event.ignore()                                         # the page scrolls; values never change by accident

    def _span(self):
        knob = px(17)
        return knob/2 + 1, self.width() - knob/2 - 1

    def _value_at(self, x):
        left, right = self._span()
        share = max(0., min(1., (x-left)/max(1., right-left)))
        return round(self.minimum() + share*(self.maximum()-self.minimum()))

    def mousePressEvent(self, event):
        if event.button() != Qt.LeftButton:
            return
        self.setSliderDown(True)
        self.setValue(self._value_at(event.position().x()))

    def mouseMoveEvent(self, event):
        if self.isSliderDown():
            self.setValue(self._value_at(event.position().x()))

    def mouseReleaseEvent(self, event):
        if self.isSliderDown():
            self.setSliderDown(False)

    def paintEvent(self, event):
        c = pal()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        if not self.isEnabled():
            painter.setOpacity(.45)
        left, right = self._span()
        y, knob = self.height()/2, px(17)
        share = (self.value()-self.minimum())/max(1, self.maximum()-self.minimum())
        x = left + share*(right-left)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(c.groove))
        painter.drawRoundedRect(QRectF(left-knob/2+1, y-px(5)/2, right-left+knob-2, px(5)), px(3), px(3))
        if self.mid:
            painter.setPen(QPen(QColor(c.bd2), 1))
            painter.drawLine(QPointF((left+right)/2, y-px(6)), QPointF((left+right)/2, y+px(6)))
        elif x > left:
            painter.setBrush(QColor(c.g))
            painter.drawRoundedRect(QRectF(left-knob/2+1, y-px(5)/2, x-left+knob/2-1, px(5)), px(3), px(3))
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(0, 0, 0, 40))
        painter.drawEllipse(QPointF(x, y+1), knob/2, knob/2)
        painter.setPen(QPen(QColor(c.g), 2))
        painter.setBrush(QColor('#ffffff' if c.light else c.tx))
        painter.drawEllipse(QPointF(x, y), knob/2-1, knob/2-1)
        painter.end()


def value_box_qss(c):
    """A spin box as the draft's value box: an edge, rounded, the number centred, no arrows."""
    return (f'QSpinBox, QDoubleSpinBox {{ border: 1px solid {c.bd}; border-radius: {px(7)}px; background: {c.white}; color: {c.tx}; '
            f'padding: 0 2px; font-family: "Cascadia Mono", "Consolas", "Microsoft YaHei UI"; font-size: {px(12.5)}px; '
            f'min-height: {px(26)-2}px; max-height: {px(26)-2}px; }}'
            f'QSpinBox:focus, QDoubleSpinBox:focus {{ border-color: {c.g}; }}'
            f'QSpinBox:disabled, QDoubleSpinBox:disabled {{ color: {c.tx3}; }}'
            'QSpinBox::up-button, QSpinBox::down-button, QDoubleSpinBox::up-button, QDoubleSpinBox::down-button '
            '{ width: 0; height: 0; border: none; }')


class ValueBox(QSpinBox):
    def __init__(self, parent=None, width=54):
        super().__init__(parent)
        self.setAlignment(Qt.AlignCenter)
        self.setButtonSymbols(QSpinBox.NoButtons)
        self.setFixedSize(px(width), px(26))
        self.setStyleSheet(value_box_qss(pal()))

    def wheelEvent(self, event):
        event.ignore()


class TimeBox(ValueBox):
    """Milliseconds, shown and typed as 00:02.4."""

    def __init__(self, parent=None):
        super().__init__(parent, 76)
        self.setSingleStep(100)

    def textFromValue(self, value):
        value = max(0, int(value))
        hours, rest = divmod(value, 3600000)
        text = f'{rest//60000:02d}:{rest%60000/1000:04.1f}'
        return f'{hours}:{text}' if hours else text

    def valueFromText(self, text):
        try:
            total = 0.
            for part in str(text).strip().split(':'):
                total = total*60 + float(part or 0)
            return int(round(total*1000))
        except ValueError:
            return self.value()

    def validate(self, text, pos):
        from PySide6.QtGui import QValidator
        return (QValidator.Acceptable if all(ch in '0123456789:. ' for ch in text) else QValidator.Invalid), text, pos


class Switch(QAbstractButton):
    """The draft's switch with its words after it."""

    def __init__(self, parent=None, text='', *, size=13.5):
        super().__init__(parent)
        self.text_px = size
        self.setText(text)
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)

    def sizeHint(self):
        width = px(38)
        if self.text():
            width += px(10) + QFontMetricsF(font_px(self.font(), self.text_px*S)).horizontalAdvance(self.text()) + 2
        return QSize(round(width), px(24))

    def minimumSizeHint(self):
        return self.sizeHint()

    def paintEvent(self, event):
        c = pal()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        if not self.isEnabled():
            painter.setOpacity(.45)
        track = QRectF(0, (self.height()-px(22))/2, px(38), px(22))
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(c.g) if self.isChecked() else QColor(c.bd2))
        painter.drawRoundedRect(track, track.height()/2, track.height()/2)
        knob = px(18)
        x = track.right()-px(2)-knob if self.isChecked() else track.left()+px(2)
        painter.setBrush(QColor(0, 0, 0, 50))
        painter.drawEllipse(QRectF(x, track.top()+px(2)+1, knob, knob))
        painter.setBrush(QColor('#ffffff'))
        painter.drawEllipse(QRectF(x, track.top()+px(2), knob, knob))
        if self.text():
            painter.setFont(font_px(self.font(), self.text_px*S))
            painter.setPen(QColor(c.tx))
            painter.drawText(QRectF(track.right()+px(10), 0, self.width(), self.height()), Qt.AlignVCenter | Qt.AlignLeft, self.text())
        painter.end()


class SliderRow(QWidget):
    """The draft's ``.sl``: name · slider · value box, on one line."""

    def __init__(self, parent, text, slider, box, name_width=84):
        super().__init__(parent)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(px(10))
        self.caption = QLabel(text, self)
        self.caption.setFixedWidth(px(name_width))
        self.caption.setStyleSheet(f'color: {pal().tx2}; font-size: {px(13.5)}px; background: transparent;')
        row.addWidget(self.caption)
        row.addWidget(slider, 1)
        row.addWidget(box)
        self.slider, self.box = slider, box
        self.setFixedHeight(px(32))


class SpinSliderRow(SliderRow):
    """A ``SliderRow`` bound to an existing spin box of the page (the 绿幕抠像 values): the slider
    previews through the spin box's own signals, ``on_commit`` runs when it is let go."""

    def __init__(self, parent, text, spin, on_commit, name_width=84, box_width=62):
        slider = LineSlider(None)
        slider.setRange(int(spin.minimum()), int(spin.maximum()))
        slider.setAccessibleName(text)
        spin.setAlignment(Qt.AlignCenter)
        spin.setButtonSymbols(QSpinBox.NoButtons)
        spin.setFixedSize(px(box_width), px(26))
        spin.setStyleSheet(value_box_qss(pal()))
        super().__init__(parent, text, slider, spin, name_width)
        self.spin, self.on_commit = spin, on_commit
        slider.setValue(int(round(spin.value())))
        spin.valueChanged.connect(self._from_spin)
        slider.valueChanged.connect(self._from_slider)
        slider.sliderReleased.connect(on_commit)
        spin.installEventFilter(self)
        slider.setEnabled(spin.isEnabled())

    def eventFilter(self, watched, event):
        if event.type() == QEvent.EnabledChange:
            self.slider.setEnabled(watched.isEnabled())
        return False

    def sync(self):
        self._from_spin(self.spin.value())

    def _from_spin(self, value):
        self.slider.blockSignals(True)
        self.slider.setValue(int(round(value)))
        self.slider.blockSignals(False)
        self.slider.update()

    def _from_slider(self, value):
        if int(round(self.spin.value())) != value:
            self.spin.setValue(float(value))
        if not self.slider.isSliderDown():
            self.on_commit()


class Banner(QWidget):
    """The draft's ``.sline``: one line that says what is being waited for. ``tone``: y · b."""

    def __init__(self, parent=None, tone='y'):
        super().__init__(parent)
        self.tone, self.lead, self.rest, self.share = tone, '', '', None
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setFixedHeight(px(40))

    def set_words(self, lead, rest='', tone=None, share=None):
        value = (lead, rest, tone or self.tone, share)
        if value != (self.lead, self.rest, self.tone, self.share):
            self.lead, self.rest, self.tone, self.share = value
        self.update()                                         # the spinner turns

    def text(self):
        return self.lead + self.rest

    def paintEvent(self, event):
        from time import monotonic
        c = pal()
        ground, edge, ink, mark = ((c.bs, c.b_edge, c.b_text, c.b) if self.tone == 'b' else (c.ys, c.y_edge, c.y_text, c.y))
        painter = QPainter(self)
        painter.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        box = QRectF(self.rect()).adjusted(.5, .5, -.5, -.5)
        painter.setPen(QPen(QColor(edge), 1))
        painter.setBrush(QColor(ground))
        painter.drawRoundedRect(box, px(10), px(10))
        size = px(18)
        x = box.left() + px(12)
        painter.save()
        painter.translate(x+size/2, box.center().y())
        painter.rotate((monotonic()*300) % 360)
        draw_icon(painter, 'spin', -size/2, -size/2, size, ink, 2.2)
        painter.restore()
        x += size + px(9)
        right = box.right() - px(12)
        if self.share is not None:
            bar = QRectF(right-px(96), box.center().y()-px(4), px(96), px(8))
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(edge))
            painter.drawRoundedRect(bar, px(4), px(4))
            painter.setBrush(QColor(mark))
            painter.drawRoundedRect(QRectF(bar.left(), bar.top(), bar.width()*max(.04, min(1., self.share)), bar.height()), px(4), px(4))
            right = bar.left() - px(9)
        bold, plain = font_px(self.font(), 13.5*S, True), font_px(self.font(), 13.5*S)
        painter.setPen(QColor(ink))
        painter.setFont(bold)
        lead_width = min(right-x, QFontMetricsF(bold).horizontalAdvance(self.lead))
        painter.drawText(QRectF(x, box.top(), lead_width+2, box.height()), Qt.AlignVCenter | Qt.AlignLeft,
                         QFontMetricsF(bold).elidedText(self.lead, Qt.ElideRight, int(right-x)))
        x += lead_width + 2
        if self.rest and right-x > 20:
            painter.setFont(plain)
            painter.drawText(QRectF(x, box.top(), right-x, box.height()), Qt.AlignVCenter | Qt.AlignLeft,
                             QFontMetricsF(plain).elidedText(self.rest, Qt.ElideRight, int(right-x)))
        painter.end()


def paint_ring(painter, rect, tone, percent, c, *, font, stroke, turn=0.):
    """The draft's ring: how far (a number), still looking (a lens, blue) or done (a tick)."""
    circle = QRectF(rect).adjusted(stroke/2+1, stroke/2+1, -stroke/2-1, -stroke/2-1)
    painter.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
    painter.setBrush(Qt.NoBrush)
    if tone == 'done':
        painter.setBrush(QColor(c.good_soft))
        painter.setPen(QPen(QColor(c.good), stroke))
        painter.drawEllipse(circle)
        size = rect.width()*.44
        draw_icon(painter, 'check', rect.center().x()-size/2, rect.center().y()-size/2, size, c.good_text, 2.6)
        return
    blue = tone == 'absent'
    painter.setPen(QPen(QColor(c.bs if blue else c.groove), stroke))
    painter.drawEllipse(circle)
    pen = QPen(QColor(c.b if blue else c.good), stroke)
    pen.setCapStyle(Qt.RoundCap)
    painter.setPen(pen)
    if blue:
        painter.drawArc(circle, int(-turn*200*16) % (360*16), 92*16)
        size = rect.width()*.38
        draw_icon(painter, 'search', rect.center().x()-size/2, rect.center().y()-size/2, size, c.b)
        return
    if percent:
        painter.drawArc(circle, 90*16, -int(percent*3.6*16))
    painter.setFont(font)
    painter.setPen(QColor(c.good_text))
    painter.drawText(QRectF(rect), Qt.AlignCenter, f'{int(percent)}%')


def hatch(painter, rect, back, stripe):
    """The draft's diagonal stripes for "the object is not in view"."""
    painter.save()
    painter.setClipRect(rect, Qt.IntersectClip)
    painter.fillRect(rect, QColor(back))
    painter.setPen(QPen(QColor(stripe), 2.4))
    x = rect.left() - rect.height()
    while x < rect.right() + rect.height():
        painter.drawLine(QPointF(x, rect.bottom()+1), QPointF(x+rect.height()+2, rect.top()-1))
        x += 6
    painter.restore()


def live_fill(rect, c):
    fill = QLinearGradient(rect.left(), 0, rect.right(), 0)
    fill.setColorAt(0, QColor(c.good))
    fill.setColorAt(1, QColor(c.good).lighter(130))
    return QBrush(fill)


class Dot(QWidget):
    """The coloured dot before a mask's name."""

    def __init__(self, parent=None, size=10, colour='#F06597', scale=S):
        super().__init__(parent)
        self.colour = QColor(colour)
        self.setFixedSize(px(size, scale), px(size, scale))

    def set_colour(self, colour):
        colour = QColor(colour)
        if colour != self.colour:
            self.colour = colour
            self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(Qt.NoPen)
        painter.setBrush(self.colour)
        painter.drawEllipse(QRectF(self.rect()))
        painter.end()


class Spinner(QWidget):
    """The draft's waiting mark; it turns each time it is painted (the panel repaints it on a timer)."""

    def __init__(self, parent=None, size=26, tone='y'):
        super().__init__(parent)
        self.tone = tone
        self.setFixedSize(px(size), px(size))

    def paintEvent(self, event):
        from time import monotonic
        c = pal()
        painter = QPainter(self)
        painter.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        painter.translate(self.width()/2, self.height()/2)
        painter.rotate((monotonic()*300) % 360)
        draw_icon(painter, 'spin', -self.width()/2, -self.height()/2, self.width(), c.b if self.tone == 'b' else c.y, 2.2)
        painter.end()


class Skeleton(QWidget):
    """Where a mask's picture will be, while its box is still waiting (the draft's ``.sk``)."""

    def __init__(self, parent=None, width=132, height=88):
        super().__init__(parent)
        self.setFixedSize(px(width), px(height))

    def paintEvent(self, event):
        from time import monotonic
        c = pal()
        painter = QPainter(self)
        painter.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        pen = QPen(QColor(c.y_edge), 1.5)
        pen.setStyle(Qt.CustomDashLine)
        pen.setDashPattern([4, 3])
        painter.setPen(pen)
        painter.setBrush(QColor(c.ys))
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), px(10), px(10))
        size = px(26)
        painter.translate(self.width()/2, self.height()/2)
        painter.rotate((monotonic()*300) % 360)
        draw_icon(painter, 'spin', -size/2, -size/2, size, c.y, 2.2)
        painter.end()


class HintPill(QWidget):
    """The line of help at the bottom of the picture: parts set apart by a faint dot, and the keys
    (Alt, Esc) drawn as keys. Parts that do not fit are left out from the end."""

    KEYS = ('Alt', 'Esc')

    def __init__(self, parent=None, scale=1.):
        super().__init__(parent)
        self.scale, self.words, self.parts = scale, '', []

    def text(self):
        return self.words

    def set_text(self, text):
        if text != self.words:
            self.words = text
            self.parts = [part.strip() for part in text.split(' · ') if part.strip()]
            self.update()

    def _fonts(self):
        return font_px(self.font(), 12.5*self.scale), font_px(self.font(), 11*self.scale)

    def _measure(self, part):
        """(key or None, words, width) of one part."""
        plain, small = self._fonts()
        key = next((name for name in self.KEYS if part.startswith(name)), None)
        words = part[len(key):].strip() if key else part
        width = QFontMetricsF(plain).horizontalAdvance(words)
        if key:
            width += max(px(20, self.scale), QFontMetricsF(small).horizontalAdvance(key) + 2*px(5, self.scale)) + px(5, self.scale)
        return key, words, width

    def fit(self, room):
        """The size for as many parts as fit in ``room``."""
        pad, gap = px(13, self.scale), px(8, self.scale)
        dot = QFontMetricsF(self._fonts()[0]).horizontalAdvance('·')
        shown, width = [], 2*pad
        for part in self.parts:
            extra = self._measure(part)[2] + ((2*gap + dot) if shown else 0)
            if shown and width + extra > room:
                break
            shown.append(part)
            width += extra
        self.shown = shown
        return QSize(int(min(max(width, 2*pad), max(room, 2*pad)))+1, px(28, self.scale))

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        box = QRectF(self.rect())
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(20, 22, 20, 190))
        painter.drawRoundedRect(box, box.height()/2, box.height()/2)
        plain, small = self._fonts()
        pad, gap = px(13, self.scale), px(8, self.scale)
        x = pad
        for index, part in enumerate(getattr(self, 'shown', self.parts)):
            key, words, _width = self._measure(part)
            painter.setFont(plain)
            if index:
                painter.setPen(QColor(255, 255, 255, 128))
                dot = QFontMetricsF(plain).horizontalAdvance('·')
                painter.drawText(QRectF(x+gap, 0, dot+1, box.height()), Qt.AlignCenter, '·')
                x += 2*gap + dot
            if key:
                wide = max(px(20, self.scale), QFontMetricsF(small).horizontalAdvance(key) + 2*px(5, self.scale))
                cap = QRectF(x, (box.height()-px(19, self.scale))/2, wide, px(19, self.scale))
                painter.setPen(QPen(QColor(255, 255, 255, 77), 1))
                painter.setBrush(QColor(255, 255, 255, 36))
                painter.drawRoundedRect(cap.adjusted(.5, .5, -.5, -.5), px(5, self.scale), px(5, self.scale))
                painter.setPen(QColor('#ffffff'))
                painter.setFont(small)
                painter.drawText(cap, Qt.AlignCenter, key)
                x += wide + px(5, self.scale)
                painter.setFont(plain)
            painter.setPen(QColor('#ffffff'))
            painter.drawText(QRectF(x, 0, box.width()-x, box.height()), Qt.AlignVCenter | Qt.AlignLeft, words)
            x += QFontMetricsF(plain).horizontalAdvance(words)
        painter.end()
