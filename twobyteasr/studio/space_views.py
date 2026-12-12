"""The monitor's extra views of the 3D scene: Top, Front and Custom beside the camera's picture.

``ViewGrid`` wraps the monitor and shows one, two (camera + top) or four (camera, top, front,
custom) views. The extra views are drawings for finding one's way in space, not renders: every
3D layer of the frame the monitor shows is a small picture on its quadrilateral, the canvas is
a frame at depth 0, and the camera is drawn with what it sees. They are painted with QPainter
from what the preview's own composer left behind (``playback.space_composer.latest``), so they
cost nothing while they are closed and never ask the graphics adapter for anything.

Top looks down the Y axis (further away is up), Front looks along Z without perspective, Custom
is a perspective view that turns about the canvas centre: drag to orbit (Top and Front: to
move), wheel to zoom, double-click to go back.
"""
from __future__ import annotations

import math

import numpy as np
from PySide6.QtCore import QPointF, QRectF, QSettings, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen, QPolygonF, QTransform
from PySide6.QtWidgets import QGridLayout, QHBoxLayout, QToolButton, QWidget

from ..i18n import tr
from ..playback import space_composer
from ..timeline import layer3d

KINDS = ('top', 'front', 'custom')
NAMES = dict(top='顶视图', front='前视图', custom='自定义视图')
COUNTS = (1, 2, 4)
_LENS = 50./36.                 # the default camera: its distance from the canvas, in canvas widths
_START = dict(yaw=-32., pitch=18.)
_BACK, _FRAME, _CAMERA, _CHOSEN, _TEXT = '#23262b', '#8d96a3', '#e0a75a', '#7bdab1', '#f4eee9'


class Projection:
    """Frame space (x right, y down, z away; pixels of the frame) to a view's widget pixels."""

    def __init__(self, kind, size, rect, *, zoom=1., pan=(0., 0.), yaw=_START['yaw'], pitch=_START['pitch']):
        self.kind, self.width, self.height = kind, float(size[0]), float(size[1])
        self.reach = self.width*_LENS                      # how far the default camera stands
        self.centre = (rect.center().x()+pan[0], rect.center().y()+pan[1])
        wide, high = max(1., rect.width()), max(1., rect.height())
        if kind == 'top':
            self.scale = min(wide/(1.5*self.width), high/(1.75*self.reach))*zoom
        elif kind == 'front':
            self.scale = min(wide/(1.5*self.width), high/(1.5*self.height))*zoom
        else:
            self.away = 1.9*self.reach
            self.focal = .5*min(wide, high*self.width/self.height)*self.away/self.width*zoom
            yaw, pitch = math.radians(yaw), math.radians(pitch)
            self.turn = (math.cos(yaw), math.sin(yaw), math.cos(pitch), math.sin(pitch))

    def __call__(self, point):
        """(x, y, depth from the viewer) or None for a point behind a perspective viewer."""
        x, y, z = point[0]-self.width/2, point[1]-self.height/2, point[2]
        if self.kind == 'top':
            return self.centre[0]+x*self.scale, self.centre[1]-(z+.38*self.reach)*self.scale, y
        if self.kind == 'front':
            return self.centre[0]+x*self.scale, self.centre[1]+y*self.scale, z
        cos_yaw, sin_yaw, cos_pitch, sin_pitch = self.turn
        x, z = x*cos_yaw+z*sin_yaw, -x*sin_yaw+z*cos_yaw
        y, z = y*cos_pitch-z*sin_pitch, y*sin_pitch+z*cos_pitch
        depth = z+self.away
        if depth < .02*self.away:
            return None
        return self.centre[0]+self.focal*x/depth, self.centre[1]+self.focal*y/depth, depth


def camera_shape(view_projection, size):
    """(eye, four corners of what the camera sees at the canvas's distance) in frame space, or None."""
    try:
        back = np.linalg.inv(np.array(view_projection, dtype=float).reshape(4, 4).T)
    except (np.linalg.LinAlgError, ValueError, TypeError):
        return None

    def world(x, y, z, w=1.):
        found = back @ np.array([x, y, z, w])
        return found[:3]/found[3] if abs(found[3]) > 1e-12 else None
    eye = world(0., 0., 1., 0.)
    ahead = world(0., 0., .5)
    if eye is None or ahead is None:
        return None
    forward = ahead-eye
    length = np.linalg.norm(forward)
    if length < 1e-9:
        return None
    forward /= length
    reach = float(size[0])*_LENS
    # As far as the plane of the canvas where the camera looks at it; a sensible distance where it does not.
    along = -eye[2]/forward[2] if abs(forward[2]) > 1e-6 else reach
    along = min(3.*reach, max(.2*reach, along)) if along > 0 else reach
    corners = []
    for x, y in ((-1., 1.), (1., 1.), (1., -1.), (-1., -1.)):        # clip space has y up
        through = world(x, y, .5)
        if through is None:
            return None
        ray = through-eye
        ray /= max(1e-12, np.linalg.norm(ray))
        cosine = float(ray @ forward)
        if cosine < 1e-6:
            return None
        corners.append(tuple(eye+ray*along/cosine))
    return tuple(eye), corners


