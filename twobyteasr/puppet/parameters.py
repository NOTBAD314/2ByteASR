"""The parameters of a puppet (``breath``, ``head_x``, ...), its expressions and its named animations: what a channel
says at a moment, and every change the tools make to them (no Qt, no engine).

A parameter is a dial with a value between its ``min`` and ``max``; ``keyforms`` in the document say what each of its
values does to parts and bones (``pose.py`` applies them). Its value at a moment is, in this order:

1. its keys in the clip's record (``param:<id>``), when it has any;
2. its track in the named animation the record plays (``animation``), when there is one;
3. what it does by itself (``auto``): breathing, blinking or swaying, a pure function of the source time and the seed,
   so the same moment gives the same value in the preview, the export and on every computer;
4. its ``default``.

Over that go the acts of the record (``acts.py``): faces and poses with a beginning and an end.

``auto`` is ``{"kind", "period_s", "amount", "seed"}``, all but the kind optional:

    breath  from the default to the maximum and back, a smooth wave every ``period_s`` (3.6 s)
    blink   from the default to the minimum and back within BLINK_MS, about every ``period_s`` (4 s: 3 to 5 s apart)
    sway    a slow, smooth wander around the default that never repeats exactly, ``period_s`` (7 s) its longest wave

``amount`` (1) is the share of the way gone.

``Player`` is the clip's clock and its tracks: the record's channels laid over those of the animation it plays. A
channel with keys in the clip is the clip's alone. The animation's time is ``(source ms - start_ms) * speed``, round
and round when ``loop`` is true, held at its ends otherwise.

Functions take the document and the record as they are and return new ones; what they are given is never changed. A
change that cannot be made raises ``skeleton.RigError``.
"""
from __future__ import annotations

import math
from collections.abc import Mapping

from ..timeline import video_keyframes
from .acts import KEY as ACTS, Acts, listed as acts_listed, values_of as acts_values, without_channels as acts_without
from .skeleton import RigError

AUTO_KINDS = ('breath', 'blink', 'sway')
PERIODS = {'breath': 3.6, 'blink': 4.0, 'sway': 7.0}    # seconds, when ``auto`` names none
BLINK_MS = 160.0            # a blink from open to open
_SHUT_MS = 30.0             # of it the eye stays shut
_LEAST_PERIOD_S = {'breath': 0.2, 'blink': 0.5, 'sway': 0.2}
NEW_KEY = 'linear'          # the curve the app's keyframe panel gives a new key


# ---------------------------------------------------------------- keys

def _number(value) -> float | None:
    """``value`` as a finite float; None for anything else (bools, text, NaN, an int too large)."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        value = float(value)
    except OverflowError:
        return None
    return value if math.isfinite(value) else None


def _key_time(point) -> float | None:
    """The time of a key [finite ms, finite value, text]; None for anything else."""
    if not isinstance(point, (list, tuple)) or len(point) != 3 or not isinstance(point[2], str):
        return None
    ms = _number(point[0])
    return None if ms is None or _number(point[1]) is None else ms


def _sampled(points, time_ms) -> float | None:
    """The channel's value at ``time_ms``, as ``video_keyframes.sample`` gives it; None when the channel is not
    a non-empty list, when a key the search reads is not [finite ms, finite value, text], when the two keys
    around the time are not in ascending time, or when the value is not finite.

    It reads O(log n) keys: those a binary search for the time looks at (``bisect_right`` on the times, as
    ``video_keyframes.sample``), and the two adjacent keys around the time (the first two before the first
    key, the last two after the last), which it then samples alone: the same value, bit for bit, as sampling
    the whole list, which needs only those two. A malformed or out-of-order key the search does not read is
    not seen (M1.2 ignored such a channel as a whole at every time; each sample here sees only its own keys,
    still a pure function of the channel and the time). Whole channels are checked where keys are written:
    ``physics.bake`` writes only finite values at ascending times."""
    if not isinstance(points, (list, tuple)) or not points:
        return None
    try:
        low, high = 0, len(points)
        while low < high:
            middle = (low + high) // 2
            ms = _key_time(points[middle])
            if ms is None:
                return None
            if time_ms < ms:
                high = middle
            else:
                low = middle + 1
        first = max(0, min(low - 1, len(points) - 2))
        pair = points[first:first + 2]
        times = [_key_time(point) for point in pair]
        if None in times or len(times) == 2 and not times[0] < times[1]:
            return None
        return _number(video_keyframes.sample(pair, time_ms, None))
    except Exception:           # a time that cannot be compared, a curve that cannot be eased
        return None


def channels(record) -> dict:
    """The record's channels, a new dict; none when ``keys`` is nothing of the kind."""
    keys = record.get('keys') if isinstance(record, Mapping) else None
    return dict(keys) if isinstance(keys, Mapping) else {}


