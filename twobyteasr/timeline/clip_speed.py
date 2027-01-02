"""The speed of a clip: all of it, or one piece after another, with everything that goes along as one undo step.

A clip on the main track gets longer or shorter where it is, and what follows moves on by as much. A moment of the
timeline inside the clip goes where the film plays it now: captions with their words, karaoke and keys, markers,
chapters, volume curves, a separated voice. Locked tracks and stand-alone sound (music) stay. On another track only
the clip itself changes, and the captions that came with it.

Times are whole milliseconds, so at twenty times the speed a caption names a moment of the film to 20 ms only. The
exact moments are therefore kept beside what was moved (``TIMES``), and the next change of speed starts from them:
a clip can be made faster and slower any number of times, and back at its own speed every word is where it was. A kept
moment counts only while its caption is still shown there; one that was moved by hand is read off the clip again.
"""
from __future__ import annotations

import copy
import uuid
from dataclasses import dataclass, replace
from fractions import Fraction

from ..projects.save_ownership import reads_owned_project
from ..projects.studio_project import MAX_CLIP_SPEED, MIN_CLIP_SPEED, span_fits_speed
from ..subtitle_rules import karaoke_timing
from .studio_caption_timeline import CLOCK, KEY, LYRICS

TIMES = 'clip_speed_times'          # receipt of a caption, and studio_state for markers, chapters and volume keys


OTHER = 'other'


# ---------------------------------------------------------------- where a moment goes

@dataclass(frozen=True)
class Warp:
    """One clip as it played, ``source`` during ``shown``, and ``pieces`` ``(source from, to, shown from, to)`` as it plays now.

    ``beside``: project time minus film time of the clips that touch it, ``OTHER`` for one at another speed or of
    another film, None where nothing touches."""
    source: tuple
    shown: tuple
    pieces: tuple
    beside: tuple = (None, None)

    @classmethod
    def load(cls, saved):
        return cls(tuple(saved['source']), tuple(saved['shown']), tuple(map(tuple, saved['pieces'])), tuple(saved['beside']))

    def saved(self):
        return dict(source=list(self.source), shown=list(self.shown), pieces=[list(piece) for piece in self.pieces],
                    beside=list(self.beside))

    @property
    def speed(self):
        return Fraction(self.source[1] - self.source[0], self.shown[1] - self.shown[0])

    @property
    def delta(self):
        return self.pieces[-1][3] - self.shown[1]

    def film(self, time):
        """The moment of the film shown at ``time`` before the change."""
        return self.source[0] + (time - self.shown[0]) * self.speed

    def was(self, film):
        """When that was."""
        return self.shown[0] + (film - self.source[0]) / self.speed

    def piece(self, film):
        return next((piece for piece in self.pieces if film < piece[1]), self.pieces[-1])

    def plays(self, film):
        a, b, start, end = self.piece(film)
        return start + (film - a) * Fraction(end - start, b - a)

    def __call__(self, time):
        if time <= self.shown[0]:
            return Fraction(time)
        return Fraction(time + self.delta) if time >= self.shown[1] else self.plays(self.film(time))

    def follow(self, time, kept=None):
        """``(film, now)``: the moment of the film a whole millisecond stands for, and where that plays now.

        ``film`` is None outside the clip; ``now`` is only shifted there."""
        if self.shown[0] <= time <= self.shown[1]:
            if kept is not None and self.shows(kept, time):
                film = _unpacked(kept)[0]
                return film, self.plays(film)
            if self.shown[0] < time < self.shown[1]:
                film = self.film(time)
                return film, self.plays(film)
        return None, self(time)

    def agrees(self, moments):
        """Whether one of these ``(time, kept)`` is still shown where it was kept for."""
        return any(self.shows(kept, time) for time, kept in moments if kept is not None)

    def shows(self, kept, time):
        film, push = _unpacked(kept)
        slack = 0 if self.speed == 1 else 1 + 1 / self.speed
        return self.source[0] <= film <= self.source[1] and abs(self.was(film) + push - time) <= slack

    def keep(self, film, now, time):
        """What to keep of ``film``, which plays at ``now`` and was written as ``time``. None: the clip itself tells."""
        a, b, start, end = self.piece(film)
        if end - start == b - a and now == time:
            return None
        push = time - round(self.plays(film) if now is None else now)
        moment = film.numerator if film.denominator == 1 else f'{film.numerator}/{film.denominator}'
        return [moment, push] if push else moment

    def offsets(self, start, end, *, now=False):
        """Project time minus film time of all that is played from ``start`` to ``end``, old times. One number: one clock."""
        found = {self.beside[0]} if start < self.shown[0] else set()
        if end > self.shown[1]:
            found.add(self.beside[1] + self.delta if now and isinstance(self.beside[1], int) else self.beside[1])
        inside = max(start, self.shown[0]), min(end, self.shown[1])
        for a, b, at, stop in self.pieces if now else ((*self.source, *self.shown),):
            if inside[0] < inside[1] and self.film(inside[0]) < b and self.film(inside[1]) > a:
                found.add(at - a if stop - at == b - a else OTHER)
        found.discard(None)
        return found.pop() if len(found) == 1 and OTHER not in found else None

    def heard(self, time):
        """Like ``film``, also on the clips beside it; None where that cannot be said."""
        side = 0 if time < self.shown[0] else 1 if time > self.shown[1] else None
        if side is None:
            return Fraction(self.film(time))
        return Fraction(time - self.beside[side]) if isinstance(self.beside[side], int) else None

    def sung(self, film):
        """Where ``heard`` plays now."""
        side = 0 if film < self.source[0] else 1 if film > self.source[1] else None
        if side is None:
            return self.plays(film)
        return film + self.beside[side] + side * self.delta if isinstance(self.beside[side], int) else None


