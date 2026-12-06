"""PiP poses in clip.effects use original asset milliseconds, not project time.

Each key stores an absolute VideoTransform pose and the easing leaving it.
Trimming, splitting, moving and changing speed do not rebase these keys. Hold
the nearest pose outside the curve. Transitions use their own project clock.
"""

from __future__ import annotations

import math
from bisect import bisect_right
from collections.abc import Mapping
from copy import deepcopy
from fractions import Fraction

from PySide6.QtCore import Qt
from PySide6.QtGui import QUndoCommand
from PySide6.QtWidgets import (
    QComboBox, QDialog, QDoubleSpinBox, QFormLayout, QHBoxLayout, QLabel,
    QPushButton, QVBoxLayout,
)

from ..projects.studio_runtime_state import DirtyDomain, state_for
from .clip_time_mapper import project_to_source, project_to_source_exact
from .studio_clip_edit import video_track_locked


EFFECT_KEY = 'pip_keyframes'
CURVES = ('linear', 'ease-in-out', 'spring')
_FIELDS = {
    'position_x': ('水平位置', -4., 5., .5), 'position_y': ('垂直位置', -4., 5., .5),
    'scale_x': ('水平缩放', .01, 20., 1.), 'scale_y': ('垂直缩放', .01, 20., 1.),
    'rotation': ('旋转 (°)', 0., 360., 0.), 'opacity': ('透明度', 0., 1., 1.),
}
_ABSENT = object()


def _bounded(field, value):
    _, low, high, default = _FIELDS[field]
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return default
    if not math.isfinite(number):
        return default
    return number % 360. if field == 'rotation' else min(high, max(low, number))


def _key(source_ms, pose, curve='linear'):
    return {'source_ms': int(source_ms), 'curve': curve if curve in CURVES else 'linear',
            **{field: _bounded(field, pose.get(field)) for field in _FIELDS}}


def _progress(curve, fraction):
    if curve == 'ease-in-out':
        return fraction * fraction * (3. - 2. * fraction)
    if curve == 'spring':
        return 1. - (1. - fraction) ** 3 * math.cos(2. * math.pi * fraction)
    return fraction


class PoseCurve:
    """Compile once per effects-list replacement; sample in O(log keys)."""

    def __init__(self, records):
        by_time = {}
        for record in records if isinstance(records, (list, tuple)) else ():
            if not isinstance(record, Mapping):
                continue
            try:
                time_ms = max(0, int(record['source_ms']))
            except (KeyError, ValueError, TypeError, OverflowError):
                continue
            by_time[time_ms] = _key(time_ms, record, record.get('curve'))
        self.times = tuple(sorted(by_time))
        self.frames = tuple(by_time[stamp] for stamp in self.times)

    def pose_at(self, source_ms):
        if not self.times:
            return {}
        right = bisect_right(self.times, source_ms)
        left_key = self.frames[max(0, right - 1)]
        if right in (0, len(self.times)) or left_key['source_ms'] == source_ms:
            return {field: left_key[field] for field in _FIELDS}
        right_key = self.frames[right]
        fraction = float((source_ms - left_key['source_ms']) /
                         (right_key['source_ms'] - left_key['source_ms']))
        progress = _progress(left_key['curve'], fraction)
        pose = {}
        for field in _FIELDS:
            difference = right_key[field] - left_key[field]
            if field == 'rotation' and abs(difference) > 180.:
                difference -= math.copysign(360., difference)
            pose[field] = _bounded(field, left_key[field] + difference * progress)
        return pose

    def transform_at(self, source_ms, base_transform):
        """Return a native transform, including anchor/fit, BEFORE transition FX."""
        base = base_transform if isinstance(base_transform, Mapping) else vars(base_transform)
        return {**base, **self.pose_at(source_ms)}


def sample_transform(effects, source_ms, base_transform):
    """One-shot preview/export sampler. For a render loop cache PoseCurve instead."""
    return PoseCurve(effects.get(EFFECT_KEY)).transform_at(source_ms, base_transform)


def sample_frame_graph(graph, milliseconds):
    """Bake only active keyed poses into a private still-frame graph before compositing."""
    from .studio_transitions import transition_windows

    project_time = Fraction(str(milliseconds)) / 1000
    windows = None
    for track in graph.get('video_tracks', ()):
        if not track.get('enabled', True):
            continue
        for clip in track['clips']:
            effects = clip.get('effects') or {}
            if not effects.get(EFFECT_KEY) or not clip.get('enabled', True):
                continue
            if windows is None:
                windows = transition_windows(graph, 'video')
            timing = windows.get((track['id'], clip['id']), clip)
            source_time = project_to_source_exact(timing, project_time)
            if source_time is not None:
                clip['transform'] = sample_transform(effects, source_time * 1000, clip.get('transform') or {})
    return graph