def rows(points) -> list:
    """The keys of a channel that ``pose_at`` can read; it passes over the others, and so do the tools."""
    return [row for row in points if _key_time(row) is not None] if isinstance(points, (list, tuple)) else []


def with_keys(record, keys: dict) -> dict:
    """The record with these channels for its own; without ``keys`` when there are none."""
    out = {key: value for key, value in record.items() if key != 'keys'}
    return {**out, 'keys': keys} if keys else out


def whole_ms(value) -> int:
    return int(round(float(value)))


def channels_keyed(record, source_ms, values: Mapping[str, float]) -> dict:
    """The record with a key at ``source_ms`` in each of these channels; a key there is replaced and keeps its
    curve."""
    keys, ms = channels(record), whole_ms(source_ms)
    for channel, value in values.items():
        value = float(value)
        if not math.isfinite(value):
            raise ValueError(f'{channel} 必须是有限数')
        there = rows(keys.get(channel))
        curve = next((row[2] for row in there if row[0] == ms), NEW_KEY)
        keys[channel] = sorted([*(row for row in there if row[0] != ms), [ms, value, curve]], key=lambda row: row[0])
    return with_keys(record, keys)


def without_channels(record, gone) -> dict:
    """The record without the channels ``gone(channel)`` is true of."""
    return with_keys(record, {name: points for name, points in channels(record).items() if not gone(name)})


# ---------------------------------------------------------------- reading the document

def _section(document, name: str) -> list:
    value = document.get(name) if isinstance(document, Mapping) else None
    return [item for item in value if isinstance(item, Mapping) and isinstance(item.get('id'), str) and item['id']
            ] if isinstance(value, (list, tuple)) else []


def parameters(document) -> list[dict]:
    """The document's parameters, in its order: ``{id, name, min, max, default, group, auto, ...}`` each."""
    return [dict(item) for item in _section(document, 'parameters')]


def expressions(document) -> list[dict]:
    """The document's expressions: ``{id, name, params: {parameter id: value}}`` each."""
    return [dict(item) for item in _section(document, 'expressions')]


def animations(document) -> list[dict]:
    """The document's named animations, without their tracks: ``{id, name, duration_ms}`` each."""
    return [{key: value for key, value in item.items() if key != 'tracks'} for item in _section(document, 'animations')]


def _named(document, section: str, name: str) -> Mapping:
    for item in _section(document, section):
        if item['id'] == name:
            return item
    raise RigError('missing')


def limits(parameter) -> tuple[float, float, float]:
    """(min, max, default) of a parameter, sound whatever it holds."""
    low, high = _number(parameter.get('min')), _number(parameter.get('max'))
    low, high = -1. if low is None else low, 1. if high is None else high
    if high < low:
        low, high = high, low
    rest = _number(parameter.get('default'))
    return low, high, min(max(0. if rest is None else rest, low), high)


# ---------------------------------------------------------------- what a parameter does by itself

_M64 = (1 << 64) - 1


