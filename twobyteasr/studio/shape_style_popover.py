"""The small window a colour chip of the 形状 card opens (2026-12-10, motion workbench M1, redesign step 1).

The user liked draft 2's clean popover and draft 1's complete set of values (``tmp/motion-m1-drafts``):
so the card shows only a chip, a width and an opacity per part, and everything else about a fill or a
stroke lives here — a palette, opacity (and width) on sliders with their keyframe diamonds, and for a
stroke the line type, dash lengths and offset, caps, joins and the miter limit; for a fill its rule.
It is drawn as the merged draft's ``.cpop`` (``merged.html``): a raised panel with a shadow, a 9-cell
palette, thin sliders, tiles for the choices and one-piece number fields.

M4 (2026-12-11): a part is one colour or a gradient, straight or from the middle out; its colours sit on
the bar the text card has (``text_card_widgets.GradientBar``), the palette and ``+`` change the chosen one.

Nothing here writes on its own: each change goes through the card (``ShapeCard``), as a preview while a
slider is dragged and one undo step when it is let go.
"""
from __future__ import annotations

from PySide6.QtCore import QPoint, QRectF, Qt
from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPen
from PySide6.QtWidgets import QAbstractButton, QGridLayout, QHBoxLayout, QSizePolicy, QVBoxLayout, QWidget

from ..i18n import bind_text, tr
from .mask_draft_kit import font_px, px
from .shape_card_widgets import (Choice, NumberField, Text, ThinSlider, Toggle, as_label, bare_spin_qss, draw_cap, draw_dash, draw_join,
                                 draw_shape_icon, draw_words, look)

PALETTE = ('#ffd25a', '#ffffff', '#1d1b18', '#e8503c', '#f08f78', '#8fb98c', '#7fb2e6', '#b9a3e8')
CAPS = (('butt', '平头：线在端点处切齐'), ('round', '圆头'), ('square', '方头：伸出半个线宽'))
JOINS = (('miter', '尖角'), ('round', '圆角'), ('bevel', '斜角'))
LINES = (('solid', '实线'), ('dash', '虚线'), ('dot', '点线（圆头）'))
RULES = (('nonzero', '非零：按路径方向，反向的里圈是洞'), ('evenodd', '奇偶：重叠处隔一层空一层'))
INKS = (('solid', '一个颜色'), ('linear', '颜色从一头慢慢变到另一头'), ('radial', '颜色从中间往外慢慢变'))
INK_WORDS = dict(solid='纯色', linear='渐变', radial='圆形渐变')
SHADOW = 10                                 # room around the panel for its shadow (logical pixels)


def line_type(dash):
    """solid / dash / dot from a stroke's dash list."""
    values = [value for value in dash or () if value > 0] if dash else []
    if not dash or not values:
        return 'solid'
    return 'dot' if len(dash) >= 2 and dash[0] <= 1. else 'dash'


class _Colour(QAbstractButton):
    """One cell of the palette (``.pal span``); ``+``: the full colour window. The chosen one has a ring."""

    def __init__(self, parent, colour):
        super().__init__(parent)
        self.colour = colour
        self.lit = False
        self.setCursor(Qt.PointingHandCursor)
        self.setAttribute(Qt.WA_Hover)
        self.setFixedHeight(px(20) + 6)
        self.setMinimumWidth(px(18))
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        bind_text(self, '更多颜色…' if colour is None else colour, property='toolTip')

    def paintEvent(self, event):
        c = look()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        box = QRectF(self.rect()).adjusted(3, 3, -3, -3)
        radius = px(5)
        if self.lit:
            painter.setPen(QPen(QColor(c.g), 2))
            painter.setBrush(Qt.NoBrush)
            painter.drawRoundedRect(box.adjusted(-2, -2, 2, 2), radius+2, radius+2)
        painter.setPen(QPen(QColor(c.g) if self.underMouse() and not self.lit else QColor(0, 0, 0, 90), 1))
        painter.setBrush(QColor(self.colour) if self.colour else QColor(c.none))
        painter.drawRoundedRect(box, radius, radius)
        if self.colour is None:
            size = px(12)
            draw_shape_icon(painter, 'plus', box.center().x()-size/2, box.center().y()-size/2, size, c.tx2, 2.6)
        painter.end()


