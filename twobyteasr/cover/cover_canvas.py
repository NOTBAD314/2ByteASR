"""Cover undo context and interactive pixel-space Qt scene."""
from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
import time

from PySide6.QtCore import QObject, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QImage, QKeySequence, QPainter, QPen, QTransform, QUndoCommand, QUndoStack
from PySide6.QtWidgets import QGraphicsItem, QGraphicsObject, QGraphicsScene, QGraphicsView

from .cover_document import CoverDocument, new_id
from .cover_geometry import draw_aids, free_transform, snap_rect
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

    def members(self, ids):
        groups = {layer.style['group'] for layer in self.document.layers if layer.id in ids and layer.style.get('group')}
        return set(ids) | {layer.id for layer in self.document.layers if layer.style.get('group') in groups}

    def group_selected(self, remove=False):
        ids = self.members(self.selected)
        if not ids or (not remove and len(ids)<2):
            return
        group = new_id()
        def operation(doc):
            for layer in doc.layers:
                if layer.id in ids:
                    if remove:
                        layer.style.pop('group', None)
                    else:
                        layer.style['group'] = group
        self.edit('取消编组' if remove else '图层编组', operation)

    def set_group_flag(self, ids, field, value):
        ids = self.members(ids)
        self.edit('图层组 · 锁定' if field == 'locked' else '图层组 · 显示',
                  lambda doc: [setattr(layer, field, value) for layer in doc.layers if layer.id in ids])

    def clone_in_place(self, ids):
        groups, copies, after = {}, set(), []
        for layer in self.document.layers:
            after.append(layer)
            if layer.id not in ids:
                continue
            copy = deepcopy(layer)
            copy.id, copy.name, copy.locked = new_id(), copy.name+' 副本', False
            if copy.style.get('group'):
                copy.style['group'] = groups.setdefault(copy.style['group'], new_id())
            copies.add(copy.id)
            after.append(copy)
        self.document.layers = after
        return copies

    def duplicate_in_place(self):
        if not self.selected:
            return
        before = self.document.snapshot()
        self.selected = self.clone_in_place(self.members(self.selected))
        self.commit(before,'原位复制图层')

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
                    copy.style.pop('group', None)
                    document.layers.append(copy)
                    selected.add(copy.id)
        self.edit('复制图层', operation)
        self.selected = selected
        self.changed.emit()


