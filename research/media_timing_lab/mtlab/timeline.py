"""The reference answer: which source frame, which source sample and which cue belong where.

Four *rules* turn a cut point into a picture. They agree when every cut lies exactly on a
picture edge and differ otherwise, so an answer always names its rule:

``start``   an output frame shows what is on the timeline at the instant the frame begins.
``snap``    ``start``, but a point stored in whole milliseconds is treated as the picture edge it
            was rounded from: nothing that overlaps the kept range by no more than the rounding
            error is shown. This is the lab's default.
``center``  an output frame shows what is on the timeline at its middle, so a cut a few
            milliseconds inside a frame falls to the nearest edge.
``trim``    ``start``, but only source frames that *begin* at or after the in point are used, which
            is what FFmpeg's ``trim`` filter leaves. A picture already on screen at the cut is lost
            and the next one is shown in its place.
"""
from __future__ import annotations

from bisect import bisect_left
from dataclasses import dataclass, field, replace
from fractions import Fraction
import json

from .audio import AudioTrack
from .domains import Domain, Instant
from .timebase import MS, NEAR_AWAY, as_fraction, ceil, floor, show, to_int
from .video import VideoTrack

START, SNAP, CENTER, TRIM = 'start', 'snap', 'center', 'trim'
RULES = (START, SNAP, CENTER, TRIM)
GAP = -1


@dataclass(frozen=True)
class Clip:
    source: str
    tl_in: Fraction
    tl_out: Fraction
    src_in: Fraction
    rate: Fraction = Fraction(1)
    src_out: Fraction | None = None      # None: exactly what the range and rate say
    layer: int = 0
    gain: float = 1.0
    stream: int = 0                      # audio stream ordinal

    def __post_init__(self):
        for name in ('tl_in', 'tl_out', 'src_in', 'rate'):
            object.__setattr__(self, name, as_fraction(getattr(self, name)))
        if self.src_out is None:
            object.__setattr__(self, 'src_out', self.src_in + (self.tl_out - self.tl_in) * self.rate)
        else:
            object.__setattr__(self, 'src_out', as_fraction(self.src_out))
        if self.tl_out <= self.tl_in or self.rate <= 0:
            raise ValueError(f'empty or backwards clip: {self}')

    def to_source(self, project: Fraction) -> Fraction:
        return self.src_in + (project - self.tl_in) * self.rate

    def to_project(self, source: Fraction) -> Fraction:
        return self.tl_in + (source - self.src_in) / self.rate


@dataclass(frozen=True)
class Cue:
    begin: Fraction
    end: Fraction
    index: int = 0
    text: str = ''

    def __post_init__(self):
        object.__setattr__(self, 'begin', as_fraction(self.begin))
        object.__setattr__(self, 'end', as_fraction(self.end))


@dataclass(frozen=True)
class Source:
    video: VideoTrack | None = None
    audio: tuple = ()                    # one AudioTrack per stream
    path: str = ''
    key: int = 0                         # identity written into every picture and into the sound


