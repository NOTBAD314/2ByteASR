"""User-initiated region and program-frame pins. All public calls run on the GUI thread."""
from __future__ import annotations

from dataclasses import dataclass
from math import hypot
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from uuid import uuid4

from PySide6.QtCore import (
    QIODevice, QMimeData, QObject, QPoint, QPointF, QRect, QRectF, QSaveFile, QSize,
    QStandardPaths, Qt, QUrl, Signal, Slot,
)
from PySide6.QtGui import (
    QActionGroup, QColor, QDrag, QFont, QGuiApplication, QImage, QKeySequence,
    QPainter, QPen, QPixmap, QPolygonF,
)
from PySide6.QtWidgets import QApplication, QFileDialog, QInputDialog, QMenu, QToolButton, QWidget

from . import asset_vault_ui
from .local_asset_vault import tools_dir


_FLAGS = Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint
_ACCENT = QColor('#ff475c')


def _hint(page, message):
    show = getattr(page, '_show_studio_hint', None)
    if show is not None:
        show(message)


def _screen_frames():
    frames = []
    for screen in QGuiApplication.screens():
        image = screen.grabWindow(0).toImage()
        if image.isNull():
            raise RuntimeError(f'未能读取屏幕 {screen.name()}，请检查系统录屏权限。')
        image.setDevicePixelRatio(1)
        frames.append((screen.geometry(), image))
    return frames


def _pixels(bounds, viewport, size):
    def edge(value, origin, length, pixels):
        return round((value - origin) * pixels / length)
    left = edge(bounds.x(), viewport.x(), viewport.width(), size.width())
    top = edge(bounds.y(), viewport.y(), viewport.height(), size.height())
    right = edge(bounds.x() + bounds.width(), viewport.x(), viewport.width(), size.width())
    bottom = edge(bounds.y() + bounds.height(), viewport.y(), viewport.height(), size.height())
    return QRect(left, top, right - left, bottom - top)


def _crop(frames, selection):
    parts = [(area, frame, area.intersected(selection)) for area, frame in frames
             if area.intersects(selection)]
    if not parts:
        return QImage(), QRect()
    if len(parts) == 1:
        area, frame, hit = parts[0]
        return frame.copy(_pixels(hit, area, frame.size())), hit
    bounds = QRect()
    for _, _, hit in parts:
        bounds = bounds.united(hit)
    density = max(frame.width() / area.width() for area, frame, _ in parts)
    size = QSize(round(bounds.width() * density), round(bounds.height() * density))
    image = QImage(size, QImage.Format_ARGB32_Premultiplied)
    if image.isNull():
        raise MemoryError('框选区域过大，请选择较小范围。')
    image.fill(Qt.transparent)
    with QPainter(image) as painter:
        for area, frame, hit in parts:
            painter.drawImage(_pixels(hit, bounds, size), frame, _pixels(hit, area, frame.size()))
    return image, bounds


class _RegionWindow(QWidget):
    def __init__(self, session, area, frame):
        super().__init__(session.page, _FLAGS)
        self.session, self.area, self.frame = session, QRect(area), frame
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.setCursor(Qt.CrossCursor)
        self.setWindowTitle('框选屏幕贴图')
        screen = QGuiApplication.screenAt(area.center())
        if screen is not None:
            self.setScreen(screen)
        self.setGeometry(area)

    def paintEvent(self, event):
        with QPainter(self) as painter:
            painter.drawImage(self.rect(), self.frame)
            painter.fillRect(self.rect(), QColor(0, 0, 0, 105))
            selection = self.session.selection.translated(-self.area.topLeft())
            if not selection.isEmpty():
                painter.save()
                painter.setClipRect(selection)
                painter.drawImage(self.rect(), self.frame)
                painter.restore()
                painter.setPen(QPen(QColor('#48cfff'), 2))
                painter.drawRect(selection.adjusted(1, 1, -1, -1))
            else:
                painter.setPen(Qt.white)
                painter.drawText(18, 30, '拖动框选区域　·　Esc 或右键取消')

    def mousePressEvent(self, event):
        if event.button() == Qt.RightButton:
            self.session.end_selection()
        elif event.button() == Qt.LeftButton:
            self.session.anchor = event.globalPosition().toPoint()
            self.session.select_to(self.session.anchor)

    def mouseMoveEvent(self, event):
        self.session.select_to(event.globalPosition().toPoint())

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and self.session.anchor is not None:
            self.session.select_to(event.globalPosition().toPoint())
            self.session.finish_selection()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape:
            self.session.end_selection()
        else:
            super().keyPressEvent(event)

    def closeEvent(self, event):
        self.frame = QImage()
        if self in self.session.overlays:
            self.session.end_selection(except_window=self)
        super().closeEvent(event)


