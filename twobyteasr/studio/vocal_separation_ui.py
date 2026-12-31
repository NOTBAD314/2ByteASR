"""Studio controls for local stem jobs and project-time mix automation."""
from __future__ import annotations

from dataclasses import asdict
from pathlib import Path
from queue import Empty, SimpleQueue
from tempfile import TemporaryDirectory
from time import perf_counter

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QKeySequence, QPainter, QPainterPath, QPen, QShortcut
from PySide6.QtWidgets import (QButtonGroup, QComboBox, QDialog, QDoubleSpinBox, QFrame, QGridLayout, QHBoxLayout,
                              QLabel, QLineEdit, QProgressBar, QPushButton, QSpinBox, QStackedWidget, QVBoxLayout, QWidget)

from ..app import ui_zoom
from ..app.rounded_window import SHADOW, RoundedWindow, WindowButtons
from ..app.ui_zoom import px
from ..design.combo_items import set_choice_enabled
from ..design.studio_theme import apply_secondary_surface_theme, create_studio_menu
from ..design.themed_icons import install_themed_icon
from ..design.widget_teardown import delete_tree_before_collection
from ..design.vocal_split_qss import build_vocal_split_qss
from ..i18n import bind_text, tr
from ..media import vocal_model_download, vocal_studio_install
from ..media import vocal_separation_service as stems
from ..media import vocal_studio_bridge as bridge
from ..playback.audio_ducking import DuckingSettings, ducking_curve
from ..playback.audio_graph import capture_lane_audio_graph
from ..playback.stem_audition import StemAudition
from ..recognition.service import CancelledError
from ..runtime_paths import get_runtime_paths
from ..timeline.audio_keyframes import (GainCurve, Keyframe, edit_keyframe_command, lane_record,
                                        replace_curve_command, track_curve)
from ..timeline.studio_edit_sequence import sequence_of
from ..timeline.studio_media_pool import media_graph_duration_ms
from ..timeline.studio_track_gain import MAX_GAIN_DB, MIN_GAIN_DB, audio_track_locked
from .vocal_split_lanes import (COLUMNS, SHORTEST, RangeWave, SplitLane, Wave, clock, from_clock, lane_loudness,
                                role_name, theme)

# What each way of separating gives; ``bridge.MODES`` keeps the short names for undo steps and messages.
MODE_NAMES = {'fast': '人声＋背景声（极速）', 'quality': '人声＋背景声（高质量）', 'general': '人声＋背景声（通用）',
              'three': '对白＋音乐＋音效', 'experiment': '人声＋背景声（实验融合）', 'extract': '只提取这条音轨'}
# Where Vocal Studio can be neither found nor installed, one way separates: it needs no「极速」to tell it from others.
WITHOUT_STUDIO = {'fast': '人声＋背景声', 'extract': '只提取这条音轨'}


def size_words(size):
    return f'{size / 10 ** 9:.1f} GB' if size >= 10 ** 9 else f'{max(1, round(size / 10 ** 6))} MB'


def _spin(minimum, maximum, value, suffix):
    widget = QDoubleSpinBox() if isinstance(value, float) else QSpinBox()
    widget.setRange(minimum, maximum)
    widget.setValue(value)
    widget.setSuffix(suffix)
    return widget


def _row(*widgets):
    layout = QHBoxLayout()
    for widget in widgets:
        layout.addWidget(widget)
    return layout


def lane_title(project, track):
    """「A1 · 中文配音」: the tag the timeline shows, then the name."""
    from ..timeline.audio_stream_lanes import lane_label, lane_sources
    name = lane_label(project, track) or (track.name if track.name != track.id else '')
    if not name:
        asset = next((asset for asset, _stream in lane_sources(project, track)), None)
        name = Path(asset.display_name).stem if asset is not None else ''
    tag = track.id if len(track.id) <= 4 else ''
    return ' · '.join(part for part in (tag, name) if part) or track.id


def duration_words(seconds):
    minutes, rest = divmod(max(1, round(seconds)), 60)
    return tr('{minutes} 分 {seconds} 秒', minutes=minutes, seconds=rest) if minutes else tr('{seconds} 秒', seconds=rest)


class CurveEditor(QWidget):
    picked = Signal(object)
    moved = Signal(object, object)
    removed = Signal()

    def __init__(self):
        super().__init__()
        self.curve = GainCurve()
        self.extent = 1
        self.selected = self.drag = self.ghost = None
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMinimumHeight(112)
        self.setAccessibleName('工程时钟 · 音量包络图')
        self.setToolTip('双击添加，拖动圆点修改，Delete 删除。也可以在下方精确输入。')

    def plot(self):
        return QRectF(self.rect()).adjusted(38, 9, -12, -17)

    def position(self, time_ms, db):
        rect = self.plot()
        return QPointF(rect.left() + time_ms / self.extent * rect.width(),
                       rect.top() + (MAX_GAIN_DB - db) / (MAX_GAIN_DB - MIN_GAIN_DB) * rect.height())

    def point_at(self, pos, interpolation='linear'):
        rect = self.plot()
        horizontal = max(0., min(1., (pos.x() - rect.left()) / rect.width()))
        vertical = max(0., min(1., (pos.y() - rect.top()) / rect.height()))
        return Keyframe(round(horizontal * self.extent), round(MAX_GAIN_DB + (MIN_GAIN_DB - MAX_GAIN_DB) * vertical, 1), interpolation)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = self.plot()
        palette = self.palette()
        painter.fillRect(self.rect(), palette.base())
        for level in (24, 0, -24, -48, -60):
            height = self.position(0, level).y()
            painter.setPen(QPen(palette.mid().color(), .7))
            painter.drawLine(QPointF(rect.left(), height), QPointF(rect.right(), height))
            painter.setPen(palette.text().color()); painter.drawText(QPointF(3, height + 4), f'{level:g}')
        painter.drawText(QPointF(rect.left(), self.height() - 2), '0 s')
        endpoint = f'{self.extent / 1000:g} s'
        painter.drawText(QPointF(rect.right() - painter.fontMetrics().horizontalAdvance(endpoint), self.height() - 2), endpoint)
        path = QPainterPath()
        width = max(1, int(rect.width()))
        for pixel in range(width + 1):
            time_ms = pixel * self.extent / width
            position = self.position(time_ms, self.curve.at(time_ms))
            if pixel: path.lineTo(position)
            else: path.moveTo(position)
        ink = palette.highlight().color()
        painter.setPen(QPen(ink, 2)); painter.drawPath(path)
        previous_pixel = -20
        for point in self.curve.points:
            position = self.position(point.time_ms, point.db)
            selected = point.time_ms == self.selected
            if position.x() - previous_pixel < 4 and not selected:
                continue
            painter.setBrush(palette.text() if selected else palette.base())
            painter.drawEllipse(position, 4, 4)
            previous_pixel = position.x()
        if self.ghost:
            painter.setBrush(ink); painter.drawEllipse(self.position(self.ghost.time_ms, self.ghost.db), 5, 5)
        painter.end()

    def mousePressEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton:
            return
        location = event.position()
        candidate = self.point_at(location)
        from bisect import bisect_left, bisect_right
        margin = max(1, round(self.extent * 9 / self.plot().width()))
        points = self.curve.points[bisect_left(self.curve.times, candidate.time_ms-margin):bisect_right(self.curve.times, candidate.time_ms+margin)]
        distance = lambda point: (self.position(point.time_ms, point.db) - location).manhattanLength()
        nearest = min(points, key=distance, default=None)
        self.drag = nearest if nearest and distance(nearest) <= 12 else None
        self.selected = self.drag.time_ms if self.drag else None
        self.picked.emit(self.drag or candidate); self.update()

    def mouseMoveEvent(self, event):
        if self.drag:
            self.ghost = self.point_at(event.position(), self.drag.interpolation); self.update()

    def mouseReleaseEvent(self, event):
        if self.drag and self.ghost and self.ghost != self.drag:
            self.moved.emit(self.drag.time_ms, self.ghost)
        self.drag = self.ghost = None; self.update()

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.selected is None:
            self.moved.emit(None, self.point_at(event.position()))

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Delete:
            self.removed.emit()
        else:
            super().keyPressEvent(event)


