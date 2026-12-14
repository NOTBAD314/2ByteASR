"""What a puppet acts out: faces and poses with a beginning and an end (no Qt, no engine).

The clip's record keeps them in ``acts``, a list of

    {'id': 'a3', 'start_ms': 1200, 'end_ms': 3200, 'strength': 1.0, 'expression': 'happy', 'values': {...}}

``expression``: one of the document's, or not there for a pose of the user's own. ``values``: ``{channel: number}`` the
user set by hand, which go before what the expression says. A channel is ``param:<id>`` or ``bone:<id>.<field>``.
``strength``: how much of the way from rest it goes. Times are the clip's source ms, like a key's.

Between its ends an act is there in full. It comes in during the ``LEAD_MS`` before its start and goes during the
``TAIL_MS`` after its end, so the playhead on its first moment shows all of it, and two acts that touch run into each
other without the rest pose between them. Acts never overlap.

An act is laid over what the channel is otherwise (``Acts.over``, used by ``parameters.Player``):

* keys of the user's own, or an animation's: the act takes over, and hands back when it goes;
* keys the speech wrote: the nods and the swaying stay and go round the act's pose. The mouth's channels are the
  speech's alone while something is being said;
* a parameter that breathes, blinks or sways by itself goes on doing so around the act's value.

Reading never raises: an act that is nothing of the kind is not there. Functions that change something take the record
as it is and return a new one.
"""
from __future__ import annotations

import math
from bisect import bisect_right
from collections.abc import Mapping

KEY = 'acts'
LEAD_MS, TAIL_MS = 180., 260.
FACE_MS, POSE_MS = 2000, 1500           # how long a new one is
LEAST_MS = 200                          # and the shortest one can be dragged to
STRENGTHS = .1, 1.5
MOUTH = 'param:mouth_open', 'param:mouth_form'      # the speech's own while it speaks
OPEN = .03                              # of the mouth: something is being said
PAUSE_MS, EASE_MS = 420., 140.          # a longer silence gives the mouth back, this softly


def _number(value) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    value = float(value)
    return value if math.isfinite(value) else None


def _smooth(x: float) -> float:
    x = min(max(x, 0.), 1.)
    return x * x * (3. - 2. * x)


# ---------------------------------------------------------------- reading

def listed(record) -> list[dict]:
    """The record's acts that are sound, the earliest first."""
    found = record.get(KEY) if isinstance(record, Mapping) else None
    out = []
    for item in found if isinstance(found, (list, tuple)) else ():
        if not isinstance(item, Mapping) or not isinstance(item.get('id'), str):
            continue
        start, end, strength = (_number(item.get(name)) for name in ('start_ms', 'end_ms', 'strength'))
        if start is None or end is None or end <= start:
            continue
        values = item.get('values')
        act = {'id': item['id'], 'start_ms': start, 'end_ms': end, 'strength': 1. if strength is None else strength,
               'values': {channel: float(value) for channel, value in values.items()
                          if isinstance(channel, str) and _number(value) is not None} if isinstance(values, Mapping) else {}}
        if isinstance(item.get('expression'), str):
            act['expression'] = item['expression']
        out.append(act)
    return sorted(out, key=lambda act: act['start_ms'])


def act_of(record, act_id) -> dict | None:
    return next((act for act in listed(record) if act['id'] == act_id), None)


def act_at(record, ms) -> dict | None:
    """The act that is there at ``ms``."""
    return next((act for act in listed(record) if act['start_ms'] <= ms < act['end_ms']), None)


def _expression(document, name) -> Mapping | None:
    found = document.get('expressions') if isinstance(document, Mapping) else None
    return next((item for item in found or () if isinstance(item, Mapping) and item.get('id') == name), None)


def values_of(document, act) -> dict[str, float]:
    """``{channel: value}`` an act asks for at full strength."""
    found = _expression(document, act.get('expression')) if act.get('expression') else None
    said = found.get('params') if found is not None else None
    known = {item.get('id') for item in document.get('parameters') or () if isinstance(item, Mapping)} if said else ()
    out = {f'param:{name}': float(value) for name, value in said.items() if name in known and _number(value) is not None
           } if isinstance(said, Mapping) else {}
    return {**out, **act['values']}