def _chance(seed: int, n: int) -> float:
    """A number in [0, 1) that belongs to (seed, n), the same on every computer (SplitMix64)."""
    x = (seed * 0x9E3779B97F4A7C15 + n * 0xD1B54A32D192ED03 + 0x632BE59BD9B4E019) & _M64
    x = (x ^ x >> 30) * 0xBF58476D1CE4E5B9 & _M64
    x = (x ^ x >> 27) * 0x94D049BB133111EB & _M64
    return ((x ^ x >> 31) >> 11) / (1 << 53)


def auto_of(parameter) -> tuple[str, float, float, int] | None:
    """(kind, period in ms, amount, seed) of what it does by itself; None when that is nothing."""
    auto = parameter.get('auto')
    if not isinstance(auto, Mapping) or auto.get('kind') not in AUTO_KINDS:
        return None
    kind, period, amount, seed = auto['kind'], *(_number(auto.get(key)) for key in ('period_s', 'amount', 'seed'))
    period = PERIODS[kind] if period is None or period <= 0 else max(period, _LEAST_PERIOD_S[kind])
    amount = 1. if amount is None else min(max(amount, 0.), 1.)
    return (kind, 1000. * period, amount, int(seed or 0)) if amount else None


def _smooth(x: float) -> float:
    return x * x * (3. - 2. * x)


def _shut(ms: float, period: float, seed: int) -> float:
    """How far a blinking eye is shut at ``ms``, 0..1: one blink in each stretch of ``period``, its middle within an
    eighth of the stretch's, so two blinks are 3/4 to 5/4 of a period apart."""
    n = math.floor(ms / period)
    away = abs(ms - period * (n + .5 + .25 * (_chance(seed, n) - .5)))
    half, held = BLINK_MS / 2, _SHUT_MS / 2
    return 0. if away >= half else 1. if away <= held else _smooth((half - away) / (half - held))


def _wander(ms: float, period: float, seed: int) -> float:
    """-1..1, smooth: three waves that never meet again the same way."""
    turns = 2. * math.pi * ms / period
    return (math.sin(turns + 6.283185307179586 * _chance(seed, 1))
            + .6 * math.sin(1.6180339887 * turns + 6.283185307179586 * _chance(seed, 2))
            + .35 * math.sin(2.7320508076 * turns + 6.283185307179586 * _chance(seed, 3))) / 1.95


def auto_value(auto: tuple[str, float, float, int], bounds: tuple[float, float, float], ms: float) -> float:
    """The value at source time ``ms`` of a parameter with ``auto_of`` and ``limits`` like these."""
    kind, period, amount, seed = auto
    low, high, rest = bounds
    if kind == 'blink':
        return rest + (low - rest) * amount * _shut(ms, period, seed)
    if kind == 'breath':
        phase = _chance(seed, 0) if seed else 0.
        return rest + (high - rest) * amount * (.5 - .5 * math.cos(2. * math.pi * (ms / period + phase)))
    gone = amount * _wander(ms, period, seed)
    return rest + gone * (high - rest if gone > 0 else rest - low)


# ---------------------------------------------------------------- the clip's clock

