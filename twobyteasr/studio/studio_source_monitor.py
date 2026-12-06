"""Independent source monitor; never attaches source media to the sequence player."""
from __future__ import annotations

import json
import sys
import threading
import time
from dataclasses import asdict
from pathlib import Path

from PySide6.QtCore import Qt, QTimer, Signal, QMimeData, QPointF, QRectF, QSize, QEvent
from PySide6.QtGui import QColor, QDrag, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (QApplication, QBoxLayout, QComboBox, QFrame, QHBoxLayout, QLabel, QLineEdit, QMenu,
    QPushButton, QScrollArea, QScrollBar, QSlider, QStackedWidget, QToolButton, QVBoxLayout, QWidget, QWidgetAction,
    QSizePolicy)

from ..design.theme_manager import theme_key
from ..design.themed_icons import install_themed_icon
from ..design.ui_theme import theme_definition
from ..playback.studio_mpv import MpvController, create_preview_controller as _platform_controller
from ..timeline.source_selection import (SOURCE_MIME, SourceSelection, SourceInsertCommand,
    source_boundary, source_capabilities, source_state)
from ..timeline.studio_media_pool import asset_by_id
from .source_media_cache import SourceWaveCache, SourceMediaResolver
from .studio_helpers import format_timeline_timecode, parse_timeline_timecode


_FOCUS_API = None


class _SourceMpvController(MpvController):
    """Use the original decode and a text-preserving filter only in the source monitor."""

    def _load_output_options(self, options=None, source_audio_stream=None):
        options = super()._load_output_options(options, source_audio_stream)
        options.update({'dscale': 'lanczos', 'dscale-antiring': '0.15',
                        'correct-downscaling': 'yes', 'video-unscaled': 'no'})
        return options

    def inspect_pixels(self, original):
        def apply():
            self._send(['set_property', 'video-align-y', 1 if original else 0])
            self._send(['set_property', 'video-unscaled', 'yes' if original else 'no'])
        return self._post(apply, coalesce_key='source-original-pixels')


def create_preview_controller():
    return _SourceMpvController() if sys.platform == 'win32' else _platform_controller()


def native_source_focus(surface):
    """None for Qt controls, otherwise whether the focused mpv owns this host."""
    if sys.platform != 'win32':return None
    import ctypes
    from ctypes import wintypes as W
    global _FOCUS_API
    if _FOCUS_API is None:
        class FocusInfo(ctypes.Structure):
            _fields_=[('cbSize',W.DWORD),('flags',W.DWORD),('hwndActive',W.HWND),
                ('hwndFocus',W.HWND),('hwndCapture',W.HWND),('hwndMenuOwner',W.HWND),
                ('hwndMoveSize',W.HWND),('hwndCaret',W.HWND),('rcCaret',W.RECT)]
        user=ctypes.WinDLL('user32',use_last_error=True)
        user.GetGUIThreadInfo.argtypes=[W.DWORD,ctypes.POINTER(FocusInfo)]
        user.GetClassNameW.argtypes=[W.HWND,W.LPWSTR,ctypes.c_int]
        user.IsChild.argtypes=[W.HWND,W.HWND]
        _FOCUS_API=(user,FocusInfo)
    user,FocusInfo=_FOCUS_API
    info=FocusInfo();info.cbSize=ctypes.sizeof(info)
    if not user.GetGUIThreadInfo(0,ctypes.byref(info)) or not info.hwndFocus:return None
    name=ctypes.create_unicode_buffer(40)
    user.GetClassNameW(info.hwndFocus,name,len(name))
    if name.value.lower()!='mpv':return None
    return bool(user.IsChild(int(surface.winId()),info.hwndFocus))


def source_mime(project, selection):
    mime = QMimeData()
    mime.setData(SOURCE_MIME, json.dumps(dict(project_id=project.project_id, **asdict(selection))).encode())
    return mime


def selection_from_mime(project, mime):
    payload = json.loads(bytes(mime.data(SOURCE_MIME)))
    if payload.pop('project_id', '') != project.project_id:
        raise ValueError('素材来自其他工程，请先添加到当前媒体池')
    selection = SourceSelection(**payload)
    selection.validate(project)
    return selection


class ElidedLabel(QLabel):
    """One-line label that middle-elides long file names, keeping the extension."""
    def __init__(self, text=''):
        super().__init__()
        self.full_text = ''
        self.setMinimumWidth(0)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.set_full_text(text)

    def set_full_text(self, text):
        self.full_text = str(text)
        self.setToolTip(self.full_text)
        self._elide()

    def _elide(self):
        super().setText(self.fontMetrics().elidedText(self.full_text, Qt.TextElideMode.ElideMiddle, max(0, self.width())))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._elide()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() in (event.Type.FontChange, event.Type.StyleChange):
            self._elide()


class StatusLabel(QLabel):
    """Transient source messages; collapses when there is nothing to say."""
    def __init__(self, parent):
        super().__init__(parent)
        self.setObjectName('sourceStatus')
        self.setWordWrap(True)
        self.setMinimumWidth(0)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.setVisible(False)

    def setText(self, text):
        super().setText(text)
        self.setVisible(bool(text))