def rest_of(document, channel: str) -> float:
    """What a channel is when nothing says anything about it."""
    return _bounds(document, channel)[2]


def _bounds(document, channel) -> tuple[float, float, float]:
    """(least, most, at rest)."""
    from .parameters import limits
    kind, _colon, name = channel.partition(':')
    if kind == 'param':
        found = next((item for item in document.get('parameters') or () if isinstance(item, Mapping) and item.get('id') == name), {})
        return limits(found)
    return -math.inf, math.inf, 1. if name.rpartition('.')[2].startswith('scale') else 0.


# ---------------------------------------------------------------- a moment

class Acts:
    """The acts of a record made ready for many moments. ``channels``: ``{channel: [(start, end, what it is there)]}``,
    the earliest first."""
    __slots__ = ('channels', 'spoken', '_said')

    def __init__(self, document, record):
        self.channels, self.spoken, self._said = {}, frozenset(), []
        acts = listed(record)
        if not acts:
            return
        for act in acts:
            for channel, value in values_of(document, act).items():
                low, high, rest = _bounds(document, channel)
                value = min(max(rest + (value - rest) * act['strength'], low), high)
                self.channels.setdefault(channel, []).append((act['start_ms'], act['end_ms'], value))
        speech = record.get('speech')
        wrote = speech.get('channels') if isinstance(speech, Mapping) else None
        keys = record.get('keys')
        if isinstance(wrote, (list, tuple)) and isinstance(keys, Mapping):
            self.spoken = frozenset(name for name in wrote if isinstance(name, str) and keys.get(name))
            if MOUTH[0] in self.spoken:
                self._said = _said(keys[MOUTH[0]])

    def speaking(self, ms: float) -> float:
        """0..1: how much the mouth is the speech's at ``ms``."""
        if not self._said:
            return 0.
        i = bisect_right(self._said, ms, key=lambda run: run[0]) - 1
        near = [start - ms if ms < start else max(0., ms - end) for start, end in self._said[max(0, i):i + 2]]
        return 1. - _smooth(min(near) / EASE_MS) if near else 0.

    def over(self, channel: str, value: float, ms: float) -> float:
        """``value`` with the acts laid over it."""
        mouth = None
        for start, end, there in self.channels.get(channel, ()):
            if ms < start - LEAD_MS:
                break
            if ms >= end + TAIL_MS:
                continue
            share = 1. if start <= ms < end else _smooth((ms - start + LEAD_MS) / LEAD_MS) if ms < start else (
                1. - _smooth((ms - end) / TAIL_MS))
            if channel in self.spoken and channel in MOUTH:
                mouth = 1. - self.speaking(ms) if mouth is None else mouth
                share *= mouth
            value += (there - value) * share
        return value


def _said(points) -> list[tuple[float, float]]:
    """[(from, to)] of the stretches in which the mouth opens, short pauses in them included."""
    runs, before, opened = [], None, False
    for point in points if isinstance(points, (list, tuple)) else ():
        ms, value = (_number(point[0]), _number(point[1])) if isinstance(point, (list, tuple)) and len(point) > 1 else (None, None)
        if ms is None or value is None:
            continue
        if value > OPEN:
            start = ms if before is None else before
            if runs and start - runs[-1][1] <= PAUSE_MS:
                runs[-1][1] = ms
            else:
                runs.append([start, ms])
        elif opened:
            runs[-1][1] = ms                                    # until it is shut
        before, opened = ms, value > OPEN
    return [tuple(run) for run in runs]


def own_value(document, record, channel: str, ms) -> float:
    """What a channel is at ``ms`` without its blinking, breathing and nodding: what a handle or a slider shows, and
    what ``posed`` takes."""
    from . import parameters
    rest, player = rest_of(document, channel), parameters.Player(document, record)
    track = player.tracks.get(channel)
    if track is not None and (player.acts is None or channel not in player.acts.spoken):
        value = player.sampled(track, ms, player.clock(ms))
        rest = rest if value is None else value
    low, high, _rest = _bounds(document, channel)
    return min(max(rest if player.acts is None else player.acts.over(channel, rest, ms), low), high)


# ---------------------------------------------------------------- changes

