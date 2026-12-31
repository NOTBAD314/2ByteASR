"""What the AI wrote in a project, value by value (2026-12-22).

One table in ``studio_state['ai_edits']``. It answers three questions the AI's tools and the 「AI 剪辑」 window ask:
which clips, sounds and transitions the AI made; which of their values a person has changed since; and what each
write changed, so that one of them can be taken back without the others.

Nothing is marked on the clips themselves. A clip is the AI's when its id is in the table; the pieces of a razored
clip are found through ``segment_lineage``; a copy has an id nobody knows and so belongs to the person. The table is
plain data in the project, so it is saved, undone and carried to a renamed file with everything else, and older
builds keep it without reading it.

``wrote`` holds the last value the AI gave each field. A person changed a field when its value is something else now.
A clip that only moved because something before it was cut was not changed: where it starts is also kept as a moment
of the film, and it is compared with where that moment is now. ``moment`` says which piece of the main track was there
and what it showed (``Piece``): a film may be of several files, and show the same moment twice. ``source_ms`` beside it
is the moment of the project's own recording alone; older builds, and rows made by them, have nothing else.

A track's volume keyframes are not in the table, and the AI's tools must not write them: those points keep their
project time when something before them is cut, so a dip made for one line would end up on another. To lower one line,
razor the recording in the pauses beside it (``clip_edit_command(..., 'split')``) and set that piece's own volume
(``clip_gain.clip_gains_command``). A razored piece counts as the clip it came from (``cut_from``): only its volume is
listed as the AI's, and taking the edit back restores the volume and leaves the cut.

A value of a clip that was cut later is on each of its pieces. A lane of keyframes is not one value: a recording is one
long clip with many camera moves on it, so a change of a lane holds only the keys it added (``after``), those it took out
(``before``) and those it left between them (``kept``). ``review`` says what has become of a change.

Where a clip is and what it shows (``PLACE``) go back together and only as they were left: ``places`` in a change says how
that was, and ``before_source_ms`` which moment of the recording the clip began at before. When a person, or a cut over the
way back, has been there since, the change stays and says so; nobody can force it.

No Qt here; ``edit_ledger_commands`` writes the table.
"""
from __future__ import annotations

import copy
import hashlib
import json
from dataclasses import dataclass, field
from typing import NamedTuple

from .studio_transitions import KEY as TRANSITIONS
from .video_keyframes import FX, MOTION, sample

KEY = 'ai_edits'
VERSION = 1
MOST_CHANGES = 600              # older ones stay in the list but can no longer be taken back one by one
MOST_UNWANTED = 200
SLACK_MS = 3                    # a cut at a fractional rate may round a clip's edge by a millisecond or two
NEAR_MS = 1500
_LONG = 200
LANE = 'kf.'                    # fields that are lanes of keyframes
PLACE = ('track', 'start', 'end', 'in', 'out', 'rate')      # where a clip is and what it shows; a transition has a track too
OF_ONE_PIECE = (*PLACE, 'asset')                            # every other value is on each razored piece

WORDS = {'track': '轨道', 'start': '时间', 'end': '长度', 'in': '素材入点', 'out': '素材出点', 'rate': '速度', 'asset': '画面内容',
         'enabled': '开关', 'audio': '原声', 'gain': '音量', 'look': '转场样式', 'duration': '转场长度', 'edge': '转场位置',
         't.position_x': '位置', 't.position_y': '位置', 't.scale_x': '大小', 't.scale_y': '大小', 't.rotation': '旋转',
         't.opacity': '透明度', 't.fit_mode': '适配方式', 'kf.position_x': '运镜', 'kf.position_y': '运镜',
         'kf.scale_x': '运镜', 'kf.scale_y': '运镜', 'kf.rotation': '旋转动画', 'kf.opacity': '透明度动画',
         'e.contentLayer': '文字或图形', 'e.looksV1': '外观', 'e.colorGradeV1': '调色', 'e.blendMode': '混合方式',
         'e.object_masks': '蒙版', 'e.crop': '裁剪', 'e.trackMatte': '遮罩', 'e.matteSource': '遮罩',
         'split': '切开', 'gone': '删掉'}


def words(names) -> str:
    """Field names as a person reads them: ``{'t.scale_x', 'start'}`` → 「大小、时间」."""
    names = set(names) - ({'end'} if 'start' in names else set())       # moved: its end went along
    found = [WORDS.get(name) or ('效果' if name.startswith('fx.') else '动画' if name.startswith('kf.') else '设置')
             for name in sorted(names)]
    return '、'.join(dict.fromkeys(found))


