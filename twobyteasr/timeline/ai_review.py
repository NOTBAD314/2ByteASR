"""What the person says about the AI's work: notes on the picture, and stretches that stay as they are (2026-12-23).

They watch the film in the 「AI 剪辑」 window, stop where something is wrong, draw round it and write a sentence; at the end
all notes go to the AI at once. An edit they like they lock: then no AI changes it, nor what is seen while it lasts, not
even when asked to (``asked=true``), until they unlock it. The person's own hand is never stopped.

Kept in the project as ``studio_state['ai_review']``, beside ``edit_ledger``'s table and apart from it, so that a build
that knows only that one hands this on untouched::

    {'v': 1, 'next': 3,
     'notes': [{'id': 'n1', 'at_ms', 'source_ms', 'moment', 'ring': [[x, y], …], 'text', 'state', 'answer', 'edits',
                'on': {'edits', 'clips', 'sounds', 'cues'}, 'since'}],
     'locks': [{'id': 'k2', 'edit': 'e4'}]}

``ring``: points as shares of the picture, none for a note about the whole moment (or its sound). ``state``: ``open`` (not
given to the AI yet), ``handed``, ``done`` or ``left`` (the AI says why not). Times are pinned to the film as those of the
AI's edits are: a note stays with its moment when something before it is cut. ``on``: ids of what was seen and heard then
besides the film, so that a card which was moved or deleted since is not taken for the one that lies there now
(``was_there``). ``since``: the number the AI's next edit had then; an edit from before is no answer to the note. An AI
that says a note is done while nothing changed is not believed: ``state`` is ``left`` and ``claimed`` is there; ``unnamed``:
something changed, but it did not say which edit is the answer. A lock has no time of its own: it is where the list has
the edit.

``Guard`` is the lock itself. It looks at the film before and after a write and compares what is seen in a locked stretch,
not which clips changed: a stream is often one clip an hour long, and a camera move at another time of it is no change
here. ``ai_review_commands`` writes the table.
"""
from __future__ import annotations

import copy

from . import edit_ledger as el
from .clip_matte import source_of, use_of
from .parenting import KEY as FOLLOWS, Family, carry_in_space
from .video_keyframes import FX, MOTION, sample, sampled_effects, sampled_transform

KEY = 'ai_review'
VERSION = 1
MOST_NOTES = 200
MOST_POINTS = 64                # of a ring
MOST_TEXT = 500
STATES = ('open', 'handed', 'done', 'left')
EVEN = 8                        # moments between two edges that are looked at besides every key: a wiggle has none
SOUND = ('gain', 'audio')       # the fields of a picture that are about its sound


class Locked(ValueError):
    """An AI's write would change what the person locked. The message says which, where, and what to do."""


# ---------------------------------------------------------------- the table

def _stored(project):
    value = (getattr(project, 'studio_state', None) or {}).get(KEY)
    return value if isinstance(value, dict) else None


def newer(project) -> bool:
    value = _stored(project)
    return value is not None and isinstance(value.get('v'), int) and value['v'] > VERSION


def read(project) -> dict:
    """The table, complete and private to the caller; an empty one when there is none (or a later build wrote it)."""
    value, table = _stored(project), {'v': VERSION, 'next': 1, 'notes': [], 'locks': []}
    if value is not None and not newer(project):
        for name, blank in table.items():
            if isinstance(value.get(name), type(blank)):
                table[name] = copy.deepcopy(value[name])
    return table


def notes(project, states=STATES) -> list:
    """The notes in film order, ``at_ms`` where their moment is now: None when it was cut away since."""
    table = read(project)
    if not table['notes']:
        return []
    film = el.moments(project)
    found = [dict(note, at_ms=stands(film, note)) for note in table['notes'] if note.get('state') in states]
    return sorted(found, key=lambda note: (note['at_ms'] is None, note['at_ms'] or 0, int(note['id'][1:])))


def stands(film, note):
    """Where the moment of a note is now in ``film`` (``edit_ledger.moments``), None when it was cut away."""
    if not el._known(note):                                 # nothing of the recording there: it stays
        return max(0, round(note['at_ms']))
    at, moment = el.now_at(film, note), note.get('moment')
    if moment is not None and at is not None and not moment[3] and not el.lifted(film, moment) and _goes_on(film, moment[2], at):
        at = None                                           # what was cut begins with the very picture that is meant
    return None if at is None else max(0, round(at))