class Player:
    """What the channels of a clip say at a moment: its keys over the tracks of the animation it plays.

    ``tracks``: ``{channel: (its keys, whether they run by the animation's time)}``; ``clock(ms)`` the animation's
    time; ``sampled(track, ms, clock)`` a track's value; ``acts``: the record's, None without any."""
    __slots__ = ('tracks', 'acts', '_start', '_speed', '_length', '_loop')

    def __init__(self, document, record):
        self.tracks, self.acts = {}, None
        if isinstance(record, Mapping) and record.get(ACTS):
            acts = Acts(document, record)
            self.acts = acts if acts.channels else None
        self._start, self._speed, self._length, self._loop = 0., 1., 0., True
        playing = record.get('animation') if isinstance(record, Mapping) else None
        if isinstance(playing, Mapping):
            found = next((item for item in _section(document, 'animations') if item['id'] == playing.get('id')), None)
            tracks = found.get('tracks') if found is not None else None
            if isinstance(tracks, Mapping):
                self._start, self._length = _number(playing.get('start_ms')) or 0., _number(found.get('duration_ms')) or 0.
                speed = _number(playing.get('speed'))
                self._speed, self._loop = 1. if speed is None else speed, playing.get('loop', True) is not False
                self.tracks = {channel: (points, True) for channel, points in tracks.items() if points}
        for channel, points in channels(record).items():
            if points:
                self.tracks[channel] = points, False

    def clock(self, ms: float) -> float:
        at = (ms - self._start) * self._speed
        if self._length <= 0:
            return 0.
        return at % self._length if self._loop else min(max(at, 0.), self._length)

    @staticmethod
    def sampled(track, ms: float, clock: float) -> float | None:
        points, animated = track
        return _sampled(points, clock if animated else ms)

    def value(self, param: str, bounds, auto, track, ms: float, clock: float) -> float:
        """A parameter's value; ``bounds``: its ``limits``, ``auto``: its ``auto_of``, ``track``: its own or None."""
        low, high, rest = bounds
        acts, channel = self.acts, 'param:' + param
        if acts is None or channel not in acts.channels:
            if track is None:
                return rest if auto is None else auto_value(auto, bounds, ms)
            value = self.sampled(track, ms, clock)
            return rest if value is None else min(max(value, low), high)
        if track is None:
            rest = min(max(acts.over(channel, rest, ms), low), high)
            return rest if auto is None else auto_value(auto, (low, high, rest), ms)
        value = self.sampled(track, ms, clock)
        value = rest if value is None else value
        value = value + acts.over(channel, rest, ms) - rest if channel in acts.spoken else acts.over(channel, value, ms)
        return min(max(value, low), high)


def value_at(document, record, param: str, ms: float) -> float:
    """The parameter's value at source time ``ms`` (see the module's text)."""
    parameter = _named(document, 'parameters', param)
    player = Player(document, record)
    return player.value(param, limits(parameter), auto_of(parameter), player.tracks.get(f'param:{param}'), ms, player.clock(ms))


# ---------------------------------------------------------------- changes to the record

def param_keyed(document, record, param: str, ms, value) -> dict:
    """The record with the parameter's value keyed at ``ms``, held within its limits. From its first key on it does
    nothing by itself any more (``param_cleared`` brings that back)."""
    low, high, _rest = limits(_named(document, 'parameters', param))
    return channels_keyed(record, ms, {f'param:{param}': min(max(float(value), low), high)})


def param_cleared(record, param: str) -> dict:
    """The record without any key of the parameter."""
    return without_channels(record, lambda channel: channel == f'param:{param}')


def expression_applied(document, record, expression: str, ms) -> dict:
    """The record with every parameter the expression names keyed at ``ms`` to what it says."""
    found = _named(document, 'expressions', expression).get('params')
    for param, value in (found.items() if isinstance(found, Mapping) else ()):
        try:
            record = param_keyed(document, record, param, ms, value)
        except RigError:            # a parameter that is gone
            continue
    return record


def with_animation(record, animation: str | None, *, start_ms=0, speed: float = 1., loop: bool = True) -> dict:
    """The record playing this named animation from source time ``start_ms`` on, or none. The clip's own keys stay
    and go before it, channel by channel."""
    out = {key: value for key, value in record.items() if key != 'animation'}
    if animation is None:
        return out
    speed = float(speed)
    if not math.isfinite(speed):
        raise ValueError('speed 必须是有限数')
    return {**out, 'animation': {'id': str(animation), 'start_ms': whole_ms(start_ms), 'speed': speed, 'loop': bool(loop)}}


# ---------------------------------------------------------------- changes to the document

def _changed(document, section: str, item_id: str, /, **fields) -> dict:
    """The document with these fields of one item set."""
    _named(document, section, item_id)
    return {**document, section: [{**item, **fields} if item.get('id') == item_id else item for item in document[section]]}


def param_renamed(document, param: str, name: str) -> dict:
    return _changed(document, 'parameters', param, name=str(name))