def _unpacked(kept):
    moment, push = kept if isinstance(kept, (list, tuple)) else (kept, 0)
    return Fraction(moment), push


class _Moments:
    """Single times that go along, each kept under its name."""

    def __init__(self, warp, known=None):
        self.warp, self.known, self.kept = warp, known or {}, {}

    def __call__(self, name, time, *, after=None, store=None):
        """Where ``time`` goes in whole milliseconds; later than ``after``. ``store``: its name from now on."""
        kept = self.known.get(name)
        film, now = self.warp.follow(time, kept)
        moved = round(now) if after is None else max(round(now), after + 1)
        if film is not None:
            kept = self.warp.keep(film, now, moved)
        if kept is not None:
            self.kept[store or name] = kept
        return moved


def _comes_after(one, two):
    """Whether ``two`` began when ``one`` had ended. In whole milliseconds they can also seem to meet where they overlap."""
    return one[1] <= two[0] and (one[5] is None or two[4] is None or one[5] - two[4] < 1)


def _whole(rows, low, high):
    """Whole milliseconds for ``rows`` of ``(old start, old end, new start, new end, film start, film end)`` in time order.

    The new ones and those of the film are exact. Each keeps a length, none begins before the end of one it came
    after, and none leaves ``low``..``high``. None when they do not all fit."""
    early = sorted(range(len(rows)), key=lambda n: rows[n][1])
    starts, ends, over, done, reached = [], [None] * len(rows), [], 0, low
    for number, row in enumerate(rows):
        while done < len(early) and rows[early[done]][1] <= row[0] and ends[early[done]] is not None:
            over.append(early[done])
            done += 1
        for before in [n for n in over if _comes_after(rows[n], row)]:
            reached = max(reached, ends[before])
            over.remove(before)
        starts.append(max(round(row[2]), reached))
        ends[number] = max(round(row[3]), starts[number] + 1)
    follow = [high] * (len(rows) + 1)
    for number in range(len(rows) - 1, -1, -1):
        after = next((n for n in range(number + 1, len(rows)) if _comes_after(rows[number], rows[n])), len(rows))
        ends[number] = min(ends[number], follow[after])
        starts[number] = min(starts[number], ends[number] - 1)
        follow[number] = min(follow[number + 1], starts[number])
    return list(zip(starts, ends)) if follow[0] >= low else None


def _crowded(rows, low, high):
    """More words than milliseconds: neighbours share one, in order, and none is left without."""
    spans, at = [], low
    for _old, _stop, start, end, *_film in rows:
        at = min(max(round(start), at), high - 1)
        spans.append((at, min(max(round(end), at + 1), high)))
    return spans


# ---------------------------------------------------------------- captions

def joined_times(captions):
    """The kept moments of captions that become one: ``(receipt, words of the caption)`` in time order."""
    each = [(receipt.get(TIMES) or {}, words) for receipt, words in captions]
    if len(each) < 2 or not any(times for times, _words in each):
        return each[0][0] if each else {}
    clocks = {times.get('clock') for times, _words in each}
    return dict(cue=[(each[0][0].get('cue') or [None])[0], (each[-1][0].get('cue') or [None])[-1]],
                words=[row for times, words in each for row in times.get('words') or [[word['text'], None, None] for word in words]],
                **({'tail': tail} if (tail := each[-1][0].get('tail')) else {}),
                **({'clock': clocks.pop()} if len(clocks) == 1 and None not in clocks else {}))


def _same_words(words, kept, warp):
    """The kept row of each of ``words``: the caption can have been cut, or joined with another, since."""
    if [word['text'] for word in words] == [row[0] for row in kept]:
        return kept
    if not kept:
        return [None] * len(words)

    def distance(word, row):
        gaps = [abs(warp.was(film) + push - word[key])
                for key, entry in zip(('start_ms', 'end_ms'), row[1:]) if entry is not None for film, push in (_unpacked(entry),)]
        return sum(gaps) if gaps else 2 * (1 + 1 / warp.speed)
    # The longest common run of texts, and of several the one that is nearest in time.
    best = [[(0, 0)] * (len(kept) + 1) for _ in range(len(words) + 1)]
    for i in range(len(words) - 1, -1, -1):
        for j in range(len(kept) - 1, -1, -1):
            best[i][j] = max(best[i + 1][j], best[i][j + 1])
            if words[i]['text'] == kept[j][0]:
                count, near = best[i + 1][j + 1]
                best[i][j] = max(best[i][j], (count + 1, near - distance(words[i], kept[j])))
    found, j = [], 0
    for i, word in enumerate(words):
        while j < len(kept) and best[i][j] == best[i][j + 1] and best[i][j] != best[i + 1][j]:
            j += 1
        if j < len(kept) and word['text'] == kept[j][0] and best[i][j] != best[i + 1][j]:
            found.append(kept[j])
            j += 1
        else:
            found.append(None)
    return found