def _written(act) -> dict:
    """An act as the record keeps it."""
    out = {'id': act['id'], 'start_ms': int(round(act['start_ms'])), 'end_ms': int(round(act['end_ms'])),
           'strength': round(min(max(float(act['strength']), STRENGTHS[0]), STRENGTHS[1]), 3)}
    if act.get('expression'):
        out['expression'] = act['expression']
    if act.get('values'):
        out['values'] = {channel: round(float(value), 5) for channel, value in act['values'].items()}
    return out


def _with(record, acts) -> dict:
    out = {key: value for key, value in record.items() if key != KEY}
    return {**out, KEY: [_written(act) for act in sorted(acts, key=lambda act: act['start_ms'])]} if acts else out


def _with_act(record, act) -> dict:
    """The record with this act in place of the one with its id, or without it when nothing is left in it."""
    others = [other for other in listed(record) if other['id'] != act['id']]
    return _with(record, [*others, act] if act.get('expression') or act['values'] else others)


def placed(record, ms, until, *, expression: str | None = None, values: Mapping | None = None) -> tuple[dict, str]:
    """(the record with a new act from ``ms`` on, its id). It is as long as a face or a pose usually is, and ends where
    the next act or the clip (``until``, its last source ms) does. ``ms`` must not be inside another act."""
    there = listed(record)
    taken = {act['id'] for act in there}
    name = next(made for made in (f'a{n}' for n in range(1, len(taken) + 2)) if made not in taken)
    end = min([ms + (FACE_MS if expression else POSE_MS), *(act['start_ms'] for act in there if act['start_ms'] > ms)])
    end = max(min(end, until), ms + 1)
    act = {'id': name, 'start_ms': ms, 'end_ms': end, 'strength': 1., 'values': dict(values or {}), 'expression': expression}
    return _with(record, [*there, act]), name


def faced(document, record, ms, until, expression: str | None) -> tuple[dict, str | None]:
    """A face was clicked with the playhead at ``ms``: (the new record, the id of the act that has it). Inside an act it
    is that act's face from now on; the expression's own values take the place of those set by hand. None is the plain
    face: an act loses its expression, and is gone when that was all of it, as is a pose without one."""
    act = act_at(record, ms)
    if act is None:
        return (record, None) if expression is None else placed(record, ms, until, expression=expression)
    if expression is None:
        left = {**act, 'expression': None, 'values': act['values'] if act.get('expression') else {}}
        return _with_act(record, left), act['id'] if left['values'] else None
    said = values_of(document, {'expression': expression, 'values': {}})
    return _with_act(record, {**act, 'expression': expression, 'values': {
        channel: value for channel, value in act['values'].items() if channel not in said}}), act['id']


def posed(document, record, ms, until, values: Mapping[str, float]) -> tuple[dict, str]:
    """(the record in which these channels are so at ``ms``, the id of the act that says so): the one that is there, or
    a new one. ``values`` as ``own_value`` has them."""
    act = act_at(record, ms)
    if act is None:
        return placed(record, ms, until, values={channel: _held(document, channel, value) for channel, value in values.items()})
    strength, own = act['strength'] or 1., dict(act['values'])
    for channel, value in values.items():
        rest = rest_of(document, channel)
        own[channel] = _held(document, channel, rest + (_held(document, channel, value) - rest) / strength)
    return _with_act(record, {**act, 'values': own}), act['id']


def _held(document, channel, value) -> float:
    value = float(value)
    if not math.isfinite(value):
        raise ValueError(f'{channel} 必须是有限数')
    low, high, _rest = _bounds(document, channel)
    return min(max(value, low), high)


def without(document, record, ms, channels) -> dict:
    """The record whose act at ``ms`` says nothing of these channels any more. An expression that does is set to rest in
    them, and goes on with the others."""
    act = act_at(record, ms)
    if act is None:
        return record
    said = values_of(document, {'expression': act.get('expression'), 'values': {}})
    values = {channel: value for channel, value in act['values'].items() if channel not in channels}
    values.update({channel: rest_of(document, channel) for channel in channels if channel in said})
    if act.get('expression') and all(values.get(channel) == rest_of(document, channel) for channel in said):
        act = {**act, 'expression': None}                       # nothing of the face is left
        values = {channel: value for channel, value in values.items() if channel not in said}
    return _with_act(record, {**act, 'values': values})


