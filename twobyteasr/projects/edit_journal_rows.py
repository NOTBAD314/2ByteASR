"""Which clips, tracks and styles the steps of the edit history are about, and where these stand now.

A record of the history knows a clip by its place in its track only, and so it is with a track, a
segment of the main picture, a media file, a style and a speaker. Such lists also change outside the
history: an older version edits the project without knowing it. Another clip then stands at the recorded
place, and it may well hold the same value: a jump back changed that one (2026-12-28).

So a step names what it goes by: ``rows`` in its node is ``[[path of a list, {id: its place after the
step}], ...]``. The path of the clips of a track has the id of the track where a record has its place:
``['video_tracks', 'V1', 'clips']``. A step that changes none of these lists has no ``rows``, and
neither has one of an older version. The captions are named apart (``edit_journal.named_captions``).

No Qt here.
"""
from __future__ import annotations

from collections.abc import Mapping
from functools import reduce

WORD = {'media_pool': '素材', 'video_tracks': '轨道', 'audio_tracks': '轨道', 'av_track_groups': '轨道', 'clips': '片段',
        'segments': '片段', 'clip_candidates': '候选片段', 'markers': '标记', 'styles': '样式', 'speakers': '说话人'}
SEQUENCE = ('segments', 'clip_candidates', 'markers')
NEST = ['studio_state', 'nestedSequences']


def _head(path):
    """How long the path of the list is that this path leads into or names, 0 when it is about none of them."""
    if path[0] == 'edit_sequence':
        return 2 if len(path) > 1 and path[1] in SEQUENCE else 0
    if path[0] == NEST[0]:
        return 4 if path[:2] == NEST and path[3:4] == ['video_tracks'] else 0
    return 1 if path[0] in WORD else 0


def _anew(path, start):
    """Whether a record writes a whole list, or what holds it: who stood there before is not known then."""
    return not start and (len(path) == _head(path) or path == ['edit_sequence'] or len(path) < 4 and path[:2] == NEST[:len(path)])


def _own(name):
    return 'asset_id' if name == 'media_pool' else 'id'


def part(value, key):
    """An entry of a dictionary or a list, or a field of a project's object."""
    return value[key] if isinstance(value, (Mapping, list, tuple)) else getattr(value, key)


def named_rows(records, live):
    """The ``rows`` of a step with these records. ``live(path)`` is a list of the project after the step,
    asked for by the places of the tracks as they are then."""
    now, named, seen = {}, {}, None

    def places(key):        # where each row that stood there at the time ends up
        if key not in now:
            now[key] = list(range(len(live(key))))
        return now[key]

    def name(key, found):
        named.setdefault(key, set()).update(place for place in found if place is not None)

    # From the last record back to the first.
    for path, old, new, *start in reversed(records):
        if path[:-1] == seen and not start:
            continue        # one more field of the same row
        at, seen = _head(path), path[:-1]
        if not at or len(path) == at and not start:
            continue
        key = tuple(path[:at])
        while len(path) > at:
            place = places(key)[path[at]:path[at]+1]
            name(key, place)
            if path[at+1:at+2] != ['clips'] or place in ([], [None]):
                break
            key, at = (*key, *place, 'clips'), at + 2
        else:
            rows, start = places(key), start[0]
            name(key, rows[max(start-1, 0):start] + rows[start+len(new):start+len(new)+1])
            rows[start:start+len(new)] = [None] * len(old)
    result = []
    for key, found in named.items():
        if found:
            rows, own, at = live(key), _own(key[-1]), _head(list(key))
            path = [part(live(key[:at])[step], 'id') if index == at else step for index, step in enumerate(key)]
            result.append([path, {part(rows[place], own): place for place in sorted(found) if place < len(rows)}])
    return result