@dataclass(frozen=True)
class Plan:
    fps: Fraction
    clips: tuple
    duration: Fraction
    start: Fraction = Fraction(0)        # first project instant that is exported
    sound: tuple | None = None           # None: the sound of the video clips
    cues: tuple = ()
    sample_rate: int = 48000
    quantum: Fraction = MS               # step in which the project stores its points; 0 = exact
    name: str = ''

    def __post_init__(self):
        for name in ('fps', 'duration', 'start', 'quantum'):
            object.__setattr__(self, name, as_fraction(getattr(self, name)))
        for name in ('clips', 'cues'):
            object.__setattr__(self, name, tuple(getattr(self, name)))
        if self.sound is not None:
            object.__setattr__(self, 'sound', tuple(self.sound))

    # -------------------------------------------------------- the output lattice

    def lead(self, rule: str) -> Fraction:
        """How far after a frame's own beginning the timeline is looked at."""
        return {SNAP: self.quantum / 2, CENTER: 1 / (2 * self.fps)}.get(rule, Fraction(0))

    def first_frame(self, project: Fraction, rule: str = SNAP) -> int:
        """The first output frame that belongs to something starting at ``project``."""
        return ceil((project - self.start - self.lead(rule)) * self.fps)

    def frame_time(self, index: int) -> Fraction:
        return self.start + Fraction(index) / self.fps

    def frame_count(self, rule: str = SNAP) -> int:
        return max(1, self.first_frame(self.start + self.duration, rule))

    def sample_count(self) -> int:
        return to_int(self.duration * self.sample_rate, NEAR_AWAY)

    # -------------------------------------------------------- pictures

    def clip_frames(self, clip: Clip, rule: str = SNAP):
        """Half-open range of output frames a clip owns, clipped to the export."""
        count = self.frame_count(rule)
        low = min(max(0, self.first_frame(clip.tl_in, rule)), count)
        high = min(max(0, self.first_frame(clip.tl_out, rule)), count)
        return low, max(low, high)

    def kept(self, clip: Clip, track: VideoTrack, slack: Fraction | None = None):
        """First and last source frame that really belong to the kept range (rule ``snap``).

        ``slack``: how much of a frame must be inside before it counts, half a storage step by default.
        """
        slack = self.quantum / 2 if slack is None else slack
        low = track.held(clip.src_in + slack)
        tick = (clip.src_out - slack + track.origin) / track.time_base
        high = bisect_left(track.pts, tick) - 1
        return low, max(low, high)

    def chooser(self, clip: Clip, track: VideoTrack, rule: str = SNAP):
        """``f(output frame) -> source frame`` for one clip."""
        if rule == START:
            return lambda index: track.held(clip.to_source(self.frame_time(index)))
        if rule == CENTER:
            return lambda index: track.held(clip.to_source(self.frame_time(index) + self.lead(CENTER)))
        if rule == TRIM:
            begin = clip.to_source(max(self.frame_time(self.clip_frames(clip, TRIM)[0]), clip.tl_in))
            first = track.first_from(begin)
            first = len(track) - 1 if first is None else first
            return lambda index: max(track.held(clip.to_source(self.frame_time(index))), first)
        track = track.true()
        # A stored point within half a step of an edge is that edge. Where only the project point
        # could be recognised, the source point may still be half a step early: look that far ahead.
        half = self.quantum / 2
        begin, source, ahead = clip.tl_in, clip.src_in, half
        near = Fraction(to_int(begin * self.fps, NEAR_AWAY)) / self.fps         # project frames count from zero
        if abs(near - begin) <= half:
            begin = near
        edge = track.edge(track.nearest_edge(source))
        if abs(edge - source) <= half:
            source, ahead = edge, Fraction(0)
        low, high = self.kept(clip, track)
        return lambda index: min(max(track.held(source + (self.frame_time(index) - begin) * clip.rate + ahead), low), high)

    def picture(self, clip: Clip, track: VideoTrack, index: int, rule: str = SNAP) -> int:
        """The source frame output frame ``index`` shows while ``clip`` owns it."""
        return self.chooser(clip, track, rule)(index)

    def owners(self, rule: str = SNAP) -> list:
        """Index of the visible clip for every output frame (``GAP`` = nothing there)."""
        out = [GAP] * self.frame_count(rule)
        order = sorted(range(len(self.clips)), key=lambda i: (self.clips[i].layer, i))
        for i in order:                                  # later and higher clips cover earlier ones
            low, high = self.clip_frames(self.clips[i], rule)
            out[low:high] = [i] * (high - low)
        return out

    def pictures(self, sources, rule: str = SNAP) -> list:
        """``[(clip index, source frame)]`` for every output frame; ``(GAP, GAP)`` is black."""
        out, choose = [], {}
        for index, owner in enumerate(self.owners(rule)):
            if owner != GAP and owner not in choose:
                clip = self.clips[owner]
                track = sources[clip.source].video
                choose[owner] = self.chooser(clip, track, rule) if track else lambda _: GAP
            out.append((owner, choose[owner](index)) if owner != GAP else (GAP, GAP))
        return out

    # -------------------------------------------------------- sound

    @property
    def sound_clips(self) -> tuple:
        return self.clips if self.sound is None else self.sound

    def sound_segments(self) -> list:
        """``[(first output sample, last + 1, clip, exact source time of the first)]``."""
        out, total = [], self.sample_count()
        for clip in self.sound_clips:
            low = min(max(0, to_int((clip.tl_in - self.start) * self.sample_rate, NEAR_AWAY)), total)
            high = min(max(0, to_int((clip.tl_out - self.start) * self.sample_rate, NEAR_AWAY)), total)
            if high > low:
                moment = self.start + Fraction(low, self.sample_rate)
                out.append((low, high, clip, clip.to_source(max(moment, clip.tl_in))))
        return out

    def seams(self) -> list:
        """Output samples at which the sound changes from one place to another."""
        edges = {0, self.sample_count()}
        for low, high, _, _ in self.sound_segments():
            edges |= {low, high}
        return sorted(edges)

    # -------------------------------------------------------- captions

    def cue_frames(self, cue: Cue, rule: str = SNAP):
        count = self.frame_count(rule)
        low = min(max(0, self.first_frame(cue.begin, rule)), count)
        high = min(max(0, self.first_frame(cue.end, rule)), count)
        return low, max(low, high)

    # -------------------------------------------------------- one instant, explained

    def explain(self, sources, index: int, rule: str = SNAP) -> str:
        """Every clock an output frame passes through, one line each."""
        moment = self.frame_time(index)
        owner = self.owners(rule)[index]
        lines = [f'規則 {rule}，輸出第 {index} 格（共 {self.frame_count(rule)} 格，{self.fps} fps）',
                 f'  {Instant(Domain.EXPORT, "output", moment - self.start)}',
                 f'  {Instant(Domain.PROJECT, self.name or "project", moment)}']
        if owner == GAP:
            return '\n'.join(lines + ['  這一刻沒有片段：黑畫面'])
        clip = self.clips[owner]
        source = clip.to_source(moment)
        lines.append(f'  片段 {owner}：工程 [{show(clip.tl_in)}, {show(clip.tl_out)})，來源 {clip.source} '
                     f'[{show(clip.src_in)}, {show(clip.src_out)})，{clip.rate} 倍速')
        lines.append(f'  {Instant(Domain.SOURCE, clip.source, source)}')
        item = sources[clip.source]
        if item.video:
            track = item.video
            frame = self.picture(clip, track, index, rule)
            low, high = track.interval(frame)
            lines.append(f'  {Instant(Domain.PRESENTATION, clip.source, track.pts[frame] * track.time_base)}'
                         f' = 第 {frame} 格，PTS {track.pts[frame]} × {track.time_base}，'
                         f'畫面在來源時間 [{show(low)}, {show(high)})')
            exact = track.held(source)
            if exact != frame:
                lines.append(f'  （不修正毫秒捨入時會是第 {exact} 格）')
        for ordinal, sound in enumerate(item.audio):
            position = sound.position(source)
            lines.append(f'  {Instant(Domain.AUDIO, f"{clip.source}#{ordinal}", source - sound.start)}'
                         f' = 節目取樣 {show(position, 3)}，解碼輸出中的位置 {show(position + sound.priming, 3)}'
                         f'（含 {sound.priming} 個前置取樣）')
        for cue in self.cues:
            low, high = self.cue_frames(cue, rule)
            if low <= index < high:
                lines.append(f'  {Instant(Domain.SUBTITLE, f"cue {cue.index}", cue.begin)} 起，'
                             f'顯示在輸出格 [{low}, {high})')
        return '\n'.join(lines)


