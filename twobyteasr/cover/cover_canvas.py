"""Cover undo context and interactive pixel-space Qt scene."""
from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
import time

from PySide6.QtCore import QObject, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QImage, QKeySequence, QPainter, QPen, QTransform, QUndoCommand, QUndoStack
from PySide6.QtWidgets import QGraphicsItem, QGraphicsObject, QGraphicsScene, QGraphicsView

from .cover_document import CoverDocument, new_id
from .cover_render import CoverRenderer


class DocumentChange(QUndoCommand):
    def __init__(self, session, before, after, label, merge_key=''):
        super().__init__(label)
        self.session, self.before, self.after = session, before, after
        self.merge_key, self.stamp = merge_key, time.monotonic()

    def id(self):
        return 701 if self.merge_key else -1

    def mergeWith(self, other):
        if (not self.merge_key or self.merge_key != other.merge_key or
                other.stamp-self.stamp > .8):
            return False
        self.after, self.stamp = other.after, other.stamp
        return True

    def undo(self):
        self.session.apply(self.before)

    def redo(self):
        self.session.apply(self.after)


class CoverSession(QObject):
    changed = Signal()

    def __init__(self, document=None, parent=None):
        super().__init__(parent)
        self.document = (document or CoverDocument()).snapshot()
        self.undo = QUndoStack(self)
        self.undo.setUndoLimit(100)
        self.filename = ''
        self.saved_signature = self.document.signature()
        self.selected = set()
        self.document_generation = 0

    @property
    def dirty(self):
        return self.document.signature() != self.saved_signature

    def apply(self, document):
        self.document = document.snapshot()
        self.selected.intersection_update(layer.id for layer in self.document.layers)
        self.changed.emit()

    def reset(self, document, filename='', *, clean=False):
        self.undo.clear()
        self.document_generation += 1
        self.document = document
        self.filename = str(filename)
        self.selected.clear()
        self.saved_signature = document.signature() if filename or clean else ''
        self.changed.emit()

    def commit(self, before, label, merge_key='') -> bool:
        used = {layer.asset for layer in self.document.layers if layer.asset}
        self.document.assets = {key: value for key, value in self.document.assets.items() if key in used}
        self.document.asset_names = {key: value for key, value in self.document.asset_names.items() if key in used}
        after = self.document.snapshot()
        if before.signature() != after.signature():
            self.undo.push(DocumentChange(self, before, after, label, merge_key))
            return True
        return False

    def edit(self, label, operation, merge_key=''):
        before = self.document.snapshot()
        try:
            operation(self.document)
        except BaseException:
            self.apply(before)
            raise
        self.commit(before, label, merge_key)

    def delete_selected(self):
        ids = {layer.id for layer in self.document.layers if layer.id in self.selected and not layer.locked}
        def operation(document):
            document.layers = [layer for layer in document.layers if layer.id not in ids]
            if document.background_id in ids:
                document.background_id = ''
        self.edit('删除图层', operation)

    def duplicate_selected(self):
        selected = set()
        def operation(document):
            for layer in list(document.layers):
                if layer.id in self.selected:
                    copy = deepcopy(layer)
                    copy.id = new_id()
                    copy.name += ' 副本'
                    copy.x += 24
                    copy.y += 24
                    copy.locked = False
                    document.layers.append(copy)
                    selected.add(copy.id)
        self.edit('复制图层', operation)
        self.selected = selected
        self.changed.emit()


def _preview_image_key(layer):
    if layer.kind == 'image':
        return layer.asset, layer.width, layer.height
    return layer.text, layer.width, layer.style.copy()


@dataclass(frozen=True)
class _TextPreviewRequest:
    document: CoverDocument
    document_generation: int
    layer_id: str
    image_key: tuple