def told(names, who='你') -> str:
    """What a person did, as a sentence: 「你后来把它切开了，还改过大小」. ``who``: 用户 in an answer to the AI."""
    names = set(names)
    if 'gone' in names:
        return f'{who}后来把它删掉了'
    rest = words(names - {'split'})
    if 'split' in names:
        return f'{who}后来把它切开了' + (f'，还改过{rest}' if rest else '')
    return f'{who}后来改过{rest}'


# ---------------------------------------------------------------- the table

def _empty() -> dict:
    return {'v': VERSION, 'next': 1, 'sheet': None, 'objects': {}, 'touched': {}, 'changes': [], 'unwanted': []}


def _stored(project):
    value = (getattr(project, 'studio_state', None) or {}).get(KEY)
    return value if isinstance(value, dict) else None


def newer(project) -> bool:
    """The table was written by a later build: the AI's tools must not change this project's edit."""
    value = _stored(project)
    return value is not None and isinstance(value.get('v'), int) and value['v'] > VERSION


def read(project) -> dict:
    """The project's table, complete and private to the caller; an empty one when there is none."""
    value, table = _stored(project), _empty()
    if value is None or newer(project):
        return table
    for name, blank in table.items():
        if isinstance(value.get(name), type(blank)) or name == 'sheet' and isinstance(value.get(name), dict):
            table[name] = copy.deepcopy(value[name])
    return table


# ---------------------------------------------------------------- the timeline as values

class Piece(NamedTuple):
    """What one clip of the film shows, and from when on the timeline."""
    clip: str
    asset: str
    first: int
    last: int
    start: int
    rate: float


@dataclass
class State:
    """The media graph at one moment, as plain rows."""
    rows: dict = field(default_factory=dict)        # {(kind, id): row}; kind = video / audio / transition
    spans: list = field(default_factory=list)       # the recording's pieces: (source in, source out, timeline in, rate)
    lineage: dict = field(default_factory=dict)     # {clip id: ids it was razored from, nearest first}
    film: dict = field(default_factory=dict)        # {clip id: Piece} in order: what the AI did not put there
    above: dict = field(default_factory=dict)       # {clip id: Piece}, of ``moments`` alone: the pictures that are not in it
    hidden: set = field(default_factory=set)        # ids of the picture tracks that are not shown
    lanes: dict = field(default_factory=dict)       # {track id: how loud its sound comes out in dB, None = muted}
    media: list = field(default_factory=list)       # the files as far as ``parenting.Family`` asks: how large the picture is
    aspect: float = 16 / 9                          # of the canvas

    def family(self, identity) -> list:
        """Ids of a video clip's pieces: itself and what was razored from it."""
        if not hasattr(self, '_families'):
            self._families = {}
            for kind, piece in self.rows:
                for whole in (piece, *self.lineage.get(piece, ())) if kind == 'video' else ():
                    self._families.setdefault(whole, []).append(piece)
        return self._families.get(identity, [])


def _record(clip) -> dict:
    from ..projects.studio_project import borrowed_record
    return copy.deepcopy(borrowed_record(clip))


def recording_spans(project, placed=()) -> list:
    """Where the project's own recording is on the timeline: ``(source in, source out, timeline in, rate)`` in order.
    ``placed``: ids of clips the AI put there, a replay of the recording among them; they are not the recording.
    Neither is a copy a person laid over it on another track."""
    from ..projects.studio_project import _primary_media_asset
    from .studio_media_pool import primary_video_track_id
    asset, placed = _primary_media_asset(project), set(placed)
    if asset is None:
        return []

    def pieces(tracks):
        return [(c.source_in_ms, c.source_out_ms, c.timeline_in_ms, c.playback_rate or 1.) for track in tracks
                for c in track.clips if c.asset_id == asset.asset_id and c.id not in placed]
    main = [track for track in project.video_tracks if track.id == primary_video_track_id(project)]
    return sorted(pieces(main) or pieces(project.video_tracks) or pieces(project.audio_tracks), key=lambda piece: piece[2])


def film_pieces(project, placed=()) -> dict:
    """``{clip id: Piece}`` in order: all of the main track but what the AI ``placed`` there. The recording alone where it
    is not on that track, as with a film that is only sound."""
    from ..projects.studio_project import _primary_media_asset
    from .studio_media_pool import primary_video_track_id
    asset, main = _primary_media_asset(project), primary_video_track_id(project)

    def pieces(tracks, only=''):
        return [Piece(c.id, c.asset_id, c.source_in_ms, c.source_out_ms, c.timeline_in_ms, c.playback_rate or 1.)
                for track in tracks for c in track.clips if c.id not in placed and only in ('', c.asset_id)]
    own = pieces([track for track in project.video_tracks if track.id == main])
    if asset is not None and all(piece.asset != asset.asset_id for piece in own):
        own = pieces(project.video_tracks, asset.asset_id) or pieces(project.audio_tracks, asset.asset_id) or own
    return {piece.clip: piece for piece in sorted(own, key=lambda piece: piece.start)}