# ---------------------------------------------------------------- editing a plan exactly

def sequence(pieces, fps, *, sample_rate=48000, quantum=MS, name='', gap=Fraction(0)) -> Plan:
    """Clips laid end to end. ``pieces``: ``(source, source in, source out[, rate])``."""
    clips, now = [], Fraction(0)
    for piece in pieces:
        source, low, high, rate = (*piece, 1)[:4]
        low, high, rate = as_fraction(low), as_fraction(high), as_fraction(rate)
        length = (high - low) / rate
        clips.append(Clip(source, now, now + length, low, rate, high))
        now += length + gap
    return Plan(as_fraction(fps), tuple(clips), now - gap, sample_rate=sample_rate, quantum=quantum, name=name)


def split(plan: Plan, at) -> Plan:
    """Razor every clip that contains ``at``. Nothing visible or audible may change."""
    at, clips = as_fraction(at), []
    for clip in plan.clips:
        if clip.tl_in < at < clip.tl_out:
            middle = clip.to_source(at)
            clips += [replace(clip, tl_out=at, src_out=middle), replace(clip, tl_in=at, src_in=middle)]
        else:
            clips.append(clip)
    return replace(plan, clips=tuple(clips))


def ripple_delete(plan: Plan, begin, end) -> Plan:
    """Take [begin, end) out of the timeline and close the hole."""
    begin, end = as_fraction(begin), as_fraction(end)
    length, clips, cues = end - begin, [], []
    for clip in plan.clips:
        if clip.tl_in < begin:
            stop = min(clip.tl_out, begin)
            clips.append(replace(clip, tl_out=stop, src_out=clip.src_out if stop == clip.tl_out
                                 else clip.to_source(stop)))
        if clip.tl_out > end:
            first = max(clip.tl_in, end)
            clips.append(replace(clip, tl_in=first - length, tl_out=clip.tl_out - length,
                                 src_in=clip.to_source(first)))
    move = lambda t: t if t <= begin else max(begin, t - length)
    for cue in plan.cues:
        low, high = move(cue.begin), move(cue.end)
        if high > low:
            cues.append(replace(cue, begin=low, end=high))
    clips.sort(key=lambda c: (c.layer, c.tl_in))
    return replace(plan, clips=tuple(clips), cues=tuple(cues), duration=plan.duration - length)