def _goes_on(film, source, at) -> bool:
    """``at`` is only the end of a piece that stops at ``source``, and something else is shown from there on."""
    here = [piece for piece in film.film.values() if piece.start - .5 <= at < piece.start + (piece.last - piece.first) / piece.rate - .5]
    return bool(here) and not any(piece.first <= source < piece.last and abs(piece.start + (source - piece.first) / piece.rate - at) < 1
                                  for piece in here)


def seen_at(project, at_ms) -> dict:
    """``{'edits', 'clips', 'sounds', 'cues'}``: ids of what there is at a moment besides the film itself; the sounds with
    their file, for nobody knows which pieces a razor made of one."""
    film = el.capture(project, borrowed=True)
    here = [(kind, name, row['clip']['asset_id']) for (kind, name), row in film.rows.items() if kind != 'transition'
            and name not in film.film and row['clip']['enabled'] and row['clip']['timeline_in_ms'] <= at_ms < row['clip']['timeline_out_ms']]
    return {'edits': [name for name, (first, last) in lasting(project, film).items() if first <= at_ms < last],
            'clips': [name for kind, name, _asset in here if kind == 'video'],
            'sounds': {name: asset for kind, name, asset in here if kind == 'audio'},
            'cues': [cue.id for cue in project.cues if cue.start_ms <= at_ms < cue.end_ms]}


def was_there(project, found, lasts) -> dict:
    """``{note id: [{'edit_id', 'clip_id' or 'cue_id', 'gone' or 'start_ms' and 'end_ms'}]}``: what was seen or heard when
    a note was written and is not at its moment now. ``found``: as ``notes`` gives them, ``lasts``: ``lasting`` now."""
    film, tracks = el.moments(project), (*project.video_tracks, *project.audio_tracks)
    clips = {clip.id: (clip.timeline_in_ms, clip.timeline_out_ms) for track in tracks for clip in track.clips}
    sounds = [(clip.asset_id, *clips[clip.id]) for track in project.audio_tracks for clip in track.clips]
    cues = {cue.id: (cue.start_ms, cue.end_ms) for cue in project.cues}
    made = {part['id']: change['id'] for change in el.read(project)['changes'] for part in change['parts']
            if not part['field'] and part['before'] is None}

    def place(name):                                        # of a clip, with what was razored from it
        there = [clips[piece] for piece in dict.fromkeys((name, *film.family(name))) if piece in clips]
        return (min(start for start, _end in there), max(end for _start, end in there)) if there else None

    def away(at, on):
        heard = {asset for asset, start, end in sounds if at is not None and start <= at < end}
        things = [*(on.get('clips') or ()), *(name for name, asset in (on.get('sounds') or {}).items() if asset not in heard)]
        edits = on.get('edits') or ()
        placed = {made[name]: name for name in things if made.get(name) in edits}
        now = [({'edit_id': name, **({'clip_id': placed[name]} if name in placed else {})}, lasts.get(name)) for name in edits]
        now += [({'clip_id': name}, place(name)) for name in things if name not in placed.values()]
        now += [({'cue_id': name}, cues.get(name)) for name in on.get('cues') or ()]
        return [dict(what, gone=True) if where is None else dict(what, start_ms=where[0], end_ms=where[1])
                for what, where in now if where is None or at is None or not where[0] - el.SLACK_MS <= at < where[1] + el.SLACK_MS]
    return {note['id']: away(note['at_ms'], note['on']) for note in found if isinstance(note.get('on'), dict)}    # an older note has none


def waiting(project) -> int:
    """How many notes the AI has not answered yet."""
    return sum(note.get('state') in ('open', 'handed') for note in read(project)['notes'])


def box(ring) -> tuple:
    """``(left, top, width, height)`` of a ring as shares of the picture; None without one."""
    if not ring:
        return None
    across, down = [point[0] for point in ring], [point[1] for point in ring]
    return min(across), min(down), max(across) - min(across), max(down) - min(down)


