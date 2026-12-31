"""「字幕时间同步」window (2026-12-09): automatic sync against speech, offset, FPS, two points.

Every choice ends in one linear map ``new = scale * old + offset`` for the
captions of one subtitle track (``subtitle_rules.subtitle_sync``); 应用 pushes
one ``RetimeCuesCommand``, so Ctrl+Z restores the old times in one step.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
from PySide6.QtCore import QRectF, Qt, QThread, Signal
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import (QComboBox, QDialog, QDoubleSpinBox, QFormLayout, QHBoxLayout, QLabel, QMessageBox,
                               QPushButton, QSlider, QSpinBox, QStackedWidget, QVBoxLayout, QWidget)

from ..i18n import tr
from ..subtitle_rules import subtitle_sync as ss

MODES = (("auto", "按语音自动对齐"), ("fps", "帧率换算"), ("two_point", "两点拉伸"), ("offset", "只整体平移"))
WINDOW_MS = 60_000


def clock(ms: float) -> str:
    ms = int(round(ms))
    sign = "-" if ms < 0 else ""
    ms = abs(ms)
    return f"{sign}{ms // 3_600_000}:{ms // 60_000 % 60:02d}:{ms // 1000 % 60:02d}.{ms % 1000:03d}"


from ..app.dialog_workers import DialogWorker


class _SpeechJob(DialogWorker):
    done = Signal(object, object, str)      # activity, estimate, error

    def __init__(self, speech_source, intervals, parent=None):
        super().__init__(parent)
        self.speech_source, self.intervals = speech_source, intervals

    def run(self):
        try:
            speech = self.speech_source()
            self.done.emit(speech, ss.estimate(speech, self.intervals), '')
        except Exception as exc:  # noqa: BLE001 - shown in the window
            self.done.emit(None, None, str(exc))


class ActivityStrip(QWidget):
    """Speech, captions now and captions after the change, over one window of time."""

    ROWS = (("语音", "#7aa2f7"), ("现在", "#9a9aa8"), ("调整后", "#e0779b"))

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('subtitleSyncStrip')
        self.setMinimumHeight(96)
        self.speech = None
        self.before: list[tuple[int, int]] = []
        self.after: list[tuple[int, int]] = []
        self.start_ms = 0

    def set_data(self, *, speech=None, before=None, after=None, start_ms=None):
        if speech is not None:
            self.speech = speech
        if before is not None:
            self.before = list(before)
        if after is not None:
            self.after = list(after)
        if start_ms is not None:
            self.start_ms = int(start_ms)
        self.update()

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        label_w = 56
        width = max(1, self.width() - label_w - 4)
        row_h = (self.height() - 18) / 3
        scale = width / WINDOW_MS
        text = self.palette().windowText().color()
        for index, (name, color) in enumerate(self.ROWS):
            top = 2 + index * row_h
            painter.setPen(text)
            painter.drawText(QRectF(0, top, label_w - 6, row_h), Qt.AlignmentFlag.AlignRight
                             | Qt.AlignmentFlag.AlignVCenter, tr(name))
            painter.fillRect(QRectF(label_w, top + 3, width, row_h - 6), QColor(127, 127, 127, 28))
            fill = QColor(color)
            if index == 0:
                if self.speech is None:
                    continue
                frames = np.asarray(self.speech)
                first = max(0, self.start_ms // ss.FRAME_MS)
                last = min(frames.size, (self.start_ms + WINDOW_MS) // ss.FRAME_MS + 1)
                runs = ss._runs(frames[first:last] > 0.5) if last > first else []
                spans = [((first + s) * ss.FRAME_MS, (first + e) * ss.FRAME_MS) for value, s, e in runs if value]
            else:
                spans = self.before if index == 1 else self.after
            for start, end in spans:
                if end < self.start_ms or start > self.start_ms + WINDOW_MS:
                    continue
                x1 = label_w + max(0, start - self.start_ms) * scale
                x2 = label_w + min(WINDOW_MS, end - self.start_ms) * scale
                painter.fillRect(QRectF(x1, top + 3, max(1.0, x2 - x1), row_h - 6), fill)
        painter.setPen(text)
        for tick in range(0, WINDOW_MS + 1, 10_000):
            x = label_w + tick * scale
            painter.drawText(QRectF(x - 40, self.height() - 16, 80, 14), Qt.AlignmentFlag.AlignCenter,
                             clock(self.start_ms + tick)[:-4])
        painter.end()


class SubtitleSyncDialog(QDialog):
    def __init__(self, parent=None, *, project, track_id: str = "", speech_source=None, apply=None,
                 playhead=None, locked=()):
        super().__init__(parent)
        self.setObjectName('subtitleSyncDialog')
        self.setWindowTitle(tr('字幕时间同步'))
        self.resize(820, 560)
        self.project = project
        self.speech_source = speech_source
        self.apply_cues = apply
        self.playhead = playhead or (lambda: 0)
        self.locked = set(locked)
        self.speech = None
        self.auto_map: ss.LinearMap | None = None
        self._job = None
        layout = QVBoxLayout(self)
        intro = QLabel(tr('把这一条字幕轨道的时间整体对到视频上：自动按语音对齐，或手动平移、换算帧率、'
                          '用两句的正确时间拉伸。应用后可以用撤销一步恢复。'))
        intro.setWordWrap(True)
        layout.addWidget(intro)
        form = QFormLayout()
        self.track = QComboBox()
        for speaker in project.speakers:
            count = sum(1 for cue in project.cues if cue.speaker_id == speaker.id)
            if count:
                self.track.addItem(tr('{name}（{count} 条）', name=speaker.name, count=count), speaker.id)
        if track_id:
            index = self.track.findData(track_id)
            if index >= 0:
                self.track.setCurrentIndex(index)
        form.addRow(tr('轨道'), self.track)
        self.mode = QComboBox()
        for key, label in MODES:
            self.mode.addItem(tr(label), key)
        form.addRow(tr('方式'), self.mode)
        layout.addLayout(form)

        self.pages = QStackedWidget()
        # auto
        auto = QWidget()
        row = QHBoxLayout(auto)
        row.setContentsMargins(0, 0, 0, 0)
        self.detect_button = QPushButton(tr('开始检测'))
        self.detect_button.clicked.connect(self._detect)
        row.addWidget(self.detect_button)
        self.auto_label = QLabel(tr('用媒体的语音起止和这条轨道的字幕起止做互相关，找出整体偏移和速率。'))
        self.auto_label.setWordWrap(True)
        row.addWidget(self.auto_label, 1)
        self.pages.addWidget(auto)
        # fps
        fps = QWidget()
        row = QHBoxLayout(fps)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(QLabel(tr('字幕原来按')))
        self.fps_from = QComboBox()
        self.fps_to = QComboBox()
        for value in ss.FPS_PRESETS:
            self.fps_from.addItem(f'{value:g} fps', value)
            self.fps_to.addItem(f'{value:g} fps', value)
        self.fps_from.setCurrentIndex(ss.FPS_PRESETS.index(25.0))
        self.fps_to.setCurrentIndex(ss.FPS_PRESETS.index(23.976))
        row.addWidget(self.fps_from)
        row.addWidget(QLabel(tr('做，换到')))
        row.addWidget(self.fps_to)
        row.addStretch(1)
        self.pages.addWidget(fps)
        # two points
        two = QWidget()
        grid = QFormLayout(two)
        grid.setContentsMargins(0, 0, 0, 0)
        self.points = []
        for name in ('A', 'B'):
            line = QHBoxLayout()
            index = QSpinBox()
            index.setPrefix(tr('字幕 #'))
            target = QDoubleSpinBox()
            target.setDecimals(3)
            target.setRange(0, 24 * 3600)
            target.setSuffix(tr(' 秒'))
            use = QPushButton(tr('用播放头'))
            caption = QLabel()
            caption.setMinimumWidth(240)
            line.addWidget(index)
            line.addWidget(QLabel(tr('应在')))
            line.addWidget(target)
            line.addWidget(use)
            line.addWidget(caption, 1)
            grid.addRow(tr('参考点 {name}', name=name), line)
            point = dict(index=index, target=target, caption=caption)
            use.clicked.connect(lambda _checked=False, p=point: p['target'].setValue(self.playhead() / 1000))
            index.valueChanged.connect(lambda _v, p=point: self._point_changed(p))
            target.valueChanged.connect(self._refresh)
            self.points.append(point)
        self.pages.addWidget(two)
        self.pages.addWidget(QWidget())     # offset only
        layout.addWidget(self.pages)

        nudge = QHBoxLayout()
        nudge.addWidget(QLabel(tr('再整体平移')))
        self.offset = QDoubleSpinBox()
        self.offset.setDecimals(3)
        self.offset.setRange(-3600, 3600)
        self.offset.setSingleStep(0.1)
        self.offset.setSuffix(tr(' 秒'))
        self.offset.setToolTip(tr('正数往后挪，负数往前挪；在上面的方式之后再加上'))
        nudge.addWidget(self.offset)
        nudge.addStretch(1)
        layout.addLayout(nudge)

        self.strip = ActivityStrip()
        layout.addWidget(self.strip, 1)
        self.window = QSlider(Qt.Orientation.Horizontal)
        self.window.setObjectName('subtitleSyncWindow')
        self.window.valueChanged.connect(lambda value: self.strip.set_data(start_ms=value * 1000))
        layout.addWidget(self.window)
        self.preview = QLabel()
        self.preview.setWordWrap(True)
        layout.addWidget(self.preview)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        self.apply_button = QPushButton(tr('应用（可撤销）'))
        self.apply_button.setObjectName('primaryButton')
        self.apply_button.clicked.connect(self._apply)
        close = QPushButton(tr('关闭'))
        close.clicked.connect(self.reject)
        buttons.addWidget(self.apply_button)
        buttons.addWidget(close)
        layout.addLayout(buttons)

        self.track.currentIndexChanged.connect(self._track_changed)
        self.mode.currentIndexChanged.connect(self._mode_changed)
        self.fps_from.currentIndexChanged.connect(self._refresh)
        self.fps_to.currentIndexChanged.connect(self._refresh)
        self.offset.valueChanged.connect(self._refresh)
        self._track_changed()
        self._mode_changed()

    # -- data ---------------------------------------------------------------
    def track_id(self) -> str:
        return str(self.track.currentData() or '')

    def cues(self):
        track = self.track_id()
        return sorted((cue for cue in self.project.cues if cue.speaker_id == track),
                      key=lambda cue: (cue.start_ms, cue.end_ms))

    def intervals(self):
        return [(cue.start_ms, cue.end_ms) for cue in self.cues()]

    def base_map(self) -> ss.LinearMap | None:
        mode = self.mode.currentData()
        if mode == 'auto':
            return self.auto_map
        if mode == 'fps':
            return ss.fps_map(float(self.fps_from.currentData()), float(self.fps_to.currentData()))
        if mode == 'two_point':
            cues = self.cues()
            (a, b) = self.points
            ia, ib = a['index'].value() - 1, b['index'].value() - 1
            if not (0 <= ia < len(cues) and 0 <= ib < len(cues)) or ia == ib:
                raise ValueError(tr('两个参考点要选不同的两句'))
            return ss.two_point_map(cues[ia].start_ms, a['target'].value() * 1000,
                                    cues[ib].start_ms, b['target'].value() * 1000)
        return ss.LinearMap()

    def mapping(self) -> ss.LinearMap | None:
        base = self.base_map()
        if base is None:
            return None
        return base.then(ss.LinearMap(1.0, self.offset.value() * 1000))

    # -- reactions ------------------------------------------------------------
    def _track_changed(self, *_args):
        cues = self.cues()
        self.auto_map = None
        for point, index in zip(self.points, (0, max(0, len(cues) - 1))):
            point['index'].blockSignals(True)
            point['index'].setRange(1, max(1, len(cues)))
            point['index'].setValue(index + 1)
            point['index'].blockSignals(False)
            point['target'].blockSignals(True)
            point['target'].setValue((cues[index].start_ms if cues else 0) / 1000)
            point['target'].blockSignals(False)
            self._point_changed(point, refresh=False)
        locked = self.track_id() in self.locked
        self.apply_button.setToolTip(tr('这条轨道已锁定，先解锁') if locked else '')
        if self.mode.currentData() == 'auto':
            self.auto_label.setText(tr('用媒体的语音起止和这条轨道的字幕起止做互相关，找出整体偏移和速率。'))
        self._refresh()

    def _mode_changed(self, *_args):
        keys = [key for key, _label in MODES]
        self.pages.setCurrentIndex(keys.index(self.mode.currentData()))
        self._refresh()

    def _point_changed(self, point, refresh=True):
        cues = self.cues()
        index = point['index'].value() - 1
        if 0 <= index < len(cues):
            point['caption'].setText(f"{clock(cues[index].start_ms)}  {cues[index].text[:30]}")
        if refresh:
            self._refresh()

    def _detect(self):
        if self.speech_source is None or self._job is not None:
            return
        self.detect_button.setEnabled(False)
        self.auto_label.setText(tr('正在读取语音并比对…'))
        speech = self.speech
        source = (lambda: speech) if speech is not None else self.speech_source
        self._job = _SpeechJob(source, self.intervals(), self)
        self._job.connect_ui(self._job.done, self._detected)
        self._job.start()

    def _detected(self, speech, estimate, error):
        self._job = None
        self.detect_button.setEnabled(True)
        if error or estimate is None:
            self.auto_label.setText(tr('没有检测成功：') + error)
            return
        self.speech = speech
        self.auto_map = estimate.mapping
        self.last_estimate = estimate
        if estimate.reason:
            self.auto_label.setText(tr(estimate.reason))
            self.auto_map = None
        else:
            level = tr('高') if estimate.confidence >= 1.5 else tr('中') if estimate.reliable else tr('低，建议手动核对')
            self.auto_label.setText(tr('检测到：整体{direction} {seconds} 秒，速率 ×{scale}；吻合度 {before} → {after}，可信度 {level}',
                                       direction=tr('往后挪') if estimate.mapping.offset_ms >= 0 else tr('往前挪'),
                                       seconds=f'{abs(estimate.mapping.offset_ms) / 1000:.3f}',
                                       scale=f'{estimate.mapping.scale:.5f}',
                                       before=f'{estimate.baseline:.2f}', after=f'{estimate.score:.2f}', level=level))
        self.strip.set_data(speech=speech)
        self._refresh()

    def _refresh(self, *_args):
        intervals = self.intervals()
        try:
            mapping = self.mapping()
            problem = ''
        except ValueError as exc:
            mapping, problem = None, str(exc)
        after = ss.retimed(intervals, mapping)[0] if mapping is not None else intervals
        last = max([end for _s, end in intervals + after] or [0])
        self.window.blockSignals(True)
        self.window.setRange(0, max(0, (last - WINDOW_MS) // 1000 + 1))
        self.window.blockSignals(False)
        if intervals and not self.window.value():
            self.window.setValue(max(0, intervals[0][0] - 5000) // 1000)
        self.strip.set_data(before=intervals, after=after, start_ms=self.window.value() * 1000)
        ready = mapping is not None and not mapping.identity and bool(intervals)
        self.apply_button.setEnabled(ready and self.track_id() not in self.locked)
        if problem:
            self.preview.setText(problem)
        elif mapping is None:
            self.preview.setText(tr('先点「开始检测」。'))
        elif not intervals:
            self.preview.setText(tr('这条轨道没有字幕。'))
        else:
            _new, clamped = ss.retimed(intervals, mapping)
            text = tr('{count} 条：第一句 {a} → {b}；最后一句 {c} → {d}；速率 ×{scale}，偏移 {offset} 秒',
                      count=len(intervals), a=clock(intervals[0][0]), b=clock(after[0][0]),
                      c=clock(intervals[-1][0]), d=clock(after[-1][0]), scale=f'{mapping.scale:.5f}',
                      offset=f'{mapping.offset_ms / 1000:+.3f}')
            if clamped:
                text += tr('；{count} 条会移到 0 秒之前，贴到开头', count=clamped)
            self.preview.setText(text)

    def _apply(self):
        try:
            mapping = self.mapping()
        except ValueError as exc:
            self.preview.setText(str(exc))
            return
        if mapping is None or mapping.identity or self.apply_cues is None:
            return
        track = self.track_id()
        if track in self.locked:
            return
        moved = {}
        for cue in self.project.cues:
            if cue.speaker_id == track:
                (start, end), = ss.retimed([(cue.start_ms, cue.end_ms)], mapping)[0]
                moved[cue.id] = cue.with_interval(start, end)
        cues = [moved.get(cue.id, cue) for cue in self.project.cues]
        self.apply_cues(cues, tr('字幕时间同步（{count} 条）', count=len(moved)))
        self.applied = (track, mapping, len(moved))
        self.accept()


def speech_source_for(page):
    """A callable that returns the media's speech activity (waveform cache first, else decode)."""
    project = page.project
    media = str(getattr(getattr(project, 'media', None), 'path', '') or '')

    def source():
        if not media or not Path(media).is_file():
            raise RuntimeError(tr('找不到这个工程的媒体文件'))
        timeline = getattr(page, 'timeline', None)
        finder = getattr(timeline, 'waveform_cache_for_source', None)
        cache = finder(media, 0) if callable(finder) else None
        if cache is not None and not getattr(cache.metadata, 'incomplete', False):
            levels = cache.metadata.levels
            finest = min(levels, key=lambda level: level.milliseconds_per_frame)
            duration = int(finest.frames * finest.milliseconds_per_frame
                           + float(cache.metadata.sample_timeline_origin_ms or 0))
            level, peaks = cache.read_window(0, duration, max(1, duration // 20))
            return ss.waveform_activity(peaks, frame_ms=level.milliseconds_per_frame,
                                        origin_ms=float(cache.metadata.sample_timeline_origin_ms or 0))
        from ..recognition.cache import decode_audio_to_array
        samples = decode_audio_to_array(media)
        samples = samples[0] if isinstance(samples, tuple) else samples
        return ss.samples_activity(samples, 16000)
    return source


def open_subtitle_sync(page, track_id: str = "") -> SubtitleSyncDialog | None:
    from ..design.studio_theme import studio_message_box
    project = getattr(page, 'project', None)
    if project is None or not project.cues:
        studio_message_box(page, QMessageBox.Icon.Information, tr('字幕时间同步'), tr('这个工程还没有字幕。'))
        return None
    if not track_id:
        from ..projects.studio_runtime_state import state_for
        selected = state_for(project).selected_cue_id or ''
        cue = next((c for c in project.cues if c.id == selected), None)
        track_id = cue.speaker_id if cue else ''

    def apply(cues, title, current=project):
        if getattr(page, 'project', None) is not current:
            return
        from ..timeline.caption_retime import RetimeCuesCommand
        page.undo_stack.push(RetimeCuesCommand(current, cues, dialog.mapping(), title, getattr(page, '_changed', None)))
        hint = getattr(page, '_show_studio_hint', None)
        if callable(hint):
            hint(title + tr('；可以撤销'))

    timeline = getattr(page, 'timeline', None)
    dialog = SubtitleSyncDialog(page, project=project, track_id=track_id, speech_source=speech_source_for(page),
                                apply=apply, playhead=lambda: getattr(timeline, 'playhead_ms', 0),
                                locked=getattr(timeline, 'locked_speakers', ()))
    dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
    dialog.show()
    return dialog
