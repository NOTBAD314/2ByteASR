"""Which part of an edited film a loaded edit list still plays, and at which of its own times.

An edit moves or removes stretches of the film. Everything it left alone is in
the list the player already holds, only at another time. Nothing here is
guessed: picture and sound are compared run by run, and what differs is not
served. No Qt, no player, no files.
"""
from __future__ import annotations

from dataclasses import dataclass
from io import StringIO
from weakref import ref

import numpy as np


NEAR_MS = 30_000
FURTHER = 64
PLACES = 32


@dataclass(frozen=True)
class ListMap:
    """``list time = project time + shift`` for every project time in ``[since, until)``."""
    shift: int
    since: int
    until: int

    def serves(self, project_ms):
        return self.since <= project_ms < self.until


def _picture(spec):
    """The film as (begin, end, file, distance to the file's own time)."""
    kept = spec.__dict__.get('_picture_rows')
    if kept is None:
        kept, begin = [], 0
        for run in spec.runs:
            end = begin + run.end_ms - run.start_ms
            distance = run.start_ms - begin if run.path else None
            if kept and kept[-1][2] == run.path and kept[-1][3] == distance:
                kept[-1] = (kept[-1][0], end, run.path, distance)
            elif end > begin:
                kept.append((begin, end, run.path, distance))
            begin = end
        spec.__dict__['_picture_rows'] = kept
    return kept


def _copies(spans):
    """When a sound plays and how many times at once: the same recording may lie on two lanes at the same place, twice as loud."""
    spans.sort()
    steps = [(a, b, 1) for a, b in spans]
    if any(one[1] > two[0] for one, two in zip(spans, spans[1:])):
        turns = {}
        for a, b in spans:
            turns[a], turns[b] = turns.get(a, 0) + 1, turns.get(b, 0) - 1
        times, steps, copies = sorted(turns), [], 0
        for a, b in zip(times, times[1:]):
            copies += turns[a]
            if copies:
                steps.append((a, b, copies))
    joined = []
    for a, b, copies in steps:
        if joined and joined[-1][1:] == (a, copies):
            joined[-1] = (joined[-1][0], b, copies)
        else:
            joined.append((a, b, copies))
    return joined


def _sound(spec):
    """Every audible stretch by what it plays. A fade counts only where it changes the sound."""
    kept = spec.__dict__.get('_sound_rows')
    if kept is not None:
        return kept
    lanes = {}
    for begin, stop, src, _track, path, stream, db, offset, envelopes in spec.sound:
        distance = src - begin
        if not envelopes:
            lanes.setdefault((path, stream, db, offset, distance, ()), []).append((begin, stop))
            continue
        fades = [(e['role'], e.get('curve'), e['start_ms'], max(e['end_ms'], e['start_ms'] + 1))
                 for e in envelopes if e['role'] != 'hold']
        edges = sorted({begin, stop, *(t for f in fades for t in f[2:] if begin < t < stop)})
        for a, b in zip(edges, edges[1:]):
            # Outside its own time a fade-in is silent before it and gone after it; a fade-out the reverse.
            if any(b <= f[2] if f[0] != 'out' else a >= f[3] for f in fades):
                continue
            active = tuple(sorted(f for f in fades if f[2] < b and f[3] > a))
            lanes.setdefault((path, stream, db, offset, distance, active), []).append((a, b))
    for spans in lanes.values():
        spans[:] = _copies(spans)
    spec.__dict__['_sound_rows'] = lanes
    return lanes


def _unlike(ours, theirs):
    """Where two sorted sets of stretches do not agree, in order."""
    ours, theirs = set(ours), set(theirs)
    left, right = sorted(ours - theirs), sorted(theirs - ours)
    points = sorted({t for rows in (left, right) for row in rows for t in row[:2]})
    i = j = 0
    for a, b in zip(points, points[1:]):
        while i < len(left) and left[i][1] <= a:
            i += 1
        while j < len(right) and right[j][1] <= a:
            j += 1
        one = left[i][2:] if i < len(left) and left[i][0] <= a else None
        two = right[j][2:] if j < len(right) and right[j][0] <= a else None
        if one != two:
            yield a, b