def retime_captions(project, warp, *, locked=(), only=None, apart=()):
    """Captions said in the clip go where their sound goes, later ones move on. Returns the tracks that stay.

    ``only``: just these captions, and none is moved. ``apart``: these follow a clip of their own."""
    from ..subtitle_rules.display_timing import handoffs_seen, reconcile_editorial_handoffs
    from .studio_caption_timeline import (
        caption_ripple_skipped, ensure_independent_captions, put_overrides_on_the_clock, shift_caption)
    ensure_independent_captions(project)
    # A project whose captions were on the timeline from the start may have no receipts yet.
    project.studio_state.setdefault(KEY, {'version': 1, 'instances': {}}).setdefault('instances', {})
    put_overrides_on_the_clock(project)
    skipped, inside, gave = caption_ripple_skipped(project, locked), {}, {}
    for cue in project.cues:
        if cue.speaker_id in skipped or cue.end_ms < warp.shown[0] or cue.id in apart or only is not None and cue.id not in only:
            continue
        # At a high speed an edge that is written on the end of the clip can stand for a moment some way inside it.
        start, end = (warp.follow(time, kept)[0] for time, kept in _edges(project, cue, warp))
        if (cue.end_ms > warp.shown[0] or end is not None and end > warp.source[0]) and (
                cue.start_ms < warp.shown[1] or start is not None and start < warp.source[1]):
            inside.setdefault(cue.speaker_id, []).append(cue)
        elif warp.delta and only is None and cue.start_ms >= warp.shown[1]:
            shift_caption(project, cue, warp.delta)
    for cues in inside.values():
        cues.sort(key=lambda cue: (cue.start_ms, cue.end_ms, cue.id))
        ends = [_edges(project, cue, warp) for cue in cues]
        for one, two in zip(ends, ends[1:]):
            # Two captions that meet do so at one moment, also when only one of them knows it (a caption split in two).
            if one[1][0] == two[0][0] and (one[1][1] is None) != (two[0][1] is None):
                one[1] = two[0] = one[1] if two[0][1] is None else two[0]
        edges = [[warp.follow(time, kept) for time, kept in pair] for pair in ends]
        rows = [(cue.start_ms, cue.end_ms, start[1], end[1], start[0], end[0]) for cue, (start, end) in zip(cues, edges)]
        spans = _whole(rows, min(warp.shown[0], round(rows[0][2])), max(warp.pieces[-1][3], round(max(row[3] for row in rows))))
        if spans is None:
            raise ValueError('变速后片段太短，放不下里面的字幕')
        for cue, span, edge in zip(cues, spans, edges):
            if tail := _retime_caption(project, cue, warp, span, edge):
                gave[cue.id, cue.start_ms, tail[1]] = tail[0]
    if gave:
        # Which overlaps give way depends on how long they are now. What gave way before may do so again.
        starts, seen = {cue.id: cue.start_ms for cue in project.cues}, handoffs_seen(project)
        for full, successor in gave.items():
            seen.setdefault(full, set()).add((successor, starts.get(successor)))
        lengths = {cue.id: cue.end_ms - cue.start_ms for cue in project.cues}
        changed = reconcile_editorial_handoffs(project, {cue_id for cue_id, _start, _end in gave})
        for cue in project.cues:
            timing, length = (cue.transform or {}).get(karaoke_timing.KEY), cue.end_ms - cue.start_ms
            if cue.id in changed and timing and timing.get('duration_ms') == lengths[cue.id] and timing['marks'][-1] <= length:
                cue.transform = {**cue.transform, karaoke_timing.KEY: {**timing, 'duration_ms': length}}
    project.cues = sorted(project.cues, key=lambda cue: (cue.start_ms, cue.end_ms, cue.id))
    return skipped


def at_own_speed(project, sequence, *, locked=()):
    """``sequence`` with every clip at its own speed, and the captions of ``project`` where they are said then.

    A cut that is made from the recording starts here: whatever the speed was, it finds every word at its own time."""
    from .studio_caption_timeline import _source_of
    segments, shift = [replace(item) for item in sorted(sequence.segments, key=lambda item: (item.timeline_in_ms, item.id))], 0
    if all(item.duration_ms == item.source_duration_ms for item in segments):
        return sequence

    def beside(item, other):
        own = other.duration_ms == other.source_duration_ms and _source_of(sequence, other) == _source_of(sequence, item)
        return other.timeline_in_ms - other.source_in_ms if own else OTHER
    for number, item in enumerate(segments):
        item.timeline_in_ms += shift
        item.timeline_out_ms += shift
        shown, film = (item.timeline_in_ms, item.timeline_out_ms), (item.source_in_ms, item.source_out_ms)
        if item.duration_ms == item.source_duration_ms or not item.duration_ms or not item.source_duration_ms:
            continue
        left = segments[number - 1] if number and segments[number - 1].timeline_out_ms == shown[0] else None
        right = segments[number + 1] if number + 1 < len(segments) and segments[number + 1].timeline_in_ms + shift == shown[1] else None
        right = right and replace(right, timeline_in_ms=right.timeline_in_ms + shift, timeline_out_ms=right.timeline_out_ms + shift)
        warp = Warp(film, shown, ((*film, shown[0], shown[0] + item.source_duration_ms),),
                    (left and beside(item, left), right and beside(item, right)))
        retime_captions(project, warp, locked=locked)
        item.timeline_out_ms += warp.delta
        shift += warp.delta
    return replace(sequence, segments=segments)


