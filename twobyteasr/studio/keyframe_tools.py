"""Compact controls of the 关键帧 section (2026-12-04 keyframe motion tools).

- ``InfluenceRow``: AE-style 出 / 入 influence sliders (Alt drags both together).
- ``PresetDrawer``: a popup of curve thumbnails plus the user's own saved curves.
- ``tool_icon`` / ``curve_icon``: small vector icons drawn with the active theme.
- ``AnchorGrid``: the 3×3 anchor picker beside 锚点 X / Y.
- ``ModifierCard``: 无 / 回弹 / 弹跳 of the selected property with three sliders.

Nothing here owns keyframes; the panel writes them through its undoable commands.
"""
from __future__ import annotations

import json
import math

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap, QPolygonF
from PySide6.QtWidgets import (QFrame, QGridLayout, QHBoxLayout, QLabel, QMenu, QSizePolicy, QSlider,
                               QToolButton, QVBoxLayout, QWidget)

from ..timeline import easing

PRESET_FILE = 'keyframe_ease_presets.json'
CUSTOM_LIMIT = 12


def _theme():
    from ..design.studio_theme import _active_theme
    return _active_theme(None)


# ---------------------------------------------------------------- icons
def curve_path(curve, rect, samples=40):
    """QPainterPath of ``curve`` inside ``rect`` (progress 0 at the bottom, 1 at the top)."""
    points = easing.sample_points(curve, samples)
    values = [value for _, value in points]
    low, high = min(0., *values), max(1., *values)
    span = max(1e-6, high - low)

    def at(fraction, value):
        return QPointF(rect.left() + rect.width() * fraction,
                       rect.bottom() - rect.height() * (value - low) / span)
    path = QPainterPath(at(*points[0]))
    if curve == easing.HOLD:
        path.lineTo(at(1., 0.))
        path.lineTo(at(1., 1.))
        return path
    for fraction, value in points[1:]:
        path.lineTo(at(fraction, value))
    return path


def curve_icon(curve, size=QSize(56, 34), color=None):
    theme = _theme()
    ratio = 2
    pixmap = QPixmap(size * ratio)
    pixmap.setDevicePixelRatio(ratio)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.Antialiasing)
    rect = QRectF(4, 4, size.width() - 8, size.height() - 8)
    painter.setPen(QPen(QColor(theme.border), 1, Qt.DotLine))
    painter.drawLine(rect.bottomLeft(), rect.topRight())
    painter.setPen(QPen(QColor(color or theme.warning), 2))
    painter.drawPath(curve_path(curve, rect))
    painter.end()
    return QIcon(pixmap)


def _diamond(painter, center, size):
    painter.drawPolygon(QPolygonF([QPointF(center.x(), center.y() - size), QPointF(center.x() + size, center.y()),
                                   QPointF(center.x(), center.y() + size), QPointF(center.x() - size, center.y())]))


def tool_icon(kind, color=None, size=18):
    """Small line icons for the keyframe toolbar (drawn, so they follow the theme).

    The icon carries its own disabled picture (the same lines at 30 %), so a button that
    cannot be used now is plainly grey instead of whatever the style derives.
    """
    theme = _theme()
    icon = QIcon()
    icon.addPixmap(_tool_pixmap(kind, QColor(color or theme.text), size), QIcon.Normal)
    # Drawn solid, then faded as a whole: lines that cross would otherwise add up and look darker.
    solid = _tool_pixmap(kind, QColor(theme.text_muted), size)
    faded = QPixmap(solid.size())
    faded.setDevicePixelRatio(solid.devicePixelRatio())
    faded.fill(Qt.transparent)
    painter = QPainter(faded)
    painter.setOpacity(.3)
    painter.drawPixmap(0, 0, solid)
    painter.end()
    icon.addPixmap(faded, QIcon.Disabled)
    return icon


def _arrow(painter, tail, tip, wing):
    """A straight arrow from ``tail`` to ``tip`` (vertical), with a ``wing`` wide head."""
    painter.drawLine(tail, tip)
    back = wing if tail.y() > tip.y() else -wing
    painter.drawLine(tip, QPointF(tip.x() - wing, tip.y() + back))
    painter.drawLine(tip, QPointF(tip.x() + wing, tip.y() + back))