def locked(project, rows=None) -> set:
    """Ids of the AI's edits that are locked and still there to be. ``rows``: the AI's list when the caller has it."""
    return set(_standing(project, rows=rows))


def stretches(project) -> list:
    """``[{'edit', 'start_ms', 'end_ms', 'held_ms', 'what'}]`` of the locks in film order, where they are now. ``held_ms``:
    how long the framing of a camera move that does not come back stays, and is held with it; None for the others."""
    if not _asked(project):
        return []
    table = el.read(project)
    film, changes = el.capture(project, table, borrowed=True), {change['id']: change for change in table['changes']}
    return [{'edit': row['id'], 'start_ms': row['start_ms'], 'end_ms': row['end_ms'], 'what': row['what'],
             'held_ms': max((last for _clip, _first, last in _held(film, changes[row['id']])), default=None)}
            for row in sorted(_standing(project, film).values(), key=lambda row: (row['start_ms'], row['id']))]


def lasting(project, film=None, rows=None) -> dict:
    """``{edit id: (start_ms, end_ms)}`` of the AI's edits that stand, for as long as they are seen or heard: a camera move
    that does not come back until its framing ends. ``film`` and ``rows``: the project's ``capture`` and the AI's list when
    the caller has them."""
    table = el.read(project)
    film, changes = film or el.capture(project, table, borrowed=True), {change['id']: change for change in table['changes']}
    return {row['id']: (row['start_ms'], max([row['end_ms'], *(last for _clip, _first, last in _held(film, changes[row['id']]))]))
            for row in rows or el.rows(project, state=film) if row['state'] == 'on' and not row['gone'] and not row['off']}


def _asked(project) -> set:
    """Ids of the edits with a lock, whatever became of them. Asked before every write: nothing is copied for it."""
    return set() if newer(project) else {lock.get('edit') for lock in (_stored(project) or {}).get('locks') or ()}


def _standing(project, film=None, rows=None) -> dict:
    """``{edit id: its row in the AI's list}`` of the locks that hold something. The list says where: an edit the person
    moved is locked where it is now, one they cut the end off for what is left; what they took back or deleted is not."""
    ids = _asked(project)
    if ids and rows is None:
        rows = el.rows(project, only=ids, state=film)
    return {row['id']: row for row in rows or () if row['id'] in ids and row['state'] != 'withdrawn' and not row['gone']
            and not row['off'] and row['end_ms'] > row['start_ms']}


# ---------------------------------------------------------------- what is seen and heard

def _source(clip, ms):
    """What of its file a clip shows at a timeline time."""
    return clip['source_in_ms'] + (ms - clip['timeline_in_ms']) * (clip['playback_rate'] or 1.)


def _pictures(film, start, end) -> list:
    """The rows of the pictures shown between two times, the lowest first; a hidden one too that cuts out another."""
    here = [(key, row) for key, row in film.rows.items() if key[0] == 'video'
            and row['clip']['timeline_in_ms'] < end and start < row['clip']['timeline_out_ms']]
    cut = {use['source'] for _key, row in here for use in (use_of(row['clip']['effects']),) if use}
    return [row for _key, row in sorted(
        ((key, row) for key, row in here if row['clip']['enabled'] or cut and (source_of(row['clip']['effects']) or {}).get('id') in cut),
        key=lambda item: (item[1]['z'], item[1]['clip']['timeline_in_ms'], item[0]))]


def _carried(film, clip) -> list:
    """What a picture follows, the nearest first; it does so also where that one has ended or is hidden."""
    if clip['effects'].get(FOLLOWS) is None:
        return []
    if not hasattr(film, '_carriers'):
        film._carriers = Family([{'clips': [row['clip'] for key, row in film.rows.items() if key[0] == 'video']}], film.media)
    return film._carriers.rig(clip['effects'][FOLLOWS]) or []


def _in_step(link, was_ms, now, now_ms) -> bool:
    """Something followed shows the same of its file at one time as at the other, and goes on as fast."""
    (first, source, rate), (start, begins, speed) = link['clock'], now['clock']
    return rate == speed and abs(source + (was_ms - first) * rate - begins - (now_ms - start) * rate) <= el.SLACK_MS * max(1., rate)