def _rows(spec):
    """Everything the film shows and sounds like as numbers: begin, end, distance to the recording's own time, what.

    Counted from the recording's own time a piece stays the same row wherever it lies in the film, so two films
    can be compared at any shift without building either again."""
    kept = spec.__dict__.get('_number_rows')
    if kept is None:
        kinds, rows = {}, []

        def add(begin, end, distance, *what):
            rows.append((begin, end, distance or 0, kinds.setdefault(what, len(kinds))))
        for begin, end, path, distance in _picture(spec):
            add(begin, end, distance, 'picture', path, distance is None)
        if spec.sound is not None:
            for (path, stream, db, offset, distance, fades), spans in _sound(spec).items():
                fades = tuple(sorted((role, str(curve), a + distance, b + distance) for role, curve, a, b in fades))
                for begin, end, copies in spans:
                    add(begin, end, distance, 'sound', path, stream, db, offset, fades, copies)
        kept = spec.__dict__['_number_rows'] = kinds, _in_order(np.array(rows, dtype=np.float64).reshape(-1, 4))
    return kept


def _in_order(rows):
    """By beginning, then what it is: two films that are alike have the same rows in the same places, at any shift."""
    return rows[np.lexsort((rows[:, 2], rows[:, 3], rows[:, 0]))]


class _Pair:
    """A loaded film and the wanted one."""

    def __init__(self, loaded, wanted):
        self.duration, self.possible = wanted.duration_ms, (
            loaded.track_id == wanted.track_id
            # The wanted film is mixed inside the list, the loaded one has no such mix.
            and (wanted.sound is None or loaded.sound is not None))
        if not self.possible:
            return
        kinds, self.theirs = _rows(wanted)
        held, ours = _rows(loaded)
        named = np.array([kinds.get(what, -1 - n) for n, what in enumerate(held)], dtype=np.float64)
        if wanted.sound is None:
            heard = np.array([what[0] == 'sound' for what in held], dtype=bool)
            ours = ours[~heard[ours[:, 3].astype(int)]]
        self.ours = ours.copy()
        self.ours[:, 3] = named[ours[:, 3].astype(int)]
        if (named != np.arange(len(named))).any():
            self.ours = _in_order(self.ours)
        holes = [named[n] for n, what in enumerate(held) if what[0] == 'picture' and what[2]]
        self.moves = ~np.isin(self.ours[:, 3], holes)

    def _between(self, begin, end, shift):
        """What touches this stretch in one film and not in the other."""
        ours, theirs = self.ours, self.theirs
        near = (ours[:, 1] >= begin + shift) & (ours[:, 0] <= end + shift)
        ours = ours[near]
        if shift:
            ours[:, :2] -= shift
            ours[self.moves[near], 2] += shift
        return _without_common(*_apart(ours, theirs[(theirs[:, 1] >= begin) & (theirs[:, 0] <= end)]))

    def until(self, at_ms, shift):
        """Up to where the loaded list plays the wanted film with this shift, or None.

        A shot used again and again is in the list at many places, and most of them part from the film within a
        clip or two. So it looks near by first, and further only while everything is still alike."""
        if not self.possible or not 0 <= at_ms < self.duration:
            return None
        reach = NEAR_MS
        while True:
            end = min(self.duration, at_ms + reach)
            until = _first_difference(*self._between(at_ms, end, shift), at_ms, end)
            if until is None or until < end or end == self.duration:
                return until
            reach *= FURTHER

    def since(self, at_ms, shift):
        """From where on it does, for a place where it does."""
        reach = NEAR_MS
        while True:
            begin = max(0, at_ms - reach)
            since = _last_difference(*self._between(begin, at_ms, shift), at_ms, begin)
            if since > begin or begin == 0:
                return since
            reach *= FURTHER

    def serve(self, at_ms, shift):
        until = self.until(at_ms, shift)
        return None if until is None else ListMap(shift, self.since(at_ms, shift), until)


def _apart(ours, theirs):
    """Without the rows both begin with and those both end with: of two films an edit apart that is nearly everything,
    and comparing them in place takes a tenth of what sorting them takes."""
    for step in (1, -1):
        size = min(len(ours), len(theirs))
        alike = (ours[::step][:size] == theirs[::step][:size]).all(axis=1)
        alike = size if alike.all() else int(alike.argmin())
        ours, theirs = ours[::step][alike:][::step], theirs[::step][alike:][::step]
    return ours, theirs