def _whole_auto(auto: Mapping | None) -> dict | None:
    """``auto`` with every field the document wants."""
    return None if auto is None else {'period_s': PERIODS[auto['kind']], 'amount': 1., 'seed': 0, **auto}


def with_auto(document, param: str, auto: Mapping | None) -> dict:
    """The parameter breathing, blinking or swaying by itself as ``auto`` says, or not at all (None)."""
    if auto is not None and auto.get('kind') not in AUTO_KINDS:
        raise ValueError(f'auto.kind 必须是 {"、".join(AUTO_KINDS)} 之一（现在是 {auto.get("kind")!r}）')
    return _changed(document, 'parameters', param, auto=_whole_auto(auto))


def add_parameter(document, *, name: str, param: str | None = None, low=-1., high=1., default=0., group: str = '',
                  auto: Mapping | None = None) -> tuple[dict, str]:
    """(the document with one more parameter, its id): ``param`` when no other has it, else ``v<n>``."""
    there = list(document.get('parameters') or ())
    taken = {item.get('id') for item in there}
    if param is None or param in taken:
        param = next(made for made in (f'v{n}' for n in range(len(taken) + 1)) if made not in taken)
    made = {'id': param, 'name': str(name), 'min': float(low), 'max': float(high), 'default': float(default),
            'group': str(group), 'auto': _whole_auto(auto)}
    return {**document, 'parameters': [*there, made]}, param


def param_removed(document, record, param: str) -> tuple[dict, dict]:
    """The document and the record without the parameter: its keyforms, its place in the expressions and the
    animations, its keys."""
    _named(document, 'parameters', param)
    out = {**document, 'parameters': [item for item in document['parameters'] if item.get('id') != param]}
    if out.get('keyforms'):
        out['keyforms'] = [form for form in out['keyforms'] if form.get('param') != param]
    if out.get('expressions'):
        out['expressions'] = [{**item, 'params': {name: value for name, value in (item.get('params') or {}).items()
                                                  if name != param}} for item in out['expressions']]
    return (without_tracks(out, lambda channel: channel == f'param:{param}'),
            acts_without(param_cleared(record, param), lambda channel: channel == f'param:{param}'))


def expression_added(document, name: str, params: Mapping[str, float]) -> tuple[dict, str]:
    """(the document with one more expression that sets these parameters, its id)."""
    there = list(document.get('expressions') or ())
    taken = {item.get('id') for item in there}
    made = next(made for made in (f'e{n}' for n in range(1, len(taken) + 2)) if made not in taken)
    return {**document, 'expressions': [*there, {'id': made, 'name': str(name), 'params': {
        key: round(float(value), 4) for key, value in params.items()}}]}, made


def expression_renamed(document, expression: str, name: str) -> dict:
    return _changed(document, 'expressions', expression, name=str(name))


def expression_removed(document, record, expression: str) -> tuple[dict, dict]:
    """The document without the expression, and the record: its acts with that face go on looking the same, by values of
    their own."""
    _named(document, 'expressions', expression)
    out = {**document, 'expressions': [item for item in document['expressions'] if item.get('id') != expression]}
    said = {act['id']: acts_values(document, act) for act in acts_listed(record) if act.get('expression') == expression}
    if not said:
        return out, record
    left = [{**{key: value for key, value in act.items() if key != 'expression'}, 'values': said[act['id']]}
            if act.get('id') in said else act for act in record[ACTS]]
    left = [act for act in left if act.get('expression') or act.get('values')]
    record = {key: value for key, value in record.items() if key != ACTS}
    return out, {**record, ACTS: left} if left else record


def without_tracks(document, gone) -> dict:
    """The document whose animations have no track ``gone(channel)`` is true of; the very object when none had."""
    if not any(gone(channel) for item in _section(document, 'animations') for channel in item.get('tracks') or ()):
        return document
    return {**document, 'animations': [
        {**item, 'tracks': {channel: points for channel, points in (item.get('tracks') or {}).items()
                            if not gone(channel)}} for item in document['animations']]}