class TimeField(QLineEdit):
    """One end of the range, as 「02:10」; typed or set by the frame on the wave."""
    chosen = Signal(int)

    def __init__(self, name):
        super().__init__()
        self.setObjectName('splitTime')
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        bind_text(self, name, property='accessibleName')
        bind_text(self, '可以直接输入，例如 2:10 或 1:02:10.5', property='toolTip')
        self.value = 0
        self.editingFinished.connect(self._typed)

    def show_time(self, milliseconds):
        self.value = milliseconds
        self.setText(clock(milliseconds))
        self.setFixedWidth(self.fontMetrics().horizontalAdvance(self.text()) + px(14))

    def _typed(self):
        wanted = from_clock(self.text())
        if wanted is None or clock(wanted) == clock(self.value):
            self.show_time(self.value)
        else:
            self.chosen.emit(wanted)


class MixDialog(QDialog):
    """「人声分离」 (draft B, 2026-12-17: frame the part on the wave, listen, then place it) and 「BGM 自动闪避」."""

    __del__ = delete_tree_before_collection

    def __init__(self, page):
        super().__init__(page)
        self.page, self.project = page, page.project
        self.job = self.cancel_job = self.on_success = self.ready = None
        self.messages = SimpleQueue()
        self.device = 'auto'
        self.loudest = .2           # of the chosen track, at least
        self.placed = None          # what was put on the timeline, while its lanes are still shown here
        self.lanes = {}
        self.stem_sound = {}
        self.setObjectName('vocalSplit')
        self.setWindowTitle(tr('人声分离与智能混音'))
        apply_secondary_surface_theme(self)
        ui_zoom.set_sheet(self, ui_zoom.logical_sheet(self) + build_vocal_split_qss(theme()), emphasis=False)
        outer = QVBoxLayout(self)               # its margin is the window's shadow
        outer.setContentsMargins(0, 0, 0, 0)
        root = QFrame(); root.setObjectName('splitRoot'); outer.addWidget(root)
        layout = QVBoxLayout(root); layout.setContentsMargins(0, 0, 0, 0); layout.setSpacing(0)
        self.tabs = QStackedWidget(); self.tabs.setObjectName('splitTabs')
        top = self._build_top(); layout.addWidget(top); layout.addWidget(self.tabs, 1)
        self.audition = StemAudition(self)
        self.audition.moved.connect(self._heard); self.audition.playing_changed.connect(self._playing)
        self.audition.failed.connect(lambda text: self.say(tr(text), error=True))
        self.space = QShortcut(QKeySequence(Qt.Key.Key_Space), self)
        self.space.activated.connect(self.toggle_audition); self.space.setEnabled(False)
        foot = self._build_foot(); self.split_tab(); self.mix_tab(); layout.addWidget(foot)
        self.quality = None
        self.quality_slot = QWidget()
        self.tabs.addWidget(self.quality_slot)
        self.fill_lanes(); self.update_runtime()
        self.chrome = RoundedWindow(self, root, title_areas=[top], buttons=self.window_buttons)
        self.tabs.currentChanged.connect(self._tab_shown); self._tab_shown(0)
        self.resize(880 + 2 * SHADOW, 560 + 2 * SHADOW)
        self.poller = QTimer(self, interval=90); self.poller.timeout.connect(self.collect)
        self.waves = QTimer(self, interval=700); self.waves.timeout.connect(self._draw_source)
        changed = getattr(page.undo_stack, 'documentIndexChanged', page.undo_stack.indexChanged)
        self._history_connection = changed.connect(self.refresh_project)
        self.shortcut = QShortcut(QKeySequence.StandardKey.Undo, self)
        self.shortcut.activated.connect(self.undo)
        video = getattr(page, 'video', None)
        if hasattr(video, 'playback_state_changed'):        # one sound at a time
            video.playback_state_changed.connect(self._project_plays)
        self.destroyed.connect(self._cancel_on_destroy())
        self._draw_source()

    def _cancel_on_destroy(self):
        control = self._control = []
        return lambda *_: control and control[0]()

    def duration(self):
        return max(1, media_graph_duration_ms(self.project))

    # ---- the window
    def _build_top(self):
        bar = QFrame(); bar.setObjectName('splitTop'); bar.setFixedHeight(56)
        row = QHBoxLayout(bar); row.setContentsMargins(16, 0, 10, 0); row.setSpacing(6)
        self.tab_buttons = QButtonGroup(self); self.tab_buttons.setExclusive(True)
        for index, name in enumerate(('人声分离', 'BGM 自动闪避')):
            button = bind_text(QPushButton(), name)
            button.setObjectName('splitTab'); button.setCheckable(True); button.setCursor(Qt.CursorShape.PointingHandCursor)
            self.tab_buttons.addButton(button, index); row.addWidget(button)
        self.tab_buttons.button(0).setChecked(True)
        self.tab_buttons.idClicked.connect(self.tabs.setCurrentIndex)
        row.addStretch(1)
        # A project-wide review action. Keep the two existing editing modes
        # together and remember which one to return to after inspection.
        from ..i18n import ui_literal
        self.quality_button = QPushButton(ui_literal('混音检查'))
        self.quality_button.setObjectName('splitTab')
        self.quality_button.setCheckable(True)
        self.quality_button.setToolTip(ui_literal('定位人声被盖住、爆音和静音，先试听再采用。再点一次返回。'))
        self.quality_button.setCursor(Qt.CursorShape.PointingHandCursor)
        install_themed_icon(self.quality_button, 'fa5s.headphones', 'accent')
        self.quality_button.clicked.connect(lambda on: self.tabs.setCurrentIndex(2 if on else self._editor_tab))
        row.addWidget(self.quality_button)
        self.window_buttons = WindowButtons(self, bar); row.addWidget(self.window_buttons)
        return bar

    def _build_foot(self):
        foot = QFrame(); foot.setObjectName('splitFoot')
        row = QHBoxLayout(foot); row.setContentsMargins(20, 12, 20, 12); row.setSpacing(10)
        words = QVBoxLayout(); words.setSpacing(7)
        self.status = QLabel(); self.status.setObjectName('splitStatus'); self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.TextFormat.PlainText); self.status.setMinimumHeight(30)
        self.status.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.progress = QProgressBar(); self.progress.setObjectName('splitProgress'); self.progress.setRange(0, 100)
        self.progress.setTextVisible(False); self.progress.hide()
        keep = self.progress.sizePolicy(); keep.setRetainSizeWhenHidden(True); self.progress.setSizePolicy(keep)
        words.addWidget(self.status); words.addWidget(self.progress); row.addLayout(words, 1)
        self.stop = bind_text(QPushButton(), '取消'); self.stop.setObjectName('splitQuiet'); self.stop.hide()
        self.stop.clicked.connect(self.cancel_active)
        self.separate_button = QPushButton(); self.bind_button = bind_text(QPushButton(), '放进时间轴')
        self.bind_button.setObjectName('splitMain'); self.bind_button.setEnabled(False)
        self.separate_button.clicked.connect(lambda: self.checked(self.start_download if self.needs_model() else self.start_split))
        self.bind_button.clicked.connect(lambda: self.checked(self.start_bind))
        for button in (self.stop, self.separate_button, self.bind_button):
            button.setCursor(Qt.CursorShape.PointingHandCursor); row.addWidget(button)
        return foot

    def say(self, text, *, error=False):
        self.status.setText(text)
        tone = 'error' if error else ''
        if self.status.property('tone') != tone:
            self.status.setProperty('tone', tone)
            self.status.style().unpolish(self.status); self.status.style().polish(self.status)

    def _tab_shown(self, index):
        self.quality_button.setChecked(index == 2)
        if index == 2:
            self.tab_buttons.setExclusive(False)
            for button in self.tab_buttons.buttons():
                button.setChecked(False)
            self.tab_buttons.setExclusive(True)
        else:
            self._editor_tab = index
            self.tab_buttons.button(index).setChecked(True)
        if index:
            self.audition.pause()
        if index == 2:
            if self.quality is None:
                from .mix_quality_panel import MixQualityPage
                layout = QVBoxLayout(self.quality_slot)
                layout.setContentsMargins(0, 0, 0, 0)
                self.quality = MixQualityPage(self)
                layout.addWidget(self.quality)
            if self.quality.report:
                self.quality.propose()
            else:
                self.say('先检查当前能听到的音轨。分析只在本机进行，不会改动素材。')
        elif self.quality is not None:
            self.quality.player.pause()
            self.status.setToolTip('')
            if index == 0:
                self.runtime_details()
            else:
                self.say('可手动编辑关键帧，也可以到「混音检查」先试听再采用。')
        self._show_actions()

    def _show_actions(self):
        """The buttons that mean something now: separate, or cancel, or place what was separated."""
        split, busy = self.tabs.currentIndex() == 0, self.job is not None
        self.stop.setVisible(busy)
        self.separate_button.setVisible(split and not busy)
        self.bind_button.setVisible(split and not busy and bool(self.stem_sound))
        offer = self.needs_model()
        if offer and offer[1] > 0: bind_text(self.separate_button, '下载分离模型（{size}）', size=size_words(offer[1]))
        elif offer: bind_text(self.separate_button, '装好这种分离方式')
        else: bind_text(self.separate_button, '重新分离' if self.stem_sound else '开始分离')
        kind = 'splitQuiet' if self.stem_sound else 'splitMain'
        if self.separate_button.objectName() != kind:
            self.separate_button.setObjectName(kind)
            self.separate_button.style().unpolish(self.separate_button); self.separate_button.style().polish(self.separate_button)
        self.space.setEnabled(split and bool(self.stem_sound))

    # ---- 人声分离
    def split_tab(self):
        section = QWidget(); section.setObjectName('splitPage'); self.tabs.addWidget(section)
        column = QVBoxLayout(section); column.setContentsMargins(20, 16, 20, 16); column.setSpacing(0)
        self.source = QComboBox(); self.source.setMinimumWidth(190); bind_text(self.source, '要分离的音轨', property='accessibleName')
        self.mode = QComboBox(); self.mode.setMinimumWidth(190); bind_text(self.mode, '分离成什么', property='accessibleName')
        self.options = QPushButton(); self.options.setObjectName('splitOptions')
        install_themed_icon(self.options, 'fa5s.sliders-h', 'window_control')
        bind_text(self.options, '运算设备与本机状态', property='toolTip'); bind_text(self.options, '运算设备与本机状态', property='accessibleName')
        self.options.clicked.connect(self._show_options)
        self.range_from, self.range_to = TimeField('范围开始'), TimeField('范围结束')
        self.range_from.chosen.connect(lambda at: self.set_range(at, self.range_wave.frame[1]))
        self.range_to.chosen.connect(lambda at: self.set_range(self.range_wave.frame[0], at))
        hint = bind_text(QLabel(), '拖波形两端选范围'); hint.setObjectName('splitMuted')
        row = QHBoxLayout(); row.setSpacing(10)
        row.addWidget(self.source); row.addWidget(self.mode); row.addWidget(self.options); row.addStretch(1); row.addWidget(hint)
        ends = QHBoxLayout(); ends.setSpacing(0)
        ends.addWidget(self.range_from); ends.addWidget(QLabel('–')); ends.addWidget(self.range_to); row.addLayout(ends)
        column.addLayout(row); column.addSpacing(12)
        self.range_wave = RangeWave(); self.range_wave.framed.connect(self._framed); self._follow_wheel(self.range_wave)
        lane = SplitLane(self.range_wave, 96, 200)
        bind_text(lane.name, '原声'); bind_text(lane.detail, '放进时间轴后自动静音')
        column.addWidget(lane, 3); column.addSpacing(14)
        title = bind_text(QLabel(), '拆出来的音轨'); title.setObjectName('splitSection')
        self.play = QPushButton(); self.play.setObjectName('splitPlay'); self.play.setEnabled(False)
        self.play.setFocusPolicy(Qt.FocusPolicy.TabFocus); self.play.clicked.connect(self.toggle_audition); self._playing(False)
        self.listen_hint = QLabel(); self.listen_hint.setObjectName('splitMuted')
        row = QHBoxLayout(); row.setSpacing(9); row.addWidget(title); row.addWidget(self.play); row.addStretch(1); row.addWidget(self.listen_hint)
        column.addLayout(row); column.addSpacing(7)
        self.stem_column = QVBoxLayout(); self.stem_column.setSpacing(8); column.addLayout(self.stem_column, 4)
        column.addStretch(0)
        sequence = sequence_of(self.project); duration = self.duration()
        marked = (sequence.in_point_ms is not None and sequence.out_point_ms is not None
                  and sequence.in_point_ms < min(duration, sequence.out_point_ms))
        self._show_range(*((sequence.in_point_ms, min(duration, sequence.out_point_ms)) if marked else (0, duration)))
        self.view = self._around(*self.region()); self.range_wave.show_part(duration, self.view)
        self.mode.currentIndexChanged.connect(self.runtime_details)
        self.mode.currentIndexChanged.connect(self.invalidate_result)
        self.source.currentIndexChanged.connect(self.invalidate_result); self.source.currentIndexChanged.connect(self._draw_source)

    def _show_options(self):
        menu = create_studio_menu(self)
        for key, label in (('auto', '沿用本机设置'), ('cpu', 'CPU 兼容（慢，显卡出问题时用）')):
            action = menu.addAction(tr(label)); action.setCheckable(True); action.setChecked(self.device == key)
            action.triggered.connect(lambda _on, key=key: self.set_device(key))
        menu.addSeparator()
        for line in self.runtime_words().split('\n'):
            menu.addAction(line).setEnabled(False)
        menu.popup(self.options.mapToGlobal(self.options.rect().bottomLeft()))

    def set_device(self, key):
        if key != self.device:
            self.device = key; self.update_runtime(); self.invalidate_result()

    def choose(self, track_id, clip_ids=()):
        """The track that was right-clicked, framed around the sounds chosen on it."""
        index = self.source.findData(track_id)
        if index < 0 or self.job is not None:
            return
        self.source.setCurrentIndex(index)
        clips = [clip for track in self.project.audio_tracks if track.id == track_id for clip in track.clips if clip.id in set(clip_ids)]
        if clips:
            self.set_range(min(clip.timeline_in_ms for clip in clips), max(clip.timeline_out_ms for clip in clips))

    def set_range(self, start, end):
        duration = self.duration()
        start, end = max(0, min(start, duration)), max(0, min(end, duration))
        if end - start < min(SHORTEST, duration):
            self.say(tr('范围结束要晚于开始'), error=True)
            start, end = self.range_wave.frame
        changed = (start, end) != self.range_wave.frame
        self._show_range(start, end)
        if changed:
            self.set_view(*self._around(start, end)); self.invalidate_result()

    def _show_range(self, start, end):
        self.range_wave.set_frame(start, end); self.range_from.show_time(start); self.range_to.show_time(end)

    def _framed(self, start, end):
        begin, finish = self.view
        if (start, end) == (0, self.duration()):        # 「选回整条」
            self.set_view(start, end)
        elif self.range_wave.frame[0] < begin and self.range_wave._drag is not None and self.range_wave._drag[0] != 'right':
            self.set_view(start, start + finish - begin)
        elif end > finish and self.range_wave._drag is not None and self.range_wave._drag[0] != 'left':
            self.set_view(end - (finish - begin), end)
        self.range_from.show_time(start); self.range_to.show_time(end); self.invalidate_result()

    # ---- which part of the project the lanes show
    def _around(self, start, end):
        """The framed part with some room on both sides; the whole project when that is not much more."""
        duration = self.duration(); room = max(500, (end - start) * .3)
        begin, finish = max(0, round(start - room)), min(duration, round(end + room))
        return (begin, finish) if finish - begin < duration * .7 else (0, duration)

    def _follow_wheel(self, wave):
        wave.zoomed.connect(self._zoom); wave.moved_by.connect(self._move_view)

    def _zoom(self, factor, about):
        begin, end = self.view; duration = self.duration()
        wide = max(min(1000, duration), min(duration, (end - begin) * factor))
        begin = about - (about - begin) * wide / max(1, end - begin)
        self.set_view(begin, begin + wide)

    def _move_view(self, part):
        begin, end = self.view; step = (end - begin) * part
        self.set_view(begin + step, end + step)

    def set_view(self, begin, end):
        duration = self.duration(); wide = min(duration, max(1, round(end - begin)))
        begin = max(0, min(duration - wide, round(begin)))
        if (begin, begin + wide) != self.view or self.range_wave.duration != duration:
            self.view = (begin, begin + wide)
            for wave in (self.range_wave, *(lane.wave for lane in self.lanes.values())): wave.show_part(duration, self.view)
            self._draw_view()

    def region(self):
        return self.range_wave.frame

    def _draw_source(self, *_):
        """The chosen track as the timeline knows it; asked again while its waveform is still being made."""
        track = self.source.currentData()
        loud, known = lane_loudness(getattr(self.page, 'timeline', None), self.project, track, (0, self.duration()))
        self.loudest = max(.2, float(loud.max(initial=0)))      # one scale for the track, however it is zoomed
        self.range_wave.note = '' if known else '波形生成中…'
        self._draw_view(loud)
        self.waves.start() if not known and track else self.waves.stop()

    def _draw_view(self, whole=None):
        if whole is None or self.view != (0, self.duration()):
            whole, _known = lane_loudness(getattr(self.page, 'timeline', None), self.project, self.source.currentData(), self.view)
        self.range_wave.show_sound(whole, *self.view, .95 / self.loudest)

    def _fill_stems(self):
        """One lane for each track the chosen mode makes: what was separated, or where it will be."""
        mode = self.mode.currentData(); roles = bridge.ROLES[mode]
        if tuple(self.lanes) != roles or any(lane.mode != mode for lane in self.lanes.values()):
            while self.stem_column.count():
                widget = self.stem_column.takeAt(0).widget(); widget.hide(); widget.deleteLater()
            self.lanes = {}
            for role in roles:
                lane = self.lanes[role] = SplitLane(Wave(role), 60, 150); lane.mode = mode
                bind_text(lane.name, role_name(role, mode))
                lane.listen.connect(self._listen); lane.wave.sought.connect(self._seek); self._follow_wheel(lane.wave)
                self.stem_column.addWidget(lane)
        start, end = self.region(); ready = bool(self.stem_sound)
        loudest = max([self.loudest, *(float(sound.max(initial=0)) for sound in self.stem_sound.values())])
        for role, lane in self.lanes.items():
            lane.wave.show_part(self.duration(), self.view); lane.wave.note = '' if ready else '分离后出现在这里'
            lane.wave.show_sound(self.stem_sound.get(role), start, end, .95 / loudest if ready else 1.)
            for button in (lane.solo, lane.mute):
                button.setEnabled(ready)
                if not ready: button.setChecked(False)
            lane.wave.faint = False; lane.wave.set_playhead(None)
        self.play.setEnabled(ready); self.range_wave.set_playhead(None)
        bind_text(self.listen_hint, '点 S 单独听，M 不放；点波形从那里听' if ready else '分离完先在这里听，满意再放进时间轴')

    # ---- listening before it is placed
    def _listen(self, role, kind, on):
        solo = {key for key, lane in self.lanes.items() if lane.solo.isChecked()}
        muted = {key for key, lane in self.lanes.items() if lane.mute.isChecked()}
        heard = (solo or set(self.lanes)) - muted
        if kind == 'solo' and on and role in muted:         # 「单独听」 of a muted lane means it is wanted
            self.lanes[role].mute.setChecked(False); heard.add(role)
        self.audition.hear(heard)
        for key, lane in self.lanes.items():
            lane.wave.faint = key not in heard; lane.wave.update()
        if kind == 'solo':
            if on: self.start_audition()
            elif not solo: self.audition.pause()

    def toggle_audition(self):
        if self.audition.playing: self.audition.pause()
        else: self.start_audition()

    def start_audition(self):
        if not self.stem_sound: return
        from .legacy_source_monitor import _pause_project
        _pause_project(self.page)
        monitor = getattr(self.page, 'source_monitor', None)
        if monitor is not None: monitor.pause()
        self.audition.play()

    def _project_plays(self, paused):
        if not paused:
            self.audition.pause()
            if self.quality is not None:
                self.quality.player.pause()

    def _seek(self, time_ms):
        self.audition.seek(time_ms - self.region()[0])

    def _heard(self, position):
        if not self.stem_sound: return
        at = self.region()[0] + position
        for wave in (self.range_wave, *(lane.wave for lane in self.lanes.values())): wave.set_playhead(at)

    def _playing(self, on):
        install_themed_icon(self.play, 'fa5s.pause' if on else 'fa5s.play', 'window_control')
        for property in ('toolTip', 'accessibleName'): bind_text(self.play, '停（空格）' if on else '听拆出来的音轨（空格）', property=property)

    def invalidate_result(self, *_):
        self.ready = self.placed = None; self.bind_button.setEnabled(False)
        if self.stem_sound:
            self.audition.unload(); self.stem_sound = {}
            self.say(self.runtime_words().split('\n')[0])
        self._fill_stems(); self._show_actions()

    def update_runtime(self):
        config = {'device': 'cpu', 'segment': 128} if self.device == 'cpu' else {}
        self.runtime_error = ''
        try:
            self.runtime = bridge.discover(config=config)
        except (OSError, ValueError) as error:
            self.runtime = None; self.runtime_error = str(error)
        engines = self.runtime.engines if self.runtime else {}
        self.offers = {}        # mode -> (what a click downloads, bytes still to download)
        studio = bool(self.runtime) and vocal_studio_install.offered()
        for mode in bridge.MODES if self.runtime else ():
            if mode in engines or mode == 'extract':
                continue
            if studio:
                self.offers[mode] = ('vocal-studio', vocal_studio_install.missing_bytes(mode))
            elif mode == 'fast' and vocal_model_download.offered():
                self.offers[mode] = ('htdemucs', vocal_model_download.SIZE)
        whole = not self.runtime or studio or 'vocal-studio' in engines.values()
        self.more_with_runtime = not whole and vocal_studio_install.needs_runtime()
        self._fill_modes(MODE_NAMES if whole else WITHOUT_STUDIO)
        for index in range(self.mode.count()):
            mode = self.mode.itemData(index)
            available = mode in engines or mode in self.offers
            set_choice_enabled(self.mode, index, available)
            self.mode.setItemData(index, None if available or not self.runtime else self.runtime.reasons.get(mode), Qt.ItemDataRole.ToolTipRole)
        if engines and self.mode.currentData() not in engines and not self.needs_model():
            self.mode.setCurrentIndex(self.mode.findData(next(iter(engines))))
        self.runtime_details(); self._fill_stems(); self._show_actions()

    def _fill_modes(self, names):
        if [self.mode.itemData(index) for index in range(self.mode.count())] != list(names):
            chosen = self.mode.currentData() or self._first_choice()
            self.mode.blockSignals(True); self.mode.clear()
            for key, label in names.items(): self.mode.addItem(tr(label), key)
            self.mode.setCurrentIndex(max(0, self.mode.findData(chosen))); self.mode.blockSignals(False)

    def _first_choice(self):
        """A way that separates and works, else one a download makes work, else the track as it is."""
        engines = self.runtime.engines if self.runtime else {}
        separating = [mode for mode in bridge.MODES if mode != 'extract']
        return (next((mode for mode in separating if mode in engines), None) or next((mode for mode in separating if mode in self.offers), None)
                or next(iter(engines), None))

    def needs_model(self):
        """What a download brings for the chosen way, (kind, bytes), when it works only after one."""
        return self.offers.get(self.mode.currentData())

    def runtime_words(self):
        """What this computer can do with the chosen mode; the first line is the one that matters."""
        if not self.runtime:
            return self.runtime_error
        later = [tr('准备好本机识别运行环境后，这里还能装另外四种分离方式')] if self.more_with_runtime else []
        if self.needs_model():
            return '\n'.join([tr('还没有分离模型，下载一次就能用；之后在这台电脑上处理，不上传'), *later])
        mode = self.mode.currentData()
        reason = self.runtime.reasons.get(mode)
        if mode not in self.runtime.engines:        # the reason starts with the mode's short name, which is not shown here
            said = tr('这种分离方式在这台电脑上不能用')
            return f'{said}：{reason.partition("：")[2] or reason}' if reason else said
        lines = [reason or tr('在这台电脑上处理，不上传')]
        if self.runtime.engines[mode] == 'vocal-studio':
            lines.append(tr('模型：{path}', path=self.runtime.models))
        return '\n'.join(lines + later)

    def runtime_details(self, *_):
        missing = bool(self.needs_model())
        usable = missing or bool(self.runtime and self.mode.currentData() in self.runtime.engines and self.source.count())
        self.separate_button.setEnabled(usable)
        words = tr('工程里还没有音轨') if not self.source.count() and not missing else self.runtime_words().split('\n')[0]
        self.say(words, error=not usable)

    def mix_tab(self):
        section = self.mix_page = QWidget(); section.setObjectName('splitPage'); self.tabs.addWidget(section)
        layout = QVBoxLayout(section); layout.setContentsMargins(20, 16, 20, 16); layout.setSpacing(10)
        self.dialogue, self.target = QComboBox(), QComboBox()
        layout.addLayout(_row(QLabel('对白轨'), self.dialogue, QLabel('调整音轨 / BGM'), self.target))
        settings = DuckingSettings()
        self.controls = {}; grid = QGridLayout()
        fields = [('threshold_db', '对白阈值', -100, 0, ' dBFS'), ('depth_db', '压低', 0, 60, ' dB'),
                  ('attack_ms', '压低用时', 0, 60000, ' ms'), ('hold_ms', '保持', 0, 60000, ' ms'),
                  ('release_ms', '恢复用时', 0, 60000, ' ms')]
        for index, (key, label, minimum, maximum, suffix) in enumerate(fields):
            widget = self.controls[key] = _spin(minimum, maximum, getattr(settings, key), suffix)
            grid.addWidget(QLabel(label), index // 3, index % 3 * 2); grid.addWidget(widget, index // 3, index % 3 * 2 + 1)
        layout.addLayout(grid)
        self.apply_duck = QPushButton('从对白生成闪避'); self.reset_duck = QPushButton('清除闪避')
        self.smart_mix = QPushButton('智能混音')
        self.smart_mix.setToolTip('平衡对白、压低背景，并按所有可听轨的采样峰值预留余量。再次点击关闭。')
        self.smart_mix.clicked.connect(lambda: self.checked(self.start_smart_mix))
        layout.addLayout(_row(self.apply_duck, self.reset_duck, self.smart_mix))
        self.kind = QComboBox(); self.kind.addItem('手动音量', 'manual'); self.kind.addItem('自动闪避', 'duck')
        layout.addLayout(_row(QLabel('编辑包络（两条增益相加）'), self.kind))
        self.editor = CurveEditor(); layout.addWidget(self.editor, 1)
        self.point_time = _spin(0, self.duration(), 0, ' ms'); self.point_db = _spin(MIN_GAIN_DB, MAX_GAIN_DB, 0., ' dB')
        self.interpolation = QComboBox()
        for key, label in [('linear', '线性'), ('smooth', '平滑'), ('hold', '保持')]: self.interpolation.addItem(label, key)
        layout.addLayout(_row(self.point_time, self.point_db, self.interpolation))
        self.add_point = QPushButton('添加关键帧'); self.change_point = QPushButton('更新选中点'); self.delete_point = QPushButton('删除选中点')
        layout.addLayout(_row(self.add_point, self.change_point, self.delete_point))
        help_text = QLabel('双击曲线区域添加，拖动圆点修改；也可输入时间和增益精确编辑。'); help_text.setWordWrap(True); layout.addWidget(help_text)
        self.kind.currentIndexChanged.connect(self.reload_editor)
        self.target.currentIndexChanged.connect(self.target_changed); self.dialogue.currentIndexChanged.connect(self.update_mix_actions)
        self.apply_duck.clicked.connect(lambda: self.checked(self.start_duck)); self.reset_duck.clicked.connect(lambda: self.checked(self.clear_duck))
        self.editor.picked.connect(self.fields); self.editor.moved.connect(self.edit_point); self.editor.removed.connect(self.remove_point)
        self.add_point.clicked.connect(lambda: self.edit_point(None, self.current_point()))
        self.change_point.clicked.connect(lambda: self.edit_point(self.editor.selected, self.current_point()))
        self.delete_point.clicked.connect(self.remove_point)

    def fill_lanes(self):
        assets = {asset.asset_id: asset for asset in self.project.media_pool}
        tracks = list(self.project.audio_tracks)
        roles = {track.id: {assets[clip.asset_id].audio_metadata.get('stem_role') for clip in track.clips if clip.asset_id in assets}
                 for track in tracks}
        vocal = next((key for key, values in roles.items() if 'vocal' in values), None)
        music = next((key for key, values in roles.items() if values & {'music', 'other'}), None)
        for combo, preferred in ((self.source, None), (self.dialogue, vocal), (self.target, music)):
            previous = combo.currentData(); combo.blockSignals(True); combo.clear()
            for track in tracks: combo.addItem(lane_title(self.project, track), track.id)
            current = combo.findData(previous or preferred)
            if current < 0 and combo is self.target and len(tracks) > 1: current = 1
            if tracks: combo.setCurrentIndex(max(0, current))
            combo.blockSignals(False)
        self.target_changed()

    def target_changed(self):
        record = lane_record(self.project, self.target.currentData()).get('duck_settings', {})
        for key, widget in self.controls.items(): widget.setValue(record.get(key, getattr(DuckingSettings(), key)))
        self.reload_editor(); self.update_mix_actions()

    def update_mix_actions(self):
        from .highlight_mix import current
        self.smart_mix.setText('关闭智能混音' if current(self.page, self.project) else '智能混音')
        target = self.target.currentData(); dialogue = self.dialogue.currentData()
        editable = bool(target and not audio_track_locked(self.project, target))
        self.apply_duck.setEnabled(editable and bool(dialogue and dialogue != target))
        self.apply_duck.setToolTip('请选不同的对白轨与 BGM，并解锁 BGM。' if not self.apply_duck.isEnabled() else '分析对白 RMS，替换目标轨的自动闪避包络。')
        self.reset_duck.setEnabled(editable and bool(track_curve(self.project, target, 'duck').points))
        self.add_point.setEnabled(editable); self.editor.setEnabled(editable)
        self.change_point.setEnabled(editable and self.editor.selected is not None); self.delete_point.setEnabled(self.change_point.isEnabled())

    def reload_editor(self):
        self.editor.curve = track_curve(self.project, self.target.currentData(), self.kind.currentData())
        self.editor.selected = None; self.editor.extent = max(self.duration(), max(self.editor.curve.times, default=0))
        self.point_time.setMaximum(self.editor.extent); self.editor.update(); self.update_mix_actions()

    def current_point(self):
        return Keyframe(self.point_time.value(), self.point_db.value(), self.interpolation.currentData())

    def fields(self, point):
        self.point_time.setValue(point.time_ms); self.point_db.setValue(point.db)
        self.interpolation.setCurrentIndex(self.interpolation.findData(point.interpolation)); self.update_mix_actions()

    def edit_point(self, previous, point):
        def apply():
            command = edit_keyframe_command(self.project, self.target.currentData(), kind=self.kind.currentData(), previous_ms=previous, point=point)
            self.page.undo_stack.push(command); self.editor.selected = point.time_ms; self.fields(point); self.editor.update()
        self.checked(apply)

    def remove_point(self):
        previous = self.editor.selected
        if previous is not None:
            self.checked(lambda: self.page.undo_stack.push(edit_keyframe_command(self.project, self.target.currentData(),
                                                                                kind=self.kind.currentData(), previous_ms=previous)))

    def clear_duck(self):
        self.page.undo_stack.push(replace_curve_command(self.project, self.target.currentData(), 'duck', GainCurve()))
        self.say(tr('已清除自动闪避，手动包络未改变。'))

    def undo(self):
        if self.page.project is self.project and self.page.undo_stack.canUndo(): self.page.undo_stack.undo()

    def refresh_project(self):
        from shiboken6 import isValid
        if self._history_connection is None or not isValid(self.page.undo_stack):
            return
        if self.page.project is not self.project:
            self.reject(); return
        if self.quality is not None:
            self.quality.changed()
        start, end = self.region(); duration = self.duration(); whole = (start, end) == (0, self.range_wave.duration)
        region = (0, duration) if whole or start >= duration else (start, min(end, duration))
        if duration != self.range_wave.duration:
            self.set_view(*((0, duration) if self.view == (0, self.range_wave.duration) else self.view))
        self.fill_lanes()
        if region != (start, end):
            self._show_range(*region); self.invalidate_result()
        self._draw_source()
        if self.placed and not any(row['source'] == self.placed[1] and row['start'] == self.placed[2]
                                   for row in self.project.studio_state.get('audio_stem_replacements', ())):
            self.ready, self.placed = self.placed, None         # undone: it can be placed again
            self.bind_button.setEnabled(True); self.say(' · '.join((tr('已分离'), tr('还没放进时间轴'))))
        self._show_actions()

    def checked(self, action):
        try:
            if self.page.project is not self.project: raise ValueError('当前工程已切换，请重新打开面板')
            action()
        except Exception as error:
            self.say(tr(str(error)) or type(error).__name__, error=not isinstance(error, CancelledError))

    def lane(self, track_id):
        layers = capture_lane_audio_graph(self.project, track_id)['segments']
        if not layers: raise ValueError('所选音轨没有可用的片段')
        return layers

    def start_job(self, operation, success):
        if self.job is not None: raise ValueError('已有运行中的任务')
        messages = self.messages = SimpleQueue()
        self.job, self.cancel_job = stems.submit(operation, progress=lambda percent, text: messages.put((percent, text)))
        self._control[:] = [self.cancel_job]; self.on_success = success
        self._lock(True); self.stop.setEnabled(True); self.progress.setValue(0); self.progress.show()
        self.say(tr('正在准备…')); self._show_actions(); self.poller.start()

    def _lock(self, busy):
        for widget in (self.source, self.mode, self.options, self.range_from, self.range_to, self.range_wave, self.mix_page, self.quality_slot,
                       self.quality_button, *self.tab_buttons.buttons()): widget.setEnabled(not busy)

    def collect(self):
        if self.page.project is not self.project:
            self.reject(); return
        try:
            while True:
                percent, text = self.messages.get_nowait(); self.progress.setValue(int(percent)); self.say(tr(text))
        except Empty: pass
        if self.job is None or not self.job.done(): return
        job, success = self.job, self.on_success
        self.poller.stop(); self._control.clear(); self.job = self.cancel_job = self.on_success = None
        self._lock(False); self.stop.setEnabled(False); self.progress.hide()
        self.checked(lambda: success(job.result())); self._show_actions()

    def cancel_active(self):
        if self.cancel_job:
            self.cancel_job(); self.on_success = lambda _result: self.say(tr('已取消，工程没有改变'))
            self.stop.setEnabled(False); self.say(tr('正在停…'))

    def done(self, result):
        if self._history_connection is not None:
            self.disconnect(self._history_connection)
            self._history_connection = None
        if self.quality is not None:
            self.quality.close_session()
        self.poller.stop()
        self.waves.stop()
        self.audition.unload()
        if self.cancel_job:
            self.cancel_job()
        self._control.clear()
        # A closing view must not retain a failed future, a Qt callback, or
        # an unclaimed preview pair while the audio worker is winding down.
        self.on_success = self.cancel_job = self.job = None
        super().done(result)

    def start_download(self):
        mode = self.mode.currentData()
        kind, size = self.offers[mode]
        def download(control):
            def report(phase, done, source):
                text = {'tool': tr('正在准备分离工具…'), 'verify': tr('正在核对文件…')}.get(phase) or tr(
                    '正在下载分离模型：{done} / {size} MB · {host}', done=done // 10 ** 6, size=size // 10 ** 6, host=source)
                control.progress(100 * done / max(size, 1), text)
            try:
                if kind == 'htdemucs':
                    vocal_model_download.fetch(control, report)
                else:
                    vocal_studio_install.install(mode, control, report)
            except CancelledError:
                raise CancelledError('已停止下载，再点一次会从这里继续') from None
        def finished(_nothing):
            self.update_runtime()
            self.say(tr('下载好了，可以开始分离') if self.source.count() else tr('工程里还没有音轨'))
        self.start_job(download, finished)

    def start_split(self):
        self.invalidate_result()
        track_id = self.source.currentData(); layers = self.lane(track_id); signature = stems.lane_source_identity(layers)
        start, end = self.region(); mode = self.mode.currentData(); began = perf_counter()
        service = stems.SeparationService(runtime=self.runtime)
        def separate(control):
            result = service.separate(layers=layers, mode=mode, start_ms=start, end_ms=end, control=control)
            control.progress(100, '正在画波形…')
            return result, {role: stems.stem_loudness(path, COLUMNS, control) for role, path in result.files.items()}
        def finished(found):
            result, sound = found
            if signature != stems.lane_source_identity(self.lane(track_id)): raise ValueError('原音轨已改变，请重新分离')
            self.audition.load(result.files)
            self.ready = (result, track_id, start, signature); self.stem_sound = sound; self.bind_button.setEnabled(True)
            self._fill_stems()
            took = tr('用的是上次的结果') if result.cached else tr('用时 {time}', time=duration_words(perf_counter() - began))
            self.say(' · '.join((tr('已分离'), took, tr('还没放进时间轴'))))
        self.start_job(separate, finished)

    def start_bind(self):
        result, track_id, start, signature = self.ready
        path = self.page.project_path
        if not path: raise ValueError('请先保存工程，再放进时间轴')
        if audio_track_locked(self.project, track_id): raise ValueError('原音轨或关联的视频轨锁着，先解锁再放进时间轴')
        if signature != stems.lane_source_identity(self.lane(track_id)): raise ValueError('音轨已改变，请重新分离')
        def finished(persisted):
            if self.page.project_path != path or signature != stems.lane_source_identity(self.lane(track_id)):
                raise ValueError('工程刚刚变了，没有放进时间轴；请再点一次')
            self.page.undo_stack.push(stems.bind_stems_command(self.project, persisted, start_ms=start, source_lane=track_id))
            self.placed, self.ready = self.ready, None; self.bind_button.setEnabled(False)      # the lanes stay, to listen to
            for combo, role_set in ((self.dialogue, {'vocal'}), (self.target, {'music', 'other'})):
                asset_paths = {str(path) for role, path in persisted.files.items() if role in role_set}
                assets = {asset.asset_id for asset in self.project.media_pool if asset.canonical_source in asset_paths}
                lane = next((track.id for track in self.project.audio_tracks if any(clip.asset_id in assets for clip in track.clips)), None)
                if lane: combo.setCurrentIndex(combo.findData(lane))
            self.say(tr('已放进时间轴：{count} 条音轨，原声在这一段自动静音 · Ctrl+Z 一次撤销', count=len(persisted.files)))
        self.start_job(lambda control: stems.persist_stems(result, path, control), finished)

    def start_smart_mix(self):
        from .highlight_mix import start
        settings = DuckingSettings(**{key: widget.value() for key, widget in self.controls.items()})
        start(self, settings, get_runtime_paths().cache_root / 'vocal-studio')

    def start_duck(self):
        import numpy as np
        dialogue, target = self.dialogue.currentData(), self.target.currentData()
        if not target or dialogue == target: raise ValueError('请选择不同的对白源和 BGM 音轨')
        settings = DuckingSettings(**{key: widget.value() for key, widget in self.controls.items()})
        layers = self.lane(dialogue); signature = stems.lane_source_identity(layers); duration = self.duration()
        before = track_curve(self.project, target, 'duck'); root = get_runtime_paths().cache_root / 'vocal-studio'
        def analyze(control):
            control.progress(5, '正在解码对白轨…'); root.mkdir(exist_ok=True, parents=True)
            with TemporaryDirectory(dir=root) as temporary:
                source, _ = stems.render_lane(layers, 0, duration, Path(temporary), control, dialogue=True)
                control.progress(80, '正在计算 RMS 与闪避曲线…'); control.check()
                with source.open('rb') as stream:
                    import mmap
                    with mmap.mmap(stream.fileno(), 0, access=mmap.ACCESS_READ) as mapped:
                        curve = ducking_curve(np.frombuffer(mapped, dtype='<f4').reshape(-1, 2), 16000, settings)
                control.check(); return curve
        def finished(curve):
            if (self.duration() != duration or signature != stems.lane_source_identity(self.lane(dialogue))
                    or before != track_curve(self.project, target, 'duck')):
                raise ValueError('分析期间音轨已改变，未替换闪避曲线')
            self.page.undo_stack.push(replace_curve_command(self.project, target, 'duck', curve, settings=asdict(settings)))
            self.kind.setCurrentIndex(self.kind.findData('duck'))
            self.say(tr('已应用 {count} 个闪避关键帧。', count=len(curve.points)) if curve.points else tr('所选阈值下没有对白，BGM 不压低。'))
        self.start_job(analyze, finished)


def open_panel(page, tab=0, *, track_id='', clip_ids=()):
    """``track_id``: the A track that was right-clicked; ``clip_ids``: the sounds chosen on it."""
    if getattr(page, 'project', None) is None:
        page._show_studio_hint('请先打开工程'); return None
    current = getattr(page, '_vocal_mix_dialog', None)
    if current is None or not current.isVisible() or current.project is not page.project:
        if current is not None: current.reject()
        current = MixDialog(page); page._vocal_mix_dialog = current
        def release():
            if getattr(page, '_vocal_mix_dialog', None) is current: page._vocal_mix_dialog = None
            current.deleteLater()
        current.finished.connect(release)
    if track_id and tab:
        current.target.setCurrentIndex(max(0, current.target.findData(track_id)))
    elif track_id:
        current.choose(track_id, clip_ids)
    current.tabs.setCurrentIndex(tab); current.show(); current.raise_(); current.activateWindow()
    return current