def sounds_of(project) -> dict:
    """``{video clip id: [(track, clip)]}``: the sound that belongs to a picture. After 「分离音频」 it is a clip of its
    own; it still counts while it lies where it was."""
    found, loose = {}, {}
    for track in project.audio_tracks:
        for clip in track.clips:
            if clip.linked_video_clip_id:
                found.setdefault(clip.linked_video_clip_id, []).append((track, clip))
            else:
                loose.setdefault((clip.asset_id, clip.timeline_in_ms, clip.timeline_out_ms, clip.source_in_ms), []).append(
                    (track, clip))
    for track in project.video_tracks if loose else ():
        for clip in track.clips:
            if clip.id not in found:
                here = loose.get((clip.asset_id, clip.timeline_in_ms, clip.timeline_out_ms, clip.source_in_ms))
                found.update({clip.id: here} if here else {})
    return found


def capture(project, table=None, *, borrowed=False) -> State:
    """The clips, sounds and transitions of ``project`` as rows (copies: later edits do not reach them; ``borrowed``: the
    project's own values, to be looked at and let go before it changes)."""
    from ..projects.studio_project import borrowed_record
    from .parenting import canvas_aspect
    from .studio_edit_sequence import sequence_of
    table = read(project) if table is None else table
    gains = {}
    for clip_id, sounds in sounds_of(project).items():
        gains[clip_id] = {track.id: clip.gain_db for track, clip in sounds}
    rows = {}
    for kind, tracks in (('video', project.video_tracks), ('audio', project.audio_tracks)):
        for track in tracks:
            for clip in track.clips:
                if kind == 'audio' and clip.linked_video_clip_id:
                    continue                                # part of its picture: the row's ``gain``
                row = {'track': track.id, 'track_name': track.name, 'z': track.z_index,
                       'clip': borrowed_record(clip) if borrowed else _record(clip)}
                if kind == 'video':         # one number, or one per sound track of a recording that has several
                    sounds = gains.get(clip.id) or {}
                    row['gain'] = next(iter(sounds.values()), None) if len(set(sounds.values())) < 2 else sounds
                rows[kind, clip.id] = row
    for record in project.studio_state.get(TRANSITIONS) or ():
        if isinstance(record, dict) and record.get('id'):
            rows['transition', record['id']] = {'record': record if borrowed else copy.deepcopy(record)}
    placed = {item['id'] for item in table['objects'].values()}
    return State(rows, recording_spans(project, placed), dict(sequence_of(project).segment_lineage), film_pieces(project, placed),
                 hidden={track.id for track in project.video_tracks if not track.enabled}, lanes=_lanes(project),
                 media=[{'asset_id': asset.asset_id, 'video_metadata': {
                     name: (asset.video_metadata or {}).get(name) for name in ('width', 'height', 'rotation')}} for asset in project.media_pool],
                 aspect=canvas_aspect(project))


def _lanes(project) -> dict:
    """How loud the sound of each track comes out, None = muted: a picture's sound comes out of the lane linked to its track."""
    from .studio_track_gain import track_gain_db
    sounds = {track.id: track for track in project.audio_tracks}
    linked = {group.video_track_id: sounds.get(group.audio_track_id) for group in project.av_track_groups if group.linked}
    found = {track.id: None if track.muted or not track.enabled else track_gain_db(project, track.id) for track in project.audio_tracks}
    for track in project.video_tracks:
        lane = linked.get(track.id)
        found[track.id] = (None if track.muted or not track.enabled else found[lane.id] if lane is not None
                           else track_gain_db(project, track.id))
    return found


def moments(project) -> State:
    """As much of ``capture`` as finding a pinned moment takes: which pictures there are, not what they are like."""
    from .studio_edit_sequence import sequence_of
    placed = {item['id'] for item in ((_stored(project) or {}).get('objects') or {}).values()}
    film = film_pieces(project, placed)
    return State({('video', clip.id): None for track in project.video_tracks for clip in track.clips},
                 recording_spans(project, placed), dict(sequence_of(project).segment_lineage), film,
                 above={c.id: Piece(c.id, c.asset_id, c.source_in_ms, c.source_out_ms, c.timeline_in_ms, c.playback_rate or 1.)
                  for track in project.video_tracks for c in track.clips if c.id not in film and c.id not in placed})