def _times(project, cue, warp):
    times = (project.studio_state[KEY]['instances'].get(cue.id) or {}).get(TIMES) or {}
    if 'tail' in times and not _giving_way(cue):
        if warp.shows(times['tail'][1], cue.end_ms):                    # it has its full length back since
            times = {**times, 'cue': [(times.get('cue') or [None])[0], times['tail'][1]]}
        else:
            times = {name: value for name, value in times.items() if name != 'tail'}
    return times


def _giving_way(cue):
    """The note of a caption that ends early for the next speaker."""
    mark = (cue.transform or {}).get('display_handoff') or {}
    return mark if mark.get('version') == 'editorial-handoff-v1' and mark.get('display_interval_ms') == [cue.start_ms, cue.end_ms] else {}


def _edges(project, cue, warp):
    """Both ends of the caption, each with what was kept of it. A caption split since begins where its first word does."""
    from .studio_caption_timeline import _words
    times, edges = _times(project, cue, warp), (cue.start_ms, cue.end_ms)
    known = list(times.get('cue') or (None, None))
    lost = [side for side in (0, 1) if known[side] is None or not warp.shows(known[side], edges[side])]
    for side in lost:
        known[side] = None
    if lost and times.get('words') and (words := _words(project, cue)[0]):
        rows = _same_words(words, times['words'], warp)
        for side in lost:
            word, row = words[-side], rows[-side]
            if row and row[1 + side] is not None and word[('start_ms', 'end_ms')[side]] == edges[side]:
                known[side] = row[1 + side]
    return list(zip(edges, known))


def _retime_caption(project, cue, warp, span, edges):
    """Put ``cue`` at ``span``. Returns ``(next speaker's caption, its full end)`` when it gives way, or did so."""
    from ..recognition.cue_word_alignment import EXACT_OVERRIDES
    from .link_timing import _graded_at, following
    from .studio_caption_timeline import _remember, _words
    old, known, gives_way = (cue.start_ms, cue.end_ms), _times(project, cue, warp), _giving_way(cue)
    words, reason = _words(project, cue)
    sung, timing = karaoke_timing.lyrics_words(project, cue), karaoke_timing.timing_of(cue)
    in_step = karaoke_timing.status(cue) == 'ok'
    times = dict(cue=[warp.keep(film, now, time) if film is not None else kept
                      for (film, now), time, kept in zip(edges, span, known.get('cue') or (None, None))])
    cue.start_ms, cue.end_ms = span
    kept_words = _same_words(words, known.get('words') or [], warp)
    if not warp.agrees([*zip(old, known.get('cue') or ()), *((word[key], entry) for word, row in zip(words, kept_words) if row
                                                             for key, entry in zip(('start_ms', 'end_ms'), row[1:]))]):
        known = {}                                                      # moved by hand since: nothing kept is true any more
    film_of = {time: film for time, (film, _now) in zip(old, edges) if film is not None}
    for word, row in zip(words, kept_words):
        for key, entry in zip(('start_ms', 'end_ms'), row[1:] if row else (None, None)):
            film_of.setdefault(word[key], warp.follow(word[key], entry)[0])
    times['words'] = _retime_words(words, kept_words, warp, old, span)
    override = project.studio_state.get('term_word_overrides', {}).get(cue.id) or {}
    if override.get('words'):
        if words and override.get('text') == cue.text and override.get('alignment_provenance') in EXACT_OVERRIDES:
            override['words'] = [dict(text=cue.text[word['char_start']:word['char_end']], start_ms=word['start_ms'],
                                      end_ms=word['end_ms']) for word in words]
        else:
            _retime_words(override['words'], [None] * len(override['words']), warp, old, span)
    _remember(project, cue, cue, words, reason)
    receipt = project.studio_state[KEY]['instances'][cue.id]

    # One clock says how far the caption is from what was heard. At another speed there is none; what it was
    # measured from is kept, and at one speed of 1 it is that again.
    before, after = warp.offsets(*old), warp.offsets(*old, now=True)
    clock = known.get('clock')
    if CLOCK in receipt and before is not None:
        clock = int(receipt[CLOCK]) - before
    receipt.pop(CLOCK, None)
    one = clock is not None and after is not None
    if one:
        receipt[CLOCK] = clock + after
    elif clock is not None:
        times['clock'] = clock

    receipt.pop(LYRICS, None)
    if sung:
        rows = [dict(start_ms=old[0] + word.start_ms, end_ms=old[0] + word.end_ms, text='') for word in sung]
        lyrics = known.get('lyrics') or []
        kept = _retime_words(rows, lyrics if len(lyrics) == len(rows) else [None] * len(rows), warp, old, span)
        if not one:
            times['lyrics'] = kept
            receipt[LYRICS] = [[row['start_ms'], row['end_ms']] for row in rows]

    look, moments, tail = dict(cue.transform or {}), _Moments(warp, known.get('look')), known.get('tail')
    waiting = known.get('karaoke') or {}
    if in_step or timing is None and waiting.get('text') == cue.text:
        # A unit that begins with a word or with the caption is sung at that very moment.
        exact = {time: film for time, film in film_of.items() if film is not None}
        _retime_karaoke(look, timing or waiting, moments, exact, old[0], span, times)
    if tail and gives_way:                                              # its note was written anew since
        moments.known = {**moments.known, _tail(gives_way): tail[1]}
    _retime_look(look, moments, old, span)
    if look != (cue.transform or {}):
        cue.transform = look
    full = cue.end_ms
    if gives_way:
        full = _giving_way(cue)['base_display_interval_ms'][1]
        film = warp.follow(gives_way['base_display_interval_ms'][1], moments.known.get(_tail(gives_way)))[0]
        tail = film is not None and [gives_way.get('successor_id'), warp.keep(film, None, full)]
    elif tail:
        tail = edges[1][0] is not None and [tail[0], warp.keep(edges[1][0], None, full)]
    if tail and after is None:
        times['tail'] = tail
    if moments.kept:
        times['look'] = moments.kept

    if receipt.get('boundaries'):
        receipt['boundaries'] = _graded_at(receipt['boundaries'], lambda time: round(warp(time)))
    if receipt.get('segment_anchors') and receipt.get('anchor_base_interval') == list(old):
        starts = []
        for number, row in enumerate(receipt['segment_anchors']):
            begin = moments(f'anchor:{number}', row['start_ms'])
            starts.append(dict(row, start_ms=min(max(begin, span[0]), span[1] - 1),
                               **({'end_ms': min(max(round(warp(row['end_ms'])), begin + 1), span[1])} if 'end_ms' in row else {})))
        receipt.update(segment_anchors=starts, anchor_base_interval=list(span))
    if link := following(receipt, *old):
        receipt['link_follow'] = dict(link, timeline_interval=None)     # its place is read off the clips at the end
    receipt.pop(TIMES, None)
    if times.keys() - {'cue', 'words'} or any(entry is not None for row in (times['cue'], *times['words']) for entry in row[-2:]):
        receipt[TIMES] = times
    return tail and (tail[0], full)