def stored(plan: Plan, quantum=MS, rounding: str = NEAR_AWAY) -> Plan:
    """The plan as an editor that saves whole ``quantum`` steps would keep it.

    Every point is rounded on its own, except that touching clips keep their shared edge and a
    clip at normal speed lasts equally long in the project and in its source.
    """
    snap = lambda t: to_int(t / quantum, rounding) * quantum
    clips = []
    for clip in plan.clips:
        low, high = snap(clip.tl_in), snap(clip.tl_out)
        if high > low:
            first = snap(clip.src_in)
            clips.append(replace(clip, tl_in=low, tl_out=high, src_in=first,
                                 src_out=first + high - low if clip.rate == 1 else snap(clip.src_out)))
    cues = [replace(c, begin=snap(c.begin), end=snap(c.end)) for c in plan.cues]
    return replace(plan, clips=tuple(clips), cues=tuple(c for c in cues if c.end > c.begin),
                   start=snap(plan.start), duration=snap(plan.duration), quantum=as_fraction(quantum))


# ---------------------------------------------------------------- JSON

def _text(value: Fraction) -> str:
    return str(value.numerator) if value.denominator == 1 else f'{value.numerator}/{value.denominator}'


def dump_plan(plan: Plan) -> dict:
    clip = lambda c: dict(source=c.source, timeline=[_text(c.tl_in), _text(c.tl_out)],
                          media=[_text(c.src_in), _text(c.src_out)], rate=_text(c.rate),
                          **({'layer': c.layer} if c.layer else {}), **({'gain': c.gain} if c.gain != 1 else {}),
                          **({'stream': c.stream} if c.stream else {}))
    return dict(schema='mtlab.plan/1', name=plan.name, fps=_text(plan.fps), sample_rate=plan.sample_rate,
                start=_text(plan.start), duration=_text(plan.duration), quantum=_text(plan.quantum),
                clips=[clip(c) for c in plan.clips],
                sound=None if plan.sound is None else [clip(c) for c in plan.sound],
                cues=[dict(index=c.index, timeline=[_text(c.begin), _text(c.end)], text=c.text) for c in plan.cues])


def load_plan(data) -> Plan:
    if not isinstance(data, dict):
        data = json.loads(data)
    if data.get('schema') != 'mtlab.plan/1':
        raise ValueError(f'not a timing plan: {data.get("schema")!r}')
    clip = lambda c: Clip(c['source'], c['timeline'][0], c['timeline'][1], c['media'][0], c.get('rate', '1'),
                          c['media'][1], c.get('layer', 0), c.get('gain', 1.0), c.get('stream', 0))
    return Plan(data['fps'], tuple(clip(c) for c in data['clips']), data['duration'], data.get('start', '0'),
                None if data.get('sound') is None else tuple(clip(c) for c in data['sound']),
                tuple(Cue(*c['timeline'], c.get('index', i), c.get('text', '')) for i, c in enumerate(data.get('cues', ()))),
                data.get('sample_rate', 48000), data.get('quantum', '1/1000'), data.get('name', ''))


def dump_track(track: VideoTrack) -> dict:
    """Compact: runs of equal frame distances instead of every PTS."""
    runs = []
    for a, b in zip(track.pts, track.pts[1:] + (track.end,)):
        if runs and runs[-1][0] == b - a:
            runs[-1][1] += 1
        else:
            runs.append([b - a, 1])
    out = dict(time_base=_text(track.time_base), first=track.pts[0], origin=_text(track.origin), runs=runs)
    return dict(out, rate=_text(track.rate)) if track.true() is not track else out      # needed to undo the rounding


def load_track(data) -> VideoTrack:
    now, pts = data['first'], []
    for step, count in data['runs']:
        for _ in range(count):
            pts.append(now)
            now += step
    return VideoTrack(as_fraction(data['time_base']), tuple(pts), now, data.get('origin', '0'),
                      as_fraction(data['rate']) if data.get('rate') else None)


def dump_audio(track: AudioTrack) -> dict:
    return dict(rate=track.rate, samples=track.samples, start=_text(track.start), priming=track.priming,
                padding=track.padding, tick=_text(track.tick))


def load_audio(data) -> AudioTrack:
    return AudioTrack(data['rate'], data['samples'], data['start'], data.get('priming', 0), data.get('padding', 0),
                      data.get('tick', '0'))