def _project_image(frozen, milliseconds):
    from ..exports.frame_export import save_project_frame
    from ..exports.video_export import capture_video_graph
    from ..playback.audio_engine import studio_ffmpeg_path
    from ..timeline.pip_keyframes import sample_frame_graph

    with TemporaryDirectory(prefix='2byte-pin-frame-') as directory:
        graph = sample_frame_graph(capture_video_graph(frozen), milliseconds)
        result = save_project_frame(frozen, graph, milliseconds, directory,
                                    '贴图', subtitles=False, require_video_frame=True, ffmpeg=studio_ffmpeg_path())
        image = QImage(result['path'])
        if image.isNull():
            raise OSError('无法读取已解码的视频帧。')
        return image


class _Session(QObject):
    frame_ready = Signal(QImage, str)

    def __init__(self, page):
        super().__init__(page)
        self.page = page
        self.pins = set()
        self.overlays = []
        self.anchor = None
        self.selection = QRect()
        self.pending_project = None
        self.pending_region = False
        self.on_selected = None      # one-shot: called with the new pin instead of leaving it a plain pin
        self.frame_ready.connect(self._frame_result, Qt.QueuedConnection)

    def show_selection(self, frames, title, then=None):
        self.end_selection()
        self.on_selected = then
        if not frames:
            raise RuntimeError('没有可用画面。')
        for area, frame in frames:
            window = _RegionWindow(self, area, frame)
            window.setWindowTitle(title)
            self.overlays.append(window)
        for window in self.overlays:
            window.show()
        self.overlays[0].activateWindow()

    def select_to(self, pos):
        if self.anchor is not None:
            self.selection = QRect(QPoint(min(self.anchor.x(), pos.x()), min(self.anchor.y(), pos.y())),
                                   QPoint(max(self.anchor.x(), pos.x()), max(self.anchor.y(), pos.y())))
            for overlay in self.overlays:
                overlay.update()

    def end_selection(self, except_window=None):
        windows, self.overlays = self.overlays, []
        self.anchor, self.selection = None, QRect()
        self.on_selected = None
        for window in windows:
            if window is not except_window:
                window.close()

    def finish_selection(self):
        then = self.on_selected
        try:
            if min(self.selection.width(), self.selection.height()) < 3:
                return
            image, bounds = _crop([(win.area, win.frame) for win in self.overlays], self.selection)
        except (MemoryError, RuntimeError) as exc:
            _hint(self.page, f'框选失败：{exc}')
            return
        finally:
            self.end_selection()
        if not image.isNull():
            pin = self.pin(image, bounds, hint=then is None)
            if then is not None:
                then(pin)

    def pin(self, image, bounds=None, *, hint=True):
        if bounds is None:
            area = self.page.screen().availableGeometry()
            size = image.size()
            size.scale(size.boundedTo(area.size()), Qt.KeepAspectRatio)
            bounds = QRect(QPoint(), size)
            bounds.moveCenter(area.center())
        pin = _PinWindow(self, image, bounds)
        self.pins.add(pin)
        pin.show()
        if hint:
            _hint(self.page, '贴图已置顶。拖动移动，Shift 拖出图片；右键或点「⋯」可标注、保存、发送。')
        return pin

    @Slot(QImage, str)
    def _frame_result(self, image, error):
        requested, self.pending_project = self.pending_project, None
        region, self.pending_region = self.pending_region, False
        if self.page.project is not requested or getattr(self.page, '_close_requested', False):
            return
        if error:
            _hint(self.page, f'未生成视频贴图：{error}')
        elif region:
            canvas = getattr(self.page, 'video', None)
            area = (QRect(canvas.mapToGlobal(QPoint()), canvas.size())
                    if isinstance(canvas, QWidget) and canvas.isVisible() else self.page.screen().availableGeometry())
            bounds = QRect(QPoint(), image.size().scaled(area.size(), Qt.KeepAspectRatio))
            bounds.moveCenter(area.center())
            self.show_selection([(bounds, image)], '框选播放头画面')
        else:
            self.pin(image)