def _retime_words(words, kept, warp, old, span):
    """Put ``words`` where their sound plays now, inside their caption, and return what to keep of them."""
    edges = [[warp.follow(word[key], entry) for key, entry in zip(('start_ms', 'end_ms'), row[1:] if row else (None, None))]
             for word, row in zip(words, kept)]
    rows = [(word['start_ms'], word['end_ms'], start[1], end[1], start[0], end[0]) for word, (start, end) in zip(words, edges)]
    low = span[0] if all(row[0] >= old[0] for row in rows) else min(span[0], *(round(row[2]) for row in rows))
    high = span[1] if all(row[1] <= old[1] for row in rows) else max(span[1], *(round(row[3]) for row in rows))
    found = []
    for word, row, edge, times in zip(words, kept, edges, _whole(rows, low, high) or _crowded(rows, low, high)):
        word['start_ms'], word['end_ms'] = times
        found.append([word['text'], *(warp.keep(film, now, time) if film is not None else entry
                                      for (film, now), time, entry in zip(edge, times, row[1:] if row else (None, None)))])
    return found


def _retime_karaoke(look, timing, moments, exact, begin, span, times):
    """The units go where they are sung. Where they are too short for a file they wait until the clip is slower again."""
    warp, length, films, marks = moments.warp, span[1] - span[0], [], []
    for number, mark in enumerate(timing['marks']):
        if 'films' in timing:                           # it waited: its marks are not on the timeline
            film, now = Fraction(timing['films'][number]), warp.sung(Fraction(timing['films'][number]))
        else:
            film, now = warp.follow(begin + mark, moments.known.get(f'karaoke:{number}') or exact.get(begin + mark))
            film = warp.heard(begin + mark) if film is None else film
        films.append(film)
        marks.append(now)
    least = karaoke_timing.MIN_UNIT_MS
    whole = karaoke_timing._clean([mark - span[0] for mark in marks], length) if None not in marks else []
    if not whole or whole[0] < 0 or any(b - a < least for a, b in zip(whole, whole[1:])):
        look.pop(karaoke_timing.KEY, None)
        if None not in films:
            times['karaoke'] = dict(timing, films=[str(film) for film in films])
        return
    for number, (film, now, mark) in enumerate(zip(films, marks, whole)):
        if film is not None and warp.source[0] <= film <= warp.source[1]:
            if (kept := warp.keep(film, now, mark + span[0])) is not None:
                moments.kept[f'karaoke:{number}'] = kept
    look[karaoke_timing.KEY] = {**{key: value for key, value in timing.items() if key != 'films'},
                                'duration_ms': length, 'marks': whole}


def _retime_look(look, moments, old, span):
    """Keys of the text layers count from the start of the caption; so does the tail left to the next speaker."""
    layers = look.get('language_layers') or {}
    if any(row.get('keyframes') for row in layers.values()):
        look['language_layers'] = layers = copy.deepcopy(dict(layers))
        for name, row in layers.items():
            for field, points in (row.get('keyframes') or {}).items():
                moved, last = [], None
                for number, (stamp, *rest) in enumerate(points):
                    last = moments(f'{name}:{field}:{number}', old[0] + stamp, after=last)
                    moved.append([last - span[0], *rest])
                row['keyframes'][field] = moved
    if mark := look.get('display_handoff'):
        look['display_handoff'] = _retime_tail(mark, old, span, moments)


def _tail(mark):
    return f"tail:{mark.get('version')}"