def fields(kind, row) -> dict:
    """A row as flat values, one per thing a person can change on its own."""
    if kind == 'transition':
        record = row['record']
        return {'left': record.get('left_clip_id', ''), 'right': record.get('right_clip_id', ''),
                'edge': record.get('edge', 'seam'), 'duration': record.get('duration_ms'), 'look': record.get('look'),
                'track': record.get('track_id'), 'media': record.get('media', 'video')}
    clip = row['clip']
    result = {'track': row['track'], 'start': clip['timeline_in_ms'], 'end': clip['timeline_out_ms'],
              'in': clip['source_in_ms'], 'out': clip['source_out_ms'], 'rate': clip['playback_rate'],
              'asset': clip['asset_id'], 'enabled': clip['enabled']}
    if kind == 'audio':
        result['gain'] = clip['gain_db']
        return result
    result.update(audio=clip['audio_enabled'], gain=row.get('gain'))
    result.update({f't.{name}': value for name, value in clip['transform'].items()})
    for name, value in clip['effects'].items():
        if name == MOTION:
            result.update({f'kf.{lane}': points for lane, points in (value or {}).items() if points})
        elif name == FX:
            result.update({f'fx.{item.get("instance") or f"#{number}"}': item for number, item in enumerate(value or ())})
        elif not (value in (None, 'normal') or name == 'chromaKey' and not value.get('enabled')):
            result[f'e.{name}'] = value                     # what is at rest says nothing
    return result


def sealed(value):
    """A value as the table keeps it for comparing: itself when short, else its digest."""
    if value is None or isinstance(value, (bool, int, str)) and len(str(value)) <= _LONG:
        return value
    if isinstance(value, float):
        return round(value, 6)
    text = json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)
    return json.loads(text) if len(text) <= _LONG else '#' + hashlib.sha1(text.encode('utf-8')).hexdigest()


def same(first, second) -> bool:
    return sealed(first) == sealed(second)


def cut_from(before: State, after: State) -> dict:
    """``{(kind, id): row}``: clips a razor made since ``before``, with the clip each was part of.

    A piece shows the same moment at the same time on the same track as the clip did; nothing else can be there."""
    pieces = {}
    lanes = {}
    for (kind, identity), row in before.rows.items():
        if kind != 'transition':
            lanes.setdefault((kind, row['track']), []).append((identity, row))
    for key, row in after.rows.items():
        if key[0] == 'transition' or key in before.rows:
            continue
        clip = row['clip']
        for identity, whole in lanes.get((key[0], row['track']), ()):
            old = whole['clip']
            source = old['source_in_ms'] + (clip['timeline_in_ms'] - old['timeline_in_ms']) * old['playback_rate']
            if (old['asset_id'] == clip['asset_id'] and old['playback_rate'] == clip['playback_rate']
                    and old['timeline_in_ms'] < clip['timeline_in_ms'] < clip['timeline_out_ms'] <= old['timeline_out_ms']
                    and abs(source - clip['source_in_ms']) <= SLACK_MS):
                pieces[key] = (identity, whole)
                break
    return pieces


def diff(before: State, after: State) -> list:
    """What changed: ``{'kind', 'id', 'field', 'before', 'after'}``; field ``''`` is a whole row made or removed.

    Cutting a clip in two is not a change: a piece is compared with the clip it came from, without its edges."""
    pieces, parts = cut_from(before, after), []
    razored = {(kind, whole[0]) for (kind, _identity), whole in pieces.items()}
    for key in [*before.rows, *(key for key in after.rows if key not in before.rows)]:
        old, new = before.rows.get(key), after.rows.get(key)
        kind, identity = key
        if key in pieces:
            old = pieces[key][1]
        if old is None or new is None:
            parts.append({'kind': kind, 'id': identity, 'field': '', 'before': old, 'after': new})
        elif old != new:
            was, now = fields(kind, old), fields(kind, new)
            edges = {'start', 'end', 'in', 'out'} if key in pieces else {'end', 'out'} if key in razored else ()
            parts.extend({'kind': kind, 'id': identity, 'field': name, 'before': was.get(name), 'after': now.get(name)}
                         for name in dict.fromkeys([*was, *now])
                         if name not in edges and not same(was.get(name), now.get(name)))
    return parts


# ---------------------------------------------------------------- moments of the film

def to_source(spans, timeline_ms):
    """The moment of the recording at a timeline time (the piece that starts there, at a cut); None outside it."""
    found = None
    for source_in, source_out, timeline_in, rate in spans:
        if timeline_in <= timeline_ms <= timeline_in + (source_out - source_in) / rate:
            found = source_in + (timeline_ms - timeline_in) * rate
    return found


def from_source(spans, source_ms):
    """Where a moment of the recording is now; None when it was cut away (or never was in it)."""
    if source_ms is None:
        return None
    found = None
    for source_in, source_out, timeline_in, rate in spans:
        if source_in <= source_ms <= source_out:
            found = timeline_in + (source_ms - source_in) / rate
            if source_ms < source_out:
                break
    return found


