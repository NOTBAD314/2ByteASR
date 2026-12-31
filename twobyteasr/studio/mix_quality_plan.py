"""Plan reversible project-clock gain curves. No transport or project mutation here."""
from __future__ import annotations

from dataclasses import dataclass
import math

import numpy as np

from ..playback.audio_ducking import DuckingSettings, ducking_curve
from ..playback.project_loudness import match_gain
from ..timeline.audio_keyframes import GainCurve, Keyframe
from .mix_quality import BACKGROUND, CEILING, Report, db, spans
from .mix_quality_scan import HOP


@dataclass(frozen=True)
class Scheme:
    lift: float
    balance: int
    depth: float
    fade: int
    attack: int
    hold: int
    release: int
    target: float
    threshold: float = -43.

    def __post_init__(self):
        if not (-6 <= self.lift <= 6 and 0 <= self.balance <= 100 and 0 <= self.depth <= 18
                and 0 <= self.fade <= 30 and 15 <= self.attack <= 400 and 100 <= self.hold <= 1500
                and 100 <= self.release <= 2500 and -30 <= self.target <= -10 and -55 <= self.threshold <= -18
                and all(type(n) is int for n in (self.fade, self.attack, self.hold, self.release))):
            raise ValueError('混音参数超出范围')


PRESETS = {
    '游戏精华': Scheme(2., 65, 10., 6, 60, 260, 460, -14.),
    '多人聊天': Scheme(1., 90, 7., 5, 90, 320, 550, -16.),
    '访谈': Scheme(0., 80, 8., 8, 100, 360, 620, -16.),
    '配音': Scheme(1.5, 50, 12., 5, 50, 200, 420, -14.),
    '教学': Scheme(1., 75, 9., 7, 80, 320, 520, -16.),
}


@dataclass(frozen=True)
class Plan:
    identity: str
    region: tuple[int, int]
    curves: dict[str, GainCurve]
    voices: dict[tuple[str, str], float]
    duck: dict[str, float]
    fades: tuple[tuple[str, int], ...]
    trim: float
    limited: bool
    advice: dict | None
    warnings: tuple[str, ...]
    previous: dict[str, GainCurve]

    def combined(self):
        return {k: _combine(self.previous[k], delta) if k in self.previous else delta
                for k, delta in self.curves.items()}


def _curve(points):
    return GainCurve(tuple(Keyframe(int(t), float(max(-60., min(24., points[t])))) for t in sorted(points)))


def _combine(*curves):
    times = set().union(*(curve.times for curve in curves))
    return _curve({t: sum(c.at(t) for c in curves) for t in times})