def paint_scene(painter, rect, kind, scene, *, selected='', zoom=1., pan=(0., 0.), yaw=_START['yaw'], pitch=_START['pitch'],
                size=(1920, 1080)):
    """Draw one view of ``scene`` (``space_composer.latest``; None: the empty canvas) into ``rect``."""
    painter.save()
    painter.setClipRect(rect)
    painter.fillRect(rect, QColor(_BACK))
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
    size = scene['size'] if scene else size
    project = Projection(kind, size, rect, zoom=zoom, pan=pan, yaw=yaw, pitch=pitch)
    width, height = float(size[0]), float(size[1])
    canvas = [(0., 0., 0.), (width, 0., 0.), (width, height, 0.), (0., height, 0.)]
    items = [('', canvas, scene.get('base') if scene else None, 1.)]
    items += list(scene['cards']) if scene else []
    drawn = []
    for order, (identity, corners, picture, opacity) in enumerate(items):
        points = [project(corner) for corner in corners]
        if any(point is None for point in points):
            continue
        drawn.append((sum(point[2] for point in points)/4, order, identity, points, picture, opacity))
    for _depth, order, identity, points, picture, opacity in sorted(drawn, key=lambda item: (-item[0], item[1])):
        quad = QPolygonF([QPointF(point[0], point[1]) for point in points])
        flat = quad.boundingRect().width() < 1.5 or quad.boundingRect().height() < 1.5 or abs(_area(points)) < 2.
        if picture is not None and not flat:
            wide, high = float(picture.width()), float(picture.height())
            mapping = QTransform.quadToQuad(QPolygonF([QPointF(0, 0), QPointF(wide, 0), QPointF(wide, high), QPointF(0, high)]), quad)
            if mapping is not None:         # None: no such mapping (the quadrilateral folds over itself)
                painter.save()
                painter.setOpacity(opacity*(.9 if order else .8))
                painter.setTransform(mapping, True)
                painter.drawImage(0, 0, picture)
                painter.restore()
        elif not order and not flat:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(255, 255, 255, 10))
            painter.drawPolygon(quad)
        chosen = bool(identity) and identity == selected
        colour = QColor(_CHOSEN if chosen else _FRAME if not order else '#c9ced6')
        painter.setPen(QPen(colour, 2.2 if chosen or (flat and order) else 1.2))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPolygon(quad)
    shape = camera_shape(scene['view_projection'], size) if scene and scene.get('view_projection') else None
    if shape is not None:
        eye, seen = project(shape[0]), [project(corner) for corner in shape[1]]
        if eye is not None and all(point is not None for point in seen):
            amber = QColor(_CAMERA)
            faint = QColor(_CAMERA)
            faint.setAlpha(120)
            painter.setPen(QPen(faint, 1.))
            for point in seen:
                painter.drawLine(QPointF(eye[0], eye[1]), QPointF(point[0], point[1]))
            painter.drawPolygon(QPolygonF([QPointF(point[0], point[1]) for point in seen]))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(amber)
            painter.drawEllipse(QPointF(eye[0], eye[1]), 5., 5.)
            painter.setPen(amber)
            painter.setFont(_font(10))
            painter.drawText(QPointF(eye[0]+9, eye[1]+4), tr('摄像机') if scene.get('camera') else tr('默认摄像机'))
            aim = project(scene['point_of_interest']) if scene.get('point_of_interest') else None
            if aim is not None:
                painter.setPen(QPen(amber, 1.4))
                painter.drawLine(QPointF(aim[0]-5, aim[1]), QPointF(aim[0]+5, aim[1]))
                painter.drawLine(QPointF(aim[0], aim[1]-5), QPointF(aim[0], aim[1]+5))
    label = tr(NAMES[kind])
    painter.setFont(_font(10, True))
    box = QRectF(rect.left()+8, rect.top()+8, painter.fontMetrics().horizontalAdvance(label)+18, 22)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(20, 17, 23, 215))
    painter.drawRoundedRect(box, 6, 6)
    painter.setPen(QColor(_TEXT))
    painter.drawText(box, Qt.AlignmentFlag.AlignCenter, label)
    if scene is None:
        painter.setFont(_font(10))
        painter.setPen(QColor('#a89aa3'))
        painter.drawText(QRectF(rect.left(), rect.bottom()-26, rect.width(), 20), Qt.AlignmentFlag.AlignCenter,
                         tr('这一刻没有 3D 图层'))
    painter.restore()