def _session(page):
    if not hasattr(page, '_screen_pin_session'):
        page._screen_pin_session = _Session(page)
    return page._screen_pin_session


def capture_screen(page, *, then=None, title='框选屏幕贴图') -> bool:
    """Start one frozen virtual-desktop selection; cancel never produces a pin.

    ``then(pin)`` receives the new pin of this one selection (框选屏幕并翻译 hangs its card on it).
    """
    session = _session(page)
    if session.overlays:
        session.overlays[0].activateWindow()
        return True
    if session.pending_region:
        _hint(page, '正在准备视频画面框选。')
        return False
    try:
        session.show_selection(_screen_frames(), title, then)
    except (RuntimeError, OSError, MemoryError) as exc:
        session.end_selection()
        _hint(page, f'无法框选屏幕：{exc}')
        return False
    return True


def capture_video(page, *, region=False) -> bool:
    """Queue the composed video at the current playhead, without UI chrome or subtitle overlays."""
    from ..projects.project_snapshot import document_snapshot

    session = _session(page)
    project = getattr(page, 'project', None)
    if project is None:
        _hint(page, '请先打开有视频的工程。')
        return False
    if region and session.overlays:
        session.overlays[0].activateWindow()
        return False
    if session.pending_project is not None:
        _hint(page, '正在提取上一帧，请稍候。')
        return False
    try:
        milliseconds = int(page.timeline.playhead_ms)
        frozen = document_snapshot(project, cues=[])
    except (AttributeError, ValueError, TypeError, RuntimeError) as exc:
        _hint(page, f'无法读取工程播放头：{exc}')
        return False

    def decode():
        try:
            image, error = _project_image(frozen, milliseconds), ''
        except Exception as exc:
            image, error = QImage(), str(exc) or type(exc).__name__
        try:
            session.frame_ready.emit(image, error)
        except RuntimeError:
            pass

    session.pending_project = project
    session.pending_region = region
    try:
        Thread(target=decode, name='studio-pin-frame', daemon=True).start()
    except RuntimeError as exc:
        session.pending_project = None
        session.pending_region = False
        _hint(page, f'无法启动取帧：{exc}')
        return False
    return True


def restore_pins(page) -> int:
    """Make this page's live click-through pins interactive again; return the number changed."""
    session = getattr(page, '_screen_pin_session', None)
    pins = [pin for pin in session.pins if pin.click_through] if session is not None else []
    for pin in pins:
        pin.set_click_through(False)
    _hint(page, f'已恢复 {len(pins)} 张穿透贴图。' if pins else '当前没有需要恢复的穿透贴图。')
    return len(pins)


@dataclass
class _Mark:
    tool: str
    points: list[QPointF]
    color: QColor
    width: int
    text: str = ''

    def bounds(self):
        return QRectF(self.points[0], self.points[-1]).normalized()