def _paths(link) -> dict:
    """What changes over time of something followed: its keys, and where the thing tracked on it is."""
    return {(kind, name): lane or () for kind, lanes in (('keys', link['effects'].get(MOTION)), ('anchor', link.get('anchor')))
            for name, lane in (lanes or {}).items()}


def _same_carried(before, one, was_ms, after, other, now_ms, length) -> bool:
    """What two pictures follow moves them alike over a length, each from its own time on."""
    rigs = _carried(before, one), _carried(after, other)
    in_step = len(rigs[0]) == len(rigs[1]) and all(_in_step(link, was_ms, now, now_ms) for link, now in zip(*rigs))
    apart = dict(clock=None, clip_id=None)
    if in_step and all({**link, **apart} == {**now, **apart} for link, now in zip(*rigs)):
        return True
    marks = {length * number / EVEN for number in range(EVEN + 1)}
    for rig, others, start in zip(rigs, rigs[::-1], (was_ms, now_ms)):
        for number, link in enumerate(rig):
            timeline_in, source_in, rate = link['clock']
            alike = _paths(others[number]) if in_step else {}       # a tracked path has a key for each frame: only when it is another
            marks.update(timeline_in + (key[0] - source_in) / rate - start for name, lane in _paths(link).items()
                         if lane != alike.get(name) for key in lane)
    marks = sorted(mark for mark in marks if 0 <= mark <= length)
    return all(abs(a - b) <= 1e-3 for start, end in zip(marks, marks[1:]) for ms in (start, (start + end) / 2, end)
               for a, b in zip(*(carry_in_space(rig, at + ms, before.aspect) for rig, at in zip(rigs, (was_ms, now_ms)))))


def _side_by_side(shown, was, shows, now):
    """The stretch from one edge of a clip to the next, before (``shown`` from ``was``) and after (``shows`` from ``now``)
    a write: ``(first, last, rows there before, rows there after)``, the times in ms from its start."""
    length = was[1] - was[0]
    edges = {0, length} | {min(length, max(0, row['clip'][edge] - start)) for rows, start in ((shown, was[0]), (shows, now[0]))
                           for row in rows for edge in ('timeline_in_ms', 'timeline_out_ms')}
    edges = sorted(edges)
    for first, last in zip(edges, edges[1:]):
        if last - first > el.SLACK_MS:                      # shorter: a cut rounded an edge
            middle = (first + last) / 2
            yield (first, last, *([row for row in rows if row['clip']['timeline_in_ms'] <= start + middle < row['clip']['timeline_out_ms']]
                                  for rows, start in ((shown, was[0]), (shows, now[0]))))


def _same_file(one, other, was_ms, now_ms, length) -> bool:
    """Two clips show the same of the same file over a length, each from its own time on."""
    return one['asset_id'] == other['asset_id'] and all(
        abs(_source(one, was_ms + at) - _source(other, now_ms + at)) <= el.SLACK_MS * max(1., one['playback_rate'] or 1.) for at in (0, length))


def _same_look(one, other, first, last) -> bool:
    """Two clips of one file look the same from one moment of the file to another. Looked at wherever either has something
    that changes, never at even steps alone: a push-in of a second is found in a stretch of an hour."""
    if one['transform'] == other['transform'] and one['effects'] == other['effects']:
        return True
    rest, others = ({name: value for name, value in clip['effects'].items() if name not in (MOTION, FX)
                     and value not in (None, 'normal', [], {}) and not (name == 'chromaKey' and not value.get('enabled'))}
                    for clip in (one, other))
    if rest != others and not el.same(rest, others):
        return False
    marks = {first, last} | {first + (last - first) * number / EVEN for number in range(EVEN)}
    lanes = [clip['effects'].get(MOTION) or {} for clip in (one, other)]
    for name in {*lanes[0], *lanes[1]}:
        if lanes[0].get(name) != lanes[1].get(name):
            marks.update(key[0] for lane in lanes for key in lane.get(name) or ())
    if one['effects'].get(FX) != other['effects'].get(FX):
        for clip in (one, other):
            for item in clip['effects'].get(FX) or ():
                marks.update((item.get('start_ms', first), item.get('end_ms', last)))
                marks.update(key[0] for keys in (item.get('source_keys') or {}).values() for key in keys)
    marks = sorted(mark for mark in marks if first <= mark <= last)
    return all(_same_moment(one, other, ms) for start, end in zip(marks, marks[1:])
               for ms in (start, (start + end) / 2, end - min(.5, (end - start) / 4)))


