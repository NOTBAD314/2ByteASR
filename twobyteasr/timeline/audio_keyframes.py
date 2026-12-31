"""Project-clock dB automation. Interpolation belongs to the point on the left."""
from __future__ import annotations

from bisect import bisect_left, bisect_right
from copy import deepcopy
from dataclasses import dataclass, field
from math import isfinite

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


def _part(curve, start, end):
    """The same loudness from ``start`` to ``end`` as points of its own. A smooth stretch that is broken off becomes short straight ones."""
    if start > end:
        return []
    inner = [point for point in curve.points if start <= point.time_ms <= end]
    points = {point.time_ms: point for point in inner}
    index = bisect_right(curve.times, start) - 1
    entered = curve.points[index] if 0 <= index < len(curve.points) - 1 and curve.times[index] < start else None
    leaving = inner[-1] if inner and inner[-1].time_ms < end and inner[-1].time_ms < curve.times[-1] else None if inner else entered
    points.setdefault(start, Keyframe(start, curve.at(start), entered.interpolation if entered else 'linear'))
    points.setdefault(end, Keyframe(end, curve.at(end)))
    for origin, first, last in ((entered, start, inner[0].time_ms if inner else end), (leaving, inner[-1].time_ms if inner else start, end)):
        if origin is not None and origin.interpolation == 'smooth':
            for step in range(8):
                at = first + (last - first) * step // 8
                points[at] = Keyframe(at, curve.at(at))
    return [points[time_ms] for time_ms in sorted(points)]


def without(curve, a, b):
    """``curve`` once ``a`` to ``b`` is cut out: every other moment keeps its loudness."""
    if not curve.points or b <= a or curve.times[-1] < a:
        return curve
    late = [Keyframe(point.time_ms - (b - a), point.db, point.interpolation) for point in curve.points if point.time_ms >= b]
    if curve.times[0] >= b:
        return GainCurve(tuple(late))
    before = _part(curve, min(curve.times[0], a - 1), a - 1) if a > 0 else []
    after = [Keyframe(point.time_ms - (b - a), point.db, point.interpolation) for point in _part(curve, b, max(curve.times[-1], b))]
    return GainCurve((*before, *after))


def retimed(curve, moved, *breaks):
    """``curve`` where the film was stretched or opened: ``moved`` says where a moment is now, and is even between ``breaks``."""
    if not curve.points:
        return curve
    edges = [min(curve.times[0], *breaks), *breaks, max(curve.times[-1], *breaks)]
    points = {}
    for start, end in zip(edges, edges[1:]):
        for point in _part(curve, start, end):
            at = max(0, round(moved(point.time_ms)))
            points[at] = Keyframe(at, point.db, point.interpolation)
    return GainCurve(tuple(points[at] for at in sorted(points)))


def opened(curve, at, width):
    """``curve`` with ``width`` of time put in at ``at``, as loud as it was there."""
    if not curve.points or curve.times[-1] <= at:
        return curve
    late = [Keyframe(point.time_ms + width, point.db, point.interpolation) for point in _part(curve, max(at, curve.times[0]), curve.times[-1])]
    if curve.times[0] >= at:
        return GainCurve(tuple(late))
    early = _part(curve, curve.times[0], at)
    return GainCurve((*early[:-1], Keyframe(at, curve.at(at)), *late))


def curves_follow(working, change, lanes, *, picture=True):
    """The curves after the film got shorter or longer. One drawn by hand belongs to the sound of its lane, so it follows
    where that did (``lanes``). The ducking of music answers the voice in the film, also where the music itself plays on."""
    bank = working.studio_state.get(KEY)
    if not bank:
        return
    changed = {}
    for lane, record in bank.items():
        changed[lane] = record = dict(record)
        for kind in KINDS:
            if record.get(kind) and (lane in lanes if kind == 'manual' else picture):
                record[kind] = change(GainCurve.from_rows(record[kind])).rows()
    working.studio_state[KEY] = changed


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

        def check_target(self, current):
            if (current is not project or not any(track.id == lane for track in current.audio_tracks)
                    or audio_track_locked(current, lane) or lane_record(current, lane) != before):
                raise ValueError('音量曲线或锁定状态已改变')

        def studio_proposal(self, current):
            self.check_target(current)
            state=project.studio_state
            old=state.get(KEY,{})
            updated=dict(old)
            if after:
                updated[lane]=after
            else:
                updated.pop(lane,None)
            records=[] if updated==old else [[['studio_state',KEY],[old] if KEY in state else [],
                                              [updated] if updated else []]]
            return records, (DirtyDomain.AUDIO_TRACKS | DirtyDomain.AUDIO_GAIN |
                             DirtyDomain.AUTOSAVE | DirtyDomain.TIMELINE_PIXELS)

        def apply(self, record):
            # A compatibility macro runs redo directly, bypassing studio_proposal.
            # Undo may need to restore a lane retired by removing its final key.
            if record is after:
                self.check_target(self.project)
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
            self.retired = lanes if len(project.audio_tracks) < len(lanes[0]) else None

        def redo(self):
            self.apply(after)

        def undo(self):
            self.apply(before)

    command=CurveCommand('修改音量关键帧' if kind == 'manual' else '修改 BGM 自动闪避')
    command.project=project
    return command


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