def pinned(state, timeline_ms, name='') -> dict:
    """A timeline time as a row keeps it, ``{'source_ms', 'moment'}`` with ``name`` before both. ``moment``: ``[clip, its
    file or '', what it shows, ms after its end]``, None before the film. The file only where it shows this nowhere else:
    then the place is known even without the clip."""
    piece = next((piece for piece in reversed(state.film.values()) if piece.start <= timeline_ms), None)
    moment = None
    if piece is not None:
        source = piece.first + (timeline_ms - piece.start) * piece.rate
        alone = all(other is piece or other.asset != piece.asset or not other.first <= source < other.last
                    for other in state.film.values())
        moment = [piece.clip, piece.asset if alone else '', min(source, piece.last),
                  max(0, round((source - piece.last) / piece.rate))]
    return {f'{name}source_ms': to_source(state.spans, timeline_ms), f'{name}moment': moment}


def _pieces_of(state, moment) -> list:
    """The clip a moment was of and what was razored from it: the clip itself first."""
    return [state.film[clip] for clip in dict.fromkeys((moment[0], *state.family(moment[0]))) if clip in state.film]


def lifted(state, moment) -> list:
    """The pieces of that clip which show this moment over the film: a person dragged them up a track, and then the film has
    nothing of it. ``Piece`` of a ``capture`` or of ``moments``."""
    if moment is None or moment[3]:
        return []
    pieces = []
    for name in [name for name in dict.fromkeys((moment[0], *state.family(moment[0]))) if name not in state.film]:
        clip = (state.rows.get(('video', name)) or {}).get('clip')          # ``moments`` has none, but it has ``above``
        if clip or name in state.above:
            pieces.append(Piece(name, clip['asset_id'], clip['source_in_ms'], clip['source_out_ms'], clip['timeline_in_ms'],
                                clip['playback_rate'] or 1.) if clip else state.above[name])
    return [piece for piece in pieces if piece.first <= moment[2] < piece.last]


def _known(row, name='') -> bool:
    return row.get(f'{name}moment') is not None or row.get(f'{name}source_ms') is not None


def now_at(state, row, name=''):
    """Where a moment ``pinned`` in a row is now; None when it was cut away or never was one."""
    moment = row.get(f'{name}moment')
    if moment is None:
        return from_source(state.spans, row.get(f'{name}source_ms'))
    own, (_clip, asset, source, past) = _pieces_of(state, moment), moment

    def shown(pieces):                      # the end of a piece only where no other goes on from there
        within = [piece for piece in pieces if piece.first <= source <= piece.last]
        return [piece.start + (source - piece.first) / piece.rate
                for piece in [piece for piece in within if source < piece.last] or within]
    if past:                                # after the end of the piece it followed, or of what is left of that
        before = ([piece for piece in own if piece.first < source <= piece.last]        # it may go on for longer now
                  or [piece for piece in own if piece.last <= source + SLACK_MS])
        piece = max(before, key=lambda piece: piece.last) if before else min(own, key=lambda piece: piece.last, default=None)
        return None if piece is None else piece.start + (piece.last - piece.first) / piece.rate + past
    found = shown(lifted(state, moment)) or shown(own)      # that first: what is left in the film may end with this very picture
    if not found and len(others := shown([piece for piece in state.film.values() if piece.asset == asset])) == 1:
        found = others
    return found[0] if found else None


def _shift(state, row, was_ms):
    """How far everything at the moment pinned in a row has moved since it was at ``was_ms``."""
    now = now_at(state, row)
    return 0 if now is None else round(now) - was_ms


def _span(state, change):
    """Where an edit is seen now, ``(start, end)`` in timeline ms: without the parts of it a later cut took away."""
    was, length = change['start_ms'], change['end_ms'] - change['start_ms']

    def now(name):                          # a moment that was cut away is where the film goes on after the cut
        found, moment = now_at(state, change, name), change.get(f'{name}moment')
        if found is not None or not _known(change, name):
            return found
        if moment is None:
            source = change[f'{name}source_ms']
            later = [(source_in, timeline_in) for source_in, _out, timeline_in, _rate in state.spans if source_in > source]
        else:
            own = _pieces_of(state, moment)
            later = [(piece.first, piece.start) for piece in state.film.values()
                     if piece.first > moment[2] and (piece in own or piece.asset == moment[1])]
        return min(later, default=(0, None))[1]
    start = now('')
    if start is None:
        return was, was + length
    end = now('end_')                       # its own moment: an edit over a cut is not as long in the recording as on screen
    return round(start), round(end) if end is not None and start <= end <= start + length else round(start) + length


# ---------------------------------------------------------------- whose it is now

def family(project, clip_id) -> list:
    """``[(track, clip)]`` of a video clip's pieces on the timeline, in time order."""
    from .studio_edit_sequence import sequence_of
    lineage = sequence_of(project).segment_lineage
    found = [(track, clip) for track in project.video_tracks for clip in track.clips
             if clip.id == clip_id or clip_id in lineage.get(clip.id, ())]
    return sorted(found, key=lambda pair: pair[1].timeline_in_ms)