def _same_moment(one, other, source_ms) -> bool:
    fx, others = (sampled_effects(clip['effects'], source_ms).get(FX) or [] for clip in (one, other))
    return _same_framing(one, other, source_ms) and (fx == others or el.same(fx, others))


def _same_framing(one, other, source_ms) -> bool:
    first, second = (sampled_transform(clip['transform'], clip['effects'], source_ms) for clip in (one, other))
    return first.keys() == second.keys() and all(
        value == second[name] or (abs(value - second[name]) <= 1e-4 if isinstance(value, (int, float)) and isinstance(
            second[name], (int, float)) else el.same(value, second[name])) for name, value in first.items())


def _joins(film, start, end, media='video') -> list:
    """The transitions and fades between two times, measured from the first: of the pictures, or (``audio``) of the sound
    that belongs to them. One of a sound of its own is that sound's."""
    found = []
    for (kind, _identity), row in film.rows.items():
        record = row.get('record') or {}
        if kind == 'transition' and record.get('media', 'video') == media and 'start_ms' in record \
                and record['start_ms'] < end and start < record['end_ms'] and not any(
                    ('audio', record.get(side)) in film.rows for side in ('left_clip_id', 'right_clip_id')):
            found.append((record.get('edge', 'seam'), record['start_ms'] - start, record['end_ms'] - start, el.sealed(record.get('look'))))
    return sorted(found, key=str)


def _same_joins(before, was, after, now, media='video') -> bool:
    first, second = _joins(before, *was, media), _joins(after, *now, media)
    return len(first) == len(second) and all(one[0] == other[0] and one[3] == other[3] and all(
        abs(one[side] - other[side]) <= el.SLACK_MS for side in (1, 2)) for one, other in zip(first, second))


def _same_picture(before, was, after, now) -> bool:
    """The same is seen from ``was[0]`` to ``was[1]`` before a write as from ``now[0]`` on after it."""
    if not _same_joins(before, was, after, now):
        return False
    for first, last, shown, shows in _side_by_side(_pictures(before, *was), was, _pictures(after, *now), now):
        if len(shown) != len(shows) or not all(
                (one['track'] in before.hidden) == (other['track'] in after.hidden)
                and _same_file(one['clip'], other['clip'], was[0] + first, now[0] + first, last - first)
                and _same_look(one['clip'], other['clip'], _source(one['clip'], was[0] + first), _source(one['clip'], was[0] + last))
                and _same_carried(before, one['clip'], was[0] + first, after, other['clip'], now[0] + first, last - first)
                for one, other in zip(shown, shows)):
            return False
    return True


# ---------------------------------------------------------------- what one edit did

def _held(film, change) -> list:
    """``[(clip, from, to)]`` in timeline ms: where the framing stays that a camera move left behind, until the next key of
    that clip or the end of it. Nothing for a move that came back to where it began."""
    parts = [part for part in change['parts'] if part['kind'] == 'video' and part['field'].startswith(el.LANE) and part['after']]
    if not parts:
        return []
    first, last = min(part['after'][0][0] for part in parts), max(part['after'][-1][0] for part in parts)
    pieces = [film.rows['video', piece]['clip'] for piece in film.family(parts[0]['id'])]
    whole = next((clip for clip in pieces if clip['source_in_ms'] <= last <= clip['source_out_ms']), None)
    names = [part['field'][len(el.LANE):] for part in parts]

    def framed(clip, source_ms):
        return [sample((clip['effects'].get(MOTION) or {}).get(name), source_ms, clip['transform'].get(name)) for name in names]

    def alike(one, other):
        return all(a is not None and b is not None and abs(a - b) <= 1e-4 for a, b in zip(one, other))
    if whole is None or alike(framed(whole, first), framed(whole, last)):
        return []
    found = []
    for clip in pieces:
        start = max(last, clip['source_in_ms'])
        later = [key[0] for name in names for key in (clip['effects'].get(MOTION) or {}).get(name) or () if key[0] > start]
        stop, rate = min([clip['source_out_ms'], *later]), clip['playback_rate'] or 1.
        if start < stop and alike(framed(clip, start), framed(whole, last)):
            found.append((clip, *(round(clip['timeline_in_ms'] + (ms - clip['source_in_ms']) / rate) for ms in (start, stop))))
    return found