def integrate_preview(page):
    """Install once per Studio page, also for reopened projects; never drive transport."""
    native = getattr(page, '_multitrack_preview_layers', None)
    if not callable(native):
        return False
    if getattr(native, '_samples_pip', False):
        return True
    from ..playback.playback_plan import playback_plan
    from .studio_transitions import transition_gain

    cache = {}

    def resolve(timeline_ms):
        nonlocal cache
        layers = native(timeline_ms)
        active = {}
        windows = None
        for layer in layers:
            effects = layer.get('effects') or {}
            records = effects.get(EFFECT_KEY)
            if not records:
                continue
            identity = (layer['track_id'], layer['clip_id'])
            cached = cache.get(identity)
            if cached is None or cached[0] is not records:
                cached = (records, PoseCurve(records))
            active[identity] = cached
            pose = cached[1].pose_at(layer['source_ms'])
            if not pose:
                continue
            overrides = getattr(page, '_video_transform_preview_overrides', {}).get(layer['clip_id'], {})
            transform = {**layer['transform'], **pose, **overrides}
            fx = layer.get('transition_fx')
            if fx is None:
                if windows is None:
                    windows = playback_plan(page.project).windows
                window = windows.get(identity, windows.get(layer['clip_id'], {}))
                envelopes = window.get('envelopes', ())
                gain = transition_gain(envelopes, timeline_ms) if envelopes else 1.
            else:
                gain = fx['opacity']
            transform['opacity'] = _bounded('opacity', transform['opacity']) * gain
            layer['transform'] = transform
            layer['effects'] = {key: value for key, value in effects.items() if key != EFFECT_KEY}
        cache = active
        return layers

    resolve._samples_pip = True
    page._multitrack_preview_layers = resolve
    return True


def _hint(page, message):
    show = getattr(page, '_show_studio_hint', None)
    if callable(show):
        show(message)


def _selection(page):
    project = getattr(page, 'project', None)
    if project is not None:
        track, clip = page._selected_video_clip()
        if track is not None and clip is not None:
            if video_track_locked(project, track):
                _hint(page, '请先解锁所选视频轨。')
            elif clip.source_out_ms <= clip.source_in_ms or clip.timeline_out_ms <= clip.timeline_in_ms:
                _hint(page, '所选镜头没有可编辑的画面。')
            else:
                return project, track, clip
            return None
    _hint(page, '请先在时间轴选中一个视频镜头。')
    return None


def _snapshot(value):
    return _ABSENT if value is _ABSENT else deepcopy(value)


class _ChangeKeys(QUndoCommand):
    def __init__(self, project, track, clip, frames, label):
        super().__init__(label)
        self.project = project
        self.track_id, self.clip_id = track.id, clip.id
        self.before = _snapshot(clip.effects.get(EFFECT_KEY, _ABSENT))
        self.after = deepcopy(frames) if frames else _ABSENT

    def _write(self, value):
        project = self.project
        track = next((item for item in project.video_tracks if item.id == self.track_id), None)
        clip = next((item for item in track.clips if item.id == self.clip_id), None) if track else None
        if clip is None:
            return
        dirty = DirtyDomain.VIDEO_COMPOSITION | DirtyDomain.TIMELINE_PIXELS | DirtyDomain.AUTOSAVE
        with state_for(project).transaction(project, action_id='pip_keyframes', dirty=dirty,
                                            snapshot_cues=False):
            effects = dict(clip.effects)
            if value is _ABSENT:
                effects.pop(EFFECT_KEY, None)
            else:
                effects[EFFECT_KEY] = deepcopy(value)
            clip.effects = effects

    def redo(self):
        self._write(self.after)

    def undo(self):
        self._write(self.before)


def _commit(page, target, frames, label):
    project, track, clip = target
    previous = clip.effects.get(EFFECT_KEY, _ABSENT)
    if previous == (frames if frames else _ABSENT):
        return False
    integrate_preview(page)
    page.undo_stack.push(_ChangeKeys(project, track, clip, frames, label))
    return True


def _pop_frames(clip):
    start = clip.source_in_ms
    end = project_to_source(clip, min(clip.timeline_in_ms + 300, clip.timeline_out_ms - 1))
    if end is None or end <= start:
        return None
    curve = PoseCurve(clip.effects.get(EFFECT_KEY))
    entry = curve.transform_at(end, clip.transform)
    initial = dict(entry, opacity=0., scale_x=entry['scale_x'] * .65, scale_y=entry['scale_y'] * .65)
    after = bisect_right(curve.times, end)
    outgoing = curve.frames[after - 1]['curve'] if after else 'linear'
    kept = {frame['source_ms']: frame for frame in curve.frames if not start <= frame['source_ms'] <= end}
    kept[start] = _key(start, initial, 'spring')
    kept[end] = _key(end, entry, outgoing)
    return [kept[stamp] for stamp in sorted(kept)]


def apply_pop(page):
    """Replace at most the first 300 project ms of the selected clip with a spring-in."""
    target = _selection(page)
    if target is None:
        return False
    frames = _pop_frames(target[2])
    if frames is None:
        _hint(page, '镜头太短，无法容纳两个不同的来源时间。')
        return False
    changed = _commit(page, target, frames, '画中画：弹入')
    if changed:
        _hint(page, '已应用弹入：实时预览和播放头贴图使用关键帧；普通成片导出暂不应用。')
    return changed