def _retime_tail(mark, old, span, moments):
    """The note that a caption shown as ``old`` ends elsewhere than it would by itself. One may lie under another."""
    full = mark.get('base_display_interval_ms') or ()
    if mark.get('display_interval_ms') != list(old) or len(full) != 2 or full[0] != old[0]:
        return mark
    whole = [span[0], moments(_tail(mark), full[1], after=span[0])]
    mark = {**mark, 'base_display_interval_ms': whole, 'display_interval_ms': list(span)}
    if 'adjustment_ms' in mark:
        mark['adjustment_ms'] = span[1] - whole[1]
    if under := mark.get('covered_handoff'):
        mark['covered_handoff'] = _retime_tail(under, full, whole, moments)
    return mark


# ---------------------------------------------------------------- everything else that is kept in project time

def _retime_curve(curve, moments, name):
    """Volume keys go with the sound under them. A step over a change of speed gets a key there."""
    from .audio_keyframes import GainCurve
    warp, rows = moments.warp, curve.rows()
    for knot in sorted({warp.shown[0], warp.shown[1], *(round(warp.was(piece[0])) for piece in warp.pieces[1:])}):
        index = next((n for n, row in enumerate(rows) if row[0] > knot), 0)
        if index and rows[index - 1][0] < knot and rows[index - 1][2] != 'hold' and rows[index - 1][1] != rows[index][1]:
            left, right = rows[index - 1], rows[index]
            rows[index - 1:index] = curve._part(left, right, left[0], knot) + (
                [[knot, curve.at(knot), 'linear']] if left[2] == 'linear' else curve._part(left, right, knot, right[0]))
    moved, last, before = [], -1, {time: number for number, time in enumerate(curve.times)}
    for number, (time, db, step) in enumerate(rows):
        last = moments(f'{name}:{before.get(time)}', time, after=last, store=f'{name}:{number}')
        moved.append([last, db, step])
    return GainCurve.from_rows(moved)


def _retime_sounds(working, sound_ids, warp, speeds, was):
    """Sounds of their own that belong to the film, cut where its speed changes. ``speeds``: that of each piece."""
    from .studio_clip_edit import _rate, sound_piece
    from .studio_edit_sequence import sequence_of
    knots = [round(warp.was(piece[0])) for piece in warp.pieces] + [warp.shown[1]]
    for lane in working.audio_tracks if sound_ids else ():
        made = []
        for sound in lane.clips:
            if sound.id not in sound_ids or sound.timeline_out_ms <= warp.shown[0]:
                made.append(sound)
                continue
            start, end, rate, stop = sound.timeline_in_ms, sound.timeline_out_ms, _rate(sound), sound.source_out_ms
            cuts = [start, *(knot for knot in dict.fromkeys(knots) if start < knot < end), end]
            films = [sound.source_in_ms, *(min(stop, sound.source_in_ms + round((cut - start) * rate)) for cut in cuts[1:-1]), stop]
            for number, (a, b) in enumerate(zip(cuts, cuts[1:])):
                if films[number] >= films[number + 1]:
                    continue
                piece = sound_piece(sequence_of(working), sound) if number else sound
                if warp.shown[0] <= a < warp.shown[1]:
                    piece.playback_rate = float(rate * speeds[max(n for n, knot in enumerate(knots[:-1]) if knot <= a)] / was)
                piece.source_in_ms, piece.source_out_ms = films[number], films[number + 1]
                piece.timeline_in_ms = round(warp(a))
                piece.timeline_out_ms = max(round(warp(b)), piece.timeline_in_ms + 1)
                made.append(piece)
        lane.clips = sorted(made, key=lambda clip: (clip.timeline_in_ms, clip.id))


def _retime_grade(working, clip, factor):
    """The keys of a colour grade count from the start of the clip on the timeline."""
    from . import grade_cut

    def longer(keys):
        return {name: [[round(float(stamp * factor), 6), value] for stamp, value in points] for name, points in keys.items()}
    if not grade_cut.has_keys(clip):
        return
    try:
        keys = longer(grade_cut._read(clip.effects[grade_cut.GRADE]['keyframes']))
        known = dict(working.studio_state.get(grade_cut.KEY) or {})
        if clip.id in known:
            cut, whole = known[clip.id]
            known[clip.id] = [round(float(cut * factor), 6), longer(grade_cut._read(whole))]
    except (ValueError, TypeError, KeyError, AttributeError):
        return
    clip.effects = {**clip.effects, grade_cut.GRADE: {**clip.effects[grade_cut.GRADE], 'keyframes': keys}}
    if known:
        working.studio_state[grade_cut.KEY] = known


# ---------------------------------------------------------------- the edit

def _located(project, clip_id):
    found = next(((track, clip) for track in project.video_tracks for clip in track.clips if clip.id == clip_id), None)
    if found is None:
        raise ValueError('片段已经不在时间轴上')
    return found


def _speed(value):
    try:
        speed = Fraction(str(value))
    except (ValueError, ZeroDivisionError):
        raise ValueError('速度必须是数字') from None
    if not Fraction(str(MIN_CLIP_SPEED)) <= speed <= Fraction(str(MAX_CLIP_SPEED)):
        raise ValueError(f'速度只能在 {MIN_CLIP_SPEED:g} 到 {MAX_CLIP_SPEED:g} 倍之间')
    return speed