def _still_framed(before, after, change) -> bool:
    """What is left of the framing a camera move holds is as it was. Only that: the rest of the picture may change then."""
    for clip, start, stop in _held(before, change):
        first, last = _source(clip, start), _source(clip, stop)
        for piece in after.family(clip['id']):
            other = after.rows['video', piece]['clip']
            low, high = max(first, other['source_in_ms']), min(last, other['source_out_ms'])
            marks = sorted({low, high, *(low + (high - low) * number / EVEN for number in range(EVEN)), *(
                key[0] for lane in (other['effects'].get(MOTION) or {}).values() for key in lane or () if low < key[0] < high)})
            if low < high and not all(_same_framing(clip, other, ms) for a, b in zip(marks, marks[1:]) for ms in (a, (a + b) / 2)):
                return False
    return True


def _is_picture(film, change) -> bool:
    """The edit is about what is seen; of one with no parts left nobody knows, so it is."""
    def seen(part):
        if part['kind'] == 'transition':
            record = (film.rows.get(('transition', part['id'])) or {}).get('record') or part['before'] or part['after'] or {}
            return (record.get('record') or record).get('media', 'video') == 'video' if isinstance(record, dict) else True
        return part['kind'] == 'video' and part['field'] not in SOUND
    return not change['parts'] or any(seen(part) for part in change['parts'])


def _fades(film, identity) -> list:
    """The fades of one sound of its own: which end, how long, what like."""
    return sorted((str(record.get('edge')), record.get('duration_ms'), str(el.sealed(record.get('look')))) for (kind, _id), row
                  in film.rows.items() if kind == 'transition' for record in (row['record'],) if record.get('media') == 'audio'
                  and identity in (record.get('left_clip_id'), record.get('right_clip_id')))


def _as_loud(before, one, after, other) -> bool:
    """Both lie on tracks that are heard alike: moving a sound to a muted track silences it too."""
    first, second = before.lanes.get(one['track']), after.lanes.get(other['track'])
    return first is second or None not in (first, second) and el.same(first, second)


def _same_sound(before, after, identity, moved, ends) -> bool:
    """A sound of its own is as it was and moved with the film by ``moved`` ms. Music under a cut may stop earlier by what
    was cut: ``ends``, where the moment it stopped at is now."""
    from .cut_ripple import SHORT_MS
    if ('audio', identity) not in after.rows:
        return False
    was, now = (el.fields('audio', film.rows['audio', identity]) for film in (before, after))
    if not _as_loud(before, before.rows['audio', identity], after, after.rows['audio', identity]) or any(
            not el.same(was[name], now[name]) for name in was if name not in ('start', 'end', 'out', 'track')) or abs(
            now['start'] - was['start'] - moved) > el.SLACK_MS or _fades(before, identity) != _fades(after, identity):
        return False
    return abs(now['end'] - was['end'] - moved) <= el.SLACK_MS or (
        was['end'] - was['start'] > SHORT_MS and ends is not None and abs(now['end'] - ends) <= el.SLACK_MS)


def _same_line(before, was, after, now, identity) -> bool:
    """The recording's own sound is heard as it was over a stretch: the same of the file, as loud, faded alike."""
    shown, shows = ([film.rows['video', piece] for piece in film.family(identity)] for film in (before, after))
    return _same_joins(before, was, after, now, 'audio') and all(
        len(first) == len(second) and all(
            _same_file(one['clip'], other['clip'], was[0] + start, now[0] + start, end - start)
            and one['clip']['audio_enabled'] == other['clip']['audio_enabled'] and el.same(one.get('gain'), other.get('gain'))
            and _as_loud(before, one, after, other)
            for one, other in zip(first, second))
        for start, end, first, second in _side_by_side(shown, was, shows, now))