class LayerItem(QGraphicsObject):
    def __init__(self, view, layer):
        super().__init__()
        self.view, self.layer = view, layer
        self.rect = QRectF()
        self.image = None
        self.error = ''
        self._image_key = None
        self.setFlags(QGraphicsItem.ItemIsSelectable | QGraphicsItem.ItemSendsGeometryChanges)
        self.setAcceptHoverEvents(True)
        self.update_layer(layer)

    def boundingRect(self):
        return self.rect

    def update_layer(self, layer):
        self.layer = layer
        key = _preview_image_key(layer)
        if self._image_key != key and not self.view._waiting_for_text_preview(layer, key):
            self._image_key = key
            self.error = ''
            try:
                image = self.view.renderer.layer_image(self.view.session.document, layer)
                rect = self.view.renderer.layer_rect(self.view.session.document, layer)
            except (ValueError, OSError) as exc:
                image = None
                rect = QRectF(0, 0, layer.width, layer.height)
                self.error = str(exc)
            if rect != self.rect:
                self.prepareGeometryChange()
                self.rect = rect
            self.image = image
            self.update()
        self.setVisible(layer.visible)
        self.setFlag(QGraphicsItem.ItemIsMovable, not layer.locked)
        self.setPos(layer.x, layer.y)
        self.setOpacity(layer.opacity)

    def paint(self, painter, option, widget=None):
        if self.image is not None:
            painter.drawImage(self.rect, self.image, QRectF(self.image.rect()))
        else:
            painter.fillRect(self.rect, QColor('#ebd9cd'))
            painter.setPen(QColor('#6d352e'))
            painter.drawText(self.rect.adjusted(8, 8, -8, -8), Qt.AlignCenter | Qt.TextWordWrap, '素材不可用\n选择图层后重新定位')

    def resize_preview(self, layer):
        self.prepareGeometryChange()
        self.rect = QRectF(0, 0, layer.width, layer.height)
        self.setPos(layer.x, layer.y)
        self._image_key = None
        self.update()

    def itemChange(self, change, value):
        if (change == QGraphicsItem.ItemPositionChange and not self.view.syncing and
                self.view.drag_constraint is not None):
            value = self.view.drag_constraint.position(self, value)
        if change == QGraphicsItem.ItemPositionHasChanged and not self.view.syncing:
            layer = self.view.session.document.layer(self.layer.id)
            if layer and not layer.locked:
                layer.x, layer.y = value.x(), value.y()
        return super().itemChange(change, value)

    def mouseDoubleClickEvent(self, event):
        if self.layer.kind == 'text':
            self.view.edit_text.emit(self.layer.id)
            event.accept()
        else:
            super().mouseDoubleClickEvent(event)