def _without_common(ours, theirs):
    """The rows only one of the two films has. A film has no row twice."""
    rows = np.concatenate((ours, theirs))
    order = np.lexsort(rows.T)
    twin = (rows[order[1:]] == rows[order[:-1]]).all(axis=1)
    alone = np.ones(len(rows), dtype=bool)
    alone[order[1:][twin]] = alone[order[:-1][twin]] = False
    return ours[alone[:len(ours)]], theirs[alone[len(ours):]]


def _differences(ours, theirs, order):
    """Where the films differ, one kind of row after another, in the order of the rows asked for."""
    rows, seen = np.concatenate((ours, theirs)), set()

    def spans(film, distance, kind):
        return [(int(a), int(b)) for a, b in film[(film[:, 2] == distance) & (film[:, 3] == kind), :2]]
    for row in rows[order(rows)]:
        distance, kind = key = row[2], row[3]
        if key not in seen:
            seen.add(key)
            yield row, _unlike(spans(ours, distance, kind), spans(theirs, distance, kind))


def _first_difference(ours, theirs, at_ms, until):
    """Where the two stop being alike after ``at_ms``, at most ``until``; None where they differ right there."""
    ours, theirs = ours[ours[:, 1] > at_ms], theirs[theirs[:, 1] > at_ms]
    for row, stretches in _differences(ours, theirs, lambda rows: np.argsort(rows[:, 0], kind='stable')):
        if row[0] >= until:
            break                      # nothing that begins later can differ earlier
        for a, b in stretches:
            if a > at_ms:
                until = min(until, a)
                break
            if b > at_ms:
                return None
    return until


def _last_difference(ours, theirs, at_ms, since):
    """Where the two begin to be alike before ``at_ms``, a place where they are; at least ``since``."""
    ours, theirs = ours[ours[:, 0] <= at_ms], theirs[theirs[:, 0] <= at_ms]
    for row, stretches in _differences(ours, theirs, lambda rows: np.argsort(-rows[:, 1], kind='stable')):
        if row[1] <= since:
            break
        since = max([since, *(b for _a, b in stretches if b <= at_ms)])
    return since


_last = (lambda: None, lambda: None, None)


def _pair(loaded, wanted):
    """Both films laid out for comparing. One edit asks twice: does the shift in use still serve, and if not, which does."""
    global _last
    one, other, pair = _last
    if one() is not loaded or other() is not wanted:
        pair = _Pair(loaded, wanted)
        _last = ref(loaded), ref(wanted), pair
    return pair


def serve(loaded, wanted, at_ms, shift):
    """How far around ``at_ms`` the loaded list plays the wanted film with this shift, or None."""
    return _pair(loaded, wanted).serve(at_ms, shift)


def _runs(spec):
    """Where every run of the film begins and ends, its place in its file, and which file: -1 for a hole."""
    kept = spec.__dict__.get('_run_rows')
    if kept is None:
        files = {}
        starts = np.array([run.start_ms for run in spec.runs], dtype=np.int64)
        ends = np.cumsum(np.array([run.end_ms for run in spec.runs], dtype=np.int64) - starts)
        begins = np.concatenate((np.zeros(1, np.int64), ends[:-1])) if len(ends) else ends
        which = np.array([files.setdefault(run.path, len(files)) if run.path else -1 for run in spec.runs], dtype=np.int64)
        kept = spec.__dict__['_run_rows'] = files, begins, ends, starts, which
    return kept


def _shifts(ours, theirs, at_ms):
    """Every place in ``theirs`` that shows what ``ours`` shows at ``at_ms``, as a distance."""
    names, begins, ends, starts, which = _runs(ours)
    here = np.flatnonzero((begins <= at_ms) & (at_ms < ends))
    if not len(here):
        return []
    here = here[0]
    files, begins2, ends2, starts2, which2 = _runs(theirs)
    if which[here] < 0:
        left = ends[here] - at_ms                          # black is black: only what follows it matters
        found = ends2[(which2 < 0) & (ends2 - left >= begins2)] - left
    else:
        path = next(name for name, number in names.items() if number == which[here])
        inside = starts[here] + at_ms - begins[here] - starts2
        found = (begins2 + inside)[(which2 == files.get(path, -2)) & (inside >= 0) & (inside < ends2 - begins2)]
    return (found - at_ms).tolist()