class SliderField(QWidget):
    """``◇ name ——o—— value`` (``.sl``): a keyed value of the popover; the slider covers ``reach`` (the box all)."""

    def __init__(self, parent, name, text, spin, reach, key, preview, commit):
        super().__init__(parent)
        self.name, self.spin, self.key = name, spin, key
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(px(6))
        row.addWidget(key)
        self.caption = Text(text, 'lab', width=30)
        row.addWidget(self.caption)
        self.slider = ThinSlider(self)
        self.slider.setRange(int(reach[0]), int(reach[1]))
        self.slider.setAccessibleName(as_label(text))
        row.addWidget(self.slider, 1)
        spin.setParent(self)
        spin.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        spin.setButtonSymbols(spin.ButtonSymbols.NoButtons)
        spin.setFrame(False)
        spin.setFixedSize(px(50), px(26))
        row.addWidget(spin)
        self.setFixedHeight(px(30))
        self.preview, self.commit = preview, commit
        self.slider.valueChanged.connect(self._slid)
        self.slider.sliderReleased.connect(commit)
        self.refresh_theme_palette()

    def refresh_theme_palette(self):    # the theme manager calls this on a theme change
        self.spin.setStyleSheet(bare_spin_qss(look(), px(26)))
        self.slider.update()

    def show_value(self, value):
        blocked = self.slider.blockSignals(True)
        self.slider.setValue(int(round(min(max(value, self.slider.minimum()), self.slider.maximum()))))
        self.slider.blockSignals(blocked)
        self.slider.update()

    def _slid(self, value):
        self.preview(float(value))
        if not self.slider.isSliderDown():  # a click on the track: one step at once
            self.commit()


def draw_ink(painter, box, value, ink):
    painter.setPen(ink)
    painter.setFont(font_px(painter.font(), 12*.9, True))
    painter.drawText(box, Qt.AlignCenter, as_label(INK_WORDS[value]))


