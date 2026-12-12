"""The fields of the Looks studio: the draft, sliders whose track shows the value's colour, the 色彩 editor, one tool's fields.

The fields are built from ``looks_engine.TOOLS``; a new tool or parameter there needs nothing here. The tool
list beside the picture (``looks_drawer``) puts one ``ToolFields`` under each opened tool.
"""
from __future__ import annotations

from copy import deepcopy
from pathlib import Path

from PySide6.QtCore import QObject, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPen
from PySide6.QtWidgets import (QDoubleSpinBox, QFileDialog, QGridLayout, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QSlider,
                               QVBoxLayout, QWidget)

from ..design.soft_widgets import SegmentedControl
from ..design.studio_theme import StudioComboBox
from ..i18n import tr
from ..playback import color_grading_engine as color
from ..playback import looks_engine as looks
from .mask_draft_kit import Switch

# How a stored value is shown: (shown per stored, digits, step).
SHOWN = {'%': (100., 0, 1.), '°': (1., 0, 1.), 'EV': (1., 2, .05), '×': (1., 2, .05)}

# The 色彩 tool's sliders that are always in view, and the ones under 「明暗」.
QUICK = ('temperature', 'tint', 'vibrance', 'saturation', 'exposure', 'contrast')
TONES = ('highlights', 'shadows', 'whites', 'blacks')
NAMES = {'temperature': '色温', 'tint': '色调', 'vibrance': '鲜艳度', 'saturation': '饱和度', 'exposure': '曝光', 'contrast': '对比度',
         'highlights': '高光', 'shadows': '阴影', 'whites': '白场', 'blacks': '黑场'}
HINTS = {'temperature': '往左偏蓝、往右偏橙', 'tint': '往左偏绿、往右偏品红', 'vibrance': '先加饱和度低的颜色，肤色不容易过艳',
         'saturation': '所有颜色一起变浓或变淡'}
WHEEL_LABELS = ('暗部', '中间调', '亮部', '整体')

# Tracks drawn in the colour the value moves towards: (left, middle, right).
NEUTRAL = '#e6e0d8'
TRACKS = {'temperature': ('#4f8fe8', NEUTRAL, '#f29b38'), 'tint': ('#4cc46c', NEUTRAL, '#d75ad2'),
          'vibrance': ('#8a828f', '#d8d0cc', '#ff6a3d'), 'saturation': ('#8a828f', '#d8d0cc', '#ff4d7a'),
          'exposure': ('#0b090c', '#7d7680', '#ffffff')}


def track_for(key, low, high, unit):
    """[(position, colour)] of a track that shows what the value does; None for a plain one."""
    if key in TRACKS and low < 0 < high:
        return [(.0, QColor(TRACKS[key][0])), (.5, QColor(TRACKS[key][1])), (1., QColor(TRACKS[key][2]))]
    if unit == '°' and key in ('hue', 'color_hue') and low >= 0:
        return [(step/12, QColor.fromHsvF(((low+(high-low)*step/12) % 360)/360, .78, .95)) for step in range(13)]
    return None


def _theme():
    from ..design.theme_manager import theme_key
    from ..design.ui_theme import theme_definition
    return theme_definition(theme_key())