def _edges(state, now, was, row) -> set:
    """Which edges of a clip are not where ``was`` has them. One that moved with the film, whose moment in ``row`` it began
    at, is; one that ``was`` does not have is a person's."""
    changed = {name for name in ('in', 'out') if name not in was or abs(now[name] - was[name]) > SLACK_MS}
    moved = now['start'] - was['start'] if 'start' in was else None
    if moved is not None and abs(moved) > SLACK_MS:
        shift = _shift(state, row, was['start'])
        moved = shift if abs(moved - shift) <= SLACK_MS else None
    if moved is None:
        return changed | {'start', 'end'}
    return changed | ({'end'} if 'end' not in was or abs(now['end'] - was['end'] - moved) > SLACK_MS else set())


def hand(state: State, item: dict) -> set:
    """The fields of one of the AI's things a person changed since: field names, ``split``, or just ``{'gone'}``."""
    kind, wrote = item['kind'], item['wrote']
    row = state.rows.get((kind, item['id']))
    pieces = state.family(item['id']) if kind == 'video' else []
    cut = len(pieces) > item.get('pieces', 1)
    if row is None:                         # ``headless``: the AI itself took the piece away that had the id
        return {'gone'} if not pieces else {'split'} if cut or not item.get('headless') else set()
    now, changed = fields(kind, row), {'split'} if cut else set()
    if kind == 'transition':
        return {name for name in ('edge', 'duration', 'look') if not same(now.get(name), wrote.get(name))}
    for name in set(now) | set(wrote):
        if name not in ('start', 'end', 'in', 'out') and sealed(now.get(name)) != wrote.get(name):
            changed.add(name)
    changed |= _edges(state, now, wrote, item)
    return changed - {'end', 'out'} if 'split' in changed else changed      # the razor shortened it, nothing else did


def by_hand(project, table, key) -> set:
    """``hand`` for the object with this key in the table."""
    return hand(capture(project, table), table['objects'][key])


def written(table, lineage, clip_id) -> dict:
    """The last values the AI gave a clip, its own or a person's; a razored piece has those of the clip it came from,
    but for what it was given since."""
    made, result = {item['id']: item['wrote'] for item in table['objects'].values()}, {}
    for identity in reversed((clip_id, *lineage.get(clip_id, ()))):
        result.update(table['touched'].get(identity) or {})
        result.update(made.get(identity) or {})
    return result


def owner(project, table, clip_id, name) -> str:
    """Who gave a clip's field its present value: ``'ai'``, ``'person'``, or ``''`` when it has none."""
    state = capture(project, table)
    row = state.rows.get(('video', clip_id))
    value = fields('video', row).get(name) if row else None
    if value is None:
        return ''
    wrote = written(table, state.lineage, clip_id)
    return 'ai' if name in wrote and wrote[name] == sealed(value) else 'person'


def refusal(project, table, about, at_ms, near_ms=NEAR_MS) -> str:
    """Why the AI may not add this kind of thing at this moment on its own; '' when it may.

    A person took it back in the window, or deleted what the AI had put there. ``about`` names the kind:
    ``effect:impact_shake``, ``camera``, ``transition:whip``, ``sound:hit``."""
    state = capture(project, table)

    def near(row, was_ms):
        now = now_at(state, row) if _known(row) else was_ms
        return now is not None and abs(now - at_ms) <= near_ms
    seconds = f'{at_ms / 1000:.1f} 秒'
    for item in table['unwanted']:
        if item.get('about') == about and near(item, item.get('at_ms', 0)):
            return f'用户在 {seconds} 附近撤掉过「{item.get("what") or about}」，不要自己加回来；用户点名要才加（asked=true）'
    for item in table['objects'].values():
        if item.get('about') == about and near(item, item['wrote'].get('start', 0)) \
                and hand(state, item) == {'gone'}:
            return f'用户在 {seconds} 附近删掉过「{item.get("what") or about}」，不要自己加回来；用户点名要才加（asked=true）'
    return ''


# ---------------------------------------------------------------- what has become of one change

def lane_change(before, after) -> dict:
    """A lane of keyframes changed by one edit, as the keys taken out, put in and left between them."""
    before, after = [list(key) for key in before or ()], [list(key) for key in after or ()]
    out, put = [key for key in before if key not in after], [key for key in after if key not in before]
    times = [key[0] for key in out + put]
    return {'before': out, 'after': put,
            'kept': [key for key in after if key in before and times and min(times) <= key[0] <= max(times)]}


def carries(part, lineage, piece) -> bool:
    """A piece has the value an edit gave the clip it was razored from; not when it was cut off before that edit
    (``apart``: the clip's other pieces at that time)."""
    for identity in (piece, *lineage.get(piece, ())):
        if identity == part['id']:
            return True
        if identity in part.get('apart', ()):
            return False
    return False