def _same_sounds(before, was, after, now, change, moved, ends) -> bool:
    """The sounds an edit placed, turned or faded are as they were."""
    for part in change['parts']:
        identity = part['id']
        if part['kind'] == 'video' and part['field'] in SOUND:
            if before.family(identity) and not _same_line(before, was, after, now, identity):
                return False
            continue
        record = (before.rows.get((part['kind'], identity)) or {}).get('record') or {}
        for sound in [identity] if part['kind'] == 'audio' else [record.get('left_clip_id'), record.get('right_clip_id')] if record.get(
                'media') == 'audio' else ():
            if ('audio', sound) in before.rows and not _same_sound(before, after, sound, moved, ends):
                return False
        if record.get('media') == 'audio' and not _same_joins(before, was, after, now, 'audio'):
            return False
    return True


# ---------------------------------------------------------------- the lock

class Guard:
    """The locks of a project as they stand before an AI writes; false when there is nothing to guard, and then it cost
    nothing. ``project`` may be a copy, and the one asked about after the write another copy of the same. ``who``: what the
    refusal calls the person, 你 in their own window."""

    def __init__(self, project, who='用户'):
        self.who, self.locks = who, {}
        if _asked(project):
            table = el.read(project)
            self.before = el.capture(project, table)
            self.locks = _standing(project, self.before)
            self.changes = {change['id']: change for change in table['changes'] if change['id'] in self.locks}
            self.pins = {identity: {**el.pinned(self.before, row['start_ms']), **el.pinned(self.before, row['end_ms'], 'end_')}
                         for identity, row in self.locks.items()}

    def __bool__(self):
        return bool(self.locks)

    def _kept(self, identity, now, after) -> bool:
        row, change, pin = self.locks[identity], self.changes[identity], self.pins[identity]
        was, there = (row['start_ms'], row['end_ms']), (now['start_ms'], now['end_ms'])
        start, ends = el.now_at(after, pin), el.now_at(after, pin, 'end_')
        if start is None and el._known(pin):                # the moment it began at was cut away
            return False
        moved = 0 if start is None else round(start) - was[0]       # nothing of the recording there: it moves with nothing
        if abs(moved) > el.SLACK_MS and el.lifted(after, pin['moment']):
            return False                                    # taken out of the film and to another time
        if not _same_sounds(self.before, was, after, there, change, moved, ends):
            return False
        if not _is_picture(self.before, change) and all(part['kind'] != 'video' for part in change['parts']):
            return True                                     # a sound of its own is all of it
        if abs(there[0] - was[0] - moved) > el.SLACK_MS or abs(there[1] - there[0] - was[1] + was[0]) > el.SLACK_MS:
            return False
        return not _is_picture(self.before, change) or (
            _same_picture(self.before, was, after, there) and _still_framed(self.before, after, change))

    def broken(self, project) -> str:
        """The first lock the write did not keep, as a sentence; '' when all hold."""
        if not self.locks:
            return ''
        after = el.capture(project, borrowed=True)
        rows = _standing(project, after)
        for identity, row in self.locks.items():
            if identity in rows and self._kept(identity, rows[identity], after):
                continue
            held = max((last for _clip, _first, last in _held(self.before, self.changes[identity])), default=0)
            where = f'{row["start_ms"] / 1000:.1f}–{row["end_ms"] / 1000:.1f} 秒的「{row["what"]}」' + (
                f'（推近以后没有收回，画面一直停到 {held / 1000:.1f} 秒）' if held > row['end_ms'] else '')
            if self.who == '你':
                return f'你锁住了 {where}，这样改会动到它，所以没有写入。先在「改了什么」里解锁，再来一次'
            return (f'{self.who}锁住了 {where}，这样改会动到它，所以没有写入。锁住的地方{self.who}点名也不能改，要先由他在「AI 剪辑」窗口里解锁；'
                    '请避开这一段。运镜没写 back_s 会一直停到下一个剪接点，写上就能在这一段之前收回；会改到整个片段的，先用 split_clip 切开')
        return ''

    def check(self, project) -> None:
        """Raise ``Locked`` when a lock was not kept."""
        said = self.broken(project)
        if said:
            raise Locked(said)