class LookDraft(QObject):
    """The look being made; the project is not touched."""
    changed = Signal()

    def __init__(self, spec=None, parent=None):
        super().__init__(parent)
        self.spec = self._read(spec)

    @staticmethod
    def _read(spec):
        found = looks.look_spec(spec)
        found.pop('on', None)               # what is being made is shown
        return found

    def load(self, spec):
        self.spec = self._read(spec)
        self.changed.emit()

    def stored(self):
        """The value for the clip; None when there is no tool in the chain."""
        return deepcopy(self.spec) if self.spec['tools'] else None

    def _write(self, tools, **values):
        self.spec = looks.look_spec(dict(self.spec, tools=tools, **values))
        self.changed.emit()

    def state(self, tool):
        values = self.spec['tools'].get(tool)
        return '' if values is None else 'off' if values.get('on', True) is False else 'on'

    def value(self, tool, key):
        values = self.spec['tools'].get(tool, {})
        return values.get(key, 1. if key == 'strength' else looks.TOOLS[tool].default(key))

    def set_value(self, tool, key, value):
        self.set_values(tool, {key: value})

    def set_values(self, tool, values):
        tools = deepcopy(self.spec['tools'])
        tools[tool] = {**{key: item for key, item in tools.get(tool, {}).items() if key != 'on'}, **values}
        self._write(tools)

    def set_on(self, tool, on):
        tools = deepcopy(self.spec['tools'])
        tools.setdefault(tool, {})['on'] = bool(on)
        self._write(tools)

    def reset(self, tool):
        self._write({**self.spec['tools'], tool: {}})

    def remove(self, tool):
        self._write({key: values for key, values in self.spec['tools'].items() if key != tool})

    def set_strength(self, value):
        self._write(self.spec['tools'], strength=value)


# ---- sliders

class TrackSlider(QSlider):
    """A slider whose track is the colour the value moves towards (or the accent from zero); a click jumps there."""
    MARGIN = 8

    def __init__(self, track=None, *, bipolar=False, parent=None):
        super().__init__(Qt.Horizontal, parent)
        self.track, self.bipolar = track, bipolar
        theme = _theme()
        # The knob is white: on a light card its ring is the strong border, or it is not seen.
        self.colours = dict(groove=QColor(theme.border), accent=QColor(theme.accent), knob=QColor('#ffffff'),
                            ring=QColor(theme.border_strong if theme.is_light else theme.app_background), focus=QColor(theme.focus))
        self.setFixedHeight(22)
        self.setCursor(Qt.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def _x(self, value):
        span = max(1, self.maximum()-self.minimum())
        return self.MARGIN+(value-self.minimum())/span*max(1., self.width()-2*self.MARGIN)

    def _value_at(self, x):
        span = self.maximum()-self.minimum()
        share = (x-self.MARGIN)/max(1., self.width()-2*self.MARGIN)
        return round(self.minimum()+min(1., max(0., share))*span)

    def paintEvent(self, event):
        c = self.colours
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        if not self.isEnabled():
            painter.setOpacity(.45)
        middle = self.height()/2
        height = 6. if self.track else 4.
        groove = QRectF(self.MARGIN, middle-height/2, max(1., self.width()-2*self.MARGIN), height)
        painter.setPen(Qt.NoPen)
        knob_x = self._x(self.value())
        if self.track:
            gradient = QLinearGradient(groove.left(), 0, groove.right(), 0)
            for position, colour in self.track:
                gradient.setColorAt(position, colour)
            painter.setBrush(gradient)
            painter.drawRoundedRect(groove, height/2, height/2)
        else:
            painter.setBrush(c['groove'])
            painter.drawRoundedRect(groove, height/2, height/2)
            start = self._x(0 if self.bipolar else self.minimum())
            painter.setBrush(c['accent'])
            painter.drawRoundedRect(QRectF(min(start, knob_x), groove.top(), abs(knob_x-start), height), height/2, height/2)
        if self.bipolar:
            painter.setPen(QPen(QColor(255, 255, 255, 90), 1))
            zero = self._x(0)
            painter.drawLine(QPointF(zero, middle-6), QPointF(zero, middle+6))
        painter.setPen(QPen(c['focus'] if self.hasFocus() else c['ring'], 2))
        painter.setBrush(c['knob'])
        painter.drawEllipse(QPointF(knob_x, middle), 7, 7)
        painter.end()

    def mousePressEvent(self, event):
        if event.button() != Qt.LeftButton:
            return super().mousePressEvent(event)
        self.setFocus(Qt.MouseFocusReason)
        self.setSliderDown(True)
        self.setValue(self._value_at(event.position().x()))
        event.accept()

    def mouseMoveEvent(self, event):
        if self.isSliderDown():
            self.setValue(self._value_at(event.position().x()))
            event.accept()

    def mouseReleaseEvent(self, event):
        if self.isSliderDown():
            self.setSliderDown(False)
            event.accept()

    def wheelEvent(self, event):
        event.ignore()                      # the wheel scrolls the list


class ValueRow(QWidget):
    """Name, slider and number of one value; a double click on the name brings the default back."""

    def __init__(self, name, low, high, default, unit, changed, *, key='', hint=''):
        super().__init__()
        self.per, digits, step = SHOWN[unit]
        self.default = default*self.per
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)
        self.name = QLabel(name)
        self.name.setObjectName('looksCaption')
        self.name.setFixedWidth(52)
        self.name.setToolTip(tr(hint)+'\n'+tr('双击恢复默认值') if hint else tr('双击恢复默认值'))
        self.name.mouseDoubleClickEvent = lambda _event: self.spin.setValue(self.default)
        self.slider = TrackSlider(track_for(key, low, high, unit), bipolar=low < 0 < high)
        self.slider.setRange(round(low*self.per/step), round(high*self.per/step))
        self.slider.setAccessibleName(name)
        self.spin = QDoubleSpinBox()
        self.spin.setButtonSymbols(QDoubleSpinBox.NoButtons)
        self.spin.setDecimals(digits)
        self.spin.setSingleStep(step)
        self.spin.setRange(low*self.per, high*self.per)
        self.spin.setSuffix({'%': '', '°': '°', 'EV': '', '×': '×'}[unit])
        self.spin.setKeyboardTracking(False)
        self.spin.setFixedWidth(52)
        self.spin.setAlignment(Qt.AlignRight)
        self.spin.setAccessibleName(name)
        self.slider.valueChanged.connect(lambda value: self.spin.setValue(value*step))
        self.spin.valueChanged.connect(self._followed)
        self._step, self._changed = step, changed
        for widget in (self.name, self.slider, self.spin):
            row.addWidget(widget, int(widget is self.slider))
        self.spin.wheelEvent = lambda event: event.ignore()        # the wheel scrolls the list

    def _followed(self, value):
        self.slider.blockSignals(True)
        self.slider.setValue(round(value/self._step))
        self.slider.blockSignals(False)
        self.slider.update()
        self._changed(value/self.per)

    def show_value(self, value):
        for widget in (self.slider, self.spin):
            widget.blockSignals(True)
        self.spin.setValue(value*self.per)
        self.slider.setValue(round(value*self.per/self._step))
        for widget in (self.slider, self.spin):
            widget.blockSignals(False)
        self.slider.update()