def _lane_changes(table, state, clip_id, name):
    """``[(change, part)]`` of the AI's edits of one lane of a clip, in the order they were made."""
    return [(change, part) for change in table['changes'] for part in change['parts']
            if part['field'] == name and carries(part, state.lineage, clip_id)]


def lane_keys(table, lineage, clip_id, lane) -> tuple:
    """``(the keys of a clip's lane that the AI's edits put there, the same without those a later edit of its took out)``."""
    found = [part for change, part in _lane_changes(table, State(lineage=lineage), clip_id, LANE + lane)
             if change['state'] == 'on']
    left = []
    for part in found:
        left = [key for key in left if key not in part['before']] + part['after']
    return [key for part in found for key in part['after']], left


def _taken_out(table, state, change, clip_id, part, points, rest) -> tuple:
    """A lane without one edit's keys: ``(points, a person changed it, a later edit of the AI's stands on it)``."""
    name, lane = part['field'], part['field'][len(LANE):]
    points = [list(key) for key in points or ()]
    ours = [*part['after'], *part['kept']]
    times = [key[0] for key in part['before'] + part['after']]
    low, high = min(times), max(times)
    inside = [key for key in points if low <= key[0] <= high]
    others = [(other, its) for other, its in _lane_changes(table, state, clip_id, name) if other['id'] != change['id']]
    later = [its for other, its in others if other['state'] == 'on' and int(other['id'][1:]) > int(change['id'][1:])]
    standing = [key for other, its in others if other['state'] == 'on' for key in its['after']]
    withdrawn = [key for other, its in others if other['state'] == 'withdrawn' for key in its['after'] if key not in standing]
    missing = [key for key in ours if key not in inside and not any(key in its['before'] for its in later)]
    taken = [key for key in ours if key not in inside and key not in missing]
    extra = [key for key in inside if key not in ours]
    known = [key for key in extra if any(key in its['after'] for its in later)]
    met = [key for key in known if any(key[:2] == old[:2] for old in taken)]        # a later move begins where this one ends
    over = [key for key in known if key not in met] or [old for old in taken if all(key[:2] != old[:2] for key in met)]
    result = sorted([key for key in points if key not in inside] + met + [key for key in part['kept'] if key in inside] + [
        key for key in part['before'] if key not in withdrawn and all(key[0] != other[0] for other in met)])
    clip, start = state.rows['video', clip_id]['clip'], part['after'][0][1] if part['after'] else rest
    stands = clip['source_out_ms'] > low and (clip['source_in_ms'] < high or bool(ours) and abs(
        max(ours)[1] - sample([key for key in result if key[0] < high], high, start)) > 1e-4)
    theirs = stands and bool(missing or len(extra) > len(known))
    following = met[0] if met else next((key for key in points if key[0] > high), None)
    if following is not None and abs(following[1] - sample([key for key in result if key[0] < following[0]],
                                                           following[0], start)) > 1e-4:
        if any(following in its['after'] for its in later):         # it starts from where this one left the picture
            over = [following]
        elif following not in standing:                             # a move of the AI's from before was there already
            theirs = True
    return result, theirs, bool(over)


def later_parts(table, change) -> list:
    """The parts of the edits made after this one that still stand."""
    return [part for other in table['changes'] if other['state'] == 'on' and int(other['id'][1:]) > int(change['id'][1:])
            for part in other['parts']]


def taken_off(table, change, identity) -> bool:
    """A later edit of the AI's took this, or what was left of it, off the timeline, not a person."""
    return any(identity in (part['id'], *part.get('of', ())) and part['field'] == '' and part['before'] is not None
               for part in later_parts(table, change))


def drift(state, part, was_ms):
    """How far the place a clip had before an edit has moved with the film since; None when it was cut away."""
    now = now_at(state, part, 'before_')
    return 0 if not _known(part, 'before_') else None if now is None else round(now) - was_ms


def _place_back(state, change, kind, parts) -> tuple:
    """What has become of where an edit put one clip, ``parts`` by name: ``(names changed since, why it cannot go back, the
    values without the edit)``."""
    identity = next(iter(parts.values()))['id']
    now, was = fields(kind, state.rows[kind, identity]), (change.get('places') or {}).get(identity)
    if was is None:                         # a table of step 1: only what was changed, and one shift for all of the edit
        shift = _shift(state, change, change['start_ms'])
        was = {**now, **{name: part['after'] + (shift if name in ('start', 'end') else 0) for name, part in parts.items()}}
    else:
        shift = now['start'] - was['start']
    changed = {name for name in ('track', 'rate') if now[name] != was[name]}
    changed |= _edges(state, now, was, was)
    start, why = parts.get('start') or {}, '之后又动过，请手动改' if changed else ''
    if not why and _known(start, 'before_'):
        there = drift(state, start, start['before'])
        if there is None or abs(there - shift) > SLACK_MS:
            why = '前面后来删过一段，和原来的位置对不上了，请手动改'
    return changed, why, {name: part['before'] + shift if name in ('start', 'end') else part['before']
                          for name, part in parts.items()}