class RowPlaces:
    """Where the clips, tracks and so on that the steps of one jump are about stand now.

    A step of an older version names none. Until something was met at another place than recorded, its
    places are taken as they are; a jump that needs both is refused, because it could change the wrong one."""

    def __init__(self):
        self.shifted, self.guessed, self.offsets = set(), set(), {}

    def begin(self, data, records, named, reverse):
        """The step ``records`` (in the order they were made) comes next."""
        self.data, self.fixed, self.near = data, set(), ([None], None)
        # Lists whose rows the step put in another order: it writes every field anew, the id among them.
        self.sorts = {tuple(path[:-2]) for path, at in ((record[0], _head(record[0])) for record in records)
                      if at and path[-1] in ('id', 'asset_id') and len(path) - at in (2, 4)}
        # Who stands where, as far as the step tells: at first after the step, where ``named`` is right.
        self.names = {}
        for path, places in sorted(named or (), key=lambda entry: len(entry[0])):
            at = _head(path)
            rows = self.names.setdefault(tuple(path[:at]), [])
            if len(path) > at:
                rows = next((row[1] for row in rows if row[0] == path[at]), [])
            for identity, place in places.items():
                self._row(rows, place)[0] = identity
        if not reverse:
            for record in reversed(records):
                self.passed(record, True)

    @staticmethod
    def _row(rows, place):
        """``[id, the clips of a track]`` at this place; both unknown where nothing told."""
        rows.extend([None, []] for _ in range(place + 1 - len(rows)))
        return rows[place]

    def passed(self, record, reverse):
        """This record was applied, or taken back: from now on others stand there."""
        path, old, new, *start = record
        if _anew(path, start):
            self.near = [None], None
            self.names = {key: rows for key, rows in self.names.items() if key[:len(path)] != tuple(path)}
            return
        at = _head(path)
        if not at or not start and path[-1] not in ('id', 'asset_id'):
            return
        self.near = [None], None
        if reverse:
            old, new = new, old
        rows = self.names.setdefault(tuple(path[:at]), [])
        while len(path) > at:
            row = self._row(rows, path[at])
            if path[at+1:] == [_own(path[at-1])] and new:
                row[0] = new[0]
            if path[at+1:at+2] != ['clips']:
                return
            rows, at = row[1], at + 2
        start, own = start[0], _own(path[-1])
        if start + len(old):
            self._row(rows, start + len(old) - 1)
        rows[start:start+len(old)] = [[row.get(own), [[clip.get('id'), []] for clip in row.get('clips') or ()]] for row in new]

    def found(self, record, reverse):
        """``record`` with the places where what it is about stands now."""
        path, old, new, *start = record
        row, place = self.near
        if path[:len(row)] == row and path[len(row):len(row)+1] != ['clips']:
            return [[*place, *path[len(row):]], old, new, *start]       # one more field of the same row
        at = _head(path)
        if not at or len(path) == at and not start:
            return record
        recorded, path = path, list(path)
        try:
            names, rows = self.names.setdefault(tuple(path[:at]), []), reduce(part, path[:at], self.data)
        except KeyError:
            return record           # this branch began without the list: ``replay`` makes it, or refuses
        while len(path) > at:
            place, row = path[at], self._row(names, path[at])
            path[at] = self._place(rows, path[:at], row[0], place, recorded[:at])
            if path[at] is None:
                raise ValueError(f'这一步改过的{WORD[path[at-1]]}已被移走或删除，未覆盖当前内容')
            if path[at+1:at+2] != ['clips']:
                self.near = recorded[:at+1], path[:at+1]
                return [path, old, new, *start]
            names, rows, at = row[1], rows[path[at]]['clips'], at + 2
        gone, back = (new, old) if reverse else (old, new)
        return [path, old, new, self._splice(names, rows, path, start[0], gone, back, recorded)]

    @staticmethod
    def _group(path):
        return path[0] if path[0] in ('styles', 'speakers') else 'media'

    @staticmethod
    def _refuse(path):
        raise ValueError(f'{WORD[path[-1]]}的位置已在历史之外改变，未覆盖当前内容')

    def _place(self, rows, path, identity, recorded, said, whole=None):
        """The place of this row in the list at ``path``, None when it is gone. ``said`` is the path the record
        gives the list, ``whole`` the row as recorded."""
        group, own, key = self._group(path), _own(path[-1]), tuple(path)
        if identity is None:
            if group in self.shifted or recorded >= len(rows):
                self._refuse(path)
            self.guessed.add(group)
            return recorded
        expected = recorded + self.offsets.get(key, 0)
        if tuple(said) in self.sorts and key in self.fixed:
            # In the middle of a new order two rows can have the same id. All of them stand equally far off, or none is moved.
            if not 0 <= expected < len(rows) or rows[expected].get(own) != identity:
                self._refuse(path)
            return expected
        place = next((at for at in (recorded, expected) if 0 <= at < len(rows) and rows[at].get(own) == identity), None)
        if place is None:
            # A clip that a step takes elsewhere is there twice for a moment.
            places = [at for at, row in enumerate(rows) if row.get(own) == identity]
            place = next((at for at in places if rows[at] == whole), places[0] if places else None)
        if place is not None:
            if place != recorded:
                if group in self.guessed:
                    self._refuse(path)
                self.shifted.add(group)
            self.offsets[key] = place - recorded
            self.fixed.add(key)
        return place

    def _splice(self, names, rows, path, start, gone, back, said):
        """Where the rows stand that a record takes out, or where those belong that it brings back."""
        if gone:
            place = self._place(rows, path, gone[0].get(_own(path[-1])), start, said, gone[0])
            return start if place is None else place        # when it is gone, ``replay`` refuses
        before, after = self._row(names, start - 1)[0] if start else None, self._row(names, start)[0]
        for neighbour, place in ((before, start - 1), (after, start)):
            found = self._place(rows, path, neighbour, place, said) if neighbour else None
            if found is not None:
                return found + start - place
        group = self._group(path)
        if not (before or after or group in self.shifted):
            return start
        # Its neighbours are gone or unknown: where it belongs by its time.
        if rows and 'timeline_in_ms' not in back[0]:
            self._refuse(path)
        self.shifted.add(group)
        return next((at for at, row in enumerate(rows) if row['timeline_in_ms'] > back[0]['timeline_in_ms']), len(rows))