# ---- the 色彩 editor

class GradeEditor(QWidget):
    """The grade inside a look. 色彩: the six sliders of ``QUICK`` in view, four wheels, and 明暗 / 曲线 / HSL that open
    below; the correction before the look (主体校正) has only the sliders."""
    changed = Signal(object)

    def __init__(self, *, full):
        super().__init__()
        from .color_grading_ui import ColorWheel
        self.value, self._busy = {}, False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        self.basic, self._rows, self.sections, self.toggles = {}, {}, {}, {}
        for key in (*QUICK, *(() if full else TONES)):
            layout.addWidget(self._row(key))
        if not full:
            return

        grid = QGridLayout()
        grid.setContentsMargins(0, 8, 0, 0)
        grid.setHorizontalSpacing(4)
        grid.setVerticalSpacing(3)
        self.wheels, self._levels = {}, {}
        for index, (key, name) in enumerate(zip(color.WHEELS, WHEEL_LABELS)):
            neutral, low, high = color.WHEELS[key]
            wheel = self.wheels[key] = ColorWheel(key, 62)
            wheel.setAccessibleName(tr('{name}色轮', name=tr(name)))
            level = self._levels[key] = QDoubleSpinBox()
            level.setButtonSymbols(QDoubleSpinBox.NoButtons)
            level.setRange(low, high)
            level.setSingleStep(.02)
            level.setValue(neutral)
            level.setKeyboardTracking(False)
            level.setFixedWidth(58)
            level.setAlignment(Qt.AlignCenter)
            level.setAccessibleName(tr('{name} 明度', name=tr(name)))
            level.setToolTip(tr('明度'))
            level.wheelEvent = lambda event: event.ignore()
            caption = QLabel(tr(name))
            caption.setObjectName('looksMuted')
            for step, widget in enumerate((wheel, caption, level)):
                grid.addWidget(widget, step, index, Qt.AlignCenter)
            wheel.changed.connect(lambda _values, key=key: self._wheel(key))
            level.valueChanged.connect(lambda value, key=key: self._level(key, value))
        layout.addLayout(grid)

        buttons = QHBoxLayout()
        buttons.setContentsMargins(0, 8, 0, 0)
        buttons.setSpacing(6)
        layout.addLayout(buttons)
        for key, name in (('tones', '明暗'), ('curves', '曲线'), ('hsl', 'HSL 分色')):
            button = self.toggles[key] = QPushButton(tr(name))
            button.setObjectName('looksMore')
            button.setCheckable(True)
            button.setAutoDefault(False)
            button.toggled.connect(lambda on, key=key: self.open_section(key, on))
            buttons.addWidget(button, 1)
            section = self.sections[key] = QWidget()      # filled when it is first opened
            section.hide()
            layout.addWidget(section)
        self.apply_theme()

    def _build(self, key):
        from .color_grading_ui import CHANNEL_NAMES, HUE_NAMES, CurveEditor
        section = self.sections[key]
        if key == 'hsl':
            table = QGridLayout(section)
            table.setContentsMargins(0, 4, 0, 0)
            table.setVerticalSpacing(5)
            self.hues = {}
            for column_index, name in enumerate(('色相 °', '饱和度', '亮度'), 1):
                caption = QLabel(tr(name))
                caption.setObjectName('looksMuted')
                table.addWidget(caption, 0, column_index, Qt.AlignCenter)
            for row_index, (hue, name) in enumerate(zip(color.HUES, HUE_NAMES), 1):
                caption = QLabel(tr(name))
                caption.setObjectName('looksCaption')
                table.addWidget(caption, row_index, 0)
                self.hues[hue] = []
                for column_index, (low, high) in enumerate(((-180, 180), (-1, 1), (-1, 1)), 1):
                    spin = QDoubleSpinBox()
                    spin.setButtonSymbols(QDoubleSpinBox.NoButtons)
                    spin.setRange(low, high)
                    spin.setDecimals(0 if column_index == 1 else 2)
                    spin.setSingleStep(1 if column_index == 1 else .05)
                    spin.setKeyboardTracking(False)
                    spin.setAccessibleName(f'{tr(name)} {column_index}')
                    spin.wheelEvent = lambda event: event.ignore()
                    spin.valueChanged.connect(lambda _value, hue=hue: self._hue(hue))
                    self.hues[hue].append(spin)
                    table.addWidget(spin, row_index, column_index)
        else:
            column = QVBoxLayout(section)
            column.setContentsMargins(0, 4, 0, 0)
            column.setSpacing(6)
            if key == 'tones':
                for tone in TONES:
                    column.addWidget(self._row(tone))
            else:
                self.channel = StudioComboBox()
                for name in CHANNEL_NAMES:
                    self.channel.addItem(tr(name))
                self.curve = CurveEditor()
                self.curve.setFixedHeight(150)
                theme = _theme()
                self.curve.set_colors(theme.media, theme.border)
                self.channel.currentIndexChanged.connect(self._channel)
                self.curve.changed.connect(lambda: self._set('curves', deepcopy(self.curve.curves)))
                column.addWidget(SegmentedControl(self.channel))
                column.addWidget(self.curve)
        section.setProperty('built', True)
        self._show_parts()

    def _row(self, key):
        low, high = color.BASIC[key]
        row = self._rows[key] = ValueRow(tr(NAMES[key]), low, high, 0., 'EV' if key == 'exposure' else '%',
                                         lambda value, key=key: self._set(key, value), key=key, hint=HINTS.get(key, ''))
        self.basic[key] = row.spin
        return row

    def open_section(self, key, on=True):
        if on and not self.sections[key].property('built'):
            self._build(key)
        self.sections[key].setVisible(bool(on))
        button = self.toggles[key]
        if button.isChecked() != bool(on):
            button.blockSignals(True)
            button.setChecked(bool(on))
            button.blockSignals(False)

    def apply_theme(self):
        theme = _theme()
        for wheel in getattr(self, 'wheels', {}).values():
            wheel.set_colors(theme.text, theme.app_background)
        if hasattr(self, 'curve'):
            self.curve.set_colors(theme.media, theme.border)

    def _set(self, key, value):
        if not self._busy:
            self.value = dict(self.value, **{key: value})
            self.changed.emit(deepcopy(self.value))

    def _wheel(self, key):
        values = list(self.wheels[key].value)
        self._busy = True
        self._levels[key].setValue(sum(values)/3)
        self._busy = False
        self._set(key, values)

    def _level(self, key, value):
        if not self._busy:
            wheel = self.wheels[key]
            mean = sum(wheel.value)/3
            wheel.set_values([part+value-mean for part in wheel.value])
            self._set(key, list(wheel.value))

    def _channel(self, index):
        self.curve.channel, self.curve.drag = color.CHANNELS[index], None
        self.curve.update()

    def _hue(self, hue):
        self._set('hsl', {**self.value.get('hsl', {}), hue: [spin.value() for spin in self.hues[hue]]})

    def show_value(self, value):
        if self._same(value):
            return                  # its own change came back: a curve being dragged stays in the hand
        self.value = deepcopy(value or {})
        self._show_parts()

    def _show_parts(self):
        self._busy = True
        try:
            for key, row in self._rows.items():
                row.show_value(self.value.get(key, 0.))
            for key, wheel in getattr(self, 'wheels', {}).items():
                values = self.value.get(key, [wheel.neutral]*3)
                wheel.set_values(values)
                self._levels[key].setValue(sum(values)/3)
            if hasattr(self, 'curve'):
                self.curve.curves = deepcopy(self.value.get('curves', {}))
                self.curve.update()
            for hue, spins in getattr(self, 'hues', {}).items():
                for spin, part in zip(spins, self.value.get('hsl', {}).get(hue, [0.]*3)):
                    spin.setValue(part)
        finally:
            self._busy = False

    def _same(self, value):
        check = looks.TOOLS['grade'].params[0].check
        try:
            return bool(self.value) and check(self.value) == check(value)
        except (ValueError, TypeError):
            return False