def _area(points):
    return sum(points[index][0]*points[(index+1) % 4][1]-points[(index+1) % 4][0]*points[index][1] for index in range(4))/2


def _font(size, bold=False):
    font = QFont()
    font.setPixelSize(size+2)
    font.setBold(bold)
    return font


class SceneView(QWidget):
    """One extra view. It only draws; where the scene comes from is ``ViewGrid``'s business."""

    def __init__(self, kind, parent=None):
        super().__init__(parent)
        self.kind = kind
        self.setObjectName(f'spaceView_{kind}')
        self.setMinimumSize(80, 60)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, True)
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.setToolTip(tr('拖动：自定义视图转动视角，顶视图和前视图平移；滚轮缩放；双击复位'))
        self._scene, self._selected, self._size = None, '', (1920, 1080)
        self._drag = None
        self.reset()

    def reset(self):
        self.zoom, self.pan, self.yaw, self.pitch = 1., (0., 0.), _START['yaw'], _START['pitch']
        self.update()

    def show_scene(self, scene, selected='', size=None):
        self._scene, self._selected = scene, selected
        if size:
            self._size = size
        self.update()

    def paintEvent(self, _event):
        painter = QPainter(self)
        paint_scene(painter, QRectF(self.rect()), self.kind, self._scene, selected=self._selected, zoom=self.zoom,
                    pan=self.pan, yaw=self.yaw, pitch=self.pitch, size=self._size)
        painter.end()

    def wheelEvent(self, event):
        steps = event.angleDelta().y()/120.
        self.zoom = min(8., max(.25, self.zoom*1.15**steps))
        self.update()
        event.accept()

    def mousePressEvent(self, event):
        self._drag = (event.position(), event.button(), self.pan, self.yaw, self.pitch)
        self.setCursor(Qt.CursorShape.ClosedHandCursor)

    def mouseMoveEvent(self, event):
        if self._drag is None:
            return
        start, button, pan, yaw, pitch = self._drag
        moved = event.position()-start
        if self.kind == 'custom' and button == Qt.MouseButton.LeftButton:
            self.yaw = yaw-moved.x()*.4
            self.pitch = min(88., max(-88., pitch+moved.y()*.3))
        else:
            self.pan = (pan[0]+moved.x(), pan[1]+moved.y())
        self.update()

    def mouseReleaseEvent(self, _event):
        self._drag = None
        self.setCursor(Qt.CursorShape.OpenHandCursor)

    def mouseDoubleClickEvent(self, _event):
        self._drag = None
        self.reset()


class ViewSwitch(QWidget):
    """1 / 2 / 4: how many views the monitor shows."""

    chosen = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('spaceViewSwitch')
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(
            'QWidget#spaceViewSwitch { background: rgba(20, 17, 23, 215); border-radius: 13px; }'
            'QToolButton { color: #f4eee9; background: transparent; border: none; border-radius: 10px;'
            ' min-width: 26px; min-height: 20px; font-weight: 600; }'
            'QToolButton:hover { background: rgba(255, 255, 255, 28); }'
            'QToolButton:checked { background: #b34470; }')
        row = QHBoxLayout(self)
        row.setContentsMargins(4, 3, 4, 3)
        row.setSpacing(2)
        self.buttons = {}
        tips = {1: '只看摄像机画面', 2: '两个视图：摄像机和顶视图', 4: '四个视图：摄像机、顶视图、前视图、自定义视图'}
        for count in COUNTS:
            button = QToolButton(self)
            button.setText(str(count))
            button.setCheckable(True)
            button.setAutoExclusive(True)
            button.setToolTip(tr(tips[count]))
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.clicked.connect(lambda _checked=False, count=count: self.chosen.emit(count))
            row.addWidget(button)
            self.buttons[count] = button
        self.adjustSize()

    def show_count(self, count):
        self.buttons[count].setChecked(True)