def _tool_pixmap(kind, ink, size):
    ratio = 2
    pixmap = QPixmap(size * ratio, size * ratio)
    pixmap.setDevicePixelRatio(ratio)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.Antialiasing)
    pen = QPen(ink, 1.5, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
    painter.setPen(pen)
    painter.setBrush(Qt.NoBrush)
    s = float(size)
    if kind in ('copy', 'paste'):
        painter.drawRoundedRect(QRectF(s * .38, s * .14, s * .46, s * .54), 2, 2)
        painter.drawRoundedRect(QRectF(s * .16, s * .34, s * .46, s * .54), 2, 2)
        if kind == 'paste':
            painter.setBrush(ink)
            _diamond(painter, QPointF(s * .39, s * .61), s * .1)
    elif kind in ('ease-copy', 'ease-paste'):
        path = QPainterPath(QPointF(s * .14, s * .82))
        path.cubicTo(QPointF(s * .62, s * .82), QPointF(s * .38, s * .2), QPointF(s * .86, s * .2))
        painter.drawPath(path)
        painter.setBrush(ink)
        painter.drawEllipse(QPointF(s * .14, s * .82), s * .07, s * .07)
        painter.drawEllipse(QPointF(s * .86, s * .2), s * .07, s * .07)
        if kind == 'ease-paste':
            painter.setBrush(Qt.NoBrush)
            painter.drawLine(QPointF(s * .62, s * .64), QPointF(s * .9, s * .64))
            painter.drawLine(QPointF(s * .76, s * .5), QPointF(s * .76, s * .78))
        else:
            painter.setBrush(Qt.NoBrush)
            painter.drawRoundedRect(QRectF(s * .58, s * .52, s * .3, s * .3), 1.5, 1.5)
    elif kind in ('clone', 'reverse'):
        painter.setBrush(ink)
        _diamond(painter, QPointF(s * .2, s * .32), s * .11)
        _diamond(painter, QPointF(s * .52, s * .32), s * .11)
        painter.setBrush(Qt.NoBrush)
        if kind == 'clone':
            _diamond(painter, QPointF(s * .52, s * .72), s * .11)
            _diamond(painter, QPointF(s * .84, s * .72), s * .11)
        else:
            painter.drawLine(QPointF(s * .78, s * .3), QPointF(s * .78, s * .72))
            painter.drawLine(QPointF(s * .78, s * .72), QPointF(s * .4, s * .72))
            painter.drawLine(QPointF(s * .4, s * .72), QPointF(s * .52, s * .62))
            painter.drawLine(QPointF(s * .4, s * .72), QPointF(s * .52, s * .82))
    elif kind == 'delete':
        painter.drawLine(QPointF(s * .18, s * .28), QPointF(s * .82, s * .28))
        painter.drawLine(QPointF(s * .4, s * .16), QPointF(s * .6, s * .16))
        painter.drawRoundedRect(QRectF(s * .27, s * .28, s * .46, s * .56), 2, 2)
        painter.drawLine(QPointF(s * .43, s * .42), QPointF(s * .43, s * .72))
        painter.drawLine(QPointF(s * .57, s * .42), QPointF(s * .57, s * .72))
    elif kind == 'expand':
        # Two arrows pushing apart, away from a short middle bar: make the graph taller.
        painter.drawLine(QPointF(s * .3, s * .5), QPointF(s * .7, s * .5))
        _arrow(painter, QPointF(s * .5, s * .38), QPointF(s * .5, s * .1), s * .16)
        _arrow(painter, QPointF(s * .5, s * .62), QPointF(s * .5, s * .9), s * .16)
    elif kind == 'collapse':
        # Two arrows with stems closing on a full-width bar: fold the graph back. (Two bare
        # chevrons meeting in the middle read as a close "×".)
        painter.drawLine(QPointF(s * .14, s * .5), QPointF(s * .86, s * .5))
        _arrow(painter, QPointF(s * .5, s * .06), QPointF(s * .5, s * .36), s * .16)
        _arrow(painter, QPointF(s * .5, s * .94), QPointF(s * .5, s * .64), s * .16)
    painter.end()
    return pixmap


# ---------------------------------------------------------------- presets
def _preset_path():
    from ..runtime_paths import user_data_root
    return user_data_root() / PRESET_FILE


_CACHE = {}


def load_custom_presets():
    """[(name, curve)] the user saved; unreadable or invalid entries are skipped (read once, cached)."""
    path = _preset_path()
    if str(path) in _CACHE:
        return list(_CACHE[str(path)])
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        data = {}
    result = []
    for item in data.get('presets', ()) if isinstance(data, dict) else ():
        if isinstance(item, dict) and easing.is_valid(item.get('curve')) and str(item.get('name') or '').strip():
            result.append((str(item['name'])[:40], item['curve']))
    _CACHE[str(path)] = result[:CUSTOM_LIMIT]
    return list(_CACHE[str(path)])


def save_custom_presets(items):
    path = _preset_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    items = list(items)[:CUSTOM_LIMIT]
    payload = {'schema_version': 1, 'presets': [{'name': name, 'curve': curve} for name, curve in items]}
    temp = path.with_suffix('.tmp')
    temp.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding='utf-8')
    temp.replace(path)
    _CACHE[str(path)] = items


