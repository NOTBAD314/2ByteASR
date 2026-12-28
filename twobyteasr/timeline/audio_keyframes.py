"""Project-clock dB automation. Interpolation belongs to the point on the left."""
from __future__ import annotations

from bisect import bisect_left, bisect_right
from copy import deepcopy
from dataclasses import dataclass, field
from math import isfinite, sqrt

from .curve_cut import cut_out
from .studio_track_gain import MAX_GAIN_DB, MIN_GAIN_DB, audio_track_id, audio_track_locked

KEY = 'audio_keyframes'
KINDS = ('manual', 'duck')


@dataclass(frozen=True)
class Keyframe:
    time_ms: int
    db: float
    interpolation: str = 'linear'

    def __post_init__(self):
        if not isinstance(self.time_ms, int) or self.time_ms < 0:
            raise ValueError('关键帧位置必须为非负整数毫秒')
        if not isfinite(self.db) or not MIN_GAIN_DB <= self.db <= MAX_GAIN_DB:
            raise ValueError('关键帧增益超出范围')
        if self.interpolation not in ('linear', 'smooth', 'hold'):
            raise ValueError('未知插值类型')


@dataclass(frozen=True)
class GainCurve:
    points: tuple[Keyframe, ...] = ()
    times: tuple[int, ...] = field(init=False, repr=False, compare=False)

    def __post_init__(self):
        points = tuple(self.points)
        times = tuple(point.time_ms for point in points)
        if any(left >= right for left, right in zip(times, times[1:])):
            raise ValueError('关键帧时间必须严格递增')
        object.__setattr__(self, 'points', points)
        object.__setattr__(self, 'times', times)

    @classmethod
    def from_rows(cls, rows):
        return cls(tuple(Keyframe(*row) for row in rows))

    def rows(self):
        return [[point.time_ms, point.db, point.interpolation] for point in self.points]

    def at(self, time_ms):
        if not self.points:
            return 0.
        index = bisect_right(self.times, time_ms)
        if index == 0 or index == len(self.points):
            return self.points[0 if index == 0 else -1].db
        left, right = self.points[index - 1:index + 1]
        if left.interpolation == 'hold':
            return left.db
        progress = (time_ms - left.time_ms) / (right.time_ms - left.time_ms)
        if left.interpolation == 'smooth':
            progress = progress * progress * (3 - 2 * progress)
        return left.db + (right.db - left.db) * progress

    def window(self, start_ms, end_ms=None):
        first = max(0, bisect_right(self.times, start_ms) - 1)
        last = len(self.times) if end_ms is None else bisect_left(self.times, end_ms) + 1
        return GainCurve(self.points[first:last])

    def without(self, start_ms, end_ms):
        """The curve once ``[start_ms, end_ms)`` is cut out of the timeline: every kept moment stays as loud."""
        return GainCurve.from_rows(cut_out(self.rows(), start_ms, end_ms, self.at, self._part))

    def _part(self, left, right, low, high):
        """Half of a smooth step has no name of its own: straight lines, at most 0.05 dB off."""
        if left[2] != 'smooth':
            return [[low, self.at(low), left[2]]]
        rise = max(abs(right[1] - left[1]), 1e-6)
        step = max(1, int((right[0] - left[0]) * sqrt(8 * .05 / (6 * rise))))
        return [[time, self.at(time), 'linear'] for time in range(low, high, step)]


def lane_record(project, lane):
    return project.studio_state.get(KEY, {}).get(audio_track_id(project, lane), {})


def track_curve(project, lane, kind='manual'):
    if kind not in KINDS:
        raise ValueError('未知音量包络')
    return GainCurve.from_rows(lane_record(project, lane).get(kind, ()))


def replace_curve_command(project, lane, kind, curve, *, settings=None):
    from PySide6.QtGui import QUndoCommand
    from ..projects.studio_runtime_state import DirtyDomain, state_for
    lane = audio_track_id(project, lane)
    if kind not in KINDS or not any(track.id == lane for track in project.audio_tracks):
        raise ValueError('找不到要编辑的音轨或包络')
    if audio_track_locked(project, lane):
        raise ValueError('请先解锁音轨')
    before = deepcopy(lane_record(project, lane))
    after = deepcopy(before)
    if curve.points:
        after[kind] = curve.rows()
    else:
        after.pop(kind, None)
    if settings is not None:
        after['duck_settings'] = deepcopy(settings)

    class CurveCommand(QUndoCommand):
        retired = None

        def apply(self, record):
            lanes = (list(project.audio_tracks), list(project.av_track_groups))
            dirty = DirtyDomain.AUDIO_TRACKS | DirtyDomain.AUDIO_GAIN | DirtyDomain.AUTOSAVE | DirtyDomain.TIMELINE_PIXELS
            with state_for(project).transaction(project, action_id=self.text(), dirty=dirty, snapshot_cues=False):
                if self.retired:
                    project.audio_tracks, project.av_track_groups = map(list, self.retired)
                bank = project.studio_state.setdefault(KEY, {})
                if record:
                    bank[lane] = deepcopy(record)
                else:
                    bank.pop(lane, None)
                if not bank:
                    project.studio_state.pop(KEY, None)
            # Without its last key, an empty lane of silent pictures is a default one again; validation takes it away.
            self.retired = lanes if len(project.audio_tracks) < len(lanes[0]) else None

        def redo(self):
            self.apply(after)

        def undo(self):
            self.apply(before)

    return CurveCommand('修改音量关键帧' if kind == 'manual' else '修改 BGM 自动闪避')


def edit_keyframe_command(project, lane, *, kind='manual', previous_ms=None, point=None):
    points = {item.time_ms: item for item in track_curve(project, lane, kind).points}
    if previous_ms is not None and points.pop(previous_ms, None) is None:
        raise ValueError('关键帧已不存在')
    if point is not None:
        if point.time_ms in points:
            raise ValueError('该时刻已有关键帧')
        points[point.time_ms] = point
    curve = GainCurve(tuple(points[time_ms] for time_ms in sorted(points)))
    return replace_curve_command(project, lane, kind, curve)
