"""The small window a colour chip of the 「文字」 card opens (2026-12-11, motion workbench M2).

One per part of the look: 填充, 描边, 阴影, 发光, 背景框, and the colour covered characters take in 动画. It is the
形状 card's popover (``StylePopover``: the raised panel, its shadow, the palette) with a text layer's parts:
a fill or stroke can be a gradient (colours on a bar, its angle, and whether it runs over the whole text, each
line or each character). Nothing here writes on its own: everything goes through the card, as a preview while
something is dragged and one undo step when it is let go.
"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QGridLayout, QHBoxLayout, QVBoxLayout, QWidget

from ..i18n import bind_text, tr
from .mask_draft_kit import px
from .shape_card_widgets import Choice, Text, Toggle, draw_join
from .shape_style_popover import JOINS, PALETTE, SHADOW, SliderField, StylePopover, _Colour
from .text_card_widgets import FlatButton, GradientBar, words

TITLES = {'fill': '填充', 'stroke': '描边', 'shadow': '阴影', 'glow': '发光', 'plate': '背景框', 'cover': '字的颜色'}
# the sliders of each part: (value, name, the reach of the slider); the box beside it takes more
SLIDERS = {'fill': (('opacity', '透明', (0, 100)),), 'stroke': (('width', '粗细', (0, 60)), ('opacity', '透明', (0, 100))),
           'shadow': (('blur', '模糊', (0, 80)), ('opacity', '透明', (0, 100))),
           'glow': (('blur', '大小', (0, 120)), ('spread', '加粗', (0, 60)), ('opacity', '透明', (0, 100))),
           'plate': (('r', '圆角', (0, 100)), ('opacity', '透明', (0, 100))), 'cover': ()}
PAIRS = {'shadow': (('dx', '右'), ('dy', '下')), 'plate': (('pad_x', '左右'), ('pad_y', '上下'))}
INKS = {'solid': '纯色', 'gradient': '渐变'}
SPACES = {'block': '整段', 'line': '每行', 'char': '每字'}
PLATES = {'block': '整段一块', 'line': '每行一块'}


class TextPopover(StylePopover):
    """``section`` of ``card``; the stroke popover shows whichever stroke the card opened it for."""

    def __init__(self, card, section):
        QWidget.__init__(self, card.card, Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint | Qt.WindowType.NoDropShadowWindowHint)
        self.card, self.section = card, section
        self.setObjectName(f'video_text_{section}_popover')
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setFixedWidth(px(268) + 2 * SHADOW)
        stack = QVBoxLayout(self)
        stack.setContentsMargins(SHADOW + px(12), SHADOW + px(10), SHADOW + px(12), SHADOW + px(12))
        stack.setSpacing(px(7))
        top = QHBoxLayout()
        top.setSpacing(px(8))
        self.title = Text(TITLES[section], 'sec')
        self.note = Text('', 'small')
        top.addWidget(self.title)
        top.addWidget(self.note)
        top.addStretch(1)
        self.on = Toggle(self, scale=.8)
        self.on.setObjectName(f'video_text_{section}_popover_on')
        bind_text(self.on, '盖住的字换成这个颜色' if section == 'cover' else '显示', property='toolTip')
        self.on.toggled.connect(lambda on: card.set_part(section, dict(on=on)))
        top.addWidget(self.on)
        stack.addLayout(top)
        self.ink = self.bar = None
        if section in ('fill', 'stroke'):
            self.ink = Choice(self, (('solid', '一个颜色'), ('gradient', '几个颜色慢慢过渡')), words(INKS), width=80)
            self.ink.setObjectName(f'video_text_{section}_ink')
            self.ink.chosen.connect(self._ink_chosen)
            stack.addWidget(self.ink)
            self.bar = GradientBar(self)
            self.bar.setObjectName(f'video_text_{section}_stops')
            self.bar.changed.connect(lambda stops, preview: self._gradient(preview, stops=stops))
            self.bar.chosen.connect(lambda _index: self._light())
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
        self.fields, self.gradient_rows = {}, []
        if self.ink is not None:
            self.gradient_rows += [self.bar, self._slider('angle', '角度', (0, 360), stack)]
        for field, text, reach in SLIDERS[section]:
            self._slider(field, text, reach, stack)
        if self.ink is not None:
            self.space = Choice(self, (('block', '颜色从整段文字的一头铺到另一头'), ('line', '每一行各铺一遍'), ('char', '每个字各铺一遍')),
                                words(SPACES), width=56)
            self.space.setObjectName(f'video_text_{section}_space')
            self.space.chosen.connect(lambda value: self._gradient(False, space=value))
            self.gradient_rows.append(self._row('铺在', self.space, stack))
        if section in PAIRS:
            pair = QHBoxLayout()
            pair.setSpacing(px(6))
            for field, text in PAIRS[section]:
                pair.addWidget(card.number(f'{section}.{field}', text, popover=True), 1)
            stack.addLayout(pair)
        if section == 'stroke':
            self.join = Choice(self, JOINS, draw_join, width=56)
            self.join.setObjectName('video_text_stroke_join')
            self.join.chosen.connect(lambda value: card.set_part('stroke', dict(join=value)))
            self._row('拐角', self.join, stack)
            self.inward = FlatButton(self, '往里')
            self.outward = FlatButton(self, '往外')
            self.remove = FlatButton(self, '删除')
            for button, name, tip in ((self.inward, 'inward', '和里面一层换位置'), (self.outward, 'outward', '和外面一层换位置'),
                                      (self.remove, 'remove', '去掉这层描边')):
                button.setObjectName(f'video_text_stroke_{name}')
                bind_text(button, tip, property='toolTip')
            self.inward.clicked.connect(lambda: card.move_stroke(card.stroke_index, -1))
            self.outward.clicked.connect(lambda: card.move_stroke(card.stroke_index, 1))
            self.remove.clicked.connect(lambda: (self.hide(), card.remove_stroke(card.stroke_index)))
            foot = QHBoxLayout()
            foot.setSpacing(px(6))
            for button in (self.inward, self.outward, self.remove):
                foot.addWidget(button, 1)
            stack.addLayout(foot)
        if section == 'plate':
            self.mode = Choice(self, (('block', '所有行用一个框'), ('line', '每行各有自己的框')), words(PLATES), width=80)
            self.mode.setObjectName('video_text_plate_mode')
            self.mode.chosen.connect(lambda value: card.set_part('plate', dict(mode=value)))
            self._row('范围', self.mode, stack)

    def _slider(self, field, text, reach, stack):
        card, name = self.card, f'{self.section}.{field}'
        spacer = QWidget(self)
        made = SliderField(self, name, text, card.spin(name, popover=True), reach, spacer,
                           lambda value: card.changed(name, value, True), lambda: card.changed(name, None, False))
        spacer.hide()
        made.spin.setFixedWidth(px(62))         # 「108.5 px」 whole
        self.fields[name] = made
        stack.addWidget(made)
        return made

    def _row(self, text, widget, stack):
        holder = QWidget(self)
        row = QHBoxLayout(holder)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(px(6))
        row.addWidget(Text(text, 'lab', width=30))
        row.addWidget(widget, 1)
        stack.addWidget(holder)
        return holder

    # ---- showing
    def refresh(self):
        """Follow the layer (the card calls this from its own refresh while the popover shows)."""
        card, section = self.card, self.section
        part = card.part(section)
        usable = card.usable() and part is not None
        for widget in (self.on, self.ink, self.bar, *self.colours, *self.fields.values()):
            if widget is not None:
                widget.setEnabled(usable)
        if part is None:
            return
        blocked = self.on.blockSignals(True)
        self.on.setChecked(bool(part['on']))
        self.on.blockSignals(blocked)
        self.on.update()
        chosen = card.chosen_words()
        self.on.setVisible(not (section == 'fill' and chosen))
        self.note.setText(tr('只改') + f'「{chosen[:6]}」' if section == 'fill' and chosen else '')
        for field in self.fields.values():
            field.show_value(field.spin.value())
        if self.ink is not None:
            gradient = part.get('gradient')
            self.ink.setVisible(not (section == 'fill' and chosen))
            self.ink.set_value('gradient' if gradient else 'solid')
            for row in self.gradient_rows:
                row.setVisible(gradient is not None)
            if gradient is not None:
                self.bar.show_stops(gradient['stops'])
                self.space.set_value(gradient['space'])
        if section == 'stroke':
            count = len(card.strokes())
            self.title.setText(tr('描边') + (f' {card.stroke_index + 1}' if count > 1 else ''))
            self.note.setText(tr('最里面一层') if count > 1 and card.stroke_index == 0 else
                              tr('最外面一层') if count > 1 and card.stroke_index == count - 1 else '')
            self.join.set_value(part['join'])
            self.inward.setEnabled(usable and card.stroke_index > 0)
            self.outward.setEnabled(usable and card.stroke_index < count - 1)
        if section == 'plate':
            self.mode.set_value(part['mode'])
        self._light()
        if self.isVisible() and self.sizeHint().height() != self.height():
            self.adjustSize()

    def _light(self):
        """The palette cell of the colour shown now (of the chosen stop of a gradient)."""
        part = self.card.part(self.section)
        now = None
        if part is not None:
            now = part['color'] if part.get('gradient') is None else self.bar.stops[self.bar.index][1]
        for chip in self.colours:
            chip.lit = bool(chip.colour) and now is not None and QColor(chip.colour).name() == QColor(now).name()
            chip.update()

    # ---- writing
    def _colour(self, colour):
        part = self.card.part(self.section)
        if part is None:
            return
        if colour is None:
            stop = self.bar.index if part.get('gradient') is not None else None
            self.hide()
            self.card.pick_colour(self.section, stop)
        elif part.get('gradient') is not None:
            self.bar.set_colour(colour)
        else:
            self.card.set_part(self.section, dict(color=colour, on=True))

    def _ink_chosen(self, kind):
        self.card.set_gradient(self.section, kind == 'gradient')

    def _gradient(self, preview, **fields):
        part = self.card.part(self.section)
        if part is not None and part.get('gradient') is not None:
            self.card.set_part(self.section, dict(gradient=dict(part['gradient'], **fields)), preview=preview)