def add_custom_preset(curve):
    """Save ``curve`` as 自订 N (an identical curve is not saved twice). Returns its name or None."""
    if not easing.is_valid(curve) or curve == easing.HOLD:
        return None
    items = load_custom_presets()
    for name, saved in items:
        if saved == curve:
            return name
    used = {name for name, _ in items}
    number = next(index for index in range(1, 100) if f'自订 {index}' not in used)
    items.append((f'自订 {number}', curve))
    save_custom_presets(items[-CUSTOM_LIMIT:])
    return f'自订 {number}'


def remove_custom_preset(name):
    items = [item for item in load_custom_presets() if item[0] != name]
    save_custom_presets(items)


class PresetDrawer(QFrame):
    """Popup grid of curve thumbnails. ``picked(curve)`` applies; 存为预设 saves the current one."""

    picked = Signal(str)
    save_requested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent, Qt.Popup | Qt.FramelessWindowHint)
        self.setObjectName('keyframePresetDrawer')
        self.setAttribute(Qt.WA_DeleteOnClose)
        theme = _theme()
        self.setStyleSheet(f'''
            QFrame#keyframePresetDrawer {{ background: {theme.surface_elevated}; border: 1px solid {theme.border};
                border-radius: 10px; }}
            QFrame#keyframePresetDrawer QLabel {{ color: {theme.text_secondary}; background: transparent; }}
            QToolButton#presetTile {{ background: {theme.input_surface}; color: {theme.text}; border: 1px solid transparent;
                border-radius: 8px; padding: 4px 2px; font-size: 11px; }}
            QToolButton#presetTile:hover {{ border-color: {theme.accent}; }}
            QToolButton#presetTile[current="true"] {{ border-color: {theme.warning}; }}
            QToolButton#presetSave {{ background: transparent; color: {theme.accent_text}; border: 1px dashed {theme.accent};
                border-radius: 8px; padding: 4px 8px; }}
        ''')
        self.layout_ = QVBoxLayout(self)
        self.layout_.setContentsMargins(10, 10, 10, 10)
        self.layout_.setSpacing(6)
        self.tiles = {}

    def populate(self, current=None, can_save=False):
        layout = self.layout_
        title = QLabel('缓动预设 · 应用到「离开当前帧」的这一段')
        layout.addWidget(title)
        grid = QGridLayout()
        grid.setSpacing(6)
        for index, (key, label, curve) in enumerate(easing.PRESETS):
            tile = self._tile(label, curve, current)
            tile.setToolTip(easing.PRESET_TIPS.get(key, label))
            grid.addWidget(tile, index // 4, index % 4)
        layout.addLayout(grid)
        custom = load_custom_presets()
        head = QHBoxLayout()
        head.addWidget(QLabel('我的预设' + ('' if custom else '（还没有）')))
        head.addStretch(1)
        save = QToolButton()
        save.setObjectName('presetSave')
        save.setText('＋ 存当前曲线')
        save.setToolTip('把当前关键帧离开时的曲线存进「我的预设」')
        save.setEnabled(can_save)
        save.clicked.connect(self._save)
        head.addWidget(save)
        self.save_button = save
        layout.addLayout(head)
        if custom:
            mine = QGridLayout()
            mine.setSpacing(6)
            for index, (name, curve) in enumerate(custom):
                tile = self._tile(name, curve, current)
                tile.setContextMenuPolicy(Qt.CustomContextMenu)
                tile.customContextMenuRequested.connect(lambda _pos, n=name, t=tile: self._remove_menu(n, t))
                tile.setToolTip(f'{name}：点击应用，右键删除')
                mine.addWidget(tile, index // 4, index % 4)
            layout.addLayout(mine)
        self.adjustSize()

    def _tile(self, label, curve, current):
        tile = QToolButton()
        tile.setObjectName('presetTile')
        tile.setToolButtonStyle(Qt.ToolButtonTextUnderIcon)
        tile.setIcon(curve_icon(curve))
        tile.setIconSize(QSize(56, 34))
        width = tile.fontMetrics().horizontalAdvance(label)
        tile.setText(label if width <= 88 else tile.fontMetrics().elidedText(label, Qt.ElideRight, 88))
        tile.setToolTip(label)
        tile.setFixedSize(98, 64)
        tile.setProperty('current', curve == current)
        tile.clicked.connect(lambda _checked=False, c=curve: self._pick(c))
        self.tiles[label] = tile
        return tile

    def _pick(self, curve):
        self.picked.emit(curve)
        self.close()

    def _save(self):
        self.save_requested.emit()
        self.close()

    def _remove_menu(self, name, tile):
        menu = QMenu(self)
        action = menu.addAction(f'删除「{name}」')
        if menu.exec(tile.mapToGlobal(tile.rect().center())) is action:
            remove_custom_preset(name)
            self.close()


# ---------------------------------------------------------------- influence
ALT_TIP = '按住 Alt 两侧对称联动'


class InfluenceRow(QWidget):
    """出 / 入 influence sliders. ``moved(side, percent, live)``; Alt moves both."""

    moved = Signal(str, float, bool)
    finished = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        whole = QHBoxLayout(self)
        whole.setContentsMargins(0, 0, 0, 0)
        whole.setSpacing(0)
        self.sliders, self.labels, self.captions = {}, {}, {}
        for side, title, tip in (('out', '出', '离开当前帧的缓动力度：越大起步越慢。' + ALT_TIP),
                                 ('in', '入', '到达当前帧的缓动力度：越大停得越柔（改的是上一段）。' + ALT_TIP)):
            if side == 'in':
                # 2026-12-04: the 出 percentage ran straight into the 入 label. 12 px with a faint line.
                whole.addSpacing(5)
                self.divider = QFrame()
                self.divider.setObjectName('keyframeToolGap')
                self.divider.setFixedSize(1, 14)
                whole.addWidget(self.divider, 0, Qt.AlignVCenter)
                whole.addSpacing(6)
            row = QHBoxLayout()
            row.setSpacing(6)
            whole.addLayout(row, 1)
            caption = QLabel(title)
            caption.setObjectName('keyframeInfluenceCaption')
            caption.setToolTip(tip)
            slider = QSlider(Qt.Horizontal)
            slider.setObjectName('keyframeInfluence')
            slider.setRange(0, 100)
            slider.setPageStep(10)
            slider.setToolTip(tip)
            slider.setAccessibleName(f'{title}影响度')
            slider.setMinimumWidth(40)
            slider.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            value = QLabel('—')
            value.setObjectName('keyframeInfluenceValue')
            value.setFixedWidth(value.fontMetrics().horizontalAdvance('100%') + 6)
            value.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            value.setToolTip(tip)
            slider.valueChanged.connect(lambda number, s=side: self._changed(s, number))
            slider.sliderReleased.connect(self.finished.emit)
            self.sliders[side], self.labels[side], self.captions[side] = slider, value, caption
            row.addWidget(caption)
            row.addWidget(slider, 1)
            row.addWidget(value)
        self._busy = False

    def _changed(self, side, number):
        if self._busy:
            return
        self.labels[side].setText(f'{number}%')
        live = self.sliders[side].isSliderDown()
        from PySide6.QtWidgets import QApplication
        if QApplication.keyboardModifiers() & Qt.AltModifier:
            other = 'in' if side == 'out' else 'out'
            if self.sliders[other].isEnabled():
                self.show_value(other, number)
                self.moved.emit('both', float(number), live)
                return
        self.moved.emit(side, float(number), live)

    def show_value(self, side, percent, enabled=True):
        slider = self.sliders[side]
        self._busy = True
        try:
            if not slider.isSliderDown():
                slider.setValue(round(percent) if percent is not None else 0)
            slider.setEnabled(enabled and percent is not None)
            self.labels[side].setText(f'{round(percent)}%' if enabled and percent is not None else '—')
        finally:
            self._busy = False

    def dragging(self):
        return any(slider.isSliderDown() for slider in self.sliders.values())


# ---------------------------------------------------------------- physics modifiers
MODIFIER_LABELS = {
    'amplitude': ('幅度', '回弹摆动的大小（1 = 按到达速度自然摆动）'),
    'frequency': ('频率', '每秒来回几次'),
    'decay': ('衰减', '越大停得越快'),
    'gravity': ('重力', '越大每次弹起越矮、越快落回'),
    'elasticity': ('弹性', '每次弹起保留多少速度'),
    'jumps': ('次数', '最多弹几下'),
}
MODIFIER_KINDS = (('', '无', '不加物理效果'),
                  ('elastic', '回弹', '到达关键帧后像弹簧一样来回摆动、逐渐停住（只需两个关键帧）'),
                  ('bounce', '弹跳', '把关键帧当成墙：撞上后往回弹几下，永远不会穿过目标值'))


def modifier_text(name, value):
    if name == 'elasticity':
        return f'{round(value * 100)}%'
    if name == 'jumps':
        return f'{int(value)} 次'
    if name == 'frequency':
        return f'{value:.1f} 次/秒'
    return f'{value:.1f}'


class ModifierCard(QFrame):
    """回弹 / 弹跳 of one property: ``changed(record or None, live)`` while editing."""

    changed = Signal(object, bool)
    finished = Signal()
    STEPS = 1000

    def __init__(self, parent=None):
        super().__init__(parent)
        from PySide6.QtWidgets import QButtonGroup, QPushButton
        from ..timeline import keyframe_modifiers as physics
        self.physics = physics
        self.setObjectName('keyframeModifier')
        outer = QVBoxLayout(self)
        outer.setContentsMargins(10, 8, 10, 8)
        outer.setSpacing(6)
        head = QHBoxLayout()
        head.setSpacing(4)
        self.title = QLabel('物理')
        self.title.setObjectName('keyframeInfluenceCaption')
        head.addWidget(self.title)
        head.addStretch(1)
        self.kind_group = QButtonGroup(self)
        self.kind_buttons = {}
        for kind, label, tip in MODIFIER_KINDS:
            button = QPushButton(label)
            button.setObjectName('keyframeModifierKind')
            button.setCheckable(True)
            button.setToolTip(tip)
            button.setMinimumHeight(26)
            button.setMinimumWidth(button.fontMetrics().horizontalAdvance(label) + 24)
            button.clicked.connect(lambda _checked=False, k=kind: self._pick_kind(k))
            self.kind_group.addButton(button)
            self.kind_buttons[kind] = button
            head.addWidget(button)
        outer.addLayout(head)
        grid = QGridLayout()
        grid.setHorizontalSpacing(6)
        grid.setVerticalSpacing(4)
        self.rows = []
        for row in range(3):
            caption = QLabel()
            caption.setObjectName('keyframeInfluenceValue')
            caption.setFixedWidth(caption.fontMetrics().horizontalAdvance('弹跳次') + 4)
            slider = QSlider(Qt.Horizontal)
            slider.setObjectName('keyframeInfluence')
            slider.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            value = QLabel()
            value.setObjectName('keyframeInfluenceValue')
            value.setFixedWidth(value.fontMetrics().horizontalAdvance('8.0 次/秒') + 6)
            value.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            slider.valueChanged.connect(lambda number, r=row: self._slid(r, number))
            slider.sliderReleased.connect(self.finished.emit)
            grid.addWidget(caption, row, 0)
            grid.addWidget(slider, row, 1)
            grid.addWidget(value, row, 2)
            self.rows.append((caption, slider, value))
        outer.addLayout(grid)
        self.hint = QLabel()
        self.hint.setObjectName('keyframeModifierHint')
        self.hint.setWordWrap(True)
        outer.addWidget(self.hint)
        self.record = None
        self._busy = False
        self.show_record(None, False)

    def set_compact(self, compact):
        """Narrow side panel: slimmer kind buttons, so the title beside them is not cut."""
        for button in self.kind_buttons.values():
            button.setMinimumWidth(button.fontMetrics().horizontalAdvance(button.text()) + (14 if compact else 24))

    # slider position <-> parameter value
    def _spec(self, name):
        return self.physics.PARAMETERS[self.record['kind']][name]

    def _to_slider(self, name, value):
        default, low, high = self._spec(name)
        if isinstance(default, int):
            return int(value)
        return round((value - low) / (high - low) * self.STEPS)

    def _from_slider(self, name, number):
        default, low, high = self._spec(name)
        if isinstance(default, int):
            return int(number)
        return low + (high - low) * number / self.STEPS

    def show_record(self, record, enabled, hint=''):
        self.record = dict(record) if record else None
        self._busy = True
        try:
            kind = self.record['kind'] if self.record else ''
            for key, button in self.kind_buttons.items():
                button.setChecked(key == kind)
                button.setEnabled(enabled)
            names = list(self.physics.PARAMETERS[kind]) if kind else []
            for row, (caption, slider, value) in enumerate(self.rows):
                visible = row < len(names)
                for widget in (caption, slider, value):
                    widget.setVisible(visible)
                if not visible:
                    continue
                name = names[row]
                label, tip = MODIFIER_LABELS[name]
                caption.setText(label)
                default, low, high = self._spec(name)
                if not slider.isSliderDown():
                    slider.setRange(*((int(low), int(high)) if isinstance(default, int) else (0, self.STEPS)))
                    slider.setValue(self._to_slider(name, self.record[name]))
                slider.setToolTip(tip)
                slider.setAccessibleName(label)
                slider.setEnabled(enabled)
                value.setText(modifier_text(name, self.record[name]))
            self.hint.setText(hint)
            self.hint.setVisible(bool(hint))
        finally:
            self._busy = False

    def dragging(self):
        return any(slider.isSliderDown() for _, slider, _ in self.rows)

    def _pick_kind(self, kind):
        if (self.record or {}).get('kind', '') == kind:
            self.kind_buttons[kind].setChecked(True)
            return
        self.record = self.physics.default(kind) if kind else None
        self.changed.emit(self.record, False)

    def _slid(self, row, number):
        if self._busy or not self.record:
            return
        name = list(self.physics.PARAMETERS[self.record['kind']])[row]
        self.record[name] = self._from_slider(name, number)
        self.rows[row][2].setText(modifier_text(name, self.record[name]))
        self.changed.emit(dict(self.record), self.rows[row][1].isSliderDown())


# ---------------------------------------------------------------- anchor grid
ANCHOR_SPOTS = tuple((column / 2, row / 2) for row in range(3) for column in range(3))
ANCHOR_NAMES = ('左上角', '上边中点', '右上角', '左边中点', '中心', '右边中点', '左下角', '下边中点', '右下角')
ANCHOR_TIP = '一键把锚点放到四角、四边中点或中心；画面位置保持不动'


class AnchorGrid(QWidget):
    """3×3 dots; clicking one emits ``picked(ax, ay)``. The dot of the current anchor is lit."""

    picked = Signal(float, float)

    def __init__(self, parent=None, side=40):
        super().__init__(parent)
        self.setFixedSize(side, side)
        self.setCursor(Qt.PointingHandCursor)
        self.setObjectName('videoAnchorGrid')
        self.setAccessibleName('锚点九宫格')
        self.setToolTip(ANCHOR_TIP)
        self._anchor = (.5, .5)
        self.hover = None
        self.reader = None     # optional () -> (ax, ay): the anchor boxes the grid mirrors
        self.setMouseTracking(True)

    @property
    def current(self):
        if callable(self.reader):
            return tuple(float(value) for value in self.reader())
        return self._anchor

    def set_anchor(self, ax, ay):
        value = (float(ax), float(ay))
        if value != self._anchor:
            self._anchor = value
            self.update()

    def lit_index(self):
        """Index of the dot the anchor sits on; None when it is anywhere else (then no dot is lit)."""
        current = self.current
        return next((index for index, spot in enumerate(ANCHOR_SPOTS)
                     if math.isclose(spot[0], current[0], abs_tol=.005)
                     and math.isclose(spot[1], current[1], abs_tol=.005)), None)

    def tip_for(self, index):
        """Tooltip over dot ``index`` (None: not over the grid)."""
        if index is None:
            current = self.current
            if self.lit_index() is None:
                return (f'{ANCHOR_TIP}。现在的锚点是自订位置（X {current[0] * 100:.0f}% · Y {current[1] * 100:.0f}%），'
                        '不在九个点上')
            return ANCHOR_TIP
        here = '（现在就在这里）' if index == self.lit_index() else ''
        return f'锚点放到{ANCHOR_NAMES[index]}{here}：画面位置保持不动'

    def _cells(self):
        side = self.width()
        step = (side - 8) / 2
        return [QPointF(4 + step * column, 4 + step * row) for row in range(3) for column in range(3)]

    def _index_at(self, point):
        cells = self._cells()
        index = min(range(9), key=lambda i: (cells[i].x() - point.x()) ** 2 + (cells[i].y() - point.y()) ** 2)
        return index

    def paintEvent(self, _event):
        theme = _theme()
        lit = self.lit_index()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        if not self.isEnabled():
            painter.setOpacity(.45)
        rect = QRectF(self.rect()).adjusted(.5, .5, -.5, -.5)
        painter.setPen(QPen(QColor(theme.border), 1))
        painter.setBrush(QColor(theme.input_surface))
        painter.drawRoundedRect(rect, 6, 6)
        inner = QRectF(4, 4, self.width() - 8, self.height() - 8)
        painter.setPen(QPen(QColor(theme.border), 1, Qt.DotLine))
        painter.setBrush(Qt.NoBrush)
        painter.drawRect(inner)
        for index, (cell, spot) in enumerate(zip(self._cells(), ANCHOR_SPOTS)):
            if index == lit:
                painter.setPen(Qt.NoPen)
                painter.setBrush(QColor(theme.warning))
                painter.drawEllipse(cell, 3.6, 3.6)
            else:
                painter.setPen(QPen(QColor(theme.accent if index == self.hover else theme.text_muted), 1.2))
                painter.setBrush(QColor(theme.surface))
                painter.drawEllipse(cell, 2.6 if index != self.hover else 3.2, 2.6 if index != self.hover else 3.2)
        painter.end()

    def mouseMoveEvent(self, event):
        index = self._index_at(event.position()) if self.isEnabled() else None
        if index != self.hover:
            self.hover = index
            self.setToolTip(self.tip_for(index))
            self.update()

    def leaveEvent(self, event):
        self.hover = None
        self.setToolTip(self.tip_for(None))
        self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton and self.isEnabled():
            spot = ANCHOR_SPOTS[self._index_at(event.position())]
            self.picked.emit(*spot)