class _KeyEditor(QDialog):
    def __init__(self, page, target):
        super().__init__(page)
        from ..design.studio_theme import apply_secondary_surface_theme
        apply_secondary_surface_theme(self)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setWindowTitle('画中画关键帧')
        self.page = page
        self.project, track, self.clip = target
        self.track_id = track.id
        self.original = _snapshot(self.clip.effects.get(EFFECT_KEY, _ABSENT))
        self.bounds = self.clip.source_in_ms, self.clip.source_out_ms
        self.curve = PoseCurve(self.original)
        playhead = min(max(page.timeline.playhead_ms, self.clip.timeline_in_ms), self.clip.timeline_out_ms - 1)
        self.cursor = project_to_source(self.clip, playhead)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel('以素材来源毫秒定位；剪短不会删除范围外的帧。'))
        layout.addWidget(QLabel('关键帧用于实时预览和播放头贴图；普通成片导出暂不应用。'))
        form = QFormLayout()
        layout.addLayout(form)
        self.keys = QComboBox()
        self.keys.addItem(f'取播放头位置（{self.cursor} ms）', None)
        for stamp in self.curve.times:
            if self.bounds[0] <= stamp < self.bounds[1]:
                self.keys.addItem(f'{stamp} ms', stamp)
        form.addRow('选择关键帧', self.keys)
        self.stamp = QDoubleSpinBox(decimals=0, minimum=self.bounds[0], maximum=self.bounds[1] - 1)
        self.stamp.setSuffix(' ms')
        form.addRow('来源时间', self.stamp)
        self.fields = {}
        for field, (label, low, high, _) in _FIELDS.items():
            control = QDoubleSpinBox(decimals=5, minimum=low, maximum=high)
            control.setSingleStep(1. if field == 'rotation' else .05)
            self.fields[field] = control
            form.addRow(label, control)
        self.easing = QComboBox()
        for label, curve in zip(('线性', '缓入缓出', '弹簧'), CURVES):
            self.easing.addItem(label, curve)
        form.addRow('到下一帧的曲线', self.easing)
        buttons = QHBoxLayout()
        layout.addLayout(buttons)
        self.save = QPushButton('保存关键帧')
        self.delete = QPushButton('删除选中帧')
        self.pop = QPushButton('应用弹入')
        self.pop.setToolTip('用弹入关键帧替换镜头开头最多 300 毫秒内的帧；可撤销。')
        cancel = QPushButton('取消')
        for button in (self.save, self.delete, self.pop, cancel):
            buttons.addWidget(button)
        self.keys.setCurrentIndex(max(0, self.keys.findData(self.cursor)))
        self._load()
        self.keys.currentIndexChanged.connect(self._load)
        self.save.clicked.connect(lambda: self._apply('save'))
        self.delete.clicked.connect(lambda: self._apply('delete'))
        self.pop.clicked.connect(lambda: self._apply('pop'))
        cancel.clicked.connect(self.reject)

    def _load(self):
        selected = self.keys.currentData()
        stamp = self.cursor if selected is None else selected
        self.stamp.setValue(stamp)
        pose = self.curve.transform_at(stamp, self.clip.transform)
        for field, control in self.fields.items():
            control.setValue(pose[field])
        after = bisect_right(self.curve.times, stamp)
        easing = self.curve.frames[after - 1]['curve'] if after else 'linear'
        self.easing.setCurrentIndex(self.easing.findData(easing))
        self.delete.setEnabled(selected is not None)

    def _apply(self, action):
        target = _selection(self.page)
        if target is None:
            self.reject()
            return
        project, track, clip = target
        if (project is not self.project or track.id != self.track_id or clip is not self.clip
                or self.bounds != (clip.source_in_ms, clip.source_out_ms)
                or clip.effects.get(EFFECT_KEY, _ABSENT) != self.original):
            _hint(self.page, '镜头或关键帧已更改，请重新打开编辑器。')
            self.reject()
            return
        if action == 'pop':
            apply_pop(self.page)
        else:
            frames = {frame['source_ms']: frame for frame in self.curve.frames}
            selected = self.keys.currentData()
            stamp = int(self.stamp.value())
            if action == 'save' and selected is not None and stamp != selected and stamp in frames:
                _hint(self.page, '目标时间已有关键帧，请选择该帧再编辑。')
                return
            if selected is not None:
                frames.pop(selected)
            if action == 'save':
                values = {field: control.value() for field, control in self.fields.items()}
                frames[stamp] = _key(stamp, values, self.easing.currentData())
            label = '画中画：保存关键帧' if action == 'save' else '画中画：删除关键帧'
            _commit(self.page, target, [frames[time] for time in sorted(frames)], label)
        self.accept()


def edit_keyframes(page):
    """Open a modeless editor at the selected clip/playhead without seeking or pausing."""
    target = _selection(page)
    if target is None:
        return None
    integrate_preview(page)
    previous = getattr(page, '_pip_key_editor', None)
    if previous is not None:
        previous.reject()
    editor = _KeyEditor(page, target)
    page._pip_key_editor = editor
    editor.finished.connect(lambda: setattr(page, '_pip_key_editor', None))
    editor.show()
    return editor