class CoverView(QGraphicsView):
    selection_changed = Signal()
    edit_text = Signal(str)
    files_dropped = Signal(list)
    zoom_changed = Signal(float)
    preview_ready = Signal()
    preview_failed = Signal(str)

    def __init__(self, session, parent=None, *, preview_job_type=None):
        super().__init__(parent)
        self.session = session
        self.renderer = CoverRenderer(preview=True)
        self._preview_job_type = preview_job_type
        self._text_preview_job = None
        self._text_preview_request = None
        self.after_first_paint = None
        self.items_by_id = {}
        self.syncing = False
        self.drag_constraint = None
        self.before_drag = None
        self.resize_drag = None
        self.pan_point = None
        self.space_down = False
        self.auto_fit = True
        self.hover_handle = None
        # Viewport pixels kept free around the fitted canvas (the editor's floating zoom pill and
        # feed preview sit in the bottom one), the mat colour around the canvas, and whether to
        # mark the corner a video platform's duration badge covers (2026-11-27).
        self.fit_padding = (24, 24, 24, 24)
        self.scene_margin = .25
        self.mat_color = None
        self.duration_corner = False
        self._canvas_background = None
        self._checker = QImage(2, 2, QImage.Format_RGB32)
        self._checker.fill(QColor('#e1e6e2'))
        self._checker.setPixelColor(0, 1, QColor('#f6f8f5'))
        self._checker.setPixelColor(1, 0, QColor('#f6f8f5'))
        self.setMouseTracking(True)
        self.setScene(QGraphicsScene(self))
        self.setObjectName('coverCanvas')
        self.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform | QPainter.TextAntialiasing)
        self.setViewportUpdateMode(QGraphicsView.BoundingRectViewportUpdate)
        self.setDragMode(QGraphicsView.RubberBandDrag)
        self.setTransformationAnchor(QGraphicsView.AnchorUnderMouse)
        self.setResizeAnchor(QGraphicsView.AnchorViewCenter)
        self.setAcceptDrops(True)
        self.setMinimumSize(260, 180)
        self.scene().selectionChanged.connect(self.on_selection)
        self.session.changed.connect(self.sync_document)
        self.sync_document()
        # setScene()/setDragMode() can reset the native viewport's tracking.
        self.setMouseTracking(True)
        self.viewport().setMouseTracking(True)

    def paintEvent(self, event):
        super().paintEvent(event)
        if self.after_first_paint is not None:
            callback, self.after_first_paint = self.after_first_paint, None
            callback()

    def sync_document(self):
        self.syncing = True
        document = self.session.document
        wanted = {layer.id for layer in document.layers}
        for key in list(self.items_by_id):
            if key not in wanted:
                item = self.items_by_id.pop(key)
                self.scene().removeItem(item)
                item.deleteLater()
        for z, layer in enumerate(document.layers):
            item = self.items_by_id.get(layer.id)
            if item is None:
                item = LayerItem(self, layer)
                self.items_by_id[layer.id] = item
                self.scene().addItem(item)
            else:
                item.update_layer(layer)
            item.setZValue(z)
            item.setSelected(layer.id in self.session.selected)
        margin = self.scene_margin
        scene_rect = QRectF(-document.width*margin, -document.height*margin,
                           document.width*(1+2*margin), document.height*(1+2*margin))
        background = (scene_rect, document.background)
        if self._canvas_background != background:
            self._canvas_background = background
            self.scene().setSceneRect(scene_rect)
            self.viewport().update()
        self.renderer.release_unused(document)
        self.syncing = False

    def on_selection(self):
        if self.syncing:
            return
        self.session.selected = {item.layer.id for item in self.scene().selectedItems() if isinstance(item, LayerItem)}
        self.selection_changed.emit()
        self.viewport().update()

    def _selection_update(self):
        items = [item for item in self.scene().selectedItems() if isinstance(item, LayerItem)]
        for item in items:
            bounds = self.mapFromScene(item.sceneBoundingRect()).boundingRect()
            self.viewport().update(bounds.adjusted(-7, -7, 7, 7))

    def _waiting_for_text_preview(self, layer, key):
        request = self._text_preview_request
        return (request is not None and request.document.id == self.session.document.id
                and request.document_generation == self.session.document_generation
                and request.layer_id == layer.id and request.image_key == key)

    def _commit_gesture(self, before, resized_layer_id=None):
        document = self.session.document
        layer = document.layer(resized_layer_id) if resized_layer_id is not None else None
        original = before.layer(resized_layer_id) if layer is not None else None
        if (self._preview_job_type is not None and layer is not None and original is not None
                and layer.kind == 'text' and _preview_image_key(layer) != _preview_image_key(original)):
            snapshot = document.snapshot()
            self._text_preview_request = _TextPreviewRequest(
                snapshot, self.session.document_generation, layer.id, _preview_image_key(snapshot.layer(layer.id)))
        committed = self.session.commit(before, '缩放图层' if resized_layer_id is not None else '移动图层')
        if resized_layer_id is not None and not committed:
            self.sync_document()
        self._start_text_preview()

    def _start_text_preview(self):
        request = self._text_preview_request
        if request is None or self._text_preview_job is not None:
            return
        layer = self.session.document.layer(request.layer_id)
        if layer is None or not self._waiting_for_text_preview(layer, _preview_image_key(layer)):
            self._text_preview_request = None
            return
        job = self._text_preview_job = self._preview_job_type(self)

        def render():
            renderer = CoverRenderer(preview=True)
            renderer.layer_image(request.document, request.document.layer(request.layer_id))
            return renderer

        def complete(renderer, error=''):
            if self._text_preview_job is not job:
                return
            self._text_preview_job = None
            job.deleteLater()
            if self._text_preview_request is request:
                current = self.session.document.layer(request.layer_id)
                matches = current is not None and self._waiting_for_text_preview(current, _preview_image_key(current))
                self._text_preview_request = None
                if matches and self.isVisible():
                    if renderer is not None:
                        self.renderer.adopt(renderer)
                        self.sync_document()
                        self.preview_ready.emit()
                    else:
                        self.preview_failed.emit(error)
            self._start_text_preview()

        job.finished.connect(complete, Qt.QueuedConnection)
        job.failed.connect(lambda error: complete(None, error), Qt.QueuedConnection)
        job.start(render)

    def fit_canvas(self):
        self.auto_fit = True
        document = self.session.document
        left, top, right, bottom = self.fit_padding
        area = self.viewport().rect()
        width, height = max(40, area.width()-left-right), max(40, area.height()-top-bottom)
        scale = max(.02, min(8., min(width/document.width, height/document.height)))
        self.resetTransform()
        self.scale(scale, scale)
        # The document's centre goes to the centre of the free area, not of the whole viewport.
        self.centerOn(document.width/2 - (left-right)/2/scale, document.height/2 - (top-bottom)/2/scale)
        self.zoom_changed.emit(scale)

    def set_zoom(self, value):
        self.auto_fit = False
        value = max(.02, min(8., float(value)))
        self.resetTransform()
        self.scale(value, value)
        self.zoom_changed.emit(value)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.auto_fit:
            self.fit_canvas()

    def wheelEvent(self, event):
        self.auto_fit = False
        current = self.transform().m11()
        factor = 1.15 if event.angleDelta().y() > 0 else 1/1.15
        if .02 <= current*factor <= 8:
            self.scale(factor, factor)
            self.zoom_changed.emit(current*factor)
        event.accept()

    def drawBackground(self, painter, rect):
        painter.fillRect(rect, self.mat_color if self.mat_color is not None else self.palette().window())
        doc = self.session.document
        canvas = QRectF(0, 0, doc.width, doc.height)
        painter.save()
        painter.setClipRect(canvas)
        color = QColor(doc.background)
        visible = rect.intersected(canvas)
        if color.alpha() < 255:
            step = 16/max(.02, self.transform().m11())
            pattern = QBrush(self._checker)
            pattern.setTransform(QTransform.fromScale(step, step))
            painter.setRenderHint(QPainter.SmoothPixmapTransform, False)
            painter.fillRect(visible, pattern)
        if color.alpha():
            painter.fillRect(visible, color)
        painter.restore()

    def drawForeground(self, painter, rect):
        doc = self.session.document
        # Dim outside the canvas; it is never part of an export.
        painter.save()
        shade = QColor(35, 48, 43, 0 if self.mat_color is not None else 100)
        painter.fillRect(QRectF(rect.left(), rect.top(), rect.width(), max(0, -rect.top())), shade)
        painter.fillRect(QRectF(rect.left(), doc.height, rect.width(), max(0, rect.bottom()-doc.height)), shade)
        painter.fillRect(QRectF(rect.left(), 0, max(0, -rect.left()), doc.height), shade)
        painter.fillRect(QRectF(doc.width, 0, max(0, rect.right()-doc.width), doc.height), shade)
        pen = QPen(QColor('#4f806b'), 1)
        pen.setCosmetic(True)
        painter.setPen(pen)
        painter.setBrush(Qt.NoBrush)
        painter.drawRect(QRectF(0, 0, doc.width, doc.height))
        handle_size = 10/max(.02, self.transform().m11())
        for item in self.scene().selectedItems():
            bounds = item.sceneBoundingRect()
            painter.drawRect(bounds)
            if len(self.session.selected) == 1 and not item.layer.locked:
                painter.setBrush(QColor('#ffffff'))
                for index, point in enumerate(self.handle_points(bounds)):
                    painter.setBrush(QColor('#79b69b') if self.hover_handle == index else QColor('#ffffff'))
                    painter.drawRect(QRectF(point.x()-handle_size/2, point.y()-handle_size/2, handle_size, handle_size))
                painter.setBrush(Qt.NoBrush)
        if self.duration_corner:
            # Video feeds print the duration over the bottom-right corner: about 15 % x 13 %.
            corner = QRectF(doc.width*.84, doc.height*.85, doc.width*.145, doc.height*.12)
            painter.setBrush(QColor(240, 192, 96, 70))
            corner_pen = QPen(QColor('#f0c060'), 1.5, Qt.DashLine)
            corner_pen.setCosmetic(True)
            painter.setPen(corner_pen)
            painter.drawRoundedRect(corner, doc.width*.006, doc.width*.006)
            badge = QRectF(corner.right()-corner.width()*.42, corner.bottom()-corner.height()*.42, corner.width()*.36, corner.height()*.32)
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(0, 0, 0, 205))
            painter.drawRoundedRect(badge, badge.height()*.2, badge.height()*.2)
            font = painter.font()
            font.setPixelSize(max(1, int(badge.height()*.62)))
            painter.setFont(font)
            painter.setPen(QColor('#ffffff'))
            painter.drawText(badge, Qt.AlignCenter, '12:34')
            painter.setBrush(Qt.NoBrush)
        if self.drag_constraint is not None:
            self.drag_constraint.paint(painter)
        painter.restore()

    @staticmethod
    def handle_points(bounds):
        return [bounds.topLeft(), bounds.topRight(), bounds.bottomLeft(), bounds.bottomRight(),
                QPointF(bounds.center().x(), bounds.top()), QPointF(bounds.right(), bounds.center().y()),
                QPointF(bounds.center().x(), bounds.bottom()), QPointF(bounds.left(), bounds.center().y())]

    def hit_handle(self, point):
        if len(self.session.selected) != 1:
            return None
        key = next(iter(self.session.selected))
        item = self.items_by_id.get(key)
        if item is None or item.layer.locked or not item.isVisible():
            return None
        candidates = []
        for index, handle in enumerate(self.handle_points(item.sceneBoundingRect())):
            delta = self.mapFromScene(handle)-point
            if abs(delta.x()) <= 10 and abs(delta.y()) <= 10:
                candidates.append((delta.x()**2+delta.y()**2, index))
        # Nearest centre wins overlapping hit regions; deterministic tie break.
        return min(candidates)[1] if candidates else None

    def handle_cursor(self, index):
        return [Qt.SizeFDiagCursor, Qt.SizeBDiagCursor, Qt.SizeBDiagCursor, Qt.SizeFDiagCursor,
                Qt.SizeVerCursor, Qt.SizeHorCursor, Qt.SizeVerCursor, Qt.SizeHorCursor][index]

    def mousePressEvent(self, event):
        if event.button() == Qt.MiddleButton or (self.space_down and event.button() == Qt.LeftButton):
            self.pan_point = event.position().toPoint()
            self.setCursor(Qt.ClosedHandCursor)
            event.accept()
            return
        if event.button() == Qt.LeftButton:
            if self.drag_constraint is not None:
                self.drag_constraint.clear()
            self.before_drag = self.session.document.snapshot()
            if len(self.session.selected) == 1:
                key = next(iter(self.session.selected))
                item = self.items_by_id[key]
                if not item.layer.locked:
                    bounds = item.sceneBoundingRect()
                    index = self.hit_handle(event.position().toPoint())
                    if index is not None:
                        proportional = index < 4 if item.layer.kind == 'text' else item.layer.keep_aspect
                        self.resize_drag = (key, index, bounds, self.mapToScene(event.position().toPoint()), proportional)
                        self.viewport().grabMouse()
                        self.setCursor(self.handle_cursor(index))
                        event.accept()
                        return
        super().mousePressEvent(event)
        if event.button() == Qt.LeftButton and self.drag_constraint is not None:
            self.drag_constraint.begin()

    def mouseMoveEvent(self, event):
        if self.pan_point is not None:
            point = event.position().toPoint()
            delta = point-self.pan_point
            self.horizontalScrollBar().setValue(self.horizontalScrollBar().value()-delta.x())
            self.verticalScrollBar().setValue(self.verticalScrollBar().value()-delta.y())
            self.pan_point = point
            event.accept()
            return
        if self.resize_drag:
            key, corner, bounds, start, proportional = self.resize_drag
            original = self.before_drag.layer(key)
            layer = self.session.document.layer(key)
            delta = self.mapToScene(event.position().toPoint())-start
            horizontal = corner in (0, 1, 2, 3, 5, 7)
            vertical = corner in (0, 1, 2, 3, 4, 6)
            left, top = corner in (0, 2, 7), corner in (0, 1, 4)
            width = max(8., bounds.width()+delta.x()*(-1 if left else 1)) if horizontal else bounds.width()
            height = max(8., bounds.height()+delta.y()*(-1 if top else 1)) if vertical else bounds.height()
            if proportional:
                rx, ry = width/bounds.width(), height/bounds.height()
                ratio = rx if abs(rx-1) >= abs(ry-1) else ry
                maximum = min(32768/bounds.width(), 32768/bounds.height())
                minimum = max(8/bounds.width(), 8/bounds.height())
                if layer.kind == 'text':
                    minimum = max(minimum, 8/float(original.style.get('size', 96)))
                    for field, limit in [('size', 2048), ('stroke', 100), ('shadow_blur', 100), ('shadow_x', 200), ('shadow_y', 200)]:
                        value = abs(float(original.style.get(field, 0)))
                        if value:
                            maximum = min(maximum, limit/value)
                ratio = max(minimum, min(maximum, ratio))
                width, height = bounds.width()*ratio, bounds.height()*ratio
            width, height = min(32768, width), min(32768, height)
            layer.width, layer.height = width, height
            if layer.kind == 'text' and proportional:
                ratio = width/bounds.width()
                layer.style = deepcopy(original.style)
                for field in ('size', 'stroke', 'shadow_blur', 'shadow_x', 'shadow_y'):
                    layer.style[field] = float(original.style.get(field, 0))*ratio
            layer.x = bounds.right()-width if left else bounds.left()
            layer.y = bounds.bottom()-height if top else bounds.top()
            if proportional and not horizontal:
                layer.x = bounds.center().x()-width/2
            if proportional and not vertical:
                layer.y = bounds.center().y()-height/2
            self._selection_update()
            self.syncing = True
            try:
                self.items_by_id[key].resize_preview(layer)
            finally:
                self.syncing = False
            self._selection_update()
            event.accept()
            return
        old_handle = self.hover_handle
        self.hover_handle = self.hit_handle(event.position().toPoint())
        if self.drag_constraint is not None:
            self.drag_constraint.modifiers = event.modifiers()
        dragging = bool(event.buttons() & Qt.LeftButton and self.before_drag is not None)
        if dragging:
            self._selection_update()
        super().mouseMoveEvent(event)
        if self.hover_handle is not None:
            self.setCursor(self.handle_cursor(self.hover_handle))
        elif not event.buttons():
            self.unsetCursor()
        if dragging or old_handle != self.hover_handle:
            self._selection_update()

    def mouseReleaseEvent(self, event):
        if self.drag_constraint is not None:
            self.drag_constraint.clear()
        if self.pan_point is not None:
            self.pan_point = None
            self.unsetCursor()
            event.accept()
            return
        resized_layer_id = self.resize_drag[0] if self.resize_drag is not None else None
        self.resize_drag = None
        if resized_layer_id is not None:
            self.viewport().releaseMouse()
            self.unsetCursor()
        else:
            super().mouseReleaseEvent(event)
        if self.before_drag is not None:
            before, self.before_drag = self.before_drag, None
            self._commit_gesture(before, resized_layer_id)
        self.viewport().update()

    def focusOutEvent(self, event):
        if self.drag_constraint is not None:
            self.drag_constraint.clear()
        self.space_down = False
        if self.resize_drag:
            resized_layer_id = self.resize_drag[0]
            self.resize_drag = None
            self.viewport().releaseMouse()
            if self.before_drag is not None:
                before, self.before_drag = self.before_drag, None
                self._commit_gesture(before, resized_layer_id)
        self.pan_point = None
        self.unsetCursor()
        super().focusOutEvent(event)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Space:
            self.space_down = True
            self.setCursor(Qt.OpenHandCursor)
        elif event.matches(QKeySequence.Delete):
            self.session.delete_selected()
        elif event.matches(QKeySequence.SelectAll):
            for item in self.items_by_id.values():
                item.setSelected(item.layer.visible and not item.layer.locked)
        elif event.modifiers() & Qt.ControlModifier and event.key() == Qt.Key_D:
            self.session.duplicate_selected()
        elif event.key() in (Qt.Key_Left, Qt.Key_Right, Qt.Key_Up, Qt.Key_Down):
            step = 10 if event.modifiers() & Qt.ShiftModifier else 1
            dx = step if event.key() == Qt.Key_Right else -step if event.key() == Qt.Key_Left else 0
            dy = step if event.key() == Qt.Key_Down else -step if event.key() == Qt.Key_Up else 0
            def move(document):
                for layer in document.layers:
                    if layer.id in self.session.selected and not layer.locked:
                        layer.x += dx
                        layer.y += dy
            self.session.edit('微调位置', move, 'nudge:'+','.join(sorted(self.session.selected)))
        else:
            super().keyPressEvent(event)

    def keyReleaseEvent(self, event):
        if event.key() == Qt.Key_Space:
            self.space_down = False
            self.unsetCursor()
        else:
            super().keyReleaseEvent(event)

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dragMoveEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event):
        paths = [url.toLocalFile() for url in event.mimeData().urls() if url.isLocalFile()]
        if paths:
            self.files_dropped.emit(paths)
            event.acceptProposedAction()