def _preview_image_key(layer):
    if layer.kind == 'image':
        return layer.asset, layer.width, layer.height, deepcopy(layer.style.get('filters')), deepcopy(layer.style.get('retouch')), deepcopy(layer.style.get('effects'))
    return layer.text, layer.width, layer.height if 'layout_width' in layer.style else None, deepcopy(layer.style)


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
        return CoverRenderer.image_target(self.rect,self.image)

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
            if rect != self.rect or CoverRenderer.image_target(rect,image)!=self.boundingRect():
                self.prepareGeometryChange()
                self.rect = rect
            self.image = image
            self.update()
        self.setVisible(layer.visible)
        self.setFlag(QGraphicsItem.ItemIsMovable, not layer.locked)
        self.setPos(layer.x, layer.y)
        self.setOpacity(layer.opacity)
        self.setTransformOriginPoint(self.rect.center())
        self.setRotation(layer.style.get('rotation', 0))

    def paint(self, painter, option, widget=None):
        if self.view.blended and self.image is not None:
            return
        if self.image is not None:
            painter.drawImage(self.boundingRect(), self.image, QRectF(self.image.rect()))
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
                self.view.invalidate_composite()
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
        self.blended = False
        self._composite = None
        self.before_drag = None
        self.resize_drag = None
        self.pan_point = None
        self.free_mode = self.smart_snap = self.grid = self.rulers = self.safe_frame = False
        self.guides = []
        self.manual_drag = None
        self.brush = None
        self.brush_drag = None
        self.brush_size = 30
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
        previous = self.blended
        self.blended = any(layer.visible and layer.style.get('blend_mode', 'normal') != 'normal'
                           for layer in document.layers)
        self.invalidate_composite()
        if previous != self.blended:
            self.viewport().update()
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

    def invalidate_composite(self):
        self._composite = None
        if self.blended:
            self.viewport().update()

    def composite(self):
        if self._composite is None:
            doc = self.session.document
            image = QImage(doc.width, doc.height, QImage.Format_ARGB32_Premultiplied)
            image.fill(QColor(doc.background))
            with QPainter(image) as painter:
                painter.setRenderHints(self.renderHints())
                for layer in doc.layers:
                    item = self.items_by_id.get(layer.id)
                    if layer.visible and item is not None and item.image is not None:
                        self.renderer.paint_layer(painter, layer, item.rect.translated(layer.x, layer.y), item.image)
            self._composite = image
        return self._composite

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
        if event.modifiers() & Qt.ControlModifier:
            point = event.position().toPoint()
            anchor = self.mapToScene(point)
            delta = event.angleDelta().y() or event.pixelDelta().y()
            self.set_zoom(self.transform().m11()*1.2**(max(-1200,min(1200,delta))/120))
            drift = self.mapFromScene(anchor)-point
            self.horizontalScrollBar().setValue(self.horizontalScrollBar().value()+drift.x())
            self.verticalScrollBar().setValue(self.verticalScrollBar().value()+drift.y())
            event.accept()
            return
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
        if self.blended:
            painter.setRenderHint(QPainter.SmoothPixmapTransform, True)
            painter.drawImage(canvas, self.composite())
        elif color.alpha():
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
        draw_aids(painter, self)
        if self.brush_drag:
            item, stroke = self.brush_drag
            painter.save()
            painter.setWorldTransform(item.sceneTransform(),True)
            radius = min(item.rect.width(),item.rect.height())*stroke['radius']
            ink = QColor(255,83,171,130)
            painter.setPen(QPen(ink,2*radius,Qt.SolidLine,Qt.RoundCap,Qt.RoundJoin))
            points = [QPointF(x*item.rect.width(),y*item.rect.height()) for x,y in stroke['points']]
            if len(points)>1:
                painter.drawPolyline(points)
            elif points:
                painter.drawPoint(points[0])
            painter.restore()
        handle_size = 10/max(.02, self.transform().m11())
        for item in self.scene().selectedItems():
            bounds = item.sceneBoundingRect()
            painter.drawPolygon(item.mapToScene(item.rect))
            if len(self.session.selected) == 1 and not item.layer.locked:
                painter.setBrush(QColor('#ffffff'))
                points = self.item_handles(item)
                if len(points) == 9:
                    painter.drawLine(points[4],points[8])
                for index, point in enumerate(points):
                    painter.setBrush(QColor('#79b69b') if self.hover_handle == index else QColor('#ffffff'))
                    marker = QRectF(point.x()-handle_size/2, point.y()-handle_size/2, handle_size, handle_size)
                    painter.drawEllipse(marker) if index == 8 else painter.drawRect(marker)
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

    def item_handles(self, item):
        points = self.handle_points(item.rect)
        if self.free_mode or item.rotation():
            points.append(points[4]-QPointF(0,25/max(.02,self.transform().m11())))
        return [item.mapToScene(point) for point in points]

    def hit_handle(self, point):
        if len(self.session.selected) != 1:
            return None
        key = next(iter(self.session.selected))
        item = self.items_by_id.get(key)
        if item is None or item.layer.locked or not item.isVisible():
            return None
        candidates = []
        for index, handle in enumerate(self.item_handles(item)):
            delta = self.mapFromScene(handle)-point
            if abs(delta.x()) <= 10 and abs(delta.y()) <= 10:
                candidates.append((delta.x()**2+delta.y()**2, index))
        # Nearest centre wins overlapping hit regions; deterministic tie break.
        return min(candidates)[1] if candidates else None

    def handle_cursor(self, index):
        return [Qt.SizeFDiagCursor, Qt.SizeBDiagCursor, Qt.SizeBDiagCursor, Qt.SizeFDiagCursor,
                Qt.SizeVerCursor, Qt.SizeHorCursor, Qt.SizeVerCursor, Qt.SizeHorCursor, Qt.CrossCursor][index]

    def _brush_point(self, point):
        item, stroke = self.brush_drag
        local = item.mapFromScene(self.mapToScene(point))
        normalized = [round(max(0,min(1,v)),5) for v in (local.x()/item.rect.width(),local.y()/item.rect.height())]
        points = stroke['points']
        if not points or normalized != points[-1]:
            if len(points)>=2048:
                points[:] = points[::2]
            points.append(normalized)
            self.viewport().update()

    def mousePressEvent(self, event):
        if event.button() == Qt.MiddleButton or (self.space_down and event.button() == Qt.LeftButton):
            self.pan_point = event.position().toPoint()
            self.setCursor(Qt.ClosedHandCursor)
            event.accept()
            return
        if event.button() == Qt.LeftButton:
            if self.brush:
                point = event.position().toPoint()
                item = self.items_by_id.get(next(iter(self.session.selected),None))
                if (item and item.layer.kind=='image' and not item.layer.locked and item.layer.visible
                        and item.rect.contains(item.mapFromScene(self.mapToScene(point)))):
                    self.brush_drag = item,dict(tool=self.brush,points=[],radius=min(1,self.brush_size/min(item.rect.width(),item.rect.height())))
                    self._brush_point(point)
                event.accept()
                return
            if self.drag_constraint is not None:
                self.drag_constraint.clear()
            self.before_drag = self.session.document.snapshot()
            point = event.position().toPoint()
            target = self.itemAt(point)
            alt_clone = bool(event.modifiers() & Qt.AltModifier and isinstance(target,LayerItem))
            if len(self.session.selected) == 1 and (not alt_clone or self.free_mode):
                key = next(iter(self.session.selected))
                item = self.items_by_id[key]
                if not item.layer.locked:
                    bounds = item.sceneBoundingRect()
                    index = self.hit_handle(event.position().toPoint())
                    if index is not None:
                        if self.free_mode or item.rotation():
                            bounds = item.rect.translated(item.pos())
                        proportional = index < 4 if item.layer.kind == 'text' else item.layer.keep_aspect
                        self.resize_drag = (key, index, bounds, self.mapToScene(event.position().toPoint()), proportional)
                        self.viewport().grabMouse()
                        self.setCursor(self.handle_cursor(index))
                        event.accept()
                        return
            if alt_clone and not target.layer.locked:
                ids = self.session.selected if target.layer.id in self.session.selected else {target.layer.id}
                self.begin_move(self.session.members(ids),point,True)
                event.accept()
                return
        super().mousePressEvent(event)
        if event.button() == Qt.LeftButton and self.drag_constraint is not None:
            self.drag_constraint.begin()
        if (event.button() == Qt.LeftButton and isinstance(target,LayerItem) and not target.layer.locked
                and target.layer.id in self.session.selected and (target.layer.style.get('group') or
                    (self.smart_snap and not getattr(self.drag_constraint, 'enabled', False)))):
            self.begin_move(self.session.members(self.session.selected),point,False)

    def begin_move(self, ids, point, clone):
        self.manual_drag = dict(ids=ids,start=self.mapToScene(point),clone=clone,positions=None)

    def update_move(self, event):
        state = self.manual_drag
        delta = self.mapToScene(event.position().toPoint())-state['start']
        if state['positions'] is None:
            if delta.manhattanLength()*self.transform().m11()<3:
                return
            if state['clone']:
                state['ids'] = self.session.clone_in_place(state['ids'])
                self.session.selected = state['ids']
                self.sync_document()
            movable = [self.items_by_id[key] for key in state['ids'] if not self.items_by_id[key].layer.locked]
            state['positions'] = {item.layer.id:item.pos() for item in movable}
            box = QRectF()
            for item in movable:
                box = box.united(item.sceneBoundingRect())
            state['bounds'] = box
        self.guides = []
        if self.smart_snap and not event.modifiers() & Qt.AltModifier:
            doc = self.session.document
            neighbors = [item.sceneBoundingRect() for key,item in self.items_by_id.items()
                         if key not in state['ids'] and item.layer.visible and key != doc.background_id]
            offset,self.guides = snap_rect(state['bounds'].translated(delta),QRectF(0,0,doc.width,doc.height),
                                          neighbors,6/max(.02,self.transform().m11()))
            delta += offset
        self.syncing = True
        try:
            for key,original in state['positions'].items():
                point = original+delta
                self.items_by_id[key].setPos(point)
                layer = self.session.document.layer(key)
                layer.x,layer.y = point.x(),point.y()
        finally:
            self.syncing = False
        self.invalidate_composite()
        self.viewport().update()

    def mouseMoveEvent(self, event):
        if self.brush_drag:
            self._brush_point(event.position().toPoint())
            event.accept()
            return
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
            if self.free_mode or original.style.get('rotation'):
                new,rotation = free_transform(bounds, original.style.get('rotation',0),corner,start,
                    self.mapToScene(event.position().toPoint()),bool(event.modifiers() & Qt.ShiftModifier),
                    bool(event.modifiers() & Qt.AltModifier))
                layer.x,layer.y = new.x(),new.y()
                if corner != 8:
                    layer.width,layer.height = new.width(),new.height()
                    if layer.kind == 'text':
                        layer.style.setdefault('layout_width', original.width)
                if corner == 8:
                    layer.style['rotation'] = rotation
                item = self.items_by_id[key]
                self.syncing = True
                try:
                    if corner != 8:
                        item.resize_preview(layer)
                    item.setTransformOriginPoint(item.rect.center())
                    item.setRotation(rotation)
                finally:
                    self.syncing = False
                self.invalidate_composite(); self.viewport().update()
                event.accept()
                return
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
            self.invalidate_composite()
            event.accept()
            return
        if self.manual_drag is not None and event.buttons() & Qt.LeftButton:
            self.update_move(event)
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
        if self.brush_drag and event.button()==Qt.LeftButton:
            self._brush_point(event.position().toPoint())
            item,stroke = self.brush_drag
            self.brush_drag = None
            layer_id = item.layer.id
            def add_stroke(doc):
                layer = doc.layer(layer_id)
                if layer and not layer.locked:
                    layer.style['retouch'] = [*layer.style.get('retouch',[]),stroke]
            self.session.edit('局部马赛克' if stroke['tool']=='mosaic' else '局部涂抹',add_stroke)
            self.viewport().update()
            event.accept()
            return
        manual, self.manual_drag = self.manual_drag, None
        self.guides = []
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
        elif not (manual and manual['clone']):
            super().mouseReleaseEvent(event)
        if self.before_drag is not None:
            before, self.before_drag = self.before_drag, None
            if manual and manual['clone']:
                self.session.commit(before,'拖拽复制图层')
            else:
                self._commit_gesture(before, resized_layer_id)
        self.viewport().update()

    def focusOutEvent(self, event):
        self.brush_drag = None
        if self.manual_drag is not None:
            self.manual_drag = None
            self.guides = []
            if self.before_drag is not None:
                before,self.before_drag = self.before_drag,None
                self.session.commit(before,'移动 / 复制图层')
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

    def toggle_transform(self):
        self.free_mode = not self.free_mode
        if self.free_mode:
            self.brush = self.brush_drag = None
            self.unsetCursor()
        self.setFocus()
        self.viewport().update()

    def pro_key(self, event):
        key = event.key()
        if event.modifiers() & Qt.ControlModifier and key in (Qt.Key_J,Qt.Key_T,Qt.Key_0,Qt.Key_1):
            if key == Qt.Key_J:
                self.session.duplicate_in_place()
            elif key == Qt.Key_T:
                self.toggle_transform()
            elif key == Qt.Key_0:
                self.fit_canvas()
            else:
                self.set_zoom(1)
        elif key in (Qt.Key_BracketLeft,Qt.Key_BracketRight):
            step = 2 if key == Qt.Key_BracketRight else -2
            if self.brush:
                self.brush_size = max(2,min(240,self.brush_size+step))
            else:
                def resize(doc):
                    for layer in doc.layers:
                        if layer.id in self.session.selected and layer.kind == 'text' and not layer.locked:
                            layer.style['size'] = max(8,min(2048,layer.style.get('size',96)+step))
                self.session.edit('调整字号',resize,'font:'+','.join(sorted(self.session.selected)))
        else:
            return False
        event.accept()
        return True

    def keyPressEvent(self, event):
        if self.brush and event.key()==Qt.Key_Escape:
            self.brush = self.brush_drag = None
            self.unsetCursor()
            self.viewport().update()
            event.accept()
            return
        if self.pro_key(event):
            return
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
                    if layer.id in ids and not layer.locked:
                        layer.x += dx
                        layer.y += dy
            ids = self.session.members(self.session.selected)
            self.session.edit('微调位置', move, 'nudge:'+','.join(sorted(ids)))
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
