"""The opened row of the 动效 page's text view: what it does, its picture, its values and 套用, where it was clicked."""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, QSignalBlocker, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter, QPixmap
from PySide6.QtWidgets import (QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton, QSizePolicy, QToolButton,
                               QVBoxLayout, QWidget)

from ..i18n import tr
from .effects_list_data import EFFECT, MOTION, TRANSITION
from .effects_stack_ui import FxStage
from .video_inspector_widgets import _WheelSafeSlider

FRAME_MS = 90                # the picture's pace, as on the card view's stage
STEPS = 24                   # pictures in one run of an effect or a transition
ARROWS = (('left', '←', '从左'), ('right', '→', '从右'), ('up', '↑', '从上'), ('down', '↓', '从下'))


def theme():
    from ..design.theme_manager import theme_key
    from ..design.ui_theme import theme_definition
    return theme_definition(theme_key())


def star_icon(on, size=16):
    import qtawesome as qta
    from ..design.card_grid import STAR_GOLD
    return qta.icon('fa5s.star' if on else 'fa5.star', color=STAR_GOLD if on else theme().text_muted).pixmap(QSize(size, size))


class LookStage(FxStage):
    """The picture of an effect or a transition with a line that shows how far the run is."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.progress = 0.

    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        line = QRectF(10, self.height() - 8, self.width() - 20, 3)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(255, 255, 255, 90))
        painter.drawRoundedRect(line, 1.5, 1.5)
        painter.setBrush(QColor('#ffffff'))
        painter.drawEllipse(QPointF(line.left() + line.width() * self.progress, line.center().y()), 3.4, 3.4)
        painter.end()

    def _button(self):
        return QRectF(self.width() - 40, 8, 30, 30)


class _ValueRow:
    """「强度 ——●—— 100%」; ``moved`` while dragging, ``chosen`` when it is let go (or stepped with the keys)."""

    def __init__(self, value, moved, chosen):
        self.moved, self.chosen = moved, chosen           # while it is dragged; (key, value) once it is let go
        self.value, self.now = value, value.value
        self.label = QLabel(str(tr(value.label)))
        self.label.setObjectName('softLabel')
        self.number = QLabel(value.shown())
        self.number.setObjectName('fxlNumber')
        self.number.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.editor = None
        if value.kind in ('text', 'color'):
            self.editor = QLineEdit(str(value.value))
            self.editor.setAccessibleName(str(tr(value.label)))
            self.editor.textEdited.connect(self._typed)
            self.editor.editingFinished.connect(self._let_go)
            self.widget = self.editor
            self.number.setText('')
            return
        self.span = max(1e-9, value.high - value.low)
        slider = self.widget = _WheelSafeSlider(Qt.Orientation.Horizontal)
        slider.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.steps = round(self.span / 50) if value.kind == 'seconds' else round(self.span * 100) if self.span <= 8 else round(self.span)
        slider.setRange(0, max(1, self.steps))
        slider.setPageStep(max(1, self.steps // 10))
        slider.setMinimumWidth(40)
        slider.setFixedHeight(22)                         # the knob's own height and a little
        slider.setAccessibleName(str(tr(value.label)))
        self.set(value.value)

        def changed(position):
            self.now = self._read(position)
            self.number.setText(value.shown(self.now))
            moved()
            if not slider.isSliderDown():                 # the keys, the wheel
                self._let_go()
        slider.valueChanged.connect(changed)
        slider.sliderReleased.connect(self._let_go)

    def _typed(self, text):
        self.now = text
        self.moved()

    def _let_go(self):
        if self.now != self.value.value:
            self.value.value = self.now
            self.chosen(self.value.key, self.now)

    def _read(self, position):
        number = self.value.low + position * self.span / max(1, self.steps)
        return round(number) if self.value.kind in ('seconds', 'integer') else round(number, 4)

    def set(self, number):
        """Show ``number`` without telling anyone."""
        self.now = number
        if self.editor is not None:
            if not self.editor.hasFocus():
                self.editor.setText(str(number))
            return
        with QSignalBlocker(self.widget):
            self.widget.setValue(round((float(number) - self.value.low) / self.span * self.steps))
        self.number.setText(self.value.shown(number))

    @property
    def held(self):
        return self.editor.hasFocus() if self.editor is not None else self.widget.isSliderDown()


class OpenCard(QFrame):
    """Lives on the list's viewport over the open row; the view above owns the edits."""

    use = Signal()                       # 套用 / 移除, or a double click (``apply``)
    apply = Signal()
    chosen = Signal(str, object)         # a value that was let go
    starred = Signal()
    menu = Signal(object)
    resized = Signal()                   # 更多参数 was opened or closed

    def __init__(self, page, parent=None):
        super().__init__(parent)
        self.page, self.row, self.on, self.rows = page, None, False, []
        self.frames = None
        self.setObjectName('fxlCard')
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self._more, self._tight = False, False
        column = QVBoxLayout(self)
        column.setContentsMargins(9, 5, 9, 9)
        column.setSpacing(6)
        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        head.setSpacing(8)
        self.name, self.beside, self.below = QLabel(), QLabel(), QLabel()
        self.name.setObjectName('fxlName')
        self.name.setMinimumWidth(1)
        self.name.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        for label in (self.beside, self.below):
            label.setObjectName('fxlHint')
            label.setMinimumWidth(1)
        self.below.setWordWrap(True)
        self.star = QToolButton()
        self.star.setObjectName('fxlStar')
        self.star.setFixedSize(22, 22)
        self.star.setCursor(Qt.CursorShape.PointingHandCursor)
        self.star.clicked.connect(self.starred)
        head.addWidget(self.name)
        head.addWidget(self.beside, 1)
        head.addWidget(self.star)
        column.addLayout(head)
        column.addWidget(self.below)
        from ..caption_style.motion_controls_ui import MotionSample
        self.words = MotionSample(page)                    # a caption motion, on the caption's own words
        self.words.set_corner_radius(9)
        self.words.font_pixel_size = 24
        self.words.setMaximumHeight(400)
        self.words.add_replay()
        self.look = LookStage()
        self.look.replay.connect(self.replay)
        column.addWidget(self.words)
        column.addWidget(self.look)
        self.controls = QWidget()
        self.controls.setObjectName('fxlPlain')
        self.grid = QGridLayout(self.controls)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setHorizontalSpacing(8)
        self.grid.setVerticalSpacing(2)
        self.grid.setColumnStretch(1, 1)
        column.addWidget(self.controls)
        self.button = QPushButton()
        self.button.setFixedHeight(34)
        self.button.setMinimumWidth(62)
        self.button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.button.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.button.clicked.connect(self.use)
        self.more = QPushButton()
        self.more.setObjectName('fxlMore')
        self.more.setCursor(Qt.CursorShape.PointingHandCursor)
        self.more.clicked.connect(self._toggle_more)
        self.timer = QTimer(self, interval=FRAME_MS)
        self.timer.timeout.connect(self._next_picture)
        self.tick = 0
        self.refresh_theme_palette()
        self.hide()

    # ---- what it shows
    def show_row(self, row, values, on, *, way='', colour=''):
        """``on``: the selection has it, so its values are the real ones and the button takes it off."""
        fresh = self.row is None or self.row.ident != row.ident
        self.row, self.on, self.values = row, on, values
        if fresh:
            self._more = False
        self.name.setText(row.name)
        self.beside.setText(row.hint)
        self.below.setText(row.hint)
        self.setAccessibleName(row.name)
        self.setAccessibleDescription(row.hint)
        self.words.setVisible(row.family == MOTION)
        self.look.setVisible(row.family != MOTION)
        self._fill(way, colour)
        self.refresh_star()
        if row.family == MOTION:
            self.timer.stop()
        elif self.isVisible():
            self.timer.start()
        if fresh:
            self.tick = 0
        self.play()

    def _fill(self, way, colour):
        for index in reversed(range(self.grid.count())):
            widget = self.grid.takeAt(index).widget()
            if widget is not None and widget not in (self.button, self.more):
                widget.hide()
                widget.deleteLater()
        self.rows, line = [], 0
        rest = [value for value in self.values if not value.main]
        for value in self.values:
            if value.main or self._more:
                row = _ValueRow(value, self.play, self.chosen.emit)
                self.rows.append(row)
                for column, widget in enumerate((row.label, row.widget, row.number)):
                    self.grid.addWidget(widget, line, column)
                line += 1
        self.way, self.colour = way, colour
        for title, made in (('方向', self._arrows(way) if way else None), ('强调颜色', self._swatches(colour) if colour else None)):
            if made is not None:
                made.setAccessibleName(str(tr(title)))
                made.setToolTip(str(tr(title)))
                self.grid.addWidget(made, line, 0, 1, 3, Qt.AlignmentFlag.AlignLeft)
                line += 1
        self.more.setVisible(bool(rest))
        if rest:
            self.more.setText(str(tr('收起')) if self._more else str(tr('更多参数 {count}', count=len(rest))))
            self.grid.addWidget(self.more, line, 0, 1, 3, Qt.AlignmentFlag.AlignLeft)
            line += 1
        self.button.setObjectName('fxlRemove' if self.on else 'fxlApply')
        self.button.setText(str(tr('移除' if self.on else '套用')))
        self.button.style().unpolish(self.button)
        self.button.style().polish(self.button)
        if self._tight:
            self.grid.addWidget(self.button, line, 0, 1, 4)
        else:
            self.grid.addWidget(self.button, 0, 3, max(1, line), 1, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        for widget in (self.button, *(part for row in self.rows for part in (row.label, row.widget, row.number))):
            widget.show()

    def _arrows(self, way):
        host = QWidget()
        host.setObjectName('fxlPlain')
        line = QHBoxLayout(host)
        line.setContentsMargins(0, 2, 0, 2)
        line.setSpacing(5)
        for value, text, says in ARROWS:
            button = QPushButton(text)
            button.setObjectName('motionDirection')
            button.setCheckable(True)
            button.setChecked(value == way)
            button.setAccessibleName(str(tr(says)))
            button.clicked.connect(lambda _=False, value=value: self._picked('direction', value))
            line.addWidget(button)
        return host

    def _swatches(self, colour):
        host = QWidget()
        host.setObjectName('fxlPlain')
        line = QGridLayout(host)
        line.setContentsMargins(0, 2, 0, 2)
        line.setSpacing(4)
        combo = self.page.motion_word_color
        for index in range(combo.count()):
            value = str(combo.itemData(index))
            dot = QToolButton()
            dot.setFixedSize(16, 16)
            dot.setToolTip(combo.itemText(index))
            dot.setAccessibleName(combo.itemText(index))
            dot.setCursor(Qt.CursorShape.PointingHandCursor)
            ring = theme().text if value.casefold() == colour.casefold() else 'transparent'
            dot.setStyleSheet(f'QToolButton {{ background: {value}; border: 2px solid {ring}; border-radius: 8px; padding: 0; }}')
            dot.clicked.connect(lambda _=False, value=value: self._picked('color', value))
            line.addWidget(dot, index // 8, index % 8)
        return host

    def _picked(self, key, value):
        way, colour = (value, self.colour) if key == 'direction' else (self.way, value)
        self._keep()
        self._fill(way, colour)
        self.play()
        self.chosen.emit(key, value)

    def _keep(self):
        """Values already moved stay when the rows are built again."""
        for row in self.rows:
            row.value.value = row.now

    def _toggle_more(self):
        self._more = not self._more
        self._keep()
        self._fill(self.way, self.colour)
        self.resized.emit()

    def settings(self):
        """Every value as it stands: {key: value}."""
        found = {value.key: value.value for value in self.values}
        found.update({row.value.key: row.now for row in self.rows})
        if self.way:
            found['direction'] = self.way
        if self.colour:
            found['color'] = self.colour
        return found

    def follow(self, values):
        """The same row, changed elsewhere (undo, the card view, the playhead): show it unless it is being dragged."""
        fresh = {value.key: value.value for value in values}
        changed = False
        for value in self.values:
            changed |= value.value != fresh.get(value.key, value.value)
            value.value = fresh.get(value.key, value.value)
        for row in self.rows:
            if not row.held and row.value.key in fresh and row.now != fresh[row.value.key]:
                changed = True
                row.set(fresh[row.value.key])
        if changed:
            self.play()

    @property
    def held(self):
        return any(row.held for row in self.rows)

    def refresh_star(self):
        from ..caption_style.motion_card_prefs import prefs
        on = self.row is not None and prefs().is_favourite(self.row.card)
        self.star.setIcon(star_icon(on))
        says = str(tr('取消收藏' if on else '收藏'))
        self.star.setToolTip(says)
        self.star.setAccessibleName(says)

    # ---- size
    def fit(self, width):
        """Lay out for ``width``; answers the height the row needs."""
        inner = max(60, width - 18)
        if (inner < 215) != self._tight:                  # 套用 goes under the values
            self._tight = not self._tight
            self._keep()
            self._fill(self.way, self.colour)
        says = self.beside.fontMetrics().horizontalAdvance(self.row.hint)
        short = self.name.sizeHint().width() + says + 50 <= inner
        self.beside.setText(self.row.hint if short else '')
        self.below.setVisible(not short and bool(self.row.hint))
        tall = max(84, min(176, round(inner * (.40 if self.row.family == MOTION else .46))))
        for stage in (self.words, self.look):
            stage.setFixedHeight(tall)
        self.grid.activate()                              # its rows were just made: no size of the last ones
        self.controls.updateGeometry()
        self.layout().invalidate()
        self.layout().activate()
        return self.layout().totalHeightForWidth(width) if self.layout().hasHeightForWidth() else self.layout().totalSizeHint().height()

    # ---- the picture
    def play(self):
        """Show the values as they stand, from the start for a caption."""
        if self.row is None or not self.isVisible():
            return
        if self.row.family == MOTION:
            self.page.motion_inspector.workflow.play_on(self.words, self.row.stage, self.row.key, self.settings())
        else:
            self._paint_look()

    def replay(self):
        self.tick = 0
        self._paint_look()

    def _next_picture(self):
        if self.row is None or self.row.family == MOTION:
            return
        if self.tick % 11 == 0 and self.frames is not None:
            self.frames.request()
        self.tick += 1
        self._paint_look()

    def _paint_look(self):
        from ..playback import video_effects_engine as engine
        if self.frames is None or self.row is None or not self.isVisible():
            return
        first, second = self.frames.pair()
        phase = self.tick % STEPS / (STEPS - 1)
        settings = self.settings()
        settings.pop('duration', None) if self.row.family == TRANSITION else None
        try:
            frame = (engine.render_effect(self.row.key, first, phase, settings, previous=second) if self.row.family == EFFECT
                     else engine.render_transition(self.row.key, first, second, phase, settings))
            pixmap = QPixmap.fromImage(engine.to_qimage(frame))
        except Exception:  # noqa: BLE001 - one effect that cannot draw must not stop the list
            pixmap = QPixmap()
        self.look.progress = phase
        self.look.show_frame(pixmap)

    def showEvent(self, event):
        super().showEvent(event)
        if self.row is not None and self.row.family != MOTION:
            self.timer.start()
        self.play()

    def hideEvent(self, event):
        self.timer.stop()
        super().hideEvent(event)

    # ---- mouse, keys, colours
    def mousePressEvent(self, event):
        event.accept()                                   # not a click on the list below

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.apply.emit()
        event.accept()

    def contextMenuEvent(self, event):
        self.menu.emit(event.globalPos())
        event.accept()

    def refresh_theme_palette(self):
        from ..design.ui_theme import blend_hex
        t = theme()
        self.setStyleSheet(f'''QFrame#fxlCard {{ background: {t.accent_soft}; border: 1.5px solid {t.accent}; border-radius: 10px; }}
            QWidget#fxlPlain {{ background: transparent; }}
            QFrame#fxlCard QLabel {{ background: transparent; border: 0; color: {t.text_secondary}; font-size: 12px; }}
            QLabel#fxlName {{ color: {t.text}; font-size: 14px; font-weight: 700; }}
            QLabel#fxlNumber {{ color: {t.text}; font-size: 12px; min-width: 38px; }}
            QToolButton#fxlStar {{ background: transparent; border: 0; border-radius: 6px; }}
            QToolButton#fxlStar:hover {{ background: {blend_hex(t.accent_soft, t.text, .12)}; }}
            QPushButton#fxlMore {{ background: transparent; border: 0; color: {t.accent_text}; padding: 0; font-size: 12px;
                min-height: 20px; max-height: 20px; min-width: 0; text-align: left; font-weight: 600; }}
            QPushButton#fxlMore:hover {{ color: {t.text}; }}
            QPushButton#fxlApply {{ background: {t.accent}; color: {t.text_on_accent}; border: 0; border-radius: 9px;
                padding: 0 14px; font-size: 13px; font-weight: 700; }}
            QPushButton#fxlApply:hover {{ background: {t.accent_hover}; }}
            QPushButton#fxlApply:pressed {{ background: {t.accent_pressed}; }}
            QPushButton#fxlRemove {{ background: {blend_hex(t.accent_soft, t.text, .1)}; color: {t.text}; border: 0; border-radius: 9px;
                padding: 0 14px; font-size: 13px; font-weight: 600; }}
            QPushButton#fxlRemove:hover {{ background: {blend_hex(t.accent_soft, t.text, .2)}; }}
            QPushButton#fxlApply:focus, QPushButton#fxlRemove:focus {{ border: 2px solid {t.text}; }}''')
        self.refresh_star()
        self.words.refresh_theme_palette()


__all__ = ['OpenCard', 'star_icon', 'theme']