# ---- one tool

class ToolFields(QWidget):
    """Every value of one tool, under its row in the tool list; changes go to the draft at once."""

    def __init__(self, draft, tool, masks=(), parent=None):
        super().__init__(parent)
        self.draft, self.tool, self.masks, self.fields, self._rows = draft, tool, list(masks or ()), {}, {}
        self.setObjectName('looksFields')
        described = looks.TOOLS[tool]
        column = QVBoxLayout(self)
        column.setContentsMargins(0, 2, 0, 0)
        column.setSpacing(6)
        self.notice = QLabel()
        self.notice.setObjectName('looksNotice')
        self.notice.setWordWrap(True)
        self.notice.hide()
        column.addWidget(self.notice)
        if tool == 'object' and not self.masks:
            self.notice.setText(tr('这个片段还没有对象蒙版。先到「蒙版」页选中人物或物体，再回来只调主体或背景。'))
            self.notice.show()
        if not any(param.key == 'amount' for param in described.params) and tool != 'grade':
            self._value_row(column, looks.Param('strength', '强度', default=1.))
        for param in described.params:
            if isinstance(param, looks.Param):
                self._value_row(column, param)
            elif isinstance(param, looks.Grade):
                editor = self.fields[param.key] = GradeEditor(full=tool == 'grade')
                editor.changed.connect(lambda value, key=param.key: self.draft.set_value(self.tool, key, value))
                self._rows[param.key] = editor.show_value
                column.addWidget(editor)
            elif isinstance(param, looks.Switch):
                switch = self.fields[param.key] = Switch(None, tr(param.name))
                switch.clicked.connect(lambda on, key=param.key: self.draft.set_value(self.tool, key, on))
                self._rows[param.key] = switch.setChecked
                column.addWidget(switch)
            elif isinstance(param, looks.Choice):
                self._choice_row(column, param.key, param.name, param.options, segmented=len(param.options) < 4)
            elif param.key == 'mask_id':
                options = [('', '全部对象'), *((row.get('id', ''), tr('蒙版 {number}', number=number)) for number, row in enumerate(self.masks, 1))]
                self._choice_row(column, param.key, param.name, options)
        if tool == 'lut':
            self._cube_row(column)
        foot = QHBoxLayout()
        foot.setContentsMargins(0, 4, 0, 0)
        foot.setSpacing(6)
        self.reset_button, self.remove_button = QPushButton(tr('恢复默认')), QPushButton(tr('移除'))
        for button in (self.reset_button, self.remove_button):
            button.setObjectName('looksSmall')
            button.setAutoDefault(False)
            foot.addWidget(button)
        foot.addStretch(1)
        self.reset_button.clicked.connect(lambda: self.draft.reset(self.tool))
        self.remove_button.clicked.connect(lambda: self.draft.remove(self.tool))
        column.addLayout(foot)
        draft.changed.connect(self.refresh)
        self.refresh()

    def _value_row(self, column, param):
        row = ValueRow(tr(param.name), param.low, param.high, param.default, param.unit,
                       lambda value, key=param.key: self.draft.set_value(self.tool, key, value), key=param.key)
        self.fields[param.key] = row.spin
        self._rows[param.key] = row.show_value
        column.addWidget(row)

    def _choice_row(self, column, key, name, options, *, segmented=False):
        combo = self.fields[key] = StudioComboBox()
        for value, label in options:
            combo.addItem(tr(label), value)
        combo.setAccessibleName(tr(name))
        combo.activated.connect(lambda _index, key=key, combo=combo: self.draft.set_value(self.tool, key, combo.currentData()))
        row = QHBoxLayout()
        row.setSpacing(8)
        caption = QLabel(tr(name))
        caption.setObjectName('looksCaption')
        caption.setFixedWidth(52)
        row.addWidget(caption)
        row.addWidget(SegmentedControl(combo) if segmented else combo, 1)
        column.addLayout(row)

        def show(value):
            combo.setCurrentIndex(max(0, combo.findData(value)))
        self._rows[key] = show

    def _cube_row(self, column):
        row = QHBoxLayout()
        choose = QPushButton(tr('选择 .cube…'))
        choose.setAutoDefault(False)
        choose.clicked.connect(self.choose_cube)
        row.addWidget(choose)
        name = QLabel()
        name.setObjectName('looksCaption')
        name.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        row.addWidget(name, 1)
        column.addLayout(row)

        def show(path):
            name.setText(Path(path).name if path else tr('未选择'))
            name.setToolTip(path)
        self._rows['path'] = show

    def choose_cube(self):
        path = QFileDialog.getOpenFileName(self, tr('导入 3D LUT'), '', '3D LUT (*.cube)')[0]
        if path:
            self.load_cube(path)

    def load_cube(self, path):
        try:
            record = color.load_cube(path)[0]
        except (OSError, ValueError) as exc:
            self.notice.setText(str(exc))
            self.notice.show()
            return
        self.notice.hide()
        self.draft.set_values('lut', dict(path=record['path'], sha256=record['sha256']))

    def refresh(self):
        state = self.draft.state(self.tool)
        self.reset_button.setEnabled(bool(state))
        self.remove_button.setEnabled(bool(state))
        for key, show in self._rows.items():
            show(self.draft.value(self.tool, key))