def _restrict(curve, start, end, duration):
    """Zero outside the half-open selection. Soften only the two *inside* edges."""
    if not curve.points:
        return curve
    length = min(35, (end-start)//2)
    first = start+length if start else 0
    last = end-length if end < duration else duration
    points = {t: curve.at(t) for t in (*curve.times, first, last) if first <= t <= last}
    if start:
        points[start] = 0.
    if end < duration:
        points[end] = 0.
    return _curve(points) if any(abs(x) > .001 for x in points.values()) else GainCurve()


def _person_curve(report, lane, scheme, shifts, start, end):
    speakers = [s for s in report.speakers if s.lane == lane]
    points = {}
    # One level per speaker, never an instantaneous compressor following each syllable.
    for speaker in speakers:
        adjustment = float(np.clip(-21.-speaker.db, -7., 6.))*scheme.balance/100
        gain = round(float(np.clip(scheme.lift+adjustment, -9., 6.)), 2)
        if len(speakers) == 1 and speaker.name == report.measured.snapshot.labels[lane]:
            shifts[lane, speaker.name] = gain
            return _curve({0: gain})
        for a, b in speaker.spans:
            if b <= start or a >= end:
                continue
            shifts[lane, speaker.name] = gain
            ramp = min(45, (b-a)//2)
            points.update({a: 0., a+ramp: gain, b-ramp: gain, b: 0.})
    return _curve(points)


def _voice_activity(report, scheme):
    # The original detector computes one RMS value per 20 ms. The proxy below has
    # exactly one sample per such window, including the last partial window.
    activity = np.zeros_like(report.voice)
    for a, b in spans(report.voice >= 10**(scheme.threshold/10), minimum=3, bridge=3):
        activity[a:b] = 1.
    return activity


def _duck(report, scheme, role, start, end):
    # The detector and its release history belong to the speaker bus, not to
    # each target. Reuse the exact full curve when inspecting another region.
    if not scheme.depth:
        return GainCurve(), 0.
    key = (scheme.threshold, scheme.attack, scheme.hold, scheme.release)
    if key not in report.duck_cache:
        activity = _voice_activity(report, scheme)
        active = (activity > 0) & (report.background > 1e-6) & (report.voice > 1e-5)
        margin = 6.
        shape = GainCurve()
        if active.any():
            margin = float(np.percentile(db(report.voice[active]) - db(report.background[active]), 30))
            settings = DuckingSettings(-6., 1., scheme.attack, scheme.release, scheme.hold, HOP)
            shape = ducking_curve(activity, 1000//HOP, settings)
        report.duck_cache.clear()
        report.duck_cache[key] = shape, margin
    shape, margin = report.duck_cache[key]
    amount = min(scheme.depth, max(0., 6.-margin))
    depth = round(amount * {'music': 1., 'game': .8, 'effect': .5}[role], 2)
    local = shape.window(start, end)
    return _curve({p.time_ms: p.db*depth for p in local.points}), depth


def _fade(cuts, length):
    # Approximate a linear amplitude ramp in the existing dB envelope. Do not leave
    # a gap at the join and do not shorten either source.
    points = {}
    for i, t in enumerate(cuts):
        side = min(length, (t-cuts[i-1])//2 if i else t,
                   (cuts[i+1]-t)//2 if i+1 < len(cuts) else length)
        if side < 1:
            continue
        for n in sorted({1, max(1, side//3), max(1, side*2//3), side}):
            points[t-n] = points[t+n] = 20*math.log10(n/side)
        points[t] = -48.
    return _curve(points)


def _gain_bounds(curve, count, offset):
    if not curve.points:
        return 1., 0.
    # All generated curves interpolate linearly in dB. Include knots inside a bin.
    points = np.array([p.db for p in curve.points])
    edges = np.interp((np.arange(count+1)+offset)*HOP, curve.times, points)
    hi = np.maximum(edges[:-1], edges[1:])
    lo = np.minimum(edges[:-1], edges[1:])
    indices = np.clip(np.array(curve.times)//HOP-offset, 0, count-1)
    np.maximum.at(hi, indices, points)
    np.minimum.at(lo, indices, points)
    upper = 10**(hi/20)
    return upper, np.maximum(np.abs(upper-1), np.abs(10**(lo/20)-1))


def _headroom(report, curves, region):
    """Conservative peak estimate; one slow trim per cluster, no sample limiter."""
    start, end = region
    offset = start//HOP
    section = slice(offset, (end+HOP-1)//HOP)
    mix = report.measured.mix.section(section)
    fixed = np.zeros_like(mix.peak)
    changed = np.zeros_like(fixed)
    delta = np.zeros_like(fixed)
    boost = np.ones_like(fixed)
    for lane, data in report.measured.tracks.items():
        peak = data.peak[section]
        if lane not in curves:
            fixed += peak
            continue
        hi, diff = _gain_bounds(curves[lane], len(fixed), offset)
        changed += peak*hi
        delta += peak*diff
        np.maximum(boost, hi, out=boost)
    ratio = np.clip(mix.tp / np.maximum(mix.peak, 1e-8), 1., 2.)
    upper = np.minimum((fixed+changed)*ratio, mix.tp+delta*ratio)
    wanted = 10**(-1.5/20)
    needs = (upper > wanted) & (changed > 1e-5)
    points = {}
    limited = bool(np.any((mix.tp > wanted) & (fixed >= wanted)))
    for a, b in spans(needs, bridge=35):
        room = wanted - fixed[a:b]*ratio[a:b]
        # Do not counter a locked over-loud track by silencing the rest.
        valid = (room > 0) & needs[a:b]
        blocked = (room <= 0) & needs[a:b]
        gain = 0.
        if blocked.any():
            # The fixed tracks have already used the headroom. Do not add a
            # positive lift on top, even though the bus cannot be repaired here.
            limited = True
            gain = -20*math.log10(float(boost[a:b][blocked].max()))
        if valid.any():
            reduction = (upper[a:b][valid]-wanted) / (changed[a:b][valid]*ratio[a:b][valid])
            gain = min(gain, 20*math.log10(max(.01, 1.-float(reduction.max()))))
        if gain >= 0:
            continue
        limited |= gain < -9.
        trim = max(-9., math.floor(gain*4)/4)
        left, right = (offset+a)*HOP, (offset+b)*HOP
        points.update({max(0, left-70): 0., left: trim, right+160: trim, right+600: 0.})
    return _curve(points), limited


def _unused(curve, start, end):
    # Only our own last, linear automation can be extended. Never overwrite a
    # prior adjustment or insert knots into a smooth/hold curve drawn by hand.
    return (curve and not curve.at(start) and not curve.at(end) and
            all(p.interpolation == 'linear' and (not p.db or not start < p.time_ms < end)
                for p in curve.points))


def plan(report: Report, scheme: Scheme, region=None, *, owned=None):
    measured = report.measured
    snap = measured.snapshot
    start, end = region or (0, snap.duration)
    if not 0 <= start < end <= snap.duration or end-start < 2:
        raise ValueError('所选时段太短或超出工程，请重新选择')
    shifts, duck, curves, fades = {}, {}, {}, []
    warnings = list(report.notices)
    previous = {}
    for lane, role in report.roles.items():
        if role == 'other':
            continue
        if lane in snap.protected:
            prior = (owned or {}).get(lane)
            if snap.protected[lane] != '已有自动包络' or not _unused(prior, start, end):
                continue
            previous[lane] = prior
        base = GainCurve()
        if role == 'voice':
            base = _person_curve(report, lane, scheme, shifts, start, end)
        elif role in BACKGROUND:
            base, duck[lane] = _duck(report, scheme, role, start, end)
        cuts = []
        if scheme.fade:
            cuts = [t for key, t in snap.cuts if key == lane and start < t < end]
            fades.extend((lane, t) for t in cuts)
        curves[lane] = _restrict(_combine(base, _fade(cuts, scheme.fade)), start, end, snap.duration)
    guard, limited = _headroom(report, curves, (start, end))
    result = {}
    for lane, curve in curves.items():
        local = _restrict(_combine(curve, guard), start, end, snap.duration)
        if local.points:
            result[lane] = local
    if limited:
        warnings.insert(0, '峰值可能仍然过高，请检查保留的音轨并复测输出。')
    if snap.protected:
        warnings.append('保留 ' + '、'.join(f'{k}（{v}）' for k, v in snap.protected.items()))
    advice = None
    if measured.integrated is not None and measured.true_peak is not None:
        advice = match_gain(measured.integrated, measured.true_peak, scheme.target, CEILING)
    return Plan(snap.identity, (start, end), result, shifts, duck, tuple(fades),
                min((p.db for p in guard.points), default=0.), limited, advice, tuple(warnings), previous)


def with_curves(snapshot, proposal):
    """The same additive track envelopes that capture_audio_graph will publish on adoption."""
    if proposal.identity != snapshot.identity:
        raise ValueError('声音已更改，请重新检查')
    for layer in snapshot.layers:
        curve = proposal.curves.get(layer['audio_track_id'])
        if not curve:
            yield layer
            continue
        points = curve.window(layer['timeline_in_ms'], layer['timeline_out_ms']).rows()
        yield dict(layer, audio_envelopes=[*layer['audio_envelopes'], dict(role='track_gain', points=points)])


def adopt(project, stack, proposal):
    from .highlight_mix import commit
    from .mix_quality_scan import freeze
    if not proposal.curves:
        raise ValueError('所选时段没有需要调整的音轨')
    if freeze(project).identity != proposal.identity:
        raise ValueError('声音、锁定状态或说话人已改变，请重新检查')
    curves = proposal.combined()
    commit(project, stack, curves, previous=proposal.previous)
    from ..timeline.audio_keyframes import track_curve
    if any(track_curve(project, lane, 'duck') != curve for lane, curve in curves.items()):
        raise ValueError('工程没有接受这组混音，请检查锁定状态')