class SourcePictureRow(QWidget):
    """The monitor's viewport: it takes whatever height the desk leaves and shows the picture
    whole inside it, centred on a dark plate (2026-12-04; it used to be exactly the picture's
    size, which left the page's spare height empty at the bottom)."""
    def __init__(self, picture, parent):
        super().__init__(parent)
        self.picture = picture
        self.monitor = parent
        picture.setParent(self)
        self.setObjectName('sourceViewport')
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setMinimumHeight(48)

    def place_picture(self):
        self.picture.move(max(0, (self.width() - self.picture.width()) // 2),
                          max(0, (self.height() - self.picture.height()) // 2))

    def paintEvent(self, event):
        painter = QPainter(self); painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        # The plate takes the panel's own input tone, so room beside a picture that cannot span the
        # page reads as part of the panel and not as black bars (user, 2026-12-04).
        from ..design.studio_theme import _active_theme
        painter.setPen(Qt.PenStyle.NoPen); painter.setBrush(QColor(_active_theme(None).input_surface))
        painter.drawRoundedRect(QRectF(self.rect()), 10, 10)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if getattr(self.monitor, '_control_steps', True) is None:
            self.monitor._fit_picture()
        else:
            self.place_picture()


class SourceDragButton(QPushButton):
    def __init__(self, label, monitor, mode):
        super().__init__(label)
        self.monitor, self.mode = monitor, mode
        self.setCheckable(True)
        self.setObjectName('sourceModeButton')
        self.setToolTip(label + '：单击加入播放头，或拖到目标轨')
        self.clicked.connect(self._insert)
        self.origin = None

    def _insert(self):
        self.monitor.set_mode(self.mode); self.monitor.insert()

    def mousePressEvent(self, event):
        self.origin = event.position().toPoint()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if (self.origin is not None and event.buttons() & Qt.MouseButton.LeftButton
                and (event.position().toPoint()-self.origin).manhattanLength() >= QApplication.startDragDistance()):
            self.setDown(False)
            self.monitor.set_mode(self.mode)
            self.monitor.start_drag(self, self.mode)
            self.origin = None
            return
        super().mouseMoveEvent(event)


class SourcePointButton(QPushButton):
    """Whole-row set-point button; double-click its timecode to edit it."""
    def __init__(self, field, callback, tip):
        super().__init__()
        self.editor = field
        self.setObjectName('sourcePoint')
        self.setAutoDefault(False)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Minimum)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip(tip + '；双击时码可手动输入')
        self.setAccessibleName(tip)
        self.clicked.connect(callback)
        self._lock_editor()
        field.installEventFilter(self)
        field.editingFinished.connect(self._lock_editor)

    def sizeHint(self):
        return self.layout().sizeHint() if self.layout() else super().sizeHint()

    def minimumSizeHint(self):
        return self.layout().minimumSize() if self.layout() else super().minimumSizeHint()

    def _lock_editor(self):
        self.editor.setReadOnly(True)
        self.editor.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.editor.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.editor.geometry().contains(event.position().toPoint()):
            self.setDown(False)
            self._edit_before = self.editor.text()
            self.editor.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, False)
            self.editor.setReadOnly(False)
            self.editor.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
            self.editor.setFocus()
            self.editor.selectAll()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def eventFilter(self, watched, event):
        if watched is self.editor and event.type() == QEvent.Type.KeyPress and not self.editor.isReadOnly():
            if event.key() in (Qt.Key_Return, Qt.Key_Enter):
                # Focus-out commits once, with focus already off the editor so
                # validation can refresh its text. Do not also emit Return's
                # editingFinished signal through the default QLineEdit path.
                self.setFocus()
                return True
            if event.key() == Qt.Key_Escape:
                blocked = self.editor.blockSignals(True)
                self.editor.setText(self._edit_before)
                self.setFocus()
                self.editor.blockSignals(blocked)
                self._lock_editor()
                return True
        return super().eventFilter(watched, event)


class SourceSelectionArea(QFrame):
    """Grab the selected range from the title/duration or card background."""
    def __init__(self, monitor):
        super().__init__()
        self.monitor = monitor
        self.origin = None
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.setToolTip('按住拖到时间线的兼容轨道和时间位置，加入当前入出点之间的选段')
        self.setAccessibleName('拖动当前源选段到时间线')

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.origin = event.position().toPoint()
            event.accept()
        else:
            super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if (self.origin is not None and event.buttons() & Qt.MouseButton.LeftButton
                and (event.position().toPoint()-self.origin).manhattanLength() >= QApplication.startDragDistance()):
            self.origin = None
            self.monitor.start_drag(self, self.monitor.mode)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        self.origin = None
        super().mouseReleaseEvent(event)


class SourceRuler(QWidget):
    """Seekable waveform/ruler, including draggable half-open selection edges."""
    def __init__(self, monitor, *, large=False):
        super().__init__(monitor)
        self.monitor = monitor
        self.large = large
        self.setMinimumHeight(130 if large else 64)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMouseTracking(True)
        self.drag_edge = ''

    def x_for(self, ms):
        m = self.monitor
        return 12 + (ms-m.view_start) / max(1, m.view_span) * max(1, self.width()-24)

    def time_for(self, x):
        m = self.monitor
        return source_boundary(m.asset, m.view_start + (x-12) / max(1, self.width()-24) * m.view_span) if m.asset else 0

    def paintEvent(self, event):
        m = self.monitor
        t = theme_definition(theme_key())
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        # The compact ruler sits on a card: labels float above a rounded track.
        body = QRectF(self.rect()) if self.large else QRectF(0, 20, self.width(), self.height()-20)
        clip = QPainterPath(); clip.addRoundedRect(body, 0 if self.large else 10, 0 if self.large else 10)
        painter.fillPath(clip, QColor(t.input_surface))
        if not m.asset:
            painter.setPen(QColor(t.text_muted))
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, '双击媒体池素材，在这里预览原文件')
            return
        start, end = m.range_ms()
        a, b = self.x_for(start), self.x_for(end)
        highlight = QColor(t.accent); highlight.setAlpha(45)
        painter.save(); painter.setClipPath(clip)
        if not self.large and m.strip_cache and m.strip_times:
            width = body.width()/len(m.strip_times)
            for index, stamp in enumerate(m.strip_times):
                image = m.strip_cache.get(m.asset.canonical_source, stamp, request_missing=False, lod_ms=m.strip_lod)
                if image is not None: painter.drawPixmap(QRectF(index*width, body.top(), width, body.height()), image, QRectF(image.rect()))
        painter.fillRect(QRectF(max(0, a), body.top(), max(0, min(self.width(), b)-max(0, a)), body.height()), highlight)
        painter.restore()
        painter.setPen(QPen(QColor(t.accent), 1))
        peaks = m.peaks
        if self.large and peaks is not None and len(peaks):
            center, amp = 24 + (self.height()-30)/2, (self.height()-34)/2
            for i, (lo, hi) in enumerate(peaks):
                x = 12 + i / max(1, len(peaks)-1) * (self.width()-24)
                painter.drawLine(QPointF(x, center-float(hi)*amp), QPointF(x, center-float(lo)*amp))
        elif self.large:
            painter.setPen(QColor(t.text))
            painter.drawText(self.rect().adjusted(15, 32, -15, -15), Qt.AlignmentFlag.AlignCenter,
                             m.wave_status + '\n可先试听、定位及设置入出点')
        ticks = 4 if self.width() >= 480 else 2
        font = painter.font()
        if font.pointSizeF() > 0:
            font.setPointSizeF(max(7.0, font.pointSizeF()*.9)); painter.setFont(font)
        for i in range(ticks+1):
            x = 12 + i*(self.width()-24)/ticks
            painter.setPen(QColor(t.border_strong))
            painter.drawLine(QPointF(x, body.top()+2 if not self.large else 20), QPointF(x, body.top()+7 if not self.large else 26))
            painter.setPen(QColor(t.text_muted))
            label = format_timeline_timecode(m.view_start+round(i*m.view_span/ticks))[3:]
            align = Qt.AlignmentFlag.AlignLeft if i == 0 else Qt.AlignmentFlag.AlignRight if i == ticks else Qt.AlignmentFlag.AlignHCenter
            painter.drawText(QRectF(max(0, min(self.width()-83, x-41)) if 0 < i < ticks else (0 if i == 0 else self.width()-83),
                                    0, 82, 18), align | Qt.AlignmentFlag.AlignVCenter, label)
        top = body.top() if not self.large else 22
        for x, label in ((a, 'I'), (b, 'O')):
            if -1 <= x <= self.width()+1:
                x = min(max(x, 1), self.width()-1)
                painter.setPen(QPen(QColor(t.accent), 2))
                painter.drawLine(QPointF(x, top), QPointF(x, self.height()))
                pill = QRectF(min(max(0, x-9), self.width()-18), self.height()-19, 18, 16)
                painter.setPen(Qt.PenStyle.NoPen); painter.setBrush(QColor(t.accent))
                painter.drawRoundedRect(pill, 8, 8)
                painter.setPen(QColor(t.text_on_accent))
                painter.drawText(pill, Qt.AlignmentFlag.AlignCenter, label)
        x = self.x_for(m.position_ms)
        if -6 <= x <= self.width()+6:
            painter.setPen(QPen(QColor(t.text), 2))
            painter.drawLine(QPointF(x, top), QPointF(x, self.height()))
            painter.setPen(Qt.PenStyle.NoPen); painter.setBrush(QColor(t.text))
            painter.drawEllipse(QPointF(x, top+4), 5, 5)

    def mousePressEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton or not self.monitor.asset:
            return
        self.setFocus()
        m = self.monitor
        a, b = (self.x_for(v) for v in m.range_ms())
        self.drag_edge = 'in_ms' if abs(event.position().x()-a) < 9 else 'out_ms' if abs(event.position().x()-b) < 9 else 'seek'
        self._move(event.position().x())

    def mouseMoveEvent(self, event):
        if event.buttons() & Qt.MouseButton.LeftButton and self.drag_edge:
            self._move(event.position().x())

    def mouseReleaseEvent(self, event):
        if self.drag_edge:
            self._move(event.position().x())
        self.drag_edge = ''

    def _move(self, x):
        value = self.time_for(x)
        if self.drag_edge == 'seek':
            self.monitor.seek(value)
        else:
            self.monitor.set_boundary(self.drag_edge, value)

    def wheelEvent(self, event):
        # Zoom has no visible control: Ctrl+wheel zooms, a plain wheel pans
        # only while zoomed so the panel itself still scrolls at full length.
        step = 1 if event.angleDelta().y() > 0 else -1
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            slider = self.monitor.zoom
            slider.setValue(slider.value() + 2*step)
            event.accept()
        elif self.monitor.zoom.value() > 1 and event.angleDelta().y():
            bar = self.monitor.scroll
            bar.setValue(bar.value() - step*max(1, bar.pageStep()//8))
            event.accept()
        else:
            super().wheelEvent(event)


class StudioSourceMonitor(QWidget):
    controller_ready = Signal(int, object, str)
    surface_retired = Signal(int)

    def __init__(self, page, parent=None, *, deferred_build=False):
        super().__init__(parent)
        self.page = page
        self.setObjectName('studioSourceMonitor')
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.asset_id = ''
        self.source_path_at_open = ''
        self.project = None
        self.position_ms = 0
        self.mode = 'av'
        self.controller = None
        self.starting = False
        self._starting_epoch = None
        self._retired_surfaces = {}
        self.epoch = 0
        self.closed = False
        self.source_token = 0
        self.load_generation = 0
        self.resolved_source = self.resolved_path = self.resolve_requested = self.playback_source = ''
        self.paused = True
        self.loading = False
        self.loaded_at = 0.0
        self.play_range_end = None
        self.view_start, self.view_span = 0, 1
        self.peaks, self.wave_key = None, ''
        self.wave_status = '正在生成波形…'
        self.wave_cache = SourceWaveCache(self)
        self.wave_cache.ready.connect(self._wave_ready)
        self.resolver = SourceMediaResolver(self)
        self.resolver.ready.connect(self._resolved)
        self.controller_ready.connect(self._controller_ready)
        self.surface_retired.connect(self._surface_retired)
        self.narrow = False
        self.compact = None; self._density_pending = False
        self._pending_status = ""
        self._pending_track = None
        self.strip_cache = None; self.strip_times = (); self.strip_lod = 1000
        self._control_steps = self._build_control_steps()
        if not deferred_build:
            for _step in self.build_steps():
                pass

    def build_steps(self):
        if self._control_steps is not None:
            yield from self._control_steps
            self._control_steps = None

    def _ensure_controls(self):
        if self._control_steps is None:
            return
        for _ in self.build_steps():
            pass
        from ..i18n import current_language
        from ..design.theme_scopes import prepare_steps
        for _ in prepare_steps(self.page, branch=self, language=current_language()):
            pass
        self.set_status(self._pending_status)
        if self._pending_track is not None:
            self.select_video_target(self._pending_track)
        self._fit_picture()

    def set_status(self, text):
        self._pending_status = text
        if self._control_steps is None:
            self.status.setText(text)

    def select_video_target(self, track_id):
        self._pending_track = str(track_id)
        if self._control_steps is None:
            index = self.video_target.findData(str(track_id))
            if index >= 0:
                self.video_target.setCurrentIndex(index)

    def _build_control_steps(self):
        """2026-12-04 (user: the page was a cramped lump on top with an empty bottom, and the three
        kinds of adding had lost their look): the 2026-11-03 capsule cards again, one job each --
        picture, strip and transport; 选段; 加到时间线 -- and a prompt instead of dead controls
        while no source is open. W2A's rule stays: picture and controls on one screen, no scrolling."""
        from ..design.gui_slices import GuiSlice
        budget = GuiSlice()
        shell = QVBoxLayout(self)
        shell.setContentsMargins(10, 8, 10, 10); shell.setSpacing(8)
        header = QHBoxLayout(); header.setSpacing(6)
        self.title = ElidedLabel('源素材'); self.title.setObjectName('sourceTitle')
        self.origin_chip = QLabel('原始'); self.origin_chip.setObjectName('sourceChip'); self.origin_chip.hide()
        self.close_button = self.icon_button('fa5s.times', '关闭源', self.close_source, 'sourceClose', 'muted', 12)
        self.pixel_view = QToolButton(self); self.pixel_view.setObjectName('sourceToggle')
        self.pixel_view.setText('1:1'); self.pixel_view.setCheckable(True)
        self.pixel_view.setToolTip('按原片像素查看中央下方的游戏对白；再点恢复完整画面')
        self.pixel_view.toggled.connect(self._pixel_view_changed)
        self.pixel_view.hide()
        # 2026-12-04 (user): the picture can be swapped for the sound's waveform; a file with
        # sound only (an mp3) always shows it.
        self.wave_view = QToolButton(self); self.wave_view.setObjectName('sourceToggle')
        self.wave_view.setText('波形'); self.wave_view.setCheckable(True)
        self.wave_view.setToolTip('把画面换成声音波形；再点回到画面')
        self.wave_view.setAccessibleName('切换音频波形视图')
        self.wave_view.toggled.connect(self._wave_view_changed)
        self.wave_view.hide()
        header.addWidget(self.title, 1); header.addWidget(self.origin_chip)
        header.addWidget(self.wave_view); header.addWidget(self.pixel_view); header.addWidget(self.close_button)
        shell.addLayout(header)
        self.visual = QStackedWidget()
        if sys.platform == 'win32':
            self.visual.setAttribute(Qt.WidgetAttribute.WA_DontCreateNativeAncestors)
            self.visual.setAttribute(Qt.WidgetAttribute.WA_NativeWindow)
        self.surface = self._new_surface()
        self.waveform = SourceRuler(self, large=True); self.waveform.setMinimumHeight(1)
        self.visual.addWidget(self.surface); self.visual.addWidget(self.waveform)
        self.visual.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.picture_row = SourcePictureRow(self.visual, self)
        shell.addWidget(self.picture_row)
        shell.setStretchFactor(self.picture_row, 1)
        self.empty = self._empty_state(); shell.addWidget(self.empty, 1)
        self.content = QFrame(); self.content.setObjectName('sourceDesk'); shell.addWidget(self.content)
        self.content.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        outer = QVBoxLayout(self.content); outer.setContentsMargins(0, 0, 0, 0); outer.setSpacing(8)
        self.bunny_exclusion_widgets = (self.content, self.close_button)

        self.ruler = SourceRuler(self); self.ruler.setMinimumHeight(40); self.ruler.setFixedHeight(46); outer.addWidget(self.ruler)
        self.ruler.setToolTip('点击定位，拖动 I/O 调整区间；Ctrl+滚轮缩放')
        self.zoom = QSlider(Qt.Orientation.Horizontal); self.zoom.setObjectName('sourceVolume'); self.zoom.setRange(1, 100)
        self.zoom.setToolTip('放大时间条'); self.zoom.valueChanged.connect(self._zoom_changed)
        self.scroll = QScrollBar(Qt.Orientation.Horizontal); self.scroll.valueChanged.connect(self._scroll_changed)
        self.zoom_row = QWidget(self.content)
        navigation = QHBoxLayout(self.zoom_row); navigation.setSpacing(8); navigation.setContentsMargins(2, 0, 2, 0)
        zoom_label = QLabel('缩放'); zoom_label.setObjectName('sourcePointLabel')
        navigation.addWidget(zoom_label); navigation.addWidget(self.zoom, 1); navigation.addWidget(self.scroll, 2)
        outer.addWidget(self.zoom_row)

        transport = self.transport_layout = QHBoxLayout(); transport.setSpacing(6); transport.setContentsMargins(2, 0, 2, 0)
        self.time_edit = self.time_field(lambda: self._time_edited('position'))
        self.time_edit.setProperty('role', 'position'); self.time_edit.setFixedWidth(132)
        self.time_edit.setToolTip('源播放头；可直接输入时间')
        transport.addWidget(self.time_edit); transport.addStretch(1)
        self.play_button = self.icon_button('fa5s.play', '播放 (Space)', self.toggle_play, 'sourcePlay', 'on_accent', 14)
        back = self.icon_button('fa5s.step-backward', '后退 1 帧 (←)', lambda: self.step(-1), 'sourceRound', 'secondary', 11)
        ahead = self.icon_button('fa5s.step-forward', '前进 1 帧 (→)', lambda: self.step(1), 'sourceRound', 'secondary', 11)
        self.transport_buttons = (back, self.play_button, ahead)
        for control in self.transport_buttons: transport.addWidget(control)
        transport.addStretch(1)
        self.mute_button = self.icon_button('fa5s.volume-up', '试听静音', self._toggle_mute, 'sourceGlyph', 'muted', 12)
        transport.addWidget(self.mute_button)
        self.volume = QSlider(Qt.Orientation.Horizontal); self.volume.setObjectName('sourceVolume')
        self.volume.setRange(0, 100); self.volume.setValue(70)
        self.volume.setFixedWidth(64); self.volume.setToolTip('试听音量'); transport.addWidget(self.volume)
        self.volume.valueChanged.connect(self._volume_changed)
        outer.addLayout(transport)
        yield from budget.checkpoint()

        # ---- 选段：入点、出点，选了多长 ----------------------------------------------------
        range_card, range_box = self.card(); range_box.setContentsMargins(10, 9, 10, 10); range_box.setSpacing(8)
        self.point_layouts = []; self.point_buttons = {}; self.nudge_buttons = {}
        self.points_layout = QHBoxLayout(); self.points_layout.setSpacing(8); range_box.addLayout(self.points_layout)
        self.in_edit = self.time_field(lambda: self._time_edited('in_ms'))
        self.out_edit = self.time_field(lambda: self._time_edited('out_ms'))
        for label, which, field, tip in (('I  入点', 'in_ms', self.in_edit, '把入点设在源播放头 (I)'),
                                         ('O  出点', 'out_ms', self.out_edit, '把出点设在源播放头 (O)')):
            column = QVBoxLayout(); column.setSpacing(4); column.setContentsMargins(0, 0, 0, 0)
            button = self.point(label, field, lambda _=False, key=which: self.set_boundary(key, self.position_ms), tip)
            column.addWidget(button); self.point_buttons[which] = button
            steps = QHBoxLayout(); steps.setSpacing(4); steps.setContentsMargins(0, 0, 0, 0)
            for direction, mark in ((-1, '−'), (1, '+')):
                control = QToolButton(); control.setObjectName('sourceNudge'); control.setText(mark + '1 帧')
                control.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
                action = label + ' ' + mark + '1f'; control.setToolTip(action); control.setAccessibleName(action)
                control.clicked.connect(lambda _, key=which, step=direction: self.nudge_boundary(key, step))
                steps.addWidget(control, 1); self.nudge_buttons[which, direction] = control
            column.addLayout(steps); self.points_layout.addLayout(column, 1)
        self.selection_card = self.selection_handle = SourceSelectionArea(self)
        self.selection_handle.setObjectName('sourceSelectionHandle')
        grip = QHBoxLayout(self.selection_handle); grip.setContentsMargins(2, 0, 2, 0); grip.setSpacing(4)
        caption = QLabel('选段'); caption.setObjectName('sourceSectionTitle')
        self.range_label = QLabel('选段'); self.range_label.setObjectName('sourceDuration')
        self.total_label = QLabel(); self.total_label.setObjectName('sourceTotal'); self.total_label.setToolTip('素材总时长')
        for widget in (caption, self.range_label, self.total_label):
            widget.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True); grip.addWidget(widget)
        grip.addStretch(1)
        # 2026-12-04 (user): the 选段 / 试看 / 清除 line under the two points is gone. Its widgets
        # stay (hidden) for the code that reads the selection's length.
        self.selection_row = QWidget(range_card); self.selection_row.hide()
        selection = QHBoxLayout(self.selection_row); selection.setSpacing(6); selection.addWidget(self.selection_handle, 1)
        selection.addWidget(self.link_button('试看', self.play_selection)); selection.addWidget(self.link_button('清除', self.clear_range))
        outer.addWidget(range_card)
        yield from budget.checkpoint()

        # ---- 加到时间线：加哪一部分，加到哪条轨 -----------------------------------------------
        add_card, add_box = self.card(); add_box.setContentsMargins(10, 9, 10, 10); add_box.setSpacing(8)
        self.add_heading = QWidget(add_card)
        heading = QHBoxLayout(self.add_heading); heading.setSpacing(6); heading.setContentsMargins(0, 0, 0, 0)
        add_title = QLabel('加到时间线'); add_title.setObjectName('sourceSectionTitle'); heading.addWidget(add_title)
        add_hint = ElidedLabel('点一下加到播放头，或拖到轨道上'); add_hint.setObjectName('sourcePointLabel')
        heading.addWidget(add_hint, 1); add_box.addWidget(self.add_heading)
        self._desk_boxes = (outer, range_box, add_box)
        segment = QFrame(); segment.setObjectName('sourceSegment')
        modes = QHBoxLayout(segment); modes.setContentsMargins(4, 4, 4, 4); modes.setSpacing(4); self.mode_buttons = {}
        for mode, label, icon in (('av', '音视频', 'fa5s.photo-video'), ('video', '仅视频', 'fa5s.film'), ('audio', '仅音频', 'fa5s.volume-up')):
            control = SourceDragButton(label, self, mode); install_themed_icon(control, icon, 'secondary'); control.setIconSize(QSize(13, 13))
            control.setCursor(Qt.CursorShape.PointingHandCursor)
            modes.addWidget(control, 1); self.mode_buttons[mode] = control
        add_box.addWidget(segment)
        self.targets_layout = QBoxLayout(QBoxLayout.Direction.TopToBottom); self.targets_layout.setSpacing(6)
        self.video_target = QComboBox(); self.audio_target = QComboBox(); self.stream = QComboBox()
        for combo, tip in ((self.video_target, '目标画面轨'), (self.audio_target, '目标音轨'), (self.stream, '源音频流')):
            combo.setObjectName('sourceTarget'); combo.setMinimumWidth(0)
            combo.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
            combo.setToolTip(tip); self.targets_layout.addWidget(combo, 1)
        self.stream.currentIndexChanged.connect(self._stream_changed); self.video_target.currentIndexChanged.connect(self._target_changed)
        add_box.addLayout(self.targets_layout)
        # Kept for callers and shortcuts; the three buttons above add in one click.
        self.insert_button = self.button('加入', self.insert); self.insert_button.setParent(add_card); self.insert_button.hide()
        outer.addWidget(add_card)
        self.status = StatusLabel(self); self.status.setWordWrap(False); outer.addWidget(self.status)
        self.setAcceptDrops(True)
        self._show_empty(True)

        yield from budget.checkpoint()
        self.timer = QTimer(self); self.timer.setInterval(40); self.timer.timeout.connect(self._tick)
        self.seek_timer = QTimer(self); self.seek_timer.setSingleShot(True); self.seek_timer.setInterval(25)
        yield from budget.checkpoint()
        self.seek_timer.timeout.connect(self._post_seek)
        self.wave_timer = QTimer(self); self.wave_timer.setSingleShot(True); self.wave_timer.setInterval(120)
        yield from budget.checkpoint()
        self.wave_timer.timeout.connect(self._request_wave)
        self.refresh_targets()
        yield from budget.checkpoint()
        self.set_mode('av')

    def _empty_state(self):
        frame = QFrame(self); frame.setObjectName('sourceEmpty')
        box = QVBoxLayout(frame); box.setContentsMargins(18, 18, 18, 18); box.setSpacing(8)
        box.addStretch(1)
        glyph = QToolButton(frame); glyph.setObjectName('sourceEmptyGlyph'); glyph.setEnabled(False)
        install_themed_icon(glyph, 'fa5s.photo-video', 'muted'); glyph.setIconSize(QSize(30, 30))
        box.addWidget(glyph, 0, Qt.AlignmentFlag.AlignHCenter)
        title = QLabel('还没有打开素材', frame); title.setObjectName('sourceEmptyTitle'); title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        hint = QLabel('把媒体池里的素材拖到这里，或在媒体池双击素材。\n在这里看原文件、设入点和出点，再加到时间线。', frame)
        hint.setObjectName('sourceEmptyHint'); hint.setAlignment(Qt.AlignmentFlag.AlignCenter); hint.setWordWrap(True)
        box.addWidget(title); box.addWidget(hint)
        self.open_current_button = self.button('看播放头处的原片', self.open_current_clip)
        self.open_current_button.setObjectName('sourceEmptyAction'); self.open_current_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.open_current_button.setToolTip('打开时间线播放头所在画面片段的原文件')
        box.addWidget(self.open_current_button, 0, Qt.AlignmentFlag.AlignHCenter)
        box.addStretch(2)
        return frame

    def _show_empty(self, empty):
        """No source: a prompt fills the page; with one, the picture and the desk."""
        self.empty.setVisible(empty); self.picture_row.setVisible(not empty); self.content.setVisible(not empty)
        self.close_button.setVisible(not empty)
        if empty:
            self.open_current_button.setVisible(bool(self.current_clip_asset()))

    def current_clip_asset(self):
        """The asset of the picture under the sequence playhead (topmost track first), else the
        first video in the pool: what "the current track's video" means with nothing chosen."""
        project = getattr(self.page, 'project', None)
        if project is None:
            return ''
        known = {asset.asset_id: asset for asset in getattr(project, 'media_pool', ())}
        playhead = int(getattr(getattr(self.page, 'timeline', None), 'playhead_ms', 0) or 0)
        fallback = ''
        for track in reversed(list(getattr(project, 'video_tracks', ()))):
            for clip in getattr(track, 'clips', ()):
                asset = known.get(getattr(clip, 'asset_id', ''))
                if asset is None or not source_capabilities(asset)[0]:
                    continue
                if clip.timeline_in_ms <= playhead < clip.timeline_out_ms:
                    return asset.asset_id
                fallback = fallback or asset.asset_id
        return fallback or next((asset.asset_id for asset in known.values() if source_capabilities(asset)[0]), '')

    def open_current_clip(self):
        asset_id = self.current_clip_asset()
        if not asset_id:
            return False
        open_source_monitor(self.page, asset_id)
        return True

    def _pool_asset(self, mime):
        project = getattr(self.page, 'project', None)
        if project is None or not mime.hasFormat(SOURCE_MIME):
            return ''
        try:
            return selection_from_mime(project, mime).asset_id
        except (ValueError, KeyError, TypeError):
            return ''

    def dragEnterEvent(self, event):
        if self._pool_asset(event.mimeData()):
            event.acceptProposedAction()
        else:
            super().dragEnterEvent(event)

    def dropEvent(self, event):
        asset_id = self._pool_asset(event.mimeData())
        if not asset_id:
            return super().dropEvent(event)
        event.acceptProposedAction()
        QTimer.singleShot(0, self, lambda: open_source_monitor(self.page, asset_id))

    @staticmethod
    def _new_surface():
        surface=QFrame()
        surface.setObjectName('videoSurface');surface.setStyleSheet('background: #101014;')
        surface.setAttribute(Qt.WidgetAttribute.WA_DontCreateNativeAncestors,sys.platform=='win32')
        surface.setAttribute(Qt.WidgetAttribute.WA_NativeWindow,sys.platform!='darwin')
        surface.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        return surface

    def _surface_retired(self,epoch):
        surface=self._retired_surfaces.pop(epoch,None)
        from shiboken6 import isValid
        if surface is not None and isValid(surface):surface.deleteLater()

    def _retire_controller(self,epoch,controller):
        def close():
            try:
                if controller is not None:controller.close()
            finally:
                try:self.surface_retired.emit(epoch)
                except RuntimeError:pass
        threading.Thread(target=close,name='source-player-close',daemon=True).start()

    @staticmethod
    def button(label, callback):
        button = QPushButton(label); button.setObjectName('studioButton')
        button.setFocusPolicy(Qt.FocusPolicy.ClickFocus); button.clicked.connect(callback)
        return button

    @staticmethod
    def link_button(label, callback):
        button = StudioSourceMonitor.button(label, callback); button.setObjectName('sourceLink')
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        return button

    @staticmethod
    def icon_button(icon, tip, callback, name='sourceRound', role='secondary', size=13):
        button = QToolButton(); button.setObjectName(name); button.setToolTip(tip)
        button.setFocusPolicy(Qt.FocusPolicy.ClickFocus); button.setCursor(Qt.CursorShape.PointingHandCursor)
        install_themed_icon(button, icon, role); button.setIconSize(QSize(size, size))
        button.clicked.connect(callback)
        return button

    @staticmethod
    def card(frame=None):
        frame = frame if frame is not None else QFrame(); frame.setObjectName('sourceCard')
        layout = QVBoxLayout(frame); layout.setContentsMargins(12, 10, 12, 12); layout.setSpacing(10)
        return frame, layout

    def point(self, label, field, callback, tip):
        frame = SourcePointButton(field, callback, tip)
        row = QHBoxLayout(frame); row.setContentsMargins(8, 5, 6, 5); row.setSpacing(4)
        text = QBoxLayout(QBoxLayout.Direction.TopToBottom); text.setSpacing(0); self.point_layouts.append(text)
        caption = QLabel(label); caption.setObjectName('sourcePointLabel')
        caption.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        text.addWidget(caption); text.addWidget(field); row.addLayout(text, 1)
        flag = self.icon_button('fa5s.flag', tip, callback, 'sourcePointSet', 'accent', 11)
        flag.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        flag.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        row.addWidget(flag)
        frame.setMinimumHeight(44)      # caption + timecode are never squeezed into each other
        return frame

    @staticmethod
    def time_field(callback):
        field = QLineEdit('00:00:00.000'); field.setObjectName('sourceTimecode')
        field.setMaximumWidth(150); field.setMinimumWidth(84)
        field.editingFinished.connect(callback)
        return field

    @property
    def asset(self):
        if self.project is not self.page.project or not self.asset_id or self.project is None:
            return None
        return next((a for a in self.project.media_pool if a.asset_id == self.asset_id), None)

    def owns_focus(self):
        if not self.isVisible() or not self.window().isActiveWindow():return False
        native=native_source_focus(self.surface)
        if native is not None:return native
        focus = QApplication.focusWidget()
        return focus is self or focus is not None and self.isAncestorOf(focus)

    def dispatch(self, sequence):
        if not self.owns_focus():
            return False
        focus = QApplication.focusWidget()
        from PySide6.QtWidgets import QAbstractSpinBox, QTextEdit, QPlainTextEdit
        if isinstance(focus, (QLineEdit, QAbstractSpinBox, QTextEdit, QPlainTextEdit)):
            return False
        callbacks = {'Space': self.toggle_play, 'I': lambda: self.set_boundary('in_ms', self.position_ms),
                     'O': lambda: self.set_boundary('out_ms', self.position_ms),
                     'Left': lambda: self.step(-1), 'Right': lambda: self.step(1)}
        callback = callbacks.get(sequence)
        if callback is None:
            return False
        callback()
        return True

    def open_asset(self, asset_id):
        self._ensure_controls()
        self.pause()
        self.resolver.reset()
        self.source_token += 1
        self.resolved_source = self.resolved_path = self.resolve_requested = ''
        self.playback_source = ''
        self.loading = True
        self.project, self.asset_id = self.page.project, str(asset_id)
        if not self.asset:
            return
        self._show_empty(False)
        self.source_path_at_open = self.asset.canonical_source
        self.closed = False
        state = source_state(self.project, self.asset_id)
        self.position_ms = min(self.asset.duration_ms, max(0, int(state.get('position_ms') or 0)))
        self.zoom.setValue(1)
        self.view_start, self.view_span = 0, max(1, self.asset.duration_ms)
        self.peaks = None
        video, audio = source_capabilities(self.asset)
        self.wave_view.blockSignals(True); self.wave_view.setChecked(False); self.wave_view.blockSignals(False)
        self.wave_view.setVisible(video and audio)
        self.visual.setCurrentIndex(0 if video else 1)
        self.pixel_view.setChecked(False)
        self.pixel_view.setVisible(video and sys.platform == 'win32')
        self.ruler.show()
        self.stream.blockSignals(True); self.stream.clear()
        streams = self.asset.audio_metadata.get('streams') or ([{}] if audio else [])
        for i, stream in enumerate(streams):
            detail = ' · '.join(str(stream.get(key) or '') for key in ('language', 'title', 'codec') if stream.get(key))
            self.stream.addItem(f'音频 {i+1}' + (' · '+detail if detail else ''), i)
        self.stream.setCurrentIndex(min(len(streams)-1, max(0, int(state.get('stream_index') or 0))))
        self.stream.blockSignals(False)
        self.set_mode('av' if video and audio else 'video' if video else 'audio')
        self.refresh_targets(); self._refresh_range(); self._zoom_changed()
        self.title.set_full_text(self.asset.display_name); self.origin_chip.show()
        self._name_tab(self.asset.display_name)
        self.status.setText('')
        self.timer.start()
        self._load_current()
        self._fit_picture()

    def refresh_metadata(self):
        if not self.asset:
            return
        video, audio = source_capabilities(self.asset)
        self.wave_view.setVisible(video and audio)
        waves = not video or audio and self.wave_view.isChecked()
        self.visual.setCurrentIndex(1 if waves else 0)
        self.pixel_view.setVisible(video and not waves and sys.platform == 'win32')
        self._fit_picture()
        self._publish_strip()
        streams = self.asset.audio_metadata.get('streams') or ([{}] if audio else [])
        if self.stream.count() != len(streams):
            selected = int(source_state(self.project, self.asset_id).get('stream_index') or 0)
            self.stream.blockSignals(True); self.stream.clear()
            for i, stream in enumerate(streams):
                label = ' · '.join(str(stream.get(k) or '') for k in ('language', 'title', 'codec') if stream.get(k))
                self.stream.addItem(f'音频 {i+1}' + (' · '+label if label else ''), i)
            self.stream.setCurrentIndex(min(len(streams)-1, selected)); self.stream.blockSignals(False)
        if self.mode == 'av' and not (video and audio) or self.mode == 'video' and not video or self.mode == 'audio' and not audio:
            self.set_mode('av' if video and audio else 'video' if video else 'audio')
        if self.view_span <= 1 and self.asset.duration_ms > 0:
            self._zoom_changed()
        self._refresh_range()

    def _name_tab(self, name=''):
        """The page's tab carries the open source's name, however it was opened."""
        tabs = getattr(self.page, 'source_tabs', None)
        index = tabs.indexOf(self) if tabs is not None else -1
        if index >= 0:
            tabs.setTabText(index, '源：'+(name[:10]+'…' if len(name) > 10 else name) if name else '源素材')
            tabs.setTabToolTip(index, name)

    def close_source(self):
        """Back to the prompt on this page (2026-12-04: it used to jump to the cue list)."""
        self.reset()
        self._name_tab()

    def _load_current(self):
        if not self.asset:
            return
        if self.controller is not None and not self.controller.running:
            self._detach_player()
        if self.asset.offline or not Path(self.asset.canonical_source).is_file():
            self._detach_player();self.loading=False
            self.status.setText('源文件缺失，请在右侧媒体池点击「重新定位」')
            return
        source = self.asset.canonical_source
        if source.lower().endswith('.flv') and self.resolved_source != source:
            if self.resolve_requested != source:
                self.resolve_requested = source
                self.resolver.request(self.source_token, source)
            self.status.setText('正在后台准备源素材时间映射…')
            return
        self.playback_source = self.resolved_path or source
        if self.controller is None:
            if self.starting:
                return
            self.starting = True
            epoch, hwnd = self.epoch, int(self.surface.winId())
            self._starting_epoch=epoch
            self.status.setText('正在准备源播放器…')
            def start():
                controller = None
                try:
                    controller = create_preview_controller()
                    controller.start(hwnd)
                    self.controller_ready.emit(epoch, controller, '')
                except Exception as exc:
                    if controller:
                        controller.close()
                    try:
                        self.controller_ready.emit(epoch, None, str(exc))
                    except RuntimeError:
                        pass
            threading.Thread(target=start, name='source-player-start', daemon=True).start()
            return
        self.loading = True
        self.load_generation += 1
        self.loaded_at = time.monotonic()
        self.controller.post_set_paused(True)
        self.controller.post_load_at(self.playback_source, self.position_ms/1000,
            generation=self.load_generation, source_audio_stream=int(self.stream.currentData() or 0))
        self.controller.post_set_subtitle_visible(False)
        if self.pixel_view.isChecked():
            self._pixel_view_changed(True)
        self._volume_changed()

    def _wave_view_changed(self, waves):
        if not self.asset:
            return
        video, audio = source_capabilities(self.asset)
        waves = not video or bool(waves and audio)
        self.visual.setCurrentIndex(1 if waves else 0)
        self.pixel_view.setVisible(video and not waves and sys.platform == 'win32')
        self._fit_picture()
        if waves and self.peaks is None:
            self.wave_timer.start()
        self.waveform.update()

    def _pixel_view_changed(self, original):
        inspect = getattr(self.controller, 'inspect_pixels', None)
        if inspect is not None:
            inspect(original)

    def _resolved(self, token, source, path, error):
        if token != self.source_token or not self.asset or self.asset.canonical_source != source:
            return
        self.resolve_requested = ''
        if error:
            self.status.setText('源素材准备失败：'+error+'；重新双击可重试')
            return
        self.resolved_source, self.resolved_path = source, path
        self._load_current()

    def _controller_ready(self, epoch, controller, error):
        if self._starting_epoch == epoch:
            self.starting=False;self._starting_epoch=None
        if epoch != self.epoch or self.closed or not self.asset:
            self._retire_controller(epoch,controller)
            if not self.closed and self.asset:
                self._load_current()
            return
        self.controller = controller
        if error:
            self.status.setText('源播放器初始化失败：'+error+'；重新双击素材可重试')
        else:
            self._load_current()

    def pause(self):
        self.paused = True
        self.play_range_end = None
        if self.controller and self.controller.running:
            self.controller.post_set_paused(True)
        if hasattr(self, "play_button"):
            self._show_playing(False)

    def _show_playing(self, playing):
        install_themed_icon(self.play_button, 'fa5s.pause' if playing else 'fa5s.play', 'on_accent')
        self.play_button.setToolTip(('暂停' if playing else '播放') + ' (Space)')

    def _toggle_mute(self):
        if self.narrow:
            # Narrow columns hide the inline slider; the speaker opens it instead.
            menu = QMenu(self); slider = QSlider(Qt.Orientation.Horizontal); slider.setObjectName('sourceVolume')
            slider.setRange(0, 100); slider.setValue(self.volume.value()); slider.setFixedWidth(140)
            slider.valueChanged.connect(self.volume.setValue)
            action = QWidgetAction(menu); action.setDefaultWidget(slider); menu.addAction(action)
            menu.exec(self.mute_button.mapToGlobal(self.mute_button.rect().bottomLeft()))
            menu.deleteLater()
            return
        if self.volume.value():
            self._unmuted_volume = self.volume.value(); self.volume.setValue(0)
        else:
            self.volume.setValue(getattr(self, '_unmuted_volume', 70) or 70)

    def toggle_play(self):
        if not self.asset or not self.controller or self.loading:
            return
        if self.paused:
            if self.position_ms >= self.asset.duration_ms-1:
                self.seek(0)
            self.paused = False
            self.controller.post_set_paused(False)
            self._show_playing(True)
        else:
            self.pause()

    def play_selection(self):
        if not self.asset or not self.controller or self.loading:
            return
        start, end = self.range_ms()
        self.seek(start); self.seek_timer.stop(); self._post_seek()
        self.paused = False; self.play_range_end = end
        self.controller.post_set_paused(False)
        self._show_playing(True)

    def seek(self, value):
        if not self.asset:
            return
        self.position_ms = source_boundary(self.asset, value)
        source_state(self.project, self.asset_id)['position_ms'] = self.position_ms
        self._refresh_position()
        self.seek_timer.start()
        self.seek_until = time.monotonic()+0.35

    def _post_seek(self):
        if self.controller and self.asset:
            # At an exclusive tail, display its preceding real frame.
            fps = float(self.asset.video_metadata.get('fps') or 25)
            last = max(0, self.asset.duration_ms - (round(1000/fps) if source_capabilities(self.asset)[0] else 1))
            self.controller.post_seek(min(self.position_ms, last)/1000, generation=self.load_generation)

    def step(self, direction):
        if self.asset:
            self.pause()
            fps = float(self.asset.video_metadata.get('fps') or 25)
            self.seek(self.position_ms + direction * (1000/fps if source_capabilities(self.asset)[0] else 10))

    def nudge_boundary(self, which, direction):
        if not self.asset:
            return
        fps = float(self.asset.video_metadata.get('fps') or 25)
        step = 1000 / max(1., fps) if source_capabilities(self.asset)[0] else 10
        start, end = self.range_ms()
        self.set_boundary(which, (start if which == 'in_ms' else end) + direction * step)

    def range_ms(self):
        if not self.asset:
            return 0, 0
        state = source_state(self.project, self.asset_id)
        return (int(state.get('in_ms') or 0), self.asset.duration_ms if state.get('out_ms') is None else int(state['out_ms']))

    def set_boundary(self, which, value):
        if not self.asset:
            return
        value = source_boundary(self.asset, value)
        start, end = self.range_ms()
        if which == 'in_ms' and value >= end or which == 'out_ms' and value <= start:
            self.status.setText('入点必须早于出点，请先移动另一侧边界')
            self._refresh_range()
            return
        source_state(self.project, self.asset_id)[which] = value
        self._refresh_range()

    def clear_range(self):
        if self.asset:
            state = source_state(self.project, self.asset_id)
            state.pop('in_ms', None); state.pop('out_ms', None)
            self._refresh_range()

    def _time_edited(self, which):
        field = self.time_edit if which == 'position' else self.in_edit if which == 'in_ms' else self.out_edit
        value = parse_timeline_timecode(field.text())
        if value is None:
            self.status.setText('请输入 HH:MM:SS.mmm 或 MM:SS.mmm')
        elif which == 'position':
            self.seek(value)
        else:
            self.set_boundary(which, value)
        self._refresh_range(); self._refresh_position()

    def _refresh_range(self):
        start, end = self.range_ms()
        for field, value in ((self.in_edit, start), (self.out_edit, end)):
            if not field.hasFocus():
                field.setText(format_timeline_timecode(value))
        span = format_timeline_timecode(end-start)
        self.range_label.setText(span[3:] if span.startswith('00:') else span)
        self.total_label.setText('/ '+format_timeline_timecode(self.asset.duration_ms if self.asset else 0))
        self.ruler.update(); self.waveform.update()
        self._refresh_position()

    def _refresh_position(self):
        if not self.time_edit.hasFocus():
            self.time_edit.setText(format_timeline_timecode(self.position_ms))
        self.ruler.update(); self.waveform.update()

    def set_mode(self, mode):
        self.mode = mode
        video, audio = source_capabilities(self.asset) if self.asset else (False, False)
        for key, button in self.mode_buttons.items():
            button.setEnabled(video and audio if key == 'av' else video if key == 'video' else audio)
            button.setChecked(key == mode)
        self.video_target.setEnabled(mode != 'audio')
        self.audio_target.setEnabled(mode == 'audio')
        self.stream.setEnabled(audio and mode != 'video')
        self.stream.setVisible(audio and self.stream.count() > 1)
        self.insert_button.setEnabled(bool(self.asset))
        self._target_changed()

    def refresh_targets(self):
        if not hasattr(self,"video_target"):
            return
        project = self.page.project
        for combo, tracks, label in ((self.video_target, project.video_tracks if project else [], '新建视频轨'),
                                     (self.audio_target, project.audio_tracks if project else [], '新建独立音轨')):
            previous = combo.currentData()
            prefix = '画面 → ' if combo is self.video_target else '声音 → '
            # 2026-11-18: "自动" is the default. It used to be a new track for
            # every insert, which left a pile of one-clip tracks behind.
            combo.blockSignals(True); combo.clear(); combo.addItem(prefix+'自动（空轨，没有就新建）', 'auto')
            combo.addItem(prefix+label, 'new')
            for track in tracks:
                combo.addItem(('画面 → ' if combo is self.video_target else '声音 → ')+f'{track.id} · {track.name}' + (' · 已锁定' if track.locked else ''), track.id)
            combo.setCurrentIndex(max(0, combo.findData(previous)))
            combo.blockSignals(False)
        self._target_changed()

    def _target_changed(self, *_):
        if self.mode == 'av':
            video_id = self.video_target.currentData()
            group = next((g for g in self.page.project.av_track_groups if g.video_track_id == video_id), None) if self.page.project else None
            follows = 'auto' if video_id == 'auto' else group.audio_track_id if group else 'new'
            self.audio_target.setCurrentIndex(max(0, self.audio_target.findData(follows)))
        self.insert_button.setToolTip('加入工程播放头位置；声音跟随视频关联轨' if self.mode == 'av'
                                      else '加入工程播放头位置；源入点决定内容，源播放头只用于预览')

    def insert(self, *_):
        if not self.asset:
            return
        try:
            selection = SourceSelection.capture(self.project, self.asset_id, self.mode)
            video = self.video_target.currentData() or 'auto'
            audio = self.audio_target.currentData() or 'auto'
            if 'auto' in (video, audio):
                from ..timeline.source_selection import resolve_insert_targets
                free_video, free_audio = resolve_insert_targets(self.project, selection, self.page.timeline.playhead_ms)
                video = free_video if video == 'auto' else video
                audio = free_audio if audio == 'auto' else audio
            command = SourceInsertCommand(self.project, selection, self.page.timeline.playhead_ms, video, audio)
            self.page.undo_stack.push(command)
            if hasattr(self.page, '_ensure_timeline_lane_space'):
                self.page._ensure_timeline_lane_space()
            message = (f'已加入 {format_timeline_timecode(command.placement["start_ms"])} → '
                       f'{format_timeline_timecode(command.placement["end_ms"])} · 可一步撤销')
            self.status.setText(message)
            QTimer.singleShot(5000, self, lambda: self.status.text() == message and self.status.setText(''))
            self.refresh_targets()
        except (ValueError, KeyError) as exc:
            self.status.setText(str(exc))

    def start_drag(self, widget, mode='auto'):
        if not self.asset:
            return
        try:
            selection = SourceSelection.capture(self.project, self.asset_id, mode)
            drag = QDrag(widget); drag.setMimeData(source_mime(self.project, selection))
            drag.exec(Qt.DropAction.CopyAction)
        except (ValueError, KeyError) as exc:
            self.status.setText(str(exc))

    def _stream_changed(self, *_):
        if self.asset:
            source_state(self.project, self.asset_id)['stream_index'] = int(self.stream.currentData() or 0)
            self.pause(); self._load_current(); self.peaks = None; self._request_wave()

    def _volume_changed(self, *_):
        if self.controller:
            self.controller.post_set_volume(self.volume.value())

    def _zoom_changed(self, *_):
        if not self.asset:
            return
        self.view_span = max(100, round(self.asset.duration_ms / self.zoom.value()))
        self.view_start = min(max(0, self.position_ms-self.view_span//2), max(0, self.asset.duration_ms-self.view_span))
        self.scroll.blockSignals(True); self.scroll.setRange(0, max(0, self.asset.duration_ms-self.view_span))
        self.scroll.setPageStep(self.view_span); self.scroll.setValue(self.view_start); self.scroll.blockSignals(False)
        self._window_changed()

    def _scroll_changed(self, value):
        self.view_start = value; self._window_changed()

    def _window_changed(self):
        self.peaks = None
        self._publish_strip()
        self.ruler.update(); self.waveform.update(); self.wave_timer.start()

    def _request_wave(self):
        if self.asset and source_capabilities(self.asset)[1] and self.visual.currentIndex() == 1:
            self.wave_status = '正在生成波形…'
            self.wave_key, peaks = self.wave_cache.request(self.asset.canonical_source,
                int(self.stream.currentData() or 0), self.view_start,
                min(self.asset.duration_ms, self.view_start+self.view_span), priority=True)
            if peaks is not None:
                self.peaks = peaks; self.waveform.update()

    def _wave_ready(self, key, peaks):
        if key == self.wave_key and self.asset:
            if isinstance(peaks, dict):
                self.wave_status = peaks.get('error', '波形解码失败')
            else:
                self.peaks = peaks
            self.waveform.update()

    def _tick(self):
        if not self.asset or not self.controller:
            return
        age=time.monotonic()-self.loaded_at
        if (not self.controller.running or
                (not self.loading or age>10) and not self.controller.source_alive()):
            self._detach_player();self.loading=False;self.pause()
            self.status.setText('源播放器连接中断；重新双击素材以重试')
            return
        props = self.controller.observed_properties()
        if (not self.playback_source or Path(str(props.get('path') or '')).resolve() != Path(self.playback_source).resolve()
                or self.loading and time.monotonic()-self.loaded_at < .12):
            if time.monotonic()-self.loaded_at > 10 and self.loading:
                self.status.setText('源素材加载失败或超时；重新双击可重试，文件缺失时请重新定位')
            return
        if self.loading:
            self.loading = False
            self.status.setText('')
        value = props.get('time-pos')
        if value is not None and not self.seek_timer.isActive() and time.monotonic() >= getattr(self, 'seek_until', 0):
            self.position_ms = max(0, min(self.asset.duration_ms, round(float(value)*1000)))
            source_state(self.project, self.asset_id)['position_ms'] = self.position_ms
            self._refresh_position()
        if self.play_range_end is not None and self.position_ms >= self.play_range_end-5:
            end = self.play_range_end; self.pause(); self.seek(end)
        elif props.get('eof-reached') and not self.paused:
            self.pause()

    def _detach_player(self):
        epoch=self.epoch
        if self.controller is not None or self._starting_epoch == epoch:
            old=self.surface
            was_current=self.visual.currentWidget() is old
            self.visual.removeWidget(old);old.hide()
            self._retired_surfaces[epoch]=old
            self.surface=self._new_surface();self.visual.insertWidget(0,self.surface)
            if was_current:self.visual.setCurrentWidget(self.surface)
        self.epoch += 1
        controller, self.controller = self.controller, None
        if controller:
            self._retire_controller(epoch,controller)

    def reset(self):
        self._pending_status = ""
        self._pending_track = None
        if self._control_steps is not None:
            return
        self.pause()
        self.timer.stop(); self.seek_timer.stop(); self.wave_timer.stop()
        self.wave_cache.reset()
        self.strip_times = ()
        if self.strip_cache: self.strip_cache.set_view(())
        self.resolver.reset(); self.source_token += 1
        self.asset_id = ''; self.project = None; self.peaks = None; self.wave_key = ''
        self.playback_source = ''; self.loading = False
        self._detach_player()
        self.title.set_full_text('源素材'); self.origin_chip.hide(); self.status.setText('')
        self.pixel_view.setChecked(False); self.pixel_view.hide(); self.wave_view.setChecked(False); self.wave_view.hide()
        self._refresh_range()
        self._show_empty(True)

    def shutdown(self):
        self.closed = True; self.reset(); self.wave_cache.close(); self.resolver.close()
        if getattr(self, 'strip_cache', None): self.strip_cache.close()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self._control_steps is not None:
            return
        self._fit_picture()
        self._publish_strip()

    DENSITY_STEP = 112      # about what the tight desk gives back to the picture

    def _fit_picture(self):
        meta = self.asset.video_metadata if self.asset else {}
        width, height = int(meta.get('width') or 16), int(meta.get('height') or 9)
        if int(meta.get('rotation') or 0) % 180: width, height = height, width
        self.narrow = self.width() < 330
        self.volume.setVisible(not self.narrow)
        row = self.picture_row
        if self.visual.currentIndex() == 1:      # the waveform uses the whole plate
            width, height = 16, 6
            size = QSize(max(1, row.width()), max(1, row.height()))
        else:
            size = QSize(max(1, width), max(1, height)).scaled(max(1, row.width()), max(1, row.height()),
                                                               Qt.AspectRatioMode.KeepAspectRatio).expandedTo(QSize(1, 1))
        self.visual.setFixedSize(size)
        row.place_picture()
        if self.compact is None:
            self._set_density(False)
        if not row.isVisible():
            return
        # Roomy while the picture still gets its share; on a short page the desk tightens instead
        # (no zoom row, heading or frame nudges, targets on one line), so the picture is never a sliver.
        # 2026-12-04 (user): a 16:9 picture should span the page; the desk tightens before it lets
        # the picture shrink (it used to give up at 36 % of the page).
        wanted = min(round(row.width()*height/max(1, width)), round(self.height()*.5))
        tighter = (True if not self.compact and row.height() < wanted - 2 else
                   False if self.compact and row.height() - self.DENSITY_STEP >= wanted + 8 else None)
        if tighter is not None and not self._density_pending:
            self._density_pending = True
            def apply():
                self._density_pending = False
                self._set_density(tighter)
            QTimer.singleShot(0, self, apply)

    def _set_density(self, compact):
        wide = compact or self.width() >= 560
        direction = QBoxLayout.Direction.LeftToRight if wide else QBoxLayout.Direction.TopToBottom
        if self.targets_layout.direction() != direction:
            self.targets_layout.setDirection(direction)
        if compact == self.compact:
            return
        self.compact = compact
        self.ruler.setFixedHeight(40 if compact else 46)
        self.zoom_row.setVisible(not compact); self.add_heading.setVisible(not compact)
        outer, range_box, add_box = self._desk_boxes
        outer.setSpacing(5 if compact else 8)
        self.layout().setSpacing(5 if compact else 8)
        self.layout().setContentsMargins(*((8, 4, 8, 6) if compact else (10, 8, 10, 10)))
        self.picture_row.setMinimumHeight(40 if compact else 48)
        for box in (range_box, add_box):
            box.setContentsMargins(*((8, 6, 8, 7) if compact else (10, 9, 10, 10))); box.setSpacing(5 if compact else 8)
        for control in self.transport_buttons:
            control.setProperty('compact', compact); control.style().unpolish(control); control.style().polish(control)
        for control in self.nudge_buttons.values():
            control.setVisible(not compact)      # short page: ← / → step the playhead, then I / O

    def _publish_strip(self):
        from .video_filmstrip import FilmstripCache, FilmstripView
        if not self.isVisible() or not self.asset or not source_capabilities(self.asset)[0]:
            self.strip_times = ()
            if self.strip_cache: self.strip_cache.set_view(())
            return
        if self.strip_cache is None:
            self.strip_cache = FilmstripCache(self, memory_bytes=4*1024*1024)
            self.strip_cache.updated.connect(lambda _path: self.ruler.update())
        count = min(12, max(2, self.width()//58)); end = max(0, self.asset.duration_ms-1)
        self.strip_lod = max(1, self.view_span//count)
        self.strip_times = tuple(min(end, self.view_start+index*self.strip_lod) for index in range(count))
        self.strip_cache.set_view((FilmstripView(self.asset.canonical_source, self.strip_times, owner='source-monitor',
            source_in_ms=0, source_out_ms=self.asset.duration_ms, lod_ms=self.strip_lod),))

    def hideEvent(self, event):
        if self._control_steps is None:
            self.pause()
            self.timer.stop()
        if self.strip_cache: self.strip_cache.set_view(())
        super().hideEvent(event)

    def showEvent(self,event):
        self._ensure_controls()
        super().showEvent(event)
        self._fit_picture(); self._publish_strip()
        if self.asset:self.timer.start()
        else:self._show_empty(True)

# Retain the installed daily's whole-source MIME for older drag callers.
from .legacy_source_monitor import (MEDIA_PART_MIME, media_part_mime, read_media_part,
    media_part_drag_move, media_part_drop, place_media_part)

def open_source_monitor(page, asset_id):
    page._set_major_panel_visible('cue_list', True)
    page.source_tabs.setCurrentWidget(page.source_monitor)
    page.source_monitor.open_asset(asset_id)

def close_source_monitor(page):
    monitor = getattr(page, 'source_monitor', None)
    if monitor is not None:
        monitor.reset()
        page.source_tabs.setCurrentIndex(0)