def _draw_mark(painter, mark, source):
    start, end = mark.points[0], mark.points[-1]
    painter.save()
    painter.setRenderHint(QPainter.Antialiasing)
    painter.setPen(QPen(mark.color, mark.width, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    if mark.tool == 'pen':
        if len(mark.points) == 1:
            painter.drawPoint(start)
        else:
            painter.drawPolyline(QPolygonF(mark.points))
    elif mark.tool == 'rect':
        painter.drawRect(mark.bounds())
    elif mark.tool == 'arrow':
        delta = end - start
        length = hypot(delta.x(), delta.y())
        if length:
            head = min(length * 0.45, max(7, mark.width * 4))
            along = delta * (head / length)
            across = QPointF(-along.y(), along.x()) * 0.5
            painter.drawLine(start, end)
            painter.drawPolyline(QPolygonF([end - along + across, end, end - along - across]))
    elif mark.tool == 'text':
        font = QFont()
        font.setPixelSize(max(14, mark.width * 7))
        painter.setFont(font)
        painter.drawText(start + QPointF(0, painter.fontMetrics().ascent()), mark.text)
    elif mark.tool == 'mosaic':
        region = mark.bounds().toAlignedRect().intersected(source.rect())
        if not region.isEmpty():
            block = max(8, mark.width * 3)
            tiles = source.copy(region).scaled(max(1, region.width() // block),
                                              max(1, region.height() // block),
                                              Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
            painter.setRenderHint(QPainter.SmoothPixmapTransform, False)
            painter.drawImage(region, tiles)
    painter.restore()


def _write_png(image, path):
    output = QSaveFile(str(path))
    if not output.open(QIODevice.WriteOnly):
        raise OSError(output.errorString())
    if not image.save(output, 'PNG'):
        output.cancelWriting()
        raise OSError('PNG 编码失败。')
    if not output.commit():
        raise OSError(output.errorString())


class _PinWindow(QWidget):
    def __init__(self, session, image, bounds):
        super().__init__(session.page, _FLAGS)
        self.session = session
        self.original = QImage(image)
        self.original.setDevicePixelRatio(1)
        self.image = QImage(self.original)
        self.history = []
        self.preview = None
        self.asset = None
        self.tool = 'move'
        self.ink = QColor(_ACCENT)
        self.press = None
        self.gesture = None
        self.home_size = bounds.size()
        self.zoom = 1.0
        self.click_through = False
        self.companion = None        # a window that stays under this pin (the translation card)
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setWindowTitle('屏幕贴图')
        self.setToolTip('拖动移动 · Shift 拖出图片 · 滚轮缩放 · Ctrl+滚轮透明度 · 右键菜单')
        self.menu = QMenu(self)
        self.button = QToolButton(self)
        self.button.setText('⋯')
        self.button.setAccessibleName('贴图菜单')
        self.button.setToolTip('标注、保存、发送或穿透')
        self.button.setPopupMode(QToolButton.InstantPopup)
        self.button.setFocusPolicy(Qt.NoFocus)
        self.button.setStyleSheet('QToolButton {background:#26303d;color:white;border:0;border-radius:3px;} '
                                  'QToolButton::menu-indicator {image:none;}')
        self.button.setMenu(self.menu)
        self._build_menu()
        self.setGeometry(bounds)

    def _build_menu(self):
        modes = QActionGroup(self.menu)
        for tool, label in [('move', '移动贴图'), ('pen', '画笔'), ('rect', '矩形'), ('arrow', '箭头'),
                            ('text', '文字'), ('mosaic', '马赛克')]:
            action = self.menu.addAction(label)
            action.setObjectName(tool)
            action.setCheckable(True)
            action.setChecked(tool == 'move')
            modes.addAction(action)
            action.triggered.connect(lambda checked, mode=tool: self.set_tool(mode))
        colors = self.menu.addMenu('标注颜色')
        for label, color in [('红', _ACCENT.name()), ('黄', '#ffcf40'), ('白', '#ffffff'), ('黑', '#151515')]:
            colors.addAction(label).triggered.connect(lambda checked, value=color: setattr(self, 'ink', QColor(value)))
        self.undo_action = self.menu.addAction('撤销标注', self.undo)
        self.undo_action.setEnabled(False)
        self.menu.addSeparator()
        self.menu.addAction('发送到时间线（画中画）', self.send_timeline)
        self.menu.addAction('发送到封面编辑器', self.send_cover)
        self.menu.addAction('另存为 PNG…', self.save_as)
        self.menu.addSeparator()
        self.menu.addAction('鼠标穿透（从工作台恢复）', lambda: self.set_click_through(True))
        self.menu.addAction('关闭贴图', self.close)

    def set_tool(self, mode):
        self.tool = mode
        self.press, self.gesture, self.preview = None, None, None
        self.setCursor(Qt.ArrowCursor if mode == 'move' else Qt.CrossCursor)
        self.update()

    def set_click_through(self, enabled):
        if self.click_through == enabled:
            return
        geometry = self.geometry()
        self.click_through = enabled
        self.press, self.gesture, self.preview = None, None, None
        self.setAttribute(Qt.WA_TransparentForMouseEvents, enabled)
        self.setWindowFlag(Qt.WindowTransparentForInput, enabled)
        self.setGeometry(geometry)
        self._position_button()
        self.show()
        self.update()
        if enabled:
            _hint(self.session.page, '贴图已穿透。请在工作台执行「恢复贴图」重新操作。')

    def _position_button(self):
        self.button.setVisible(not self.click_through and self.width() >= 40 and self.height() >= 28)
        self.button.setGeometry(self.width() - 26, 2, 24, 20)

    def resizeEvent(self, event):
        self._position_button()
        super().resizeEvent(event)
        if self.companion is not None:
            self.companion.follow()

    def moveEvent(self, event):
        super().moveEvent(event)
        if self.companion is not None:
            self.companion.follow()

    def paintEvent(self, event):
        with QPainter(self) as painter:
            painter.drawImage(self.rect(), self.image)
            if self.preview is not None:
                painter.scale(self.width() / self.image.width(), self.height() / self.image.height())
                _draw_mark(painter, self.preview, self.image)

    def contextMenuEvent(self, event):
        self.menu.popup(event.globalPos())
        event.accept()

    def _image_point(self, local):
        return QPointF(max(0, min(self.image.width() - 1, local.x() * self.image.width() / self.width())),
                       max(0, min(self.image.height() - 1, local.y() * self.image.height() / self.height())))

    def _append_mark(self, mark):
        source = QImage(self.image) if mark.tool == 'mosaic' else self.image
        with QPainter(self.image) as painter:
            _draw_mark(painter, mark, source)

    def _commit(self, mark):
        self._append_mark(mark)
        self.history.append(mark)
        self.asset = None
        self.undo_action.setEnabled(True)
        self.update()

    def undo(self):
        if self.history:
            self.history.pop()
            self.image = QImage(self.original)
            for mark in self.history:
                self._append_mark(mark)
            self.asset = None
            self.undo_action.setEnabled(bool(self.history))
            self.update()

    def mousePressEvent(self, event):
        if event.button() != Qt.LeftButton:
            return super().mousePressEvent(event)
        self.press = event.globalPosition().toPoint()
        self.window_start = self.pos()
        self.gesture = 'export' if event.modifiers() & Qt.ShiftModifier else self.tool
        if self.gesture in ('move', 'export'):
            return
        point = self._image_point(event.position())
        width = max(2, min(16, round(max(self.image.width(), self.image.height()) / 450)))
        mark = _Mark(self.tool, [point], QColor(self.ink), width)
        if self.tool == 'text':
            self.press, self.gesture = None, None
            text, accepted = QInputDialog.getText(self, '贴图标注', '输入文字：')
            if accepted and text.strip():
                mark.text = text
                self._commit(mark)
        else:
            self.preview = mark
            self.update()

    def _extend(self, local):
        point = self._image_point(local)
        points = self.preview.points
        if self.tool != 'pen':
            points[1:] = [point]
        elif point != points[-1]:
            points.append(point)

    def mouseMoveEvent(self, event):
        if self.press is None:
            return
        delta = event.globalPosition().toPoint() - self.press
        if self.gesture == 'export':
            if delta.manhattanLength() >= QApplication.startDragDistance():
                self.press, self.gesture = None, None
                self._drag_file()
        elif self.gesture == 'move':
            self.move(self.window_start + delta)
        elif self.preview is not None:
            self._extend(event.position())
            self.update()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and self.press is not None:
            if self.preview is not None:
                self._extend(event.position())
                mark, self.preview = self.preview, None
                if mark.tool == 'pen' or mark.points[0] != mark.points[-1]:
                    self._commit(mark)
                self.update()
            self.press, self.gesture = None, None
        else:
            super().mouseReleaseEvent(event)

    def wheelEvent(self, event):
        steps = event.angleDelta().y() / 120 or event.pixelDelta().y() / 100
        if not steps:
            return event.ignore()
        if event.modifiers() & Qt.ControlModifier:
            self.setWindowOpacity(max(0.2, min(1.0, self.windowOpacity() + steps * 0.1)))
        else:
            local = event.position()
            width, height = self.width(), self.height()
            self.zoom = max(0.1, min(8.0, self.zoom * 1.15 ** max(-30, min(30, steps))))
            self.resize((self.home_size * self.zoom).expandedTo(QSize(1, 1)))
            offset = QPoint(round(local.x() * self.width() / width), round(local.y() * self.height() / height))
            self.move(event.globalPosition().toPoint() - offset)
        event.accept()

    def keyPressEvent(self, event):
        if event.matches(QKeySequence.Undo):
            self.undo()
        elif event.matches(QKeySequence.Save):
            self.save_as()
        elif event.key() == Qt.Key_Escape:
            if self.preview is not None:
                self.press, self.gesture, self.preview = None, None, None
                self.update()
            else:
                self.close()
        else:
            super().keyPressEvent(event)

    def save_as(self):
        folder = QStandardPaths.writableLocation(QStandardPaths.PicturesLocation)
        chosen, _ = QFileDialog.getSaveFileName(self, '保存贴图', str(Path(folder) / '贴图.png'), 'PNG 图片 (*.png)')
        if not chosen:
            return
        path = Path(chosen)
        if not path.suffix:
            path = path.with_suffix('.png')
            if path.exists():
                _hint(self.session.page, f'{path.name} 已存在。请用完整 PNG 文件名确认覆盖，或另选名称。')
                return
        if path.suffix.lower() != '.png':
            _hint(self.session.page, '贴图只保存为 PNG，请选择 .png 文件名。')
            return
        try:
            _write_png(self.image, path)
        except OSError as exc:
            _hint(self.session.page, f'贴图保存失败：{exc}')
        else:
            _hint(self.session.page, f'贴图已保存：{path}')

    def _asset_path(self):
        if self.asset is None or not self.asset.is_file():
            directory = tools_dir() / 'pins'
            directory.mkdir(parents=True, exist_ok=True)
            path = directory.resolve() / f'贴图-{uuid4().hex}.png'
            _write_png(self.image, path)
            self.asset = path
        return str(self.asset)

    def send_timeline(self):
        page = self.session.page
        if not getattr(page, 'project', None):
            _hint(page, '请先打开要插入画中画的工程。')
            return
        try:
            if not asset_vault_ui.queue_insert(page, self._asset_path(), pip=True):
                _hint(page, '未送入时间线：素材面板不可用。')
        except (OSError, RuntimeError, ValueError) as exc:
            _hint(page, f'未送入时间线：{exc}')

    def send_cover(self):
        page = self.session.page
        controller = getattr(page, 'cover_controller', None)
        try:
            editor = controller.show_editor() if controller is not None else None
            if editor is None:
                _hint(page, '未送入封面：请先打开可用的封面编辑器。')
                return
            editor.add_images([self._asset_path()])
        except (OSError, RuntimeError, ValueError) as exc:
            _hint(page, f'未送入封面：{exc}')

    def _drag_file(self):
        try:
            path = self._asset_path()
        except OSError as exc:
            _hint(self.session.page, f'无法拖出贴图：{exc}')
            return
        mime = QMimeData()
        mime.setData(asset_vault_ui.PIN_MIME, path.encode('utf-8'))
        mime.setUrls([QUrl.fromLocalFile(path)])
        drag = QDrag(self)
        drag.setMimeData(mime)
        preview = self.image.scaled(96, 72, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        drag.setPixmap(QPixmap.fromImage(preview))
        drag.exec(Qt.CopyAction)
        drag.deleteLater()

    def closeEvent(self, event):
        self.session.pins.discard(self)
        companion, self.companion = self.companion, None
        if companion is not None:
            companion.close()
        super().closeEvent(event)
