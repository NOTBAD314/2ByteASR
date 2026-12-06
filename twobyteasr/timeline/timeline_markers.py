"""Source-preserving timeline markers and project-clock J/K/L shuttle."""
from copy import deepcopy
from dataclasses import replace
from uuid import uuid4

from PySide6.QtCore import QElapsedTimer, QEvent, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QFormLayout,
                               QLineEdit, QWidget)

from .studio_edit_sequence import TimelineMarker, runtime_of, sequence_of

COLORS = {'金色': '#efb750', '红色': '#f46e70', '绿色': '#48be94',
          '蓝色': '#5fa4ed', '紫色': '#b389ed'}


def marker_command(project, marker, changed=None):
    from .studio_edit_commands import EditSequenceCommand
    sequence = deepcopy(sequence_of(project))
    marker = replace(marker)
    marker.validate()
    existing = next((index for index, item in enumerate(sequence.markers)
                     if item.id == marker.id or item.time_ms == marker.time_ms), None)
    if existing is None:
        sequence.markers.append(marker)
    else:
        sequence.markers[existing] = replace(marker, id=sequence.markers[existing].id)
    sequence.markers.sort(key=lambda item: (item.time_ms, item.id))
    return EditSequenceCommand(project, sequence, None, '编辑标记' if existing is not None else '添加标记', changed)


def marker_at(project, head):
    return next(iter(runtime_of(project).visible_markers(head, head + 1)), None) if project else None


def add_or_edit(page):
    project = page.project
    if project is None:
        return False
    head = int(page.timeline.playhead_ms)
    marker = marker_at(project, head)
    if marker is None or marker.time_ms != head:
        marker = TimelineMarker(uuid4().hex, head, '标记', COLORS['金色'])
        page.undo_stack.push(marker_command(project, marker, page._sequence_changed))
        return True
    dialog = QDialog(page)
    dialog.setWindowTitle('编辑播放头标记')
    dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
    form = QFormLayout(dialog)
    label = QLineEdit(marker.label, dialog)
    colors = QComboBox(dialog)
    for name, color in COLORS.items():
        colors.addItem(name, color)
        colors.setItemData(colors.count() - 1, QColor(color), Qt.ItemDataRole.DecorationRole)
    colors.setCurrentIndex(max(0, colors.findData(marker.kind)))
    form.addRow('名称', label); form.addRow('颜色', colors)
    buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel, dialog)
    form.addRow(buttons)
    def save():
        if page.project is project and marker_at(project, head) == marker:
            updated = replace(marker, label=label.text().strip() or '标记', kind=colors.currentData())
            if updated != marker:
                page.undo_stack.push(marker_command(project, updated, page._sequence_changed))
        dialog.accept()
    buttons.accepted.connect(save); buttons.rejected.connect(dialog.reject)
    dialog.open(); label.selectAll(); label.setFocus()
    return dialog


def jump_marker(page, direction):
    if not page.project:
        return False
    head = int(page.timeline.playhead_ms)
    times = [marker.time_ms for marker in sequence_of(page.project).markers]
    target = (min((time for time in times if time > head), default=None) if direction > 0 else
              max((time for time in times if time < head), default=None))
    if target is None:
        page._show_studio_hint('此方向没有其他标记'); return False
    page._seek(target / 1000.0)
    return True


class MarkerColors(QWidget):
    """A mouse-transparent color pass over the existing indexed ruler markers."""
    def __init__(self, timeline, stack):
        super().__init__(timeline)
        self.timeline = timeline
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.resize(timeline.width(), 18)
        timeline.installEventFilter(self)
        timeline.view_changed.connect(self.update)
        getattr(stack, 'documentIndexChanged', stack.indexChanged).connect(self.update_markers)
        self.show()

    def update_markers(self, _index):
        self.update()

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Type.Resize:
            self.resize(event.size().width(), 18)
        return False

    def paintEvent(self, _event):
        timeline = self.timeline
        if not timeline.project:
            return
        start = max(0, int(timeline.visible_start_ms))
        markers = runtime_of(timeline.project).visible_markers(start, start + int(timeline.visible_duration_ms) + 1)
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(Qt.PenStyle.NoPen)
            pixels = set()
            for marker in markers:
                if not marker.kind.startswith('#') or not QColor.isValidColorName(marker.kind):
                    continue
                position = round(timeline._time_to_x(marker.time_ms))
                if timeline.TRACK_HEADER_WIDTH <= position <= timeline._content_right() and position not in pixels:
                    pixels.add(position)
                    painter.setBrush(QColor(marker.kind))
                    painter.drawEllipse(QRectF(position - 4, 6, 8, 8))
        finally:
            painter.end()


def next_rate(previous, direction):
    if not direction:
        return 0
    magnitude = min(8, abs(previous) * 2) if previous * direction > 0 else 1
    return -magnitude if direction < 0 else magnitude


class Shuttle:
    def __init__(self, page):
        self.page = page
        self.clock = QElapsedTimer()
        self.timer = QTimer(page)
        self.timer.setInterval(42)
        self.timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.timer.timeout.connect(self.tick)
        page._reverse_timer = self.timer
        self.reverse_rate = 0
        self.start_head = 0
        self.last_seek = 0
        self.project = None

    def tick(self):
        page = self.page
        if (self.project is not page.project or not page.isVisible() or not page.video._paused
                or abs(int(page.timeline.playhead_ms) - self.last_seek) > 1):
            self.timer.stop(); return
        target = max(0, self.start_head + self.reverse_rate * self.clock.elapsed())
        self.last_seek = target
        page._seek(target / 1000.0, accurate=False)
        if not target:
            self.timer.stop()

    def run(self, direction):
        page = self.page
        if not page.project or not page.video.controller:
            self.timer.stop(); return False
        prior = self.reverse_rate if self.timer.isActive() else (getattr(page, '_shuttle_rate', None) or 0)
        rate = next_rate(prior, direction)
        self.timer.stop()
        try:
            if rate > 0:
                page._shuttle_rate = float(rate)
                page._apply_transport_rate(float(rate))
                page.video.set_paused(False)
            else:
                page.video.set_paused(True)
                page._shuttle_rate = None
                page._apply_transport_rate(1.0, resume_playback=False)
                if rate < 0:
                    self.project, self.reverse_rate = page.project, rate
                    self.last_seek = self.start_head = int(page.timeline.playhead_ms)
                    self.clock.start(); self.timer.start()
            page._sync_play_button(rate <= 0)
            return True
        except RuntimeError as error:
            self.timer.stop(); page._show_video_error(str(error)); return False
