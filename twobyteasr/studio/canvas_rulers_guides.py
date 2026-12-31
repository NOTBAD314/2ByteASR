"""Picture-space rulers and non-rendering alignment guides for the sequence monitor."""
from __future__ import annotations

from dataclasses import asdict, dataclass
import math
import uuid

from PySide6.QtCore import QEvent, QObject, QPoint, QPointF, QRect, QSettings, QSignalBlocker, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QKeySequence, QPainter, QPen, QRegion, QShortcut
from PySide6.QtWidgets import QApplication, QToolButton, QWidget

from ..timeline.parenting import on_canvas


@dataclass
class Guide:
    axis: str
    fraction: float
    locked: bool = False
    key: str = ''

    def __post_init__(self):
        if self.axis not in ('x', 'y') or not math.isfinite(self.fraction) or not 0 <= self.fraction <= 1:
            raise ValueError('参考线坐标超出画布')
        self.key = self.key or uuid.uuid4().hex


VISIBLE_KEY, PERCENT_KEY = 'studio/canvas_rulers_visible', 'studio/canvas_rulers_percent'
GUIDES_ONLY_KEY = 'studio/canvas_guides_only'


def _stored(key):
    """Off unless the user switched it on before (2026-12-04, user: rulers are for those who ask)."""
    value = QSettings('2ByteASR', '2ByteASR').value(key, False)
    return value if isinstance(value, bool) else str(value).lower() in ('1', 'true', 'yes')


PRESETS = {'中心': (('x', .5), ('y', .5)), 'B站安全区': (('y', .25), ('y', .85)),
           '抖音安全框': (('x', .08), ('x', .8), ('y', .10), ('y', .78))}


def snap_point(x, y, width, height, guides=(), tolerance=(6., 6.)):
    def nearest(value, span, axis, radius):
        if span <= 0: return value
        targets = [span*.5, *(line.fraction*span for line in guides if line.axis == axis)]
        target = min(targets, key=lambda point: abs(value-point))
        return target if abs(value-target) <= radius else value
    return nearest(x, width, 'x', tolerance[0]), nearest(y, height, 'y', tolerance[1])