def _speed_of(film, length):
    """What makes ``film`` last ``length``. At the limits a length in whole milliseconds may round past them."""
    speed = Fraction(film, length)
    limit = min(max(speed, Fraction(str(MIN_CLIP_SPEED))), Fraction(str(MAX_CLIP_SPEED)))
    return limit if span_fits_speed(length, film, limit) else _speed(speed)


def set_speed_command(project, clip_id, speed, *, page=None, locked_speakers=(), label='改变片段速度'):
    """The clip plays ``speed`` times as fast as its file."""
    speed, (_track, clip) = _speed(speed), _located(project, clip_id)
    span = clip.source_out_ms - clip.source_in_ms
    pieces = [(clip.source_in_ms, clip.source_out_ms, max(1, round(span / speed)))]
    return _retime(project, clip_id, pieces, [speed], page, locked_speakers, label)


def restore_speed_command(project, clip_id, *, page=None, locked_speakers=()):
    return set_speed_command(project, clip_id, 1, page=page, locked_speakers=locked_speakers, label='恢复原速')


def set_duration_command(project, clip_id, length_ms, *, page=None, locked_speakers=()):
    """The clip plays all it plays now, in ``length_ms``."""
    _track, clip = _located(project, clip_id)
    return set_speed_pieces_command(project, clip_id, [(clip.source_in_ms, clip.source_out_ms, length_ms)],
                                    page=page, locked_speakers=locked_speakers, label='设定片段时长')


def set_speed_pieces_command(project, clip_id, pieces, *, page=None, locked_speakers=(), label='改变片段速度'):
    """The clip in ``pieces`` of its film ``(source from, to, length)``, one after another without a gap. A curve is many."""
    _track, clip = _located(project, clip_id)
    pieces = [tuple(int(value) for value in piece) for piece in pieces]
    if (not pieces or pieces[0][0] != clip.source_in_ms or pieces[-1][1] != clip.source_out_ms
            or any(a[1] != b[0] for a, b in zip(pieces, pieces[1:])) or any(a >= b or length < 1 for a, b, length in pieces)):
        raise ValueError('变速的各段必须首尾相接，正好盖满片段')
    speeds = [_speed_of(b - a, length) for a, b, length in pieces]
    return _retime(project, clip_id, pieces, speeds, page, locked_speakers, label)


@reads_owned_project
def _retime(project, clip_id, pieces, speeds, page, locked_speakers, label):
    from . import grade_cut, nest_sound
    from ..playback.chapter_progress_bar import follow_film
    from .link_timing import _linked_clips, following
    from .set_aside_captions import note, waiting
    from .studio_caption_timeline import locked_caption_speakers
    from .studio_clip_edit import _editable, _finalize_edit, _rate, _rippled_sound, _shift, _working_copy, video_track_locked
    from .studio_edit_sequence import sequence_of
    from .studio_media_pool import primary_video_track_id
    track, clip = _located(project, clip_id)
    main = track.id == primary_video_track_id(project)
    _editable(project, track.id, clip_ids=[item.id for item in track.clips if item.id == clip_id or main and item.timeline_in_ms >= clip.timeline_out_ms])
    shown, at = [], clip.timeline_in_ms
    for a, b, length in pieces:
        shown.append((a, b, at, at + length))
        at += length

    def beside(other):
        own = other.timeline_out_ms - other.timeline_in_ms == other.source_out_ms - other.source_in_ms and other.asset_id == clip.asset_id
        return other.timeline_in_ms - other.source_in_ms if own else OTHER
    left = next((item for item in track.clips if item.timeline_out_ms == clip.timeline_in_ms), None)
    right = next((item for item in track.clips if item.timeline_in_ms == clip.timeline_out_ms), None)
    warp = Warp((clip.source_in_ms, clip.source_out_ms), (clip.timeline_in_ms, clip.timeline_out_ms), tuple(shown),
                (left and beside(left), right and beside(right)))
    if len(pieces) == 1 and not warp.delta and float(speeds[0]) == float(clip.playback_rate or 1.0):
        raise ValueError('片段速度没有改变')

    working, was = _working_copy(project), _rate(clip)
    receipts = working.studio_state.get(KEY, {}).get('instances', {})
    linked, apart = set(), set()        # captions that came with this clip, and those said during it that came with another
    for cue in working.cues:
        if link := following(receipts.get(cue.id), cue.start_ms, cue.end_ms):
            if any(item.id == clip_id for _track, item in _linked_clips(project, link)):
                linked.add(cue.id)
            elif cue.start_ms < warp.shown[1]:
                apart.add(cue.id)
    if main:
        sounds = nest_sound.going_with(project, [item.id for item in track.clips if item.timeline_in_ms >= clip.timeline_in_ms])
        free = [item.id for item in project.video_tracks if not video_track_locked(project, item)]
        lanes, _apart = _rippled_sound(project, free, False, False)
        voices = {lane for row in project.studio_state.get('audio_stem_replacements', ()) if row['source'] in lanes for lane in row['lanes']}
        sounds |= {sound.id for lane in project.audio_tracks if lane.id in voices and not lane.locked for sound in lane.clips}
        moments = _Moments(warp, working.studio_state.get(TIMES))
        _move_other_tracks(project, working, warp, moments, free, track.id)
        for item in _located(working, clip_id)[0].clips:
            if item.timeline_in_ms >= warp.shown[1]:
                _shift(item, warp.delta)
    else:
        sounds = nest_sound.going_with(project, [clip_id])
    _retime_sounds(working, sounds, warp, speeds, was)
    _place_clip(working, clip_id, warp, speeds)

    locked = locked_caption_speakers(project, page, locked_speakers)
    skipped = retime_captions(working, warp, locked=locked, only=None if main else linked, apart=apart)
    if main:
        note(working.studio_state, waiting(project), 'speed', locked=locked, warp=warp.saved())
        sequence = sequence_of(working)
        for name in ('in_point_ms', 'out_point_ms'):
            if (value := getattr(sequence, name)) is not None:
                setattr(sequence, name, moments(name, value))
        sequence.markers = [replace(mark, time_ms=moments(f'marker:{mark.id}', mark.time_ms)) for mark in sequence.markers]
        count = iter(range(10 ** 9))
        follow_film(working.studio_state, lambda time: moments(f'chapter:{next(count)}', time))
        _retime_sound_settings(working, moments, lanes)
        working.studio_state.pop(TIMES, None)
        if moments.kept:
            working.studio_state[TIMES] = moments.kept
    for lane in working.video_tracks:
        lane.clips.sort(key=lambda item: (item.timeline_in_ms, item.id))
    point = round(warp(int(page.timeline.playhead_ms))) if page is not None and main else None
    command = _finalize_edit(project, working, label, page=page, playhead_after=point, locked_speakers=locked_speakers)
    command.skipped_caption_speakers = frozenset(skipped)
    return command


