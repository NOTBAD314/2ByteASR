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
        self.base_tip = tip + '；双击时码可手动输入'
        self.setToolTip(self.base_tip)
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


_TICK_STEPS_MS = (100, 200, 500, 1000, 2000, 5000, 10_000, 15_000, 30_000, 60_000, 120_000, 300_000,
                  600_000, 900_000, 1_800_000, 3_600_000, 7_200_000)


def _tick_label(ms, step, span):
    text = format_timeline_timecode(int(ms))           # HH:MM:SS.mmm
    if step % 1000 == 0:
        text = text[:-4]
    return text[3:] if span < 3_600_000 else text


def _dim_color(theme):
    """Outside the I–O range: a shade that darkens the track on light and dark themes alike."""
    return QColor(0, 0, 0, 34 if QColor(theme.input_surface).lightnessF() > .5 else 96)


class SourceSurface(QFrame):
    """The source picture's native host (mpv draws into it from its own process).

    mpv creates its child window disabled (WS_DISABLED), so Windows hands the pointer to this
    widget, as for the main canvas. A press that moves past the system drag distance drags the
    picture into the timeline -- the I–O range, or the whole source, as 音视频 does -- while a plain
    click keeps doing what it did: it only puts the keyboard focus on the monitor (2026-12-08)."""
    def __init__(self, monitor):
        super().__init__()
        self.monitor = monitor
        self.origin = None
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.setToolTip('按住拖到时间线的兼容轨道和时间位置，加入当前入出点之间的选段')

    def mousePressEvent(self, event):
        self.origin = event.position().toPoint() if event.button() == Qt.MouseButton.LeftButton else None
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if (self.origin is not None and event.buttons() & Qt.MouseButton.LeftButton
                and (event.position().toPoint()-self.origin).manhattanLength() >= QApplication.startDragDistance()):
            self.origin = None
            self.monitor.drag_picture(self)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        self.origin = None
        super().mouseReleaseEvent(event)