class StylePopover(QWidget):
    """The fill (``section='fill'``) or stroke popover of ``card``."""

    def __init__(self, card, section):
        super().__init__(card.card, Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint | Qt.WindowType.NoDropShadowWindowHint)
        self.card, self.section = card, section
        self.setObjectName(f'video_shape_{section}_popover')
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setFixedWidth(px(268) + 2*SHADOW)
        stack = QVBoxLayout(self)
        stack.setContentsMargins(SHADOW + px(12), SHADOW + px(10), SHADOW + px(12), SHADOW + px(12))
        stack.setSpacing(px(8))
        top = QHBoxLayout()
        top.setSpacing(px(8))
        self.title = Text('填充' if section == 'fill' else '描边', 'sec')
        top.addWidget(self.title)
        top.addStretch(1)
        self.on = Toggle(self, scale=.8)
        self.on.setObjectName(f'video_shape_{section}_popover_on')
        bind_text(self.on, '显示填充' if section == 'fill' else '显示描边', property='toolTip')
        self.on.toggled.connect(lambda on: card.set_style(section, 'on', on))
        top.addWidget(self.on)
        stack.addLayout(top)
        from .text_card_widgets import GradientBar
        self.ink = Choice(self, INKS, draw_ink, width=56)
        self.ink.setObjectName(f'video_shape_{section}_ink')
        self.ink.chosen.connect(self._ink_chosen)
        stack.addWidget(self.ink)
        self.bar = GradientBar(self)
        self.bar.setObjectName(f'video_shape_{section}_stops')
        self.bar.changed.connect(lambda stops, preview: self._gradient(preview, stops=stops))
        self.bar.chosen.connect(lambda _index: self._show_stop())
        stack.addWidget(self.bar)
        colours = QGridLayout()
        colours.setHorizontalSpacing(max(0, px(5) - 6))
        colours.setVerticalSpacing(0)
        self.colours = []
        for index, colour in enumerate((*PALETTE, None)):
            chip = _Colour(self, colour)
            chip.clicked.connect(lambda _on=False, colour=colour: self._colour(colour))
            colours.addWidget(chip, 0, index)
            self.colours.append(chip)
        stack.addLayout(colours)
        self.angle = card.plain_spin(f'video_shape_{section}_angle', -3600, 3600, 0, '', self._angle_finished)
        self.stop_opacity = card.plain_spin(f'video_shape_{section}_stop_opacity', 0, 100, 0, '', self._stop_opacity_finished)
        self.gradient_row = QWidget(self)
        pair = QHBoxLayout(self.gradient_row)
        pair.setContentsMargins(0, 0, 0, 0)
        pair.setSpacing(px(6))
        self.angle_field = NumberField(self.gradient_row, '角度', self.angle, '°', value_width=24, expanding=True)
        stop_field = NumberField(self.gradient_row, '这个颜色', self.stop_opacity, '%', value_width=24, expanding=True)
        bind_text(self.angle_field, '颜色往哪边变：90 是从左到右，180 是从上到下', property='toolTip')
        bind_text(stop_field, '选中的颜色有多实，0 是全透明', property='toolTip')
        pair.addWidget(self.angle_field, 1)
        pair.addWidget(stop_field, 1)
        stack.addWidget(self.gradient_row)
        self.fields = {}
        names = ('fill.opacity',) if section == 'fill' else ('stroke.width', 'stroke.opacity')
        for name in names:
            spin, key = card.value_spin(name, popover=True), card.value_key(name)
            reach = (0, 100) if name.endswith('opacity') else (0, 60)
            field = SliderField(self, name, '透明' if name.endswith('opacity') else '粗细', spin, reach, key,
                                lambda value, name=name: card.value_changed(name, value, True),
                                lambda name=name: card.value_changed(name, None, False))
            self.fields[name] = field
            stack.addWidget(field)
        if section == 'fill':
            self.rule = Choice(self, RULES, draw_words, width=56)
            self.rule.setObjectName('video_shape_rule')
            self.rule.chosen.connect(lambda value: card.set_style('fill', 'rule', value))
            stack.addLayout(self._line('规则', self.rule))
            return
        self.line_type = Choice(self, LINES, draw_dash, width=56)
        self.line_type.setObjectName('video_shape_line_type')
        self.line_type.chosen.connect(self._line_type)
        stack.addLayout(self._line('线型', self.line_type))
        dashes = QHBoxLayout()
        dashes.setSpacing(px(6))
        self.dash_on = card.plain_spin('video_shape_dash_on', 0, 10000, 1, '', self._dash_finished)
        self.dash_off = card.plain_spin('video_shape_dash_off', 0, 10000, 1, '', self._dash_finished)
        bind_text(self.dash_on, '每段虚线多长（像素）', property='toolTip')
        bind_text(self.dash_off, '两段之间空多长（像素）', property='toolTip')
        self.dash_fields = [NumberField(self, '段', self.dash_on, value_width=24, expanding=True),
                            NumberField(self, '隔', self.dash_off, value_width=24, expanding=True)]
        offset = card._number('偏移', card.value_spin('stroke.dash_offset'), '', value_width=24, expanding=True,
                              name='stroke.dash_offset')
        offset.setParent(self)
        self.fields['stroke.dash_offset'] = offset
        for field in (*self.dash_fields, offset):
            dashes.addWidget(field, 1)
        stack.addLayout(dashes)
        self.cap = Choice(self, CAPS, draw_cap, width=56)
        self.cap.setObjectName('video_shape_cap')
        self.cap.chosen.connect(lambda value: card.set_style('stroke', 'cap', value))
        stack.addLayout(self._line('端点', self.cap))
        self.join = Choice(self, JOINS, draw_join, width=56)
        self.join.setObjectName('video_shape_join')
        self.join.chosen.connect(lambda value: card.set_style('stroke', 'join', value))
        stack.addLayout(self._line('拐角', self.join))
        self.miter = card.plain_spin('video_shape_miter', 1, 100, 1, '', lambda: card.set_style('stroke', 'miter', self.miter.value()))
        miter = QHBoxLayout()
        miter.setSpacing(px(8))
        self.miter_field = QWidget(self)
        inside = QHBoxLayout(self.miter_field)
        inside.setContentsMargins(0, 0, 0, 0)
        inside.setSpacing(px(8))
        inside.addWidget(Text('尖角限制', 'lab', width=56))
        inside.addWidget(NumberField(self.miter_field, '×', self.miter, value_width=40))
        miter.addWidget(self.miter_field)
        miter.addStretch(1)
        miter.addWidget(Text('尖角太长时切平', 'small'))
        stack.addLayout(miter)
        # 2026-12-11 (step 2): the 霓虹 look draws a faint wider line under the stroke; 0 takes it away.
        self.glow = card.plain_spin('video_shape_glow', 0, 200, 0, '', lambda: card.set_style('stroke', 'glow', self.glow.value()))
        glow = QHBoxLayout()
        glow.setSpacing(px(8))
        glow.addWidget(Text('光晕', 'lab', width=56))
        glow.addWidget(NumberField(self, '宽', self.glow, 'px', value_width=40))
        glow.addStretch(1)
        glow.addWidget(Text('线条外一圈淡光，0 是没有', 'small'))
        stack.addLayout(glow)

    @staticmethod
    def _line(text, widget):
        row = QHBoxLayout()
        row.setSpacing(px(8))
        row.addWidget(Text(text, 'lab', width=30))
        row.addWidget(widget, 1)
        return row

    def refresh_theme_palette(self):    # painted from the theme: a repaint is enough (no window sheet for this popup)
        self.update()

    def paintEvent(self, event):
        c = look()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        box = QRectF(self.rect()).adjusted(SHADOW, SHADOW, -SHADOW, -SHADOW)
        radius = px(13)
        painter.setPen(Qt.NoPen)
        for step in range(SHADOW, 0, -2):      # a soft shadow, darker below (box-shadow 0 18px 50px)
            shade = QColor(0, 0, 0, round(5 + (SHADOW - step) * 2.2))
            painter.setBrush(shade)
            painter.drawRoundedRect(box.adjusted(-step*.6, -step*.3, step*.6, step*.9), radius + step*.6, radius + step*.6)
        painter.setPen(QPen(QColor(c.bd2), 1))
        painter.setBrush(QColor(c.surface))
        painter.drawRoundedRect(box.adjusted(.5, .5, -.5, -.5), radius, radius)
        painter.end()

    # ---- showing
    def open_under(self, widget):
        self.refresh()
        self.adjustSize()
        point = widget.mapToGlobal(QPoint(0, widget.height()+px(6)))
        screen = QGuiApplication.screenAt(point) or QGuiApplication.primaryScreen()
        room = screen.availableGeometry()
        x = min(max(room.left()+4, point.x()-px(40)-SHADOW), room.right()-self.width()-4)
        y = point.y()-SHADOW if point.y()+self.height() <= room.bottom()-4 else widget.mapToGlobal(QPoint(0, 0)).y()-self.height()-px(6)+SHADOW
        self.move(x, max(room.top()+4, y))
        self.show()
        self.raise_()

    def showEvent(self, event):
        super().showEvent(event)
        self.card.popover_shown(self.section, True)

    def hideEvent(self, event):
        super().hideEvent(event)
        self.card.popover_shown(self.section, False)

    def refresh(self):
        """Follow the chosen shape (the card calls this from its own refresh while the popover shows)."""
        card = self.card
        item = card.item()
        usable = card.usable() and item is not None
        for widget in self.findChildren(QWidget):
            if widget is not self:
                widget.setEnabled(usable)
        if item is None:
            return
        part = item[self.section]
        blocked = self.on.blockSignals(True)
        self.on.setChecked(bool(part['on']))
        self.on.blockSignals(blocked)
        self.on.update()
        self._show_ink(part)
        for field in self.fields.values():
            if isinstance(field, SliderField):
                field.show_value(field.spin.value())
        if self.section == 'fill':
            self.rule.set_value(part['rule'])
            return
        dash = list(part['dash'])
        self.line_type.set_value(line_type(dash))
        self.line_type.set_tint(part['color'] if QColor(part['color']).lightness() > 60 else None)
        for spin, value in ((self.dash_on, dash[0] if dash else 0.), (self.dash_off, dash[1] if len(dash) > 1 else (dash[0] if dash else 0.))):
            if not spin.hasFocus() and abs(spin.value()-value) > 1e-6:
                card.set_quietly(spin, value)
        self.cap.set_value(part['cap'])
        self.join.set_value(part['join'])
        self.miter_field.setEnabled(usable and part['join'] == 'miter')
        if abs(self.miter.value()-part['miter']) > 1e-6:
            card.set_quietly(self.miter, part['miter'])
        if not self.glow.hasFocus() and abs(self.glow.value()-part.get('glow', 0.)) > 1e-6:
            card.set_quietly(self.glow, part.get('glow', 0.))

    def _show_ink(self, part):
        from .shape_operator_widgets import kernel
        gradient = part.get('gradient')
        self.ink.set_value(gradient['type'] if gradient else 'solid')
        if self.ink.isEnabled():
            self.ink.setEnabled(gradient is not None or kernel() is not None)
        if gradient is not None:
            self.bar.show_stops(gradient['stops'])
            if not self.angle.hasFocus() and abs(self.angle.value()-gradient['angle']) > 1e-6:
                self.card.set_quietly(self.angle, gradient['angle'])
        self._show_stop()
        self.angle_field.setVisible(gradient is not None and gradient['type'] == 'linear')
        changed = self.bar.isHidden() == (gradient is not None)
        for widget in (self.bar, self.gradient_row):
            widget.setVisible(gradient is not None)
        if changed:
            self.layout().activate()
            self.adjustSize()

    def _show_stop(self):
        """The palette cell and the opacity of the colour that is chosen."""
        item = self.card.item()
        part = item[self.section] if item else None
        if part is None:
            return
        now = part['color']
        if part.get('gradient'):
            _at, now, opacity = self.bar.stops[self.bar.index]
            if not self.stop_opacity.hasFocus():
                self.card.set_quietly(self.stop_opacity, opacity*100)
        for chip in self.colours:
            chip.lit = bool(chip.colour) and QColor(chip.colour).name() == QColor(now).name()
            chip.update()

    # ---- writing
    def _ink_chosen(self, kind):
        from ..timeline.shape_operators import new_gradient
        item = self.card.item()
        if item is None:
            return
        part = item[self.section]
        gradient = None
        if kind != 'solid':
            gradient = dict(part.get('gradient') or new_gradient(part['color']), type=kind)
            if not part.get('gradient'):
                self.bar.index = 0
        self.card.set_gradient(self.section, gradient)

    def _gradient(self, preview, **fields):
        item = self.card.item()
        gradient = item[self.section].get('gradient') if item else None
        if gradient:
            self.card.set_gradient(self.section, dict(gradient, **fields), preview=preview)

    def _angle_finished(self):
        item = self.card.item()
        gradient = item[self.section].get('gradient') if item else None
        if gradient and abs(gradient['angle']-self.angle.value()) >= .5:      # its box shows whole degrees
            self._gradient(False, angle=self.angle.value())

    def _stop_opacity_finished(self):
        stops = self.bar.value()
        if abs(stops[self.bar.index][2]*100-self.stop_opacity.value()) >= .5:
            stops[self.bar.index][2] = self.stop_opacity.value()/100
            self._gradient(False, stops=stops)

    def _colour(self, colour):
        if colour is None:
            self.hide()
            self.card.pick_colour(self.section)
        else:
            self.card.set_colour(self.section, colour)

    def _line_type(self, kind):
        item = self.card.item()
        if item is None:
            return
        width = max(1., float(item['stroke']['width']))
        if kind == 'solid':
            self.card.set_style('stroke', 'dash', [])
        elif kind == 'dash':
            self.card.set_style('stroke', 'dash', [round(max(4., width*2.), 1), round(max(3., width*1.4), 1)])
        else:                               # dots: a very short dash with round caps
            self.card.set_style('stroke', None, dict(dash=[.5, round(max(3., width*2.), 1)], cap='round'))

    def _dash_finished(self):
        on, off = self.dash_on.value(), self.dash_off.value()
        self.card.set_style('stroke', 'dash', [on, off] if on > 0 or off > 0 else [])