def _place_clip(working, clip_id, warp, speeds):
    from . import grade_cut
    from .studio_edit_sequence import sequence_of
    track, clip = _located(working, clip_id)
    whole, lineage, made = copy.deepcopy(clip), sequence_of(working).segment_lineage, []
    for number, ((a, b, start, end), speed) in enumerate(zip(warp.pieces, speeds)):
        piece = clip
        if number:
            piece = copy.deepcopy(whole)
            piece.id = 'clip-' + uuid.uuid4().hex[:12]
            grade_cut.begin_later(working, piece, clip_id, float((a - whole.source_in_ms) / warp.speed))
            lineage[piece.id] = list(dict.fromkeys([clip_id, *lineage.get(clip_id, [])]))
            track.clips.append(piece)
            for group in working.av_track_groups:
                sound = next((lane for lane in working.audio_tracks if group.linked and group.video_track_id == track.id
                              and lane.id == group.audio_track_id), None)
                if sound and (first := next((item for item in sound.clips if item.linked_video_clip_id == clip_id), None)):
                    sibling = copy.deepcopy(first)
                    sibling.id, sibling.linked_video_clip_id = 'audio-' + uuid.uuid4().hex[:12], piece.id
                    sound.clips.append(sibling)
        piece.source_in_ms, piece.source_out_ms, piece.timeline_in_ms, piece.timeline_out_ms = a, b, start, end
        piece.playback_rate = float(speed)
        made.append(piece)
    for piece, (a, b, start, end) in zip(made, warp.pieces):        # each piece was cut from the clip as it was
        _retime_grade(working, piece, warp.speed * Fraction(end - start, b - a))


def _move_other_tracks(project, working, warp, moments, free, main_id):
    """Pictures over the clip begin where they did in the film; text and other made layers also end there."""
    from . import nest_sound
    from .held_pictures import held
    from .studio_clip_edit import _editable, _rate, _shift
    assets, moved = {asset.asset_id: asset for asset in working.media_pool}, {}
    for track in working.video_tracks:
        if track.id == main_id or track.id not in free:
            continue
        for item in track.clips:
            start, end = item.timeline_in_ms, item.timeline_out_ms
            if end <= warp.shown[0] or start < warp.shown[0] and not held(assets[item.asset_id]):
                continue
            begin = moments(f'clip:{item.id}', start)
            if start < warp.shown[1] and held(assets[item.asset_id]):
                item.timeline_in_ms, item.timeline_out_ms = begin, moments(f'clip-end:{item.id}', end, after=begin)
                item.source_out_ms = item.source_in_ms + max(1, round((item.timeline_out_ms - begin) * _rate(item)))
            elif begin != start:
                _shift(item, begin - start)
                moved.setdefault(begin - start, set()).add(item.id)
        if changed := [item.id for item in track.clips if item != _located(project, item.id)[1]]:
            _editable(project, track.id, clip_ids=changed)
    for delta, ids in moved.items():
        nest_sound.shift(working, nest_sound.going_with(project, ids), delta)


def _retime_sound_settings(working, moments, lanes):
    from .audio_keyframes import KEY, KINDS, GainCurve
    for lane, record in working.studio_state.get(KEY, {}).items():
        if lane in lanes:
            record.update({kind: _retime_curve(GainCurve.from_rows(record[kind]), moments, f'curve:{lane}:{kind}').rows()
                           for kind in KINDS if kind in record})
    if rows := working.studio_state.get('audio_stem_replacements'):
        working.studio_state['audio_stem_replacements'] = [
            {**row, 'start': (start := moments(f'voice:{number}', row['start'])), 'end': moments(f'voice-end:{number}', row['end'], after=start)}
            if row['source'] in lanes else row for number, row in enumerate(rows)]