def review(table, state, change) -> tuple:
    """What has become of the values one edit gave clips that were there before it:
    ``(names a person changed since, names a later edit of the AI's changed or stands on, why it cannot go back whoever
    asks, {(kind, id): {name: value as it would be without the edit}})``. ``gone`` is a name when nothing is left of a
    clip."""
    hand, later, stuck, back, places = set(), set(), '', {}, {}
    for part in change['parts']:
        kind, name = part['kind'], part['field']
        if not name:
            continue
        pieces = [piece for piece in state.family(part['id']) if carries(part, state.lineage, piece)] if (
            kind == 'video' and name not in OF_ONE_PIECE) else [part['id']] if (kind, part['id']) in state.rows else []
        if not pieces:
            (later if taken_off(table, change, part['id']) else hand).add('gone')
        elif kind != 'transition' and name in PLACE:
            places.setdefault((kind, part['id']), {})[name] = part
            continue
        for piece in pieces:
            values = fields(kind, state.rows[kind, piece])
            now, value = values.get(name), part['before']
            if name.startswith(LANE):
                value, changed, over = _taken_out(table, state, change, piece, part, now, values.get('t.' + name[len(LANE):]))
                value = value or None
            else:
                changed = not same(now, part['after'])
                over = changed and now is not None and (written(table, state.lineage, piece).get(name) == sealed(now) or any(
                    other['field'] == name and same(other['after'], now) and carries(other, state.lineage, piece)
                    for other in later_parts(table, change)))
                changed = changed and not over
            hand |= {name} if changed else set()
            later |= {name} if over else set()
            back.setdefault((kind, piece), {})[name] = value
    for (kind, identity), parts in places.items():
        if any(part['id'] == identity and part['field'] in PLACE for part in later_parts(table, change)):
            later |= set(parts)
            continue
        changed, why, values = _place_back(state, change, kind, parts)
        hand, stuck = hand | changed, stuck or why
        back.setdefault((kind, identity), {}).update(values)
    return hand, later, stuck, back


# ---------------------------------------------------------------- the list

def rows(project, only=None, state=None) -> list:
    """Every write for the window and ``list_edits``, in film order: id, start_ms, end_ms, shot, about, what, why, state
    (``on`` / ``withdrawn`` / ``fixed`` only Ctrl+Z / ``old`` too long ago), hand (what a person changed since),
    gone (a person deleted all it made or changed), off (a later edit of the AI's did), clips and transitions (ids it
    is about). ``only``: the ids to list; ``state``: the project's ``capture`` when the caller has it."""
    table = read(project)
    state, objects = state or capture(project, table, borrowed=True), {item['id']: item for item in table['objects'].values()}
    found = []
    for change in table['changes']:
        if only is not None and change['id'] not in only:
            continue
        (start, end), changed = _span(state, change), set()
        if change['state'] == 'on':
            changed |= review(table, state, change)[0]
            for part in change['parts']:
                kind, identity = part['kind'], part['id']
                if part['field'] or part['before'] is not None:
                    continue                                # the values above; something the AI removed has none
                row, item = state.rows.get((kind, identity)), objects.get(identity)
                changed |= hand(state, item) if item is not None else {'gone'} if row is None and not taken_off(
                    table, change, identity) else set()
                if row and kind != 'transition' and len(change['parts']) == 1:
                    start, end = row['clip']['timeline_in_ms'], row['clip']['timeline_out_ms']
        def there(parts):
            return any(state.family(part['id']) or (part['kind'], part['id']) in state.rows for part in parts)
        made = [part for part in change['parts'] if part['field'] or part['before'] is None]
        found.append({'id': change['id'], 'start_ms': max(0, start), 'end_ms': max(0, end), 'shot': change.get('shot', ''),
                      'about': change.get('about', ''), 'what': change['what'], 'why': change.get('why', ''), 'state': change['state'],
                      'hand': words(changed), 'gone': 'gone' in changed and not there(change['parts']),
                      'off': change['state'] == 'on' and 'gone' not in changed and bool(made) and not there(made),
                      'at': change.get('at', ''), 'clips': [part['id'] for part in change['parts'] if part['kind'] != 'transition'],
                      'transitions': [part['id'] for part in change['parts'] if part['kind'] == 'transition']})
    return sorted(found, key=lambda row: (row['start_ms'], int(row['id'][1:])))