def timed(record, act_id: str, start_ms, end_ms, first, last) -> dict:
    """The record with the act between these moments, held inside ``first``..``last`` (the clip's) and between its
    neighbours, at least ``LEAST_MS`` long where there is room. One whose length stays the same is moved, else the end
    that differs is."""
    acts = listed(record)
    act = next((act for act in acts if act['id'] == act_id), None)
    if act is None:
        return record
    low = max([float(first), *(other['end_ms'] for other in acts if other['end_ms'] <= act['start_ms'])])
    high = min([float(last), *(other['start_ms'] for other in acts if other['start_ms'] >= act['end_ms'])])
    low, high = min(low, act['start_ms']), max(high, act['end_ms'])         # one that hangs over the clip's end may stay so
    length = end_ms - start_ms
    if abs(length - (act['end_ms'] - act['start_ms'])) < 1:
        start = min(max(start_ms, low), high - length)
        end = start + length
    else:
        least = min(LEAST_MS, act['end_ms'] - act['start_ms'])
        start, end = max(start_ms, low), min(end_ms, high)
        if start != act['start_ms']:
            start = min(start, end - least)
        end = max(end, start + least)
    return _with(record, [{**other, 'start_ms': start, 'end_ms': end} if other is act else other for other in acts])


def neighbours(record, act_id: str, first, last) -> tuple[float, float]:
    """The moments between which the act can lie: the end of the one before it and the start of the next."""
    acts = listed(record)
    act = next(act for act in acts if act['id'] == act_id)
    return (max([float(first), *(other['end_ms'] for other in acts if other['end_ms'] <= act['start_ms'])]),
            min([float(last), *(other['start_ms'] for other in acts if other['start_ms'] >= act['end_ms'])]))


def strengthened(record, act_id: str, strength: float) -> dict:
    act = act_of(record, act_id)
    return record if act is None else _with_act(record, {**act, 'strength': float(strength)})


def removed(record, act_id: str) -> dict:
    return _with(record, [act for act in listed(record) if act['id'] != act_id])


def copied(record, act_id: str, ms, until) -> tuple[dict, str | None]:
    """(the record with the act once more from ``ms`` on, the new one's id); (the record, None) when one is there."""
    act = act_of(record, act_id)
    if act is None or act_at(record, ms) is not None:
        return record, None
    made, name = placed(record, ms, until, expression=act.get('expression'), values=act['values'])
    later = [other['start_ms'] for other in listed(record) if other['start_ms'] > ms]
    new = act_of(made, name)
    end = min([ms + act['end_ms'] - act['start_ms'], until, *later])
    return _with_act(made, {**new, 'strength': act['strength'], 'end_ms': max(end, ms + 1)}), name


def title(document, act) -> str:
    """What an act is called: its expression, else the name of what it moves most; '' when neither has a name."""
    found = _expression(document, act.get('expression')) if act.get('expression') else None
    if found is not None and isinstance(found.get('name'), str) and found['name']:
        return found['name']

    def share(row):
        low, high, rest = _bounds(document, row[0])
        return abs(row[1] - rest) / (high - low if math.isfinite(high - low) and high > low else 90.)
    for channel, _value in sorted(act['values'].items(), key=share, reverse=True):
        kind, _colon, name = channel.partition(':')
        section, name = ('parameters', name) if kind == 'param' else ('bones', name.rpartition('.')[0])
        item = next((item for item in document.get(section) or () if isinstance(item, Mapping) and item.get('id') == name), None)
        if item is not None and isinstance(item.get('name'), str) and item['name']:
            return item['name']
    return ''


def without_channels(record, gone) -> dict:
    """The record whose acts say nothing of the channels ``gone(channel)`` is true of; the very object when none did."""
    acts = listed(record)
    if not any(gone(channel) for act in acts for channel in act['values']):
        return record
    acts = [{**act, 'values': {channel: value for channel, value in act['values'].items() if not gone(channel)}} for act in acts]
    return _with(record, [act for act in acts if act.get('expression') or act['values']])