def find(loaded, wanted, at_ms, *, keep=None):
    """The map with the longest way ahead of ``at_ms``; ``keep`` is the shift in use and wins a draw.

    An edit moves the rest of the film by a little, so the nearest places are tried first, no more than a few
    dozen, and one that plays to the end of the film cannot be bettered."""
    pair, ahead = _pair(loaded, wanted), {}
    near = keep or 0
    places = sorted({near, *_shifts(wanted, loaded, at_ms)}, key=lambda shift: abs(shift - near))
    for shift in places[:PLACES]:
        until = pair.until(at_ms, shift)
        if until is not None:
            ahead[shift] = until
            if until == wanted.duration_ms:
                break
    if not ahead:
        return None
    # This pair holds the same immutable comparison for the full search.
    # Reuse the exact right edge already proven for the winning shift.
    best = max(ahead, key=ahead.get)
    return ListMap(best, pair.since(at_ms, best), ahead[best])


def _ass_time(text):
    hours, minutes, seconds = text.split(':')
    return (int(hours) * 60 + int(minutes)) * 60_000 + round(float(seconds) * 1000)


def _ass_text(ms):
    tenths = max(0, ms + 5) // 10
    return f'{tenths // 360_000}:{tenths // 6000 % 60:02d}:{tenths // 100 % 60:02d}.{tenths % 100:02d}'


_DIALOGUE = np.frombuffer(b'Dialogue:', np.uint8)
_DIGITS = np.array([0, 2, 3, 5, 6, 8, 9])                      # of 0:00:00.00
_WORTH = np.array([360_000, 60_000, 6000, 1000, 100, 10, 1], np.int32)
_BASE = np.array([10, 6, 10, 6, 10, 10, 10], np.int32)


def _moved_at_once(content, shift):
    """The same for every line together, or None when a time is not written as 0:00:00.00.

    Line by line a film with 10,000 captions took 26 ms of the interpreter while the window was painting the cut."""
    data = np.frombuffer(content.encode('utf-8', 'surrogatepass'), np.uint8).copy()
    ends = np.flatnonzero(data == 10) + 1
    if not len(ends) or ends[-1] != len(data):
        return None
    begins = np.concatenate((np.zeros(1, ends.dtype), ends[:-1]))
    long = ends - begins > len(_DIALOGUE)
    begins, ends = begins[long], ends[long]
    said = (np.lib.stride_tricks.sliding_window_view(data, len(_DIALOGUE))[begins] == _DIALOGUE).all(axis=1)
    begins, ends = begins[said], ends[said]
    if not len(begins):
        return content
    commas = np.flatnonzero(data == 44)
    first = np.searchsorted(commas, begins)
    if first[-1] + 2 >= len(commas):
        return None
    one, two, three = commas[first], commas[first + 1], commas[first + 2]
    if (three >= ends).any() or (two - one != 11).any() or (three - two != 11).any():
        return None
    spots = np.stack((one, two))[..., None] + 1 + _DIGITS
    digits = data[spots].astype(np.int32) - 48
    if (digits < 0).any() or (digits > 9).any() or (digits[..., [1, 3]] > 5).any():
        return None
    times = (digits @ _WORTH).astype(np.int64) * 10 + shift
    hundredths = np.maximum(0, times + 5) // 10
    if hundredths.max() >= 3_600_000:
        return None
    data[spots] = hundredths.astype(np.int32)[..., None] // _WORTH % _BASE + 48
    gone = times[1] <= 0
    if gone.any():
        kept = np.ones(len(data), dtype=bool)
        for begin, end in zip(begins[gone], ends[gone]):
            kept[begin:end] = False
        data = data[kept]
    return data.tobytes().decode('utf-8', 'surrogatepass')


def moved_ass(content, shift):
    """Caption events in the list's own time. What would end before its beginning has no place in it."""
    if not shift:
        return content
    moved = _moved_at_once(content, shift)
    return _moved_by_line(content, shift) if moved is None else moved


def _moved_by_line(content, shift):
    lines = []
    for line in StringIO(content, newline='\n'):
        if line.startswith('Dialogue:'):
            layer, begin, end, rest = line.split(',', 3)
            stop = _ass_time(end) + shift
            if stop <= 0:
                continue
            line = ','.join((layer, _ass_text(_ass_time(begin) + shift), _ass_text(stop), rest))
        lines.append(line)
    return ''.join(lines)


__all__ = ['ListMap', 'find', 'moved_ass', 'serve']