class ViewGrid(QWidget):
    """The monitor with its extra views around it."""

    count_changed = Signal(int)

    def __init__(self, page, monitor, parent=None):
        super().__init__(parent)
        self.setObjectName('spaceViewGrid')
        self.page, self.monitor, self.count = page, monitor, 1
        self._grid = QGridLayout(self)
        self._grid.setContentsMargins(0, 0, 0, 0)
        self._grid.setSpacing(2)
        self._grid.addWidget(monitor, 0, 0)
        self.views = {kind: SceneView(kind, self) for kind in KINDS}
        for view in self.views.values():
            view.hide()
        self.switch = ViewSwitch(self)
        self.switch.chosen.connect(self.set_count)
        self.switch.hide()
        self._shown = None
        self._timer = QTimer(self)
        self._timer.setInterval(100)
        self._timer.timeout.connect(self.refresh)

    def remembered(self) -> int:
        """The number of views to go to from one: what was last used, two to begin with."""
        try:
            count = int(QSettings('2ByteASR', '2ByteASR').value('studio/space_views', 2))
        except (TypeError, ValueError):
            count = 2
        return count if count in (2, 4) else 2

    def toggle(self) -> None:
        self.set_count(1 if self.count > 1 else self.remembered())

    def set_count(self, count: int) -> None:
        if count not in COUNTS or count == self.count:
            self.switch.show_count(self.count)
            return
        self.count = count
        places = {2: dict(top=(0, 1)), 4: dict(top=(0, 1), front=(1, 0), custom=(1, 1))}.get(count, {})
        for kind, view in self.views.items():
            self._grid.removeWidget(view)
            view.setVisible(kind in places)
            if kind in places:
                self._grid.addWidget(view, *places[kind])
        for index in (0, 1):
            self._grid.setColumnStretch(index, 1 if index == 0 or count > 1 else 0)
            self._grid.setRowStretch(index, 1 if index == 0 or count == 4 else 0)
        self.switch.setVisible(count > 1)
        self.switch.show_count(count)
        space_composer.watch(count > 1)
        if count > 1:
            QSettings('2ByteASR', '2ByteASR').setValue('studio/space_views', count)
            self._timer.start()
            redraw = getattr(getattr(self.page, 'video_compositor', None), '_redraw_space_frame', None)
            if redraw is not None:
                redraw()                # the frame on screen was drawn before anyone was watching
        else:
            self._timer.stop()
        self._shown = None
        self._place_switch()
        self.refresh()
        button = getattr(self.page, 'space_views_button', None)
        if button is not None:
            button.setChecked(count > 1)
        self.count_changed.emit(count)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._place_switch()

    def _place_switch(self):
        self.switch.adjustSize()
        self.switch.move(self.width()-self.switch.width()-8, 8)
        self.switch.raise_()

    def scene_now(self):
        """(serial, scene) to show: the newest previewed frame, or nothing when no 3D layer is on screen now."""
        page = self.page
        project = getattr(page, 'project', None)
        if project is None:
            return None
        now = int(getattr(page.timeline, 'playhead_ms', 0))
        if not any(layer3d.enabled(clip.effects) and clip.timeline_in_ms <= now < clip.timeline_out_ms and clip.enabled
                   for track in project.video_tracks if track.enabled for clip in track.clips):
            return None
        return space_composer.latest()

    def refresh(self) -> None:
        if self.count == 1:
            return
        found = self.scene_now()
        project = getattr(self.page, 'project', None)
        selected = str(getattr(self.page.timeline, 'selected_video_clip_id', '') or '')
        size = (int(project.media.width or 1920), int(project.media.height or 1080)) if project else (1920, 1080)
        key = (found[0] if found else None, selected, size)
        if key == self._shown:
            return
        self._shown = key
        for view in self.views.values():
            if view.isVisible():
                view.show_scene(found[1] if found else None, selected, size)


def install(page, monitor, parent) -> ViewGrid:
    """Wrap the monitor; the page keeps the grid as ``page.space_views``."""
    grid = ViewGrid(page, monitor, parent)
    page.space_views = grid
    return grid


def install_button(page) -> QToolButton:
    """The toolbar button that opens and closes the extra views."""
    from ..design.themed_icons import install_themed_icon
    from ..i18n_widgets import bind_text
    button = QToolButton(page)
    button.setObjectName('spaceViewsButton')
    install_themed_icon(button, 'fa5s.th-large', 'secondary')
    button.setCheckable(True)
    button.setAutoRaise(True)
    bind_text(button, '3D 视图：在摄像机画面旁边打开顶视图 / 前视图 / 自定义视图', property='toolTip')
    button.clicked.connect(lambda _checked=False: page.space_views.toggle())
    page.space_views_button = button
    return button