class SourceRuler(QWidget):
    """Seekable scrub bar (compact) or waveform (large) over the source's own time.

    2026-12-08 (user): the compact bar no longer carries thumbnails. It is a time ruler with ticks,
    a track whose I–O range is a solid accent band (the rest dimmed), I and O handles that can be
    dragged, and the playhead; click or drag anywhere else to seek."""
    LABELS = 15             # tick label band above the compact track
    TAB_W, TAB_H = 15, 14   # the lettered tabs on the I and O handles

    def __init__(self, monitor, *, large=False):
        super().__init__(monitor)
        self.monitor = monitor
        self.large = large
        self.setMinimumHeight(130 if large else 40)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMouseTracking(True)
        self.drag_edge = ''

    def x_for(self, ms):
        m = self.monitor
        return 12 + (ms-m.view_start) / max(1, m.view_span) * max(1, self.width()-24)

    def time_for(self, x):
        m = self.monitor
        return source_boundary(m.asset, m.view_start + (x-12) / max(1, self.width()-24) * m.view_span) if m.asset else 0

    def track_rect(self):
        """The compact bar's track (widget coordinates)."""
        return QRectF(4, self.LABELS + 2, max(1, self.width()-8), max(8, self.height()-self.LABELS-3))

    def band_rect(self):
        """The filled I–O band on the track, clipped to it."""
        track = self.track_rect()
        if not self.monitor.asset:
            return QRectF()
        a, b = (self.x_for(v) for v in self.monitor.range_ms())
        a, b = max(track.left(), a), min(track.right(), b)
        return QRectF(a, track.top(), max(0., b-a), track.height())

    def range_is_set(self):
        m = self.monitor
        if not m.asset:
            return False
        start, end = m.range_ms()
        return start > 0 or end < m.asset.duration_ms

    def tab_rects(self):
        """Hit and paint areas of the I and O tabs: inside the band's ends, or outside it when the
        band is too narrow for both."""
        band = self.band_rect()
        if band.isNull():
            return {}
        a, b = (self.x_for(v) for v in self.monitor.range_ms())
        top = self.track_rect().top() + (self.track_rect().height()-self.TAB_H)/2
        inside = b - a >= 2*self.TAB_W + 6
        left = a if inside else a - self.TAB_W
        right = b - self.TAB_W if inside else b
        return {'in_ms': QRectF(left, top, self.TAB_W, self.TAB_H), 'out_ms': QRectF(right, top, self.TAB_W, self.TAB_H)}

    def edge_at(self, x, y=None):
        """'in_ms' / 'out_ms' when (x, y) grabs a handle, else ''."""
        if not self.monitor.asset:
            return ''
        a, b = (self.x_for(v) for v in self.monitor.range_ms())
        if y is not None and not self.large:
            for edge, rect in self.tab_rects().items():
                if rect.adjusted(-2, -4, 2, 4).contains(QPointF(x, y)):
                    return edge
        near_a, near_b = abs(x-a), abs(x-b)
        if min(near_a, near_b) >= 9:
            return ''
        if near_a < 9 and near_b < 9:                 # touching handles: the side of the pointer decides
            return 'in_ms' if x <= (a+b)/2 else 'out_ms'
        return 'in_ms' if near_a < near_b else 'out_ms'

    def paintEvent(self, event):
        m = self.monitor
        t = theme_definition(theme_key())
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self.large:
            self._paint_wave(painter, t)
        else:
            self._paint_scrub(painter, t)

    def _set_small_font(self, painter):
        font = painter.font()
        if font.pointSizeF() > 0:
            font.setPointSizeF(max(7.0, font.pointSizeF()*.88)); painter.setFont(font)
        return font

    def _ticks(self, painter, t, baseline, minor_to, avoid=()):
        """Labelled major ticks, at a round step that leaves room for each label, and minor ticks;
        a label that would collide with one of ``avoid`` (the I / O times) is left out."""
        m = self.monitor
        span = max(1, m.view_span)
        width = max(1, self.width()-24)
        label_w = painter.fontMetrics().horizontalAdvance(_tick_label(span, 1000, span)) + 18
        step = next((s for s in _TICK_STEPS_MS if s/span*width >= label_w), _TICK_STEPS_MS[-1])
        minor = step/5 if step/5/span*width >= 6 else step/2 if step/2/span*width >= 6 else step
        first = int(m.view_start // minor) * minor
        value = first
        while value <= m.view_start + span + .5:
            x = self.x_for(value)
            if 0 <= x <= self.width():
                major = abs(value/step - round(value/step)) < 1e-6
                painter.setPen(QPen(QColor(t.border_strong if major else t.border), 1))
                painter.drawLine(QPointF(x, baseline-(5 if major else 2)), QPointF(x, minor_to))
                if major:
                    label = _tick_label(value, step, span)
                    w = painter.fontMetrics().horizontalAdvance(label)
                    left = min(max(0., x-w/2), self.width()-w)
                    rect = QRectF(left, 0, w+1, baseline-4)
                    if not any(rect.adjusted(-4, 0, 4, 0).intersects(other) for other in avoid):
                        painter.setPen(QColor(t.text_muted))
                        painter.drawText(rect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, label)
            value += minor

    def point_labels(self, painter):
        """Where the I and O times are written above their handles (label band), kept apart."""
        m = self.monitor
        start, end = m.range_ms()
        metrics = painter.fontMetrics()
        texts = [_tick_label(v, 1, m.view_span) for v in (start, end)]
        widths = [metrics.horizontalAdvance(text) + 2 for text in texts]
        a, b = self.x_for(start), self.x_for(end)
        left = min(max(0., a - widths[0]), self.width() - widths[0] - widths[1] - 6)      # I: ends at its handle
        right = min(max(b, left + widths[0] + 6), self.width() - widths[1])               # O: starts at its handle
        top = 0.; height = self.LABELS
        return [(QRectF(left, top, widths[0], height), texts[0]), (QRectF(right, top, widths[1], height), texts[1])]

    def _paint_scrub(self, painter, t):
        m = self.monitor
        track = self.track_rect()
        radius = min(7., track.height()/2)
        clip = QPainterPath(); clip.addRoundedRect(track, radius, radius)
        painter.fillPath(clip, QColor(t.input_surface))
        painter.setPen(QPen(QColor(t.border), 1)); painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(track.adjusted(.5, .5, -.5, -.5), radius, radius)
        if not m.asset:
            return
        self._set_small_font(painter)
        band = self.band_rect()
        set_range = self.range_is_set()
        labels = []
        if set_range:
            # The I and O times above their handles, in the band's colour: readable even when the
            # transport row has no room for the pills' timecodes.
            font = painter.font(); font.setBold(True); painter.setFont(font)
            labels = self.point_labels(painter)
            painter.setPen(QColor(t.accent_text or t.accent))
            for rect, text in labels:
                painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, text)
            font.setBold(False); painter.setFont(font)
        self._ticks(painter, t, self.LABELS + 1, self.LABELS + 1, avoid=[rect for rect, _text in labels])
        painter.save(); painter.setClipPath(clip)
        if set_range:
            painter.fillRect(QRectF(track.left(), track.top(), max(0., band.left()-track.left()), track.height()), _dim_color(t))
            painter.fillRect(QRectF(band.right(), track.top(), max(0., track.right()-band.right()), track.height()), _dim_color(t))
            fill = QColor(t.accent); fill.setAlpha(225)
        else:
            fill = QColor(t.accent_soft)
        painter.fillRect(band, fill)
        painter.restore()
        if set_range and band.width() > 0:
            # How long the range is, inside the band when it fits between the two tabs.
            span = format_timeline_timecode(m.range_ms()[1]-m.range_ms()[0])
            span = span[3:] if span.startswith('00:') else span
            room = band.adjusted(self.TAB_W+4, 0, -self.TAB_W-4, 0)
            wide = painter.fontMetrics().horizontalAdvance(span) + 8
            if wide <= room.width():
                text = QRectF(room.center().x()-wide/2, room.top(), wide, room.height())
                head = self.x_for(m.position_ms)
                if text.left()-3 <= head <= text.right()+3:      # beside the playhead, not under it
                    if room.right() - head >= wide + 4:
                        text.moveLeft(head + 4)
                    elif head - room.left() >= wide + 4:
                        text.moveRight(head - 4)
                painter.setPen(QColor(t.text_on_accent))
                painter.drawText(text, Qt.AlignmentFlag.AlignCenter, span)
        handle = QColor(t.accent_pressed if set_range else t.accent)
        tabs = self.tab_rects()
        bold = painter.font(); bold.setBold(True); painter.setFont(bold)
        for edge, letter in (('in_ms', 'I'), ('out_ms', 'O')):
            x = band.left() if edge == 'in_ms' else band.right()
            if set_range:
                painter.setPen(QPen(QColor(t.text_on_accent), 4.6))
                painter.drawLine(QPointF(x, track.top()-2), QPointF(x, track.bottom()))
            painter.setPen(QPen(handle, 2.4))
            painter.drawLine(QPointF(x, track.top()-3), QPointF(x, track.bottom()+1))
            rect = tabs.get(edge)
            if rect is not None:
                # A light rim parts the tab from the band in light and dark themes alike.
                painter.setPen(QPen(QColor(t.text_on_accent), 1.5)); painter.setBrush(handle)
                painter.drawRoundedRect(rect, 4, 4)
                painter.setPen(QColor(t.text_on_accent))
                painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, letter)
        x = self.x_for(m.position_ms)
        if -6 <= x <= self.width()+6:
            # A halo keeps the playhead readable on the accent band.
            painter.setPen(QPen(QColor(t.surface), 4)); painter.drawLine(QPointF(x, track.top()), QPointF(x, track.bottom()))
            painter.setPen(QPen(QColor(t.text), 2)); painter.drawLine(QPointF(x, track.top()-2), QPointF(x, track.bottom()))
            head = QPainterPath(); top = track.top()-1
            head.moveTo(x-5, top-5); head.lineTo(x+5, top-5); head.lineTo(x, top+1); head.closeSubpath()
            painter.setPen(Qt.PenStyle.NoPen); painter.setBrush(QColor(t.text)); painter.drawPath(head)

    def _paint_wave(self, painter, t):
        m = self.monitor
        body = QRectF(self.rect())
        painter.fillRect(body, QColor(t.input_surface))
        if not m.asset:
            painter.setPen(QColor(t.text_muted))
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, '双击媒体池素材，在这里预览原文件')
            return
        start, end = m.range_ms()
        a, b = self.x_for(start), self.x_for(end)
        if self.range_is_set():
            painter.fillRect(QRectF(0, 0, max(0., a), body.height()), _dim_color(t))
            painter.fillRect(QRectF(b, 0, max(0., self.width()-b), body.height()), _dim_color(t))
            highlight = QColor(t.accent); highlight.setAlpha(70)
            painter.fillRect(QRectF(max(0, a), 0, max(0, min(self.width(), b)-max(0, a)), body.height()), highlight)
        painter.setPen(QPen(QColor(t.accent), 1))
        peaks = m.peaks
        if peaks is not None and len(peaks):
            center, amp = 24 + (self.height()-30)/2, (self.height()-34)/2
            for i, (lo, hi) in enumerate(peaks):
                x = 12 + i / max(1, len(peaks)-1) * (self.width()-24)
                painter.drawLine(QPointF(x, center-float(hi)*amp), QPointF(x, center-float(lo)*amp))
        else:
            painter.setPen(QColor(t.text))
            painter.drawText(self.rect().adjusted(15, 32, -15, -15), Qt.AlignmentFlag.AlignCenter,
                             m.wave_status + '\n可先试听、定位及设置入出点')
        self._set_small_font(painter)
        self._ticks(painter, t, 20, 26)
        top = 22
        handle = QColor(t.accent_pressed)
        for x, label in ((a, 'I'), (b, 'O')):
            if -1 <= x <= self.width()+1:
                x = min(max(x, 1), self.width()-1)
                painter.setPen(QPen(handle, 2))
                painter.drawLine(QPointF(x, top), QPointF(x, self.height()))
                pill = QRectF(min(max(0, x-9), self.width()-18), self.height()-19, 18, 16)
                painter.setPen(Qt.PenStyle.NoPen); painter.setBrush(handle)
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
        point = event.position()
        self.drag_edge = self.edge_at(point.x(), point.y()) or 'seek'
        # A handle grabbed by its tab keeps its place under the pointer instead of jumping to it.
        start, end = self.monitor.range_ms()
        self._grab_offset = (0. if self.drag_edge == 'seek' else
                             self.x_for(start if self.drag_edge == 'in_ms' else end) - point.x())
        if self.drag_edge == 'seek':
            self._move(point.x())

    def mouseMoveEvent(self, event):
        if event.buttons() & Qt.MouseButton.LeftButton and self.drag_edge:
            self._move(event.position().x() + getattr(self, '_grab_offset', 0.))
        elif not event.buttons():
            point = event.position()
            self.setCursor(Qt.CursorShape.SizeHorCursor if self.edge_at(point.x(), point.y())
                           else Qt.CursorShape.ArrowCursor)

    def mouseReleaseEvent(self, event):
        if self.drag_edge:
            self._move(event.position().x() + getattr(self, '_grab_offset', 0.))
        self.drag_edge = ''; self._grab_offset = 0.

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
        self.tier = None; self._tier_widths = None
        self._pending_status = ""
        self._pending_track = None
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
        """2026-12-08 (user): the picture whole and as large as the page allows; no thumbnail strip,
        a plain scrub bar over the source's time with the I–O range as a solid band; 入点 / 出点 in the
        transport row in the band's colour; the 音视频 / 仅视频 / 仅音频 sources compact; and the
        picture itself can be dragged into the timeline. The two point cards and the 加到时间线 card
        are gone. W2A's rule stays: picture and controls on one screen, no scrolling."""
        from ..design.gui_slices import GuiSlice
        budget = GuiSlice()
        shell = QVBoxLayout(self)
        shell.setContentsMargins(8, 6, 8, 8); shell.setSpacing(6)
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
        outer = QVBoxLayout(self.content); outer.setContentsMargins(0, 0, 0, 0); outer.setSpacing(6)
        # 兔白 keeps out of the open source monitor as she keeps out of the main picture; she is never
        # masked against it (2026-12-08: the mask read as the panel covering her).
        self.bunny_exclusion_widgets = (self.picture_row, self.content, self.close_button)

        self.ruler = SourceRuler(self); self.ruler.setFixedHeight(42); outer.addWidget(self.ruler)
        self.ruler.setToolTip('点击定位，拖动 I/O 调整区间；Ctrl+滚轮缩放')
        # Zoom has no visible control (Ctrl+wheel on the bar); the slider and scroll bar hold the state.
        self.zoom = QSlider(Qt.Orientation.Horizontal); self.zoom.setObjectName('sourceVolume'); self.zoom.setRange(1, 100)
        self.zoom.setToolTip('放大时间条'); self.zoom.valueChanged.connect(self._zoom_changed)
        self.scroll = QScrollBar(Qt.Orientation.Horizontal); self.scroll.valueChanged.connect(self._scroll_changed)
        self.zoom_row = QWidget(self.content); self.zoom_row.hide()
        navigation = QHBoxLayout(self.zoom_row); navigation.setSpacing(8); navigation.setContentsMargins(2, 0, 2, 0)
        navigation.addWidget(self.zoom, 1); navigation.addWidget(self.scroll, 2)

        # ---- transport: playhead time, I, back / play / ahead, O, volume ------------------------
        transport = self.transport_layout = QHBoxLayout(); transport.setSpacing(4); transport.setContentsMargins(0, 0, 0, 0)
        self.time_edit = self.time_field(lambda: self._time_edited('position'))
        self.time_edit.setProperty('role', 'position'); self.time_edit.setFixedWidth(132)
        self.time_edit.setToolTip('源播放头；可直接输入时间')
        self.play_button = self.icon_button('fa5s.play', '播放 (Space)', self.toggle_play, 'sourcePlay', 'on_accent', 14)
        back = self.icon_button('fa5s.step-backward', '后退 1 帧 (←)', lambda: self.step(-1), 'sourceRound', 'secondary', 11)
        ahead = self.icon_button('fa5s.step-forward', '前进 1 帧 (→)', lambda: self.step(1), 'sourceRound', 'secondary', 11)
        self.transport_buttons = (back, self.play_button, ahead)
        self.point_layouts = []; self.point_buttons = {}; self.nudge_buttons = {}
        self.in_edit = self.time_field(lambda: self._time_edited('in_ms'))
        self.out_edit = self.time_field(lambda: self._time_edited('out_ms'))
        groups = {}
        for letter, label, which, field, tip in (('I', '入点', 'in_ms', self.in_edit, '把入点设在源播放头 (I)'),
                                                 ('O', '出点', 'out_ms', self.out_edit, '把出点设在源播放头 (O)')):
            button = self.point(label, field, lambda _=False, key=which: self.set_boundary(key, self.position_ms), tip, letter=letter)
            self.point_buttons[which] = button
            group = QHBoxLayout(); group.setSpacing(2); group.setContentsMargins(0, 0, 0, 0)
            for direction, mark in ((-1, '−'), (1, '+')):
                control = QToolButton(); control.setObjectName('sourceNudge'); control.setText(mark + '1')
                action = letter + '  ' + label + ' ' + mark + '1f'; control.setToolTip(action); control.setAccessibleName(action)
                control.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                control.clicked.connect(lambda _, key=which, step=direction: self.nudge_boundary(key, step))
                self.nudge_buttons[which, direction] = control
            group.addWidget(self.nudge_buttons[which, -1]); group.addWidget(button); group.addWidget(self.nudge_buttons[which, 1])
            groups[which] = group
        transport.addWidget(self.time_edit); transport.addStretch(1)
        transport.addLayout(groups['in_ms']); transport.addSpacing(4)
        for control in self.transport_buttons: transport.addWidget(control)
        transport.addSpacing(4); transport.addLayout(groups['out_ms'])
        transport.addStretch(1)
        self.mute_button = self.icon_button('fa5s.volume-up', '试听静音', self._toggle_mute, 'sourceGlyph', 'muted', 12)
        transport.addWidget(self.mute_button)
        self.volume = QSlider(Qt.Orientation.Horizontal); self.volume.setObjectName('sourceVolume')
        self.volume.setRange(0, 100); self.volume.setValue(70)
        self.volume.setFixedWidth(64); self.volume.setToolTip('试听音量'); transport.addWidget(self.volume)
        self.volume.valueChanged.connect(self._volume_changed)
        outer.addLayout(transport)
        yield from budget.checkpoint()

        # The selection's length and its 试看 / 清除 stay as hidden widgets (2026-12-04) for the code
        # and audits that read them; the band on the bar shows the length now.
        self.selection_card = self.selection_handle = SourceSelectionArea(self)
        self.selection_handle.setObjectName('sourceSelectionHandle')
        grip = QHBoxLayout(self.selection_handle); grip.setContentsMargins(2, 0, 2, 0); grip.setSpacing(4)
        caption = QLabel('选段'); caption.setObjectName('sourceSectionTitle')
        self.range_label = QLabel('选段'); self.range_label.setObjectName('sourceDuration')
        self.total_label = QLabel(); self.total_label.setObjectName('sourceTotal'); self.total_label.setToolTip('素材总时长')
        for widget in (caption, self.range_label, self.total_label):
            widget.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True); grip.addWidget(widget)
        grip.addStretch(1)
        self.selection_row = QWidget(self.content); self.selection_row.hide()
        selection = QHBoxLayout(self.selection_row); selection.setSpacing(6); selection.addWidget(self.selection_handle, 1)
        selection.addWidget(self.link_button('试看', self.play_selection)); selection.addWidget(self.link_button('清除', self.clear_range))
        yield from budget.checkpoint()

        # ---- adding: which part (click = at the playhead, drag = onto a track), which tracks ---------
        self.add_layout = QBoxLayout(QBoxLayout.Direction.LeftToRight); self.add_layout.setSpacing(6)
        self.add_layout.setContentsMargins(0, 0, 0, 0)
        segment = self.mode_segment = QFrame(); segment.setObjectName('sourceSegment')
        segment.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        modes = QHBoxLayout(segment); modes.setContentsMargins(2, 2, 2, 2); modes.setSpacing(2); self.mode_buttons = {}
        for mode, label, icon in (('av', '音视频', 'fa5s.photo-video'), ('video', '仅视频', 'fa5s.film'), ('audio', '仅音频', 'fa5s.volume-up')):
            control = SourceDragButton(label, self, mode); install_themed_icon(control, icon, 'secondary'); control.setIconSize(QSize(12, 12))
            control.setCursor(Qt.CursorShape.PointingHandCursor)
            modes.addWidget(control); self.mode_buttons[mode] = control
        self.add_layout.addWidget(segment)
        self.targets_layout = QBoxLayout(QBoxLayout.Direction.LeftToRight); self.targets_layout.setSpacing(6)
        self.video_target = QComboBox(); self.audio_target = QComboBox(); self.stream = QComboBox()
        for combo, tip in ((self.video_target, '目标画面轨'), (self.audio_target, '目标音轨'), (self.stream, '源音频流')):
            combo.setObjectName('sourceTarget'); combo.setMinimumWidth(0)
            combo.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
            combo.setToolTip(tip); self.targets_layout.addWidget(combo, 1)
        self.stream.currentIndexChanged.connect(self._stream_changed); self.video_target.currentIndexChanged.connect(self._target_changed)
        self.add_layout.addLayout(self.targets_layout, 1)
        outer.addLayout(self.add_layout)
        # Kept for callers and shortcuts; the three buttons above add in one click.
        self.insert_button = self.button('加入', self.insert); self.insert_button.setParent(self.content); self.insert_button.hide()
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

    def _new_surface(self):
        surface=SourceSurface(self)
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

    def point(self, label, field, callback, tip, letter=''):
        """A set-at-playhead pill for the transport row (2026-12-08): the lettered badge in the
        band's colour, the caption when there is room, and the point's timecode."""
        frame = SourcePointButton(field, callback, tip)
        row = QHBoxLayout(frame); row.setContentsMargins(4, 2, 8, 2); row.setSpacing(5)
        self.point_layouts.append(row)
        frame.badge = QLabel(letter); frame.badge.setObjectName('sourcePointBadge')
        frame.badge.setAlignment(Qt.AlignmentFlag.AlignCenter); frame.badge.setVisible(bool(letter))
        frame.caption = QLabel(label); frame.caption.setObjectName('sourcePointLabel')
        for widget in (frame.badge, frame.caption):
            widget.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
            row.addWidget(widget)
        row.addWidget(field)
        frame.setProperty('point', 'in' if letter == 'I' else 'out' if letter == 'O' else '')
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
        for which, value in (('in_ms', start), ('out_ms', end)):
            button = self.point_buttons[which]
            button.setToolTip(button.base_tip + '\n' + format_timeline_timecode(value))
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

    def picture_mode(self):
        """What a drag of the picture carries: what 音视频 carries, or the part the source has."""
        video, audio = source_capabilities(self.asset) if self.asset else (False, False)
        return 'av' if video and audio else 'video' if video else 'audio'

    def drag_picture(self, widget):
        if not self.asset:
            return
        mode = self.picture_mode()
        self.set_mode(mode)
        self.start_drag(widget, mode)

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

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self._control_steps is not None:
            return
        self._arrange()
        self._fit_picture()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() in (QEvent.Type.StyleChange, QEvent.Type.FontChange) and self._control_steps is None:
            self._tier_widths = None          # the rows' widths are measured again under the new style
            QTimer.singleShot(0, self, self._arrange)

    def _fit_picture(self):
        """The picture (or waveform) fills the viewport row, whole: aspect kept, never cropped."""
        meta = self.asset.video_metadata if self.asset else {}
        width, height = int(meta.get('width') or 16), int(meta.get('height') or 9)
        if int(meta.get('rotation') or 0) % 180: width, height = height, width
        row = self.picture_row
        if self.visual.currentIndex() == 1:      # the waveform uses the whole plate
            size = QSize(max(1, row.width()), max(1, row.height()))
        else:
            size = QSize(max(1, width), max(1, height)).scaled(max(1, row.width()), max(1, row.height()),
                                                               Qt.AspectRatioMode.KeepAspectRatio).expandedTo(QSize(1, 1))
        if self.visual.size() != size:
            self.visual.setFixedSize(size)
        row.place_picture()

    # Transport row, widest first: the pills' captions go first, then the ±1 frame nudges, then the
    # pills' timecodes (the band still shows the range), and last the volume slider (the speaker
    # opens it). Measured once per style, so a splitter drag only compares numbers.
    TIERS = ('full', 'roomy', 'medium', 'tight')

    def _apply_tier(self, tier):
        captions, nudges, codes = tier == 'full', tier in ('full', 'roomy'), tier != 'tight'
        for button in self.point_buttons.values():
            button.caption.setVisible(captions); button.editor.setVisible(codes)
        for control in self.nudge_buttons.values():
            control.setVisible(nudges)
        compact = tier == 'tight'
        if bool(self.time_edit.property('compact')) != compact:
            self.time_edit.setProperty('compact', compact)
            self.time_edit.style().unpolish(self.time_edit); self.time_edit.style().polish(self.time_edit)
            for control in self.transport_buttons:
                control.setProperty('compact', compact); control.style().unpolish(control); control.style().polish(control)
        self.time_edit.setFixedWidth(self._timecode_width(self.time_edit, 14) if compact else 132)
        self.tier = tier

    @staticmethod
    def _timecode_width(field, pad):
        field.ensurePolished()
        return field.fontMetrics().horizontalAdvance('00:00:00.000') + pad

    def _measure_tiers(self):
        for field in (self.in_edit, self.out_edit):
            width = self._timecode_width(field, 10)
            field.setMinimumWidth(width); field.setMaximumWidth(width)
        self.volume.setVisible(True)
        def invalidate(layout):
            # Sub-layouts and widget items keep cached hints until the next activation; measure now.
            layout.invalidate()
            for index in range(layout.count()):
                item = layout.itemAt(index)
                item.invalidate()
                if item.layout() is not None:
                    invalidate(item.layout())
                elif item.widget() is not None:
                    if item.widget().layout() is not None:
                        invalidate(item.widget().layout())
                    item.widget().updateGeometry()          # drops the item's cached size hints
        widths = {}
        for tier in self.TIERS:
            self._apply_tier(tier)
            invalidate(self.transport_layout)
            widths[tier] = self.transport_layout.sizeHint().width()
        self.volume.setVisible(not self.narrow)
        self._tier_widths = widths
        self.tier = None

    def _arrange(self):
        if self._control_steps is not None:
            return
        if self._tier_widths is None:
            self._measure_tiers()
        room = self.width() - 16
        tier = next((name for name in self.TIERS if self._tier_widths[name] <= room), 'tight')
        if tier != self.tier:
            self._apply_tier(tier)
        narrow = room < self._tier_widths['tight']
        if narrow != self.narrow or self.volume.isVisible() == narrow:
            self.narrow = narrow
            self.volume.setVisible(not narrow)
        one_line = room >= self.mode_segment.sizeHint().width() + 2*190
        direction = QBoxLayout.Direction.LeftToRight if one_line else QBoxLayout.Direction.TopToBottom
        if self.add_layout.direction() != direction:
            self.add_layout.setDirection(direction)
        targets = QBoxLayout.Direction.LeftToRight if room >= 300 else QBoxLayout.Direction.TopToBottom
        if self.targets_layout.direction() != targets:
            self.targets_layout.setDirection(targets)

    def hideEvent(self, event):
        if self._control_steps is None:
            self.pause()
            self.timer.stop()
        super().hideEvent(event)

    def showEvent(self,event):
        self._ensure_controls()
        super().showEvent(event)
        self._arrange(); self._fit_picture()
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