class CanvasRulers(QWidget):
    gutter = 18
    guides_changed = Signal()
    lent = False                    # the picture is in another window to be watched (``review_player``)

    def __init__(self, picture, document_size=(1920, 1080)):
        self.floating = QApplication.platformName() == 'windows'
        flags = (Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowDoesNotAcceptFocus
                 if self.floating else Qt.WindowType.Widget)
        super().__init__(picture, flags)
        self.setObjectName('canvasRulersGuides')
        self.picture = picture; self.document_size = document_size; self.project = None
        self.guides = []; self.drag = None; self.percent = _stored(PERCENT_KEY); self.magnet = True
        self.guides_only = _stored(GUIDES_ONLY_KEY)    # 2026-12-17 (user): the lines without the two rulers
        self.blocked = None          # callable: True while the project loads (no rulers over the loading card)
        self._drag_point = None; self._editor = None
        self.setAttribute(Qt.WidgetAttribute.WA_DontCreateNativeAncestors)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.requested = _stored(VISIBLE_KEY)
        self._owners = []
        self._gate_timer = QTimer(self, interval=250)
        self._gate_timer.timeout.connect(self._sync_geometry)
        self._sync_timer = QTimer(self, singleShot=True, interval=0)
        self._sync_timer.timeout.connect(self._sync_geometry)
        self.setMouseTracking(True)
        self._watch_ancestors()
        self.setToolTip('从上标尺向下或从左标尺向右拖出参考线，拖回标尺收掉；双击输入位置，右键锁定、删除或隐藏标尺')
        self._sync_geometry()

    def _watch_ancestors(self):
        from shiboken6 import isValid
        owners = []
        widget = self.picture if isValid(self.picture) else None
        while widget is not None:
            owners.append(widget)
            widget = widget.parentWidget()
        # 2026-12-08: a former ancestor can be gone by now. The export page borrows the
        # picture and is deleted right after handing it back; Qt runs that deletion before
        # the queued re-sync, so the old list still named the page's frames. Touching one
        # raised 「Internal C++ object (QFrame) already deleted」, the list was never
        # replaced, and every later project open failed at 建立时间轴. A deleted widget
        # has already dropped its event filters.
        for widget in self._owners:
            if isValid(widget) and widget not in owners: widget.removeEventFilter(self)
        for widget in owners:
            if widget not in self._owners: widget.installEventFilter(self)
        self._owners = owners

    def set_requested(self, visible, remember=True):
        self.requested = bool(visible)
        if remember: QSettings('2ByteASR', '2ByteASR').setValue(VISIBLE_KEY, self.requested)
        self._sync_geometry()

    @property
    def edge(self):
        """How far the rulers reach into the picture: nothing when only the lines are shown."""
        return 0 if self.guides_only else self.gutter

    def set_guides_only(self, only):
        self.guides_only = bool(only)
        QSettings('2ByteASR', '2ByteASR').setValue(GUIDES_ONLY_KEY, self.guides_only)
        self._sync_geometry()

    def add_guide(self, axis):
        """A line of one's own without pulling it off a ruler: in the middle, or beside a line there."""
        taken = [line.fraction for line in self.guides if line.axis == axis]
        at = next((f for f in (.5, 1/3, 2/3, .25, .75, .4, .6, .1, .9) if all(abs(f-other) > .01 for other in taken)), .5)
        self.guides.append(Guide(axis, at))
        self.persist()

    def _held_back(self):
        """No picture to measure yet: a project is opening, or none is open."""
        if self.project is None: return True
        try: return bool(self.blocked and self.blocked())
        except RuntimeError: return True

    def _sync_geometry(self):
        from shiboken6 import isValid
        self._watch_ancestors()
        picture = self.picture
        if not isValid(picture):
            self._gate_timer.stop(); self.hide()
            return
        if not (self.requested or self.safe_canvas) and self.isHidden():
            # 2026-12-08: switched off. Every divider step resized the picture and re-measured,
            # re-masked and repainted the hidden rulers; set_requested(True) measures again.
            self._gate_timer.stop()
            return
        origin = picture.mapToGlobal(QPoint()) if self.floating else QPoint()
        self.setGeometry(QRect(origin, picture.size()))
        self.redraw()
        held = (self.requested or self.safe_canvas) and self._held_back()
        # 2026-12-04 (user: the rulers showed over the loading card, before the picture): they
        # come with the picture, once the project is open.
        if held != self._gate_timer.isActive():
            self._gate_timer.start() if held else self._gate_timer.stop()
        visible = ((self.safe_canvas or (self.requested and (not self.guides_only or bool(self.guides)))) and not held and not self.lent
                   and (not self.floating or (picture.isVisible() and not picture.window().isMinimized())))
        self.setVisible(visible)
        if visible: self.raise_()
        elif self._editor is not None: self._editor.close()

    def sync_safe_area(self):
        from ..projects.caption_canvas import picture_size
        self.safe_canvas = bool(self.project and self.project.studio_state.get('portrait_canvas'))
        if self.project:
            self.document_size = picture_size(self.project) or (1920,1080)
        self._sync_geometry()

    def safe_rect(self):
        from ..caption_style.canvas_flow import safe_area
        from ..caption_style.portrait_layout import fit
        from PySide6.QtCore import QRectF
        area = fit(QRectF(0,0,*self.document_size),QRectF(self.rect()))
        return safe_area(area.width(),area.height()).translated(area.topLeft()).toAlignedRect()

    safe_canvas = False

    def bind(self, project):
        if project is self.project: return
        self.project = project; self.drag = None; self.guides = []
        if project:
            self.document_size = (project.media.width or 1920, project.media.height or 1080)
            for row in project.studio_state.get('canvas_guides', []):
                try: self.guides.append(Guide(**row))
                except (TypeError, ValueError): continue
        self.sync_safe_area(); self.guides_changed.emit()

    def persist(self):
        if self.project:
            from ..projects.studio_runtime_state import DirtyDomain as D, state_for
            with state_for(self.project).transaction(self.project, action_id='canvas_guides', dirty=D.AUTOSAVE):
                self.project.studio_state['canvas_guides'] = [asdict(line) for line in self.guides]
        if self.guides_only: self._sync_geometry()      # shown only while there are lines
        else: self.redraw()
        self.guides_changed.emit()

    def preset(self, name):
        for index, (axis, fraction) in enumerate(PRESETS[name]):
            key = f'preset:{name}:{index}'
            if not any(line.key == key for line in self.guides):
                self.guides.append(Guide(axis, fraction, key=key))
        self.persist()

    def preset_active(self, name):
        return all(any(line.key == f'preset:{name}:{index}' for line in self.guides)
                   for index in range(len(PRESETS[name])))

    def toggle_preset(self, name, was_visible):
        if was_visible and self.preset_active(name):
            self.guides = [line for line in self.guides if line.locked or not line.key.startswith(f'preset:{name}:')]
            self.persist()
        else:
            self.preset(name)

    def snap(self, x, y, width, height, radius=6.):
        if not self.magnet or self.isHidden(): return x, y
        return snap_point(x, y, width, height, self.guides,
                          (radius*width/max(1, self.width()), radius*height/max(1, self.height())))

    def coordinate(self, line):
        return round(line.fraction*((self.width() if line.axis == 'x' else self.height())-1))

    def near(self, point):
        def distance(line):
            return abs((point.x() if line.axis == 'x' else point.y())-self.coordinate(line))
        nearest = min(self.guides, key=distance, default=None)
        return nearest if nearest and distance(nearest) <= 4 else None

    def redraw(self):
        region = QRegion(0, 0, self.width(), self.edge) | QRegion(0, 0, self.edge, self.height())
        for line in self.guides:
            coord = self.coordinate(line)
            region |= QRegion(coord-3, 0, 7, self.height()) if line.axis == 'x' else QRegion(0, coord-3, self.width(), 7)
        chip = self._chip_rect()
        if chip is not None: region |= QRegion(chip.adjusted(-2, -2, 2, 2))
        if self.safe_canvas:
            if not self.requested:
                region = QRegion()
            rect = self.safe_rect()
            region |= QRegion(rect.adjusted(-2,-2,2,2))-QRegion(rect.adjusted(2,2,-2,-2))
        self.setAttribute(Qt.WA_TransparentForMouseEvents, self.safe_canvas and not self.requested)
        if not region.isEmpty(): self.setMask(region)       # an empty mask would mean "all of it"
        self.update()

    def readout(self, line):
        """'X 562 px · 29.3%': both units while a line moves (user: no live value)."""
        pixels = self.document_size[0 if line.axis == 'x' else 1]
        return f"{line.axis.upper()} {round(line.fraction*pixels)} px · {line.fraction*100:.1f}%"

    def _chip_rect(self):
        line, point = self.drag, self._drag_point
        if line is None or point is None: return None
        metrics = self.fontMetrics()
        width, height = metrics.horizontalAdvance(self.readout(line))+18, metrics.height()+8
        pos = self.coordinate(line)
        if line.axis == 'x':
            left = pos+10 if pos+10+width <= self.width() else pos-10-width
            top = min(max(self.gutter+4, round(point.y())-height//2), max(self.gutter+4, self.height()-height-4))
        else:
            top = pos+10 if pos+10+height <= self.height() else pos-10-height
            left = min(max(self.gutter+4, round(point.x())-width//2), max(self.gutter+4, self.width()-width-4))
        return QRect(left, top, width, height)

    def eventFilter(self, owner, event):
        if owner in self.__dict__.get('_owners', ()):   # empty while the rulers are being torn down
            kind = event.type()
            if self.floating and kind == QEvent.Type.Hide:
                self.hide()
            if kind in (QEvent.Type.Resize, QEvent.Type.Move) and owner is self.picture and self.isVisible():
                # 2026-12-08: the floating rulers are their own window; follow the picture in
                # the same turn as its resize (the queued re-sync lagged a divider step behind).
                self._sync_timer.stop()
                self._sync_geometry()
            elif kind in (QEvent.Type.Resize, QEvent.Type.Move, QEvent.Type.Show, QEvent.Type.Hide,
                          QEvent.Type.WindowStateChange, QEvent.Type.ParentChange, QEvent.Type.DevicePixelRatioChange):
                self._sync_timer.start()
        return False

    def paintEvent(self, event):
        painter = QPainter(self); edge = self.edge
        if self.safe_canvas:
            painter.setPen(QPen(QColor('#73e7cd'), 2, Qt.DashLine))
            painter.drawRect(self.safe_rect())
            if not self.requested:
                painter.end()
                return
        painter.fillRect(0, 0, self.width(), edge, QColor('#1c2837'))
        painter.fillRect(0, 0, edge, self.height(), QColor('#1c2837'))
        font = painter.font(); font.setPixelSize(10); painter.setFont(font)
        for axis, extent, pixels in (() if self.guides_only else (
                ('x', self.width(), self.document_size[0]), ('y', self.height(), self.document_size[1]))):
            painter.save()
            if axis == 'y': painter.translate(self.gutter, 0); painter.rotate(90)
            span = 100 if self.percent else max(1, pixels)
            ideal = max(1e-6, span*55/max(1,extent)); scale = 10**math.floor(math.log10(ideal))
            step = next(unit for unit in (1, 2, 5, 10) if unit*scale >= ideal)*scale
            for index in range(1, int(span/step*5)+1):
                value = index*step/5; pos = round(value/span*(extent-1)); major = index%5 == 0
                painter.setPen(QColor('#adbed2')); painter.drawLine(pos, self.gutter-(6 if major else 3), pos, self.gutter-1)
                if major: painter.drawText(pos+2, 10, f'{value:g}' + ('%' if self.percent else ''))
            painter.restore()
        for line in self.guides:
            pos = self.coordinate(line)
            ends = (pos, edge, pos, self.height()) if line.axis == 'x' else (edge, pos, self.width(), pos)
            painter.setPen(QPen(QColor('#251228'), 4)); painter.drawLine(*ends)
            color = '#ff40c8' if line.key.startswith('preset:中心:') else '#43edf2'
            painter.setPen(QPen(QColor('#ffcb77' if line.locked else color), 2,
                                Qt.PenStyle.DashLine if line.locked else Qt.PenStyle.SolidLine)); painter.drawLine(*ends)
        chip = self._chip_rect()
        if chip is not None:
            painter.setFont(self.font()); painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(QPen(QColor('#43edf2'), 1)); painter.setBrush(QColor('#141a24'))
            painter.drawRoundedRect(chip, 6, 6)
            painter.setPen(QColor('#f2f6fb')); painter.drawText(chip, Qt.AlignmentFlag.AlignCenter, self.readout(self.drag))
        painter.end()

    def _move(self, point):
        line = self.drag
        if line:
            value, span = (point.x(), self.width()) if line.axis == 'x' else (point.y(), self.height())
            line.fraction = max(0., min(1., value/max(1, span-1))); self._drag_point = QPointF(point); self.redraw()

    def mousePressEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton: return super().mousePressEvent(event)
        point = event.position(); self.drag = None
        if self.guides_only: pass
        elif point.y() < self.gutter and point.x() >= self.gutter: self.drag = Guide('y', 0.)
        elif point.x() < self.gutter and point.y() >= self.gutter: self.drag = Guide('x', 0.)
        if self.drag: self.guides.append(self.drag)
        else:
            line = self.near(point); self.drag = line if line and not line.locked else None
        if self.drag: self.grabMouse(); self._move(point); event.accept()

    def mouseMoveEvent(self, event):
        if self.drag: self._move(event.position())
        else:
            line = self.near(event.position())
            cursor = Qt.CursorShape.ArrowCursor
            if line and not line.locked: cursor = Qt.CursorShape.SizeHorCursor if line.axis == 'x' else Qt.CursorShape.SizeVerCursor
            self.setCursor(cursor)

    def mouseReleaseEvent(self, event):
        if self.drag and event.button() == Qt.MouseButton.LeftButton:
            self._move(event.position()); line = self.drag
            self.drag = self._drag_point = None; self.releaseMouse()
            # Pulled back onto its ruler (or out of the picture without rulers): the line is put away.
            back = event.position().x() < self.edge if line.axis == 'x' else event.position().y() < self.edge
            if back and line in self.guides: self.guides.remove(line)
            self.persist()

    def mouseDoubleClickEvent(self, event):
        line = self.near(event.position())
        if not line or line.locked: return
        self.edit_position(line, event.globalPosition().toPoint())

    def edit_position(self, line, at):
        """A small card of the app's own (2026-12-04, user: the Windows box, and three decimals,
        were out of place): whole pixels, or tenths of a percent."""
        if self._editor is not None: self._editor.close()
        self._editor = GuidePositionCard(self, line); self._editor.show_at(at)
        return self._editor

    def contextMenuEvent(self, event):
        from ..design.studio_theme import create_studio_menu
        line = self.near(event.pos())
        menu = create_studio_menu(self)
        lock = remove = exact = None
        if line:
            exact = menu.addAction('输入位置…'); exact.setEnabled(not line.locked)
            lock = menu.addAction('解锁' if line.locked else '锁定'); remove = menu.addAction('删除这条参考线')
            remove.setEnabled(not line.locked); menu.addSeparator()
        clear = menu.addAction('清除全部参考线'); clear.setEnabled(any(not each.locked for each in self.guides))
        only = menu.addAction('显示标尺' if self.guides_only else '只显示参考线，收起标尺')
        hide = menu.addAction('隐藏标尺和参考线    Ctrl+R')
        action = menu.exec(event.globalPos())
        if action is None: return
        if action == only:
            switch = getattr(self, 'actions', {}).get('guides_only')
            switch.trigger() if switch is not None else self.set_guides_only(not self.guides_only)
            return
        if action == hide:
            toggle = getattr(self, 'actions', {}).get('shown')
            toggle.setChecked(False) if toggle is not None else self.set_requested(False)
            return
        if action == exact: self.edit_position(line, event.globalPos()); return
        if action == lock: line.locked = not line.locked
        elif action == remove: self.guides.remove(line)
        elif action == clear: self.guides = [each for each in self.guides if each.locked]
        self.persist()


class GuidePositionCard(QWidget):
    """Type where a guide sits: themed, closes on Enter / Esc / a click elsewhere."""

    def __init__(self, rulers, line):
        from PySide6.QtWidgets import QHBoxLayout, QLabel, QLineEdit
        from ..design.studio_theme import _active_theme
        super().__init__(rulers.window(), Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.NoDropShadowWindowHint)
        self.setObjectName('guidePositionCard'); self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.rulers, self.line = rulers, line
        self.percent = rulers.percent
        self.limit = 100. if self.percent else float(rulers.document_size[0 if line.axis == 'x' else 1])
        t = _active_theme(None)
        self.setStyleSheet(f"""
            QWidget#guidePositionCard {{ background: {t.surface_elevated}; border: 1px solid {t.border}; border-radius: 10px; }}
            QLabel {{ color: {t.text_secondary}; background: transparent; }}
            QLineEdit {{ background: {t.surface}; color: {t.text}; border: 1px solid {t.border}; border-radius: 7px;
                padding: 4px 8px; min-height: 22px; selection-background-color: {t.accent}; }}
            QLineEdit:focus {{ border-color: {t.accent}; }}
        """)
        row = QHBoxLayout(self); row.setContentsMargins(12, 9, 12, 9); row.setSpacing(8)
        row.addWidget(QLabel(('竖线 X' if line.axis == 'x' else '横线 Y'), self))
        self.field = QLineEdit(self); self.field.setFixedWidth(76); self.field.setAlignment(Qt.AlignmentFlag.AlignRight)
        value = line.fraction*self.limit
        self.field.setText(f'{value:.1f}'.rstrip('0').rstrip('.') if self.percent else str(round(value)))
        self.field.setAccessibleName('参考线位置'); row.addWidget(self.field)
        self.unit = QLabel('%' if self.percent else f'px / {round(self.limit)}', self); row.addWidget(self.unit)
        self.field.returnPressed.connect(self.accept)

    def show_at(self, point):
        self.adjustSize(); self.move(point + QPoint(12, 12)); self.show()
        self.field.setFocus(Qt.FocusReason.PopupFocusReason); self.field.selectAll()

    def accept(self):
        try: value = float(self.field.text().replace('%', '').replace('px', '').strip())
        except ValueError: self.close(); return
        value = max(0., min(self.limit, value))
        if self.line in self.rulers.guides:
            self.line.fraction = value/self.limit; self.rulers.persist()
        self.close()

    def closeEvent(self, event):
        if self.rulers._editor is self: self.rulers._editor = None
        super().closeEvent(event)


class LayerDragSnap(QObject):
    def __init__(self, owner, rulers):
        super().__init__(owner); self.rulers = rulers; owner.installEventFilter(self)

    def eventFilter(self, scene, event):
        if event.type() != QEvent.Type.MouseMove or not self.rulers.magnet or self.rulers.isHidden(): return False
        drag = scene._drag
        if not drag or drag['hit'].kind != 'move' or event.modifiers() & Qt.KeyboardModifier.AltModifier: return False
        width, height = max(1, scene.width()), max(1, scene.height())
        # 2026-12-09: the place seen on the canvas snaps; a child's parents are taken out again by the scene.
        values = on_canvas(drag['transform'], width, height); delta = event.position()-drag['start']
        values['position_x'], values['position_y'] = self.rulers.snap(
            values.get('position_x', .5)+delta.x()/width, values.get('position_y', .5)+delta.y()/height, 1., 1.)
        scene.show_dragged(values); event.accept()
        return True


PRESET_HINTS = {'中心': 'x 50% · y 50%', 'B站安全区': 'y 25% · y 85%', '抖音安全框': 'x 8% · 80% · y 10% · 78%'}


class _KeepOpen(QObject):
    """Ticking a switch in the ruler panel keeps the panel open."""

    def eventFilter(self, menu, event):
        if event.type() == QEvent.Type.MouseButtonRelease and event.button() == Qt.MouseButton.LeftButton:
            action = menu.actionAt(event.position().toPoint())
            if action is not None and action.isEnabled() and action.isCheckable():
                action.trigger(); return True
        return False


class RulerPanel(QWidget):
    """The 标尺 card (design B): switch with Ctrl R, 像素 / 百分比, preset rows with their
    lines, 吸附 switch, a hint. Every control triggers the matching QAction."""

    def __init__(self, shown, units, presets, snap, only, add_guide):
        from PySide6.QtWidgets import QCheckBox, QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout
        from ..design.studio_theme import _active_theme
        from ..design.ui_widgets import SwitchControl
        super().__init__()
        self.setObjectName('rulerPanel')
        self.setFixedWidth(330)
        self.shown_action, self.unit_actions, self.preset_actions, self.snap_action = shown, units, presets, snap
        self.only_action = only
        t = _active_theme(None)
        self.setStyleSheet(f"""
            QWidget#rulerPanel {{ background: transparent; }}
            QLabel {{ color: {t.text}; background: transparent; }}
            QLabel[muted="true"] {{ color: {t.text_muted}; font-size: 11px; }}
            QLabel#rulerTitle {{ font-weight: 700; font-size: 13px; }}
            QFrame#rulerUnits {{ background: {t.surface}; border-radius: 8px; }}
            QFrame#rulerUnits QPushButton {{ background: transparent; color: {t.text_secondary}; border: 0;
                border-radius: 6px; padding: 5px 0; min-height: 22px; }}
            QFrame#rulerUnits QPushButton:checked {{ background: {t.surface_elevated}; color: {t.text}; font-weight: 700; }}
            QPushButton#rulerAdd {{ background: {t.surface}; color: {t.text_secondary}; border: 1px solid {t.border};
                border-radius: 6px; padding: 3px 12px; min-height: 22px; }}
            QPushButton#rulerAdd:hover {{ color: {t.text}; border-color: {t.border_strong}; }}
            QFrame#rulerPresetRow {{ border-radius: 8px; }}
            QFrame#rulerPresetRow:hover {{ background: {t.selected}; }}
            QFrame#rulerLine {{ background: {t.border}; max-height: 1px; }}
        """)
        layout = QVBoxLayout(self); layout.setContentsMargins(14, 12, 14, 12); layout.setSpacing(8)

        def line():
            rule = QFrame(self); rule.setObjectName('rulerLine'); rule.setFixedHeight(1); layout.addWidget(rule)

        def switch(action):
            widget = SwitchControl('', self); widget.setMinimumHeight(28); widget.setFixedSize(50, 28)
            widget.setAccessibleName(action.text()); widget.setToolTip(action.toolTip() or action.text())
            widget.clicked.connect(lambda checked, act=action: act.isChecked() != checked and act.trigger())
            return widget

        head = QHBoxLayout()
        title = QLabel('标尺与参考线', self); title.setObjectName('rulerTitle'); head.addWidget(title, 1)
        key = QLabel('Ctrl R', self); key.setProperty('muted', True); head.addWidget(key)
        self.shown_switch = switch(shown); head.addWidget(self.shown_switch)
        layout.addLayout(head)
        row = QHBoxLayout(); row.setSpacing(10)
        words = QVBoxLayout(); words.setSpacing(0)
        label = QLabel('只显示参考线', self); label.setStyleSheet('font-weight: 700;'); words.addWidget(label)
        hint = QLabel('收起上、左两条标尺，只留下线', self); hint.setProperty('muted', True); words.addWidget(hint)
        row.addLayout(words, 1)
        self.only_switch = switch(only); row.addWidget(self.only_switch)
        layout.addLayout(row)
        row = QHBoxLayout(); row.setSpacing(6)
        row.addWidget(QLabel('加一条线', self)); row.addStretch(1)
        self.add_buttons = {}
        for axis, text in (('x', '竖线'), ('y', '横线')):
            button = QPushButton(text, self); button.setObjectName('rulerAdd'); button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.clicked.connect(lambda _=False, key=axis: add_guide(key))
            row.addWidget(button); self.add_buttons[axis] = button
        layout.addLayout(row)
        row = QHBoxLayout(); row.setSpacing(10)
        row.addWidget(QLabel('单位', self))
        box = QFrame(self); box.setObjectName('rulerUnits')
        segments = QHBoxLayout(box); segments.setContentsMargins(3, 3, 3, 3); segments.setSpacing(2)
        self.unit_buttons = {}
        for percent, action in units.items():
            button = QPushButton(action.text(), box); button.setCheckable(True); button.setAutoExclusive(True)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.clicked.connect(lambda _=False, act=action: act.isChecked() or act.trigger())
            segments.addWidget(button, 1); self.unit_buttons[percent] = button
        row.addWidget(box, 1); layout.addLayout(row)
        line()
        caption = QLabel('预设（可同时开几组）', self); caption.setProperty('muted', True); layout.addWidget(caption)
        self.preset_boxes = {}
        for name, action in presets.items():
            item = QFrame(self); item.setObjectName('rulerPresetRow'); item.setToolTip(action.toolTip())
            line_box = QHBoxLayout(item); line_box.setContentsMargins(6, 4, 6, 4); line_box.setSpacing(10)
            check = QCheckBox(item); check.setAccessibleName(name)
            check.clicked.connect(lambda checked, act=action: act.isChecked() != checked and act.trigger())
            line_box.addWidget(check)
            words = QVBoxLayout(); words.setSpacing(0)
            label = QLabel(name, item); label.setStyleSheet('font-weight: 700;'); words.addWidget(label)
            hint = QLabel(PRESET_HINTS[name], item); hint.setProperty('muted', True); words.addWidget(hint)
            line_box.addLayout(words, 1)
            item.mouseReleaseEvent = lambda event, act=action: act.trigger()
            layout.addWidget(item); self.preset_boxes[name] = check
        line()
        row = QHBoxLayout(); row.setSpacing(10)
        words = QVBoxLayout(); words.setSpacing(0)
        label = QLabel('吸附', self); label.setStyleSheet('font-weight: 700;'); words.addWidget(label)
        hint = QLabel('拖位置时吸到中心和参考线；按住 Alt 暂停', self); hint.setProperty('muted', True); words.addWidget(hint)
        row.addLayout(words, 1)
        self.snap_switch = switch(snap); row.addWidget(self.snap_switch)
        layout.addLayout(row)
        line()
        note = QLabel('从上 / 左标尺拖出参考线，拖回标尺（或拖出画面）就收掉；双击线输入位置，右键锁定或删除。', self)
        note.setProperty('muted', True); note.setWordWrap(True); layout.addWidget(note)
        for action in (shown, snap, only, *units.values(), *presets.values()):
            action.toggled.connect(self.sync)
        self.sync()

    def sync(self, *_):
        pairs = [(self.shown_switch, self.shown_action), (self.snap_switch, self.snap_action),
                 (self.only_switch, self.only_action),
                 *((self.unit_buttons[key], action) for key, action in self.unit_actions.items()),
                 *((self.preset_boxes[name], action) for name, action in self.preset_actions.items())]
        for widget, action in pairs:
            if widget.isChecked() != action.isChecked():
                with QSignalBlocker(widget): widget.setChecked(action.isChecked())


def install_guides(page, row=None):
    """Rulers over the sequence picture. 2026-12-03 (user, design B): the
    switches live in one 「标尺」 button on the transport bar instead of a row
    above the picture; ``page.ruler_button`` is placed by the workspace."""
    from PySide6.QtGui import QAction, QActionGroup
    from PySide6.QtWidgets import QWidgetAction
    from ..design.studio_theme import create_studio_menu
    from ..design.themed_icons import install_themed_icon
    from ..design.tool_menu import set_click_menu
    rulers = CanvasRulers(page.video); page.canvas_guides = rulers; page.snap_canvas_point = rulers.snap

    def opening():
        session = page.window().__dict__.get('_studio_loading_session')
        if session is not None and (getattr(session, 'active', False) or session.view.isVisible()): return True
        readiness = page.__dict__.get('_readiness')
        return readiness is not None and bool(getattr(readiness, 'active', False)) and not getattr(readiness, 'ready', True)
    rulers.blocked = opening
    button = QToolButton(); button.setObjectName('rangeAction'); button.setText('标尺')
    button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon); button.setProperty('menuOnly', True)
    button.setToolTip('标尺与参考线：显示开关 (Ctrl+R)、单位、预设和吸附')
    menu = create_studio_menu(button, theme_on_show=True); menu.setObjectName('rulerMenu'); menu.setToolTipsVisible(True)
    keep = _KeepOpen(menu); menu.installEventFilter(keep); menu._keep_open = keep
    # 2026-12-03 (design B card): the QActions stay the model (tests, Ctrl+R);
    # the menu shows one card whose widgets drive and mirror them.
    shown = QAction('显示标尺和参考线', menu); shown.setCheckable(True); shown.setChecked(rulers.requested)
    units = QActionGroup(menu); units.setExclusive(True); unit_actions = {}
    for percent, label in ((False, '像素'), (True, '百分比')):
        action = QAction(label, menu); action.setCheckable(True); action.setChecked(percent == rulers.percent)
        units.addAction(action); unit_actions[percent] = action
    presets = {}
    for name in PRESETS:
        action = QAction(name, menu); action.setCheckable(True)
        action.setToolTip('再点一次收回这组线；锁定过的线会留下'); presets[name] = action
    snap = QAction('吸附到中心和参考线', menu); snap.setCheckable(True); snap.setChecked(rulers.magnet)
    snap.setToolTip('拖字幕位置或画面图层时吸附；按住 Alt 暂停')
    only = QAction('只显示参考线', menu); only.setCheckable(True); only.setChecked(rulers.guides_only)
    only.setToolTip('收起上、左两条标尺，只留下参考线')
    def add_guide(axis):
        show(True); rulers.add_guide(axis)
    card = RulerPanel(shown, unit_actions, presets, snap, only, add_guide)
    holder = QWidgetAction(menu); holder.setDefaultWidget(card); menu.addAction(holder); rulers.panel = card

    def paint():
        install_themed_icon(button, 'fa5s.ruler-combined', 'accent' if rulers.requested else 'secondary')
        button.setProperty('active', rulers.requested); button.style().unpolish(button); button.style().polish(button)
    def show(visible):
        rulers.set_requested(visible)
        with QSignalBlocker(shown): shown.setChecked(visible)
        paint(); card.sync()
    def units_changed(action):
        rulers.percent = action is unit_actions[True]
        QSettings('2ByteASR', '2ByteASR').setValue(PERCENT_KEY, rulers.percent); show(True); rulers.update()
    def apply_preset(name):
        was_visible = rulers.requested
        show(True); rulers.toggle_preset(name, was_visible)
    def refresh_presets():
        for name, action in presets.items():
            with QSignalBlocker(action): action.setChecked(rulers.preset_active(name))
        card.sync()
    def magnet(checked):
        rulers.magnet = checked
        if checked: show(True)
    def lines_only(checked):
        rulers.set_guides_only(checked)
        if checked: show(True)
    shown.toggled.connect(show)
    only.toggled.connect(lines_only)
    units.triggered.connect(units_changed)
    for name, action in presets.items():
        action.triggered.connect(lambda _=False, preset=name: apply_preset(preset))
    snap.toggled.connect(magnet)
    rulers.guides_changed.connect(refresh_presets)
    set_click_menu(button, menu, refresh_presets)
    shortcut = QShortcut(QKeySequence('Ctrl+R'), page); shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
    shortcut.activated.connect(lambda: show(not rulers.requested)); rulers.shortcut = shortcut
    page.ruler_button = button; rulers.menu = menu
    rulers.actions = dict(shown=shown, pixels=unit_actions[False], percent=unit_actions[True], snap=snap, guides_only=only, **presets)
    paint()
    if row is not None: row.addWidget(button)
    overlay = getattr(page, 'position_overlay', None)
    if overlay:
        original = overlay._dragged_video_position
        def snapped(point):
            x, y = original(point)
            if not overlay._snap_enabled: return x, y
            return tuple(round(value) for value in rulers.snap(x, y, overlay.play_res_x, overlay.play_res_y))
        overlay._dragged_video_position = snapped
    if getattr(page, 'video_compositor', None): rulers.layer_drag = LayerDragSnap(page.video_compositor, rulers)
    return rulers
