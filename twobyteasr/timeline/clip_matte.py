"""One layer cut out by another: track mattes (轨道遮罩), 2026-12-11, M4.

Two keys in ``clip.effects``, joined by a short token::

    trackMatte  = {'v': 1, 'source': token, 'use': 'alpha' | 'luma', 'invert': bool}    the layer that is cut
    matteSource = {'v': 1, 'id': token, 'show': bool}                                   the layer that cuts

A token and not a clip id, so that the ordinary edits need no care: the two halves of a split clip
both carry it, a moved or trimmed clip keeps it. A program that knows neither key opens the project
and shows both layers as they are.

What it means:

- The matte is the source as it looks on the canvas at the same moment: its transform, parents,
  keyframes, crop, opacity and effects; its blend mode does not count. ``alpha`` takes how opaque it
  is, ``luma`` how bright it is over black. Every source with the token that is there at that moment
  counts; two at once (the two sides of a transition) add up.
- Where no source is there (it is shorter, has a gap, was moved away) the matte is empty: the layer
  is not seen, or is seen whole when inverted.
- When no clip carries the token any more (the source was deleted, or its file is gone) there is no
  matte: the layer shows as it is, and has its matte back after an undo.
- A source is not drawn itself while a layer uses it, unless ``show``. A hidden track or clip still
  serves. A source nobody uses is an ordinary layer.
- A matte may be cut by another matte. A loop is refused when it is made; one found in a file loses
  the link that closes it.
- Adjustment layers can be cut (the adjustment then only acts inside the matte) but cannot cut;
  control layers and cameras have no picture and can do neither.

``Links`` reads a project or an export graph. ``marks`` hands each clip the part a painter needs:
its ``trackMatte`` only when it has a matte, its ``matteSource`` only when it is in use, then with
``hidden``. Pure Python, no Qt.
"""
from __future__ import annotations

import copy
import uuid

USES = 'trackMatte'
GIVES = 'matteSource'
KEYS = (USES, GIVES)
VERSION = 1
ALPHA, LUMA = 'alpha', 'luma'


def _get(item, name, default=None):
    return item.get(name, default) if isinstance(item, dict) else getattr(item, name, default)


def use_of(effects):
    """The stored use of a matte made safe, or None."""
    raw = effects.get(USES) if effects else None
    if not isinstance(raw, dict) or not isinstance(raw.get('source'), str) or not raw['source']:
        return None
    return dict(v=VERSION, source=raw['source'][:64], use=LUMA if raw.get('use') == LUMA else ALPHA,
                invert=bool(raw.get('invert')))


def source_of(effects):
    """The stored source mark made safe, or None."""
    raw = effects.get(GIVES) if effects else None
    if not isinstance(raw, dict) or not isinstance(raw.get('id'), str) or not raw['id']:
        return None
    return dict(v=VERSION, id=raw['id'][:64], show=bool(raw.get('show')))


def any_in(effects) -> bool:
    return bool(effects) and (USES in effects or GIVES in effects)


def hidden(effects) -> bool:
    """A painter's question, of the effects ``marks`` handed out: is this clip there only as a matte?"""
    given = effects.get(GIVES) if effects else None
    return bool(isinstance(given, dict) and given.get('hidden'))


def can_cut(effects) -> bool:
    """Whether a layer has a picture of its own that could cut another."""
    from . import camera3d
    from .layer_placement import is_adjustment
    return not is_adjustment(effects) and not camera3d.enabled(effects)


def can_be_cut(effects) -> bool:
    from . import camera3d
    from .layer_placement import is_adjustment
    return not camera3d.enabled(effects) and not (is_adjustment(effects) and (effects or {}).get('adjustBelow') is False)


class Links:
    """Who cuts whom in ``tracks`` (a project's or an export graph's)."""

    def __init__(self, tracks, available=None):
        """``available(clip)``: whether the clip's media can be shown at all; everything can by default."""
        self.sources: dict = {}         # token -> [clip id of every clip that gives this matte]
        self.uses: dict = {}            # clip id -> the cleaned use, only where the matte exists
        self._given: dict = {}          # clip id -> its cleaned source mark
        self._off: set = set()          # clips nobody would see: on a hidden track, or hidden themselves
        wanted = {}
        for track in tracks:
            shown = _get(track, 'enabled', True) is not False
            for clip in _get(track, 'clips') or ():
                effects = _get(clip, 'effects')
                if not any_in(effects):
                    continue
                identity = str(_get(clip, 'id') or '')
                if not shown or _get(clip, 'enabled', True) is False:
                    self._off.add(identity)
                given = source_of(effects)
                if given and can_cut(effects) and (available is None or available(clip)):
                    self._given[identity] = given
                    self.sources.setdefault(given['id'], []).append(identity)
                use = use_of(effects)
                if use and can_be_cut(effects):
                    wanted[identity] = use
        for identity, use in wanted.items():
            if use['source'] in self.sources and not self._reaches(use['source'], identity):
                self.uses[identity] = use
        self.used = {use['source'] for use in self.uses.values()}

    def __bool__(self):
        return bool(self.uses)

    def _reaches(self, token, identity, seen=()):
        """Whether the matte ``token`` is itself cut, at any depth, by a layer that is ``identity``."""
        for source in self.sources.get(token, ()):
            if source == identity:
                return True
            use = self.uses.get(source)
            if use is not None and source not in seen and self._reaches(use['source'], identity, (*seen, source)):
                return True
        return False

    def serves(self, identity) -> bool:
        """Whether this clip is the matte of some layer."""
        given = self._given.get(identity)
        return given is not None and given['id'] in self.used

    def behind(self, identity) -> bool:
        """A clip on a hidden track (or hidden itself) that still has to be there as a matte."""
        return identity in self._off and self.serves(identity)

    def users(self, token):
        return [identity for identity, use in self.uses.items() if use['source'] == token]

    def marks(self, identity, effects):
        """``effects`` as a painter wants them: the same object when the clip has nothing to do with mattes."""
        if not any_in(effects):
            return effects
        marked = {key: value for key, value in effects.items() if key not in KEYS}
        if identity in self.uses:
            marked[USES] = self.uses[identity]
        if self.serves(identity):
            given = self._given[identity]
            marked[GIVES] = dict(given, hidden=not given['show'] or identity in self._off)
        return marked


def links(tracks, available=None):
    """The ``Links`` of these tracks, or None when no layer has a matte (the usual case, quickly told)."""
    if not any(USES in (_get(clip, 'effects') or ()) for track in tracks for clip in _get(track, 'clips') or ()):
        return None
    return Links(tracks, available) or None


def marked(found, identity, effects):
    """``effects`` with the marks of ``found`` (``links``); without any when no layer has a matte."""
    if found is not None:
        return found.marks(identity, effects)
    return {key: value for key, value in effects.items() if key not in KEYS}


def marked_tracks(tracks, media_pool=()):
    """The tracks of an export graph with the marks in place. Idle keys are dropped, so a project that has
    none in use is exported exactly as one without; a matte on a hidden track comes along on its own."""
    if not any(any_in(clip.get('effects')) for track in tracks for clip in track.get('clips') or ()):
        return tracks
    offline = {_get(asset, 'asset_id') for asset in media_pool if _get(asset, 'offline', False)}
    found = Links(tracks, lambda clip: clip.get('asset_id') not in offline)
    result = []
    for track in tracks:
        clips = [dict(clip, effects=found.marks(str(clip.get('id') or ''), clip.get('effects')))
                 if any_in(clip.get('effects')) else clip for clip in track.get('clips') or ()]
        behind = {str(clip.get('id') or '') for clip in clips if found.behind(str(clip.get('id') or ''))}
        if behind:
            dark = track.get('enabled', True) is False
            clips = [dict(clip, enabled=True) if str(clip.get('id') or '') in behind else clip
                     for clip in clips if not dark or str(clip.get('id') or '') in behind]
            track = dict(track, enabled=True)
        result.append(dict(track, clips=clips))
    return result


# ---------------------------------------------------------------- editing (on a working copy of the project)

def _clips(project):
    return {clip.id: (track, clip) for track in project.video_tracks for clip in track.clips}


def _put(clip, **values):
    effects = {key: value for key, value in (clip.effects or {}).items() if key not in values}
    effects.update({key: value for key, value in values.items() if value is not None})
    clip.effects = effects


def overlap_ms(one, other):
    return max(0, min(one.timeline_out_ms, other.timeline_out_ms) - max(one.timeline_in_ms, other.timeline_in_ms))


def candidates(project, clip_id):
    """The clips that could cut ``clip_id``, as (track, clip), top layer first: those shown at the same time
    somewhere, with a picture, that would not close a loop."""
    clips = _clips(project)
    if clip_id not in clips:
        return []
    _track, target = clips[clip_id]
    found = Links(project.video_tracks)
    rows = []
    for track in sorted(project.video_tracks, key=lambda item: item.z_index, reverse=True):
        for clip in sorted(track.clips, key=lambda item: item.timeline_in_ms):
            if (clip.id == clip_id or not overlap_ms(clip, target) or not can_cut(clip.effects)
                    or _closes_loop(found, clip, clip_id)):
                continue
            rows.append((track, clip))
    return rows


def _closes_loop(found, source, clip_id):
    """Whether ``clip_id`` cut by ``source`` would go round: the source is cut, at some depth, by ``clip_id``."""
    use = found.uses.get(source.id)
    return use is not None and found._reaches(use['source'], clip_id)


def above(project, clip_id, at_ms=None, *, choices=None):
    """The layer directly above ``clip_id``: on the nearest higher track that has one it overlaps. At
    ``at_ms`` if one is there then, else the one it shares most time with. None when there is none."""
    clips = _clips(project)
    if clip_id not in clips:
        return None
    track, target = clips[clip_id]
    if choices is None:
        choices = candidates(project, clip_id)
    higher = [(other, clip) for other, clip in choices if other.z_index > track.z_index]
    if not higher:
        return None
    nearest = min(other.z_index for other, _clip in higher)
    row = [clip for other, clip in higher if other.z_index == nearest]
    now = [clip for clip in row if at_ms is not None and clip.timeline_in_ms <= at_ms < clip.timeline_out_ms]
    return max(now or row, key=lambda clip: overlap_ms(clip, target))


def refusal(project, clip_id, source_id) -> str:
    """'' when ``source_id`` can cut ``clip_id``, else why not (shown to the user as it is)."""
    clips = _clips(project)
    if clip_id not in clips or source_id not in clips:
        return '图层已经不在时间轴上了'
    if clip_id == source_id:
        return '图层不能当自己的遮罩'
    if not can_be_cut(clips[clip_id][1].effects):
        return '这个图层没有画面，不需要遮罩'
    if not can_cut(clips[source_id][1].effects):
        return '调整层、控制层和镜头没有自己的画面，不能当遮罩'
    if _closes_loop(Links(project.video_tracks), clips[source_id][1], clip_id):
        return '不能互相当遮罩：那个图层已经用着这个图层的遮罩'
    return ''


def put(project, clip_id, source_id, *, use=None, invert=None):
    """``source_id`` becomes the matte of ``clip_id``; how it is used stays as it was unless given."""
    reason = refusal(project, clip_id, source_id)
    if reason:
        raise ValueError(reason)
    clips = _clips(project)
    clip, source = clips[clip_id][1], clips[source_id][1]
    before = use_of(clip.effects)
    given = source_of(source.effects)
    if given is None:
        given = dict(v=VERSION, id='matte-' + uuid.uuid4().hex[:12], show=False)
        _put(source, **{GIVES: given})
    kept = before or dict(use=ALPHA, invert=False)
    _put(clip, **{USES: dict(v=VERSION, source=given['id'], use=kept['use'] if use is None else use,
                             invert=kept['invert'] if invert is None else bool(invert))})
    if before and before['source'] != given['id']:
        _let_go(project, before['source'])


def change(project, clip_id, *, use=None, invert=None):
    clip = _clips(project)[clip_id][1]
    stored = use_of(clip.effects)
    if stored is None:
        raise ValueError('这个图层没有遮罩')
    if use is not None:
        stored['use'] = LUMA if use == LUMA else ALPHA
    if invert is not None:
        stored['invert'] = bool(invert)
    _put(clip, **{USES: stored})


def show_source(project, clip_id, shown):
    """Draw the matte layer of ``clip_id`` as well (or not): every clip that gives this matte."""
    stored = use_of(_clips(project)[clip_id][1].effects)
    for _track, clip in _clips(project).values():
        given = source_of(clip.effects)
        if stored and given and given['id'] == stored['source']:
            _put(clip, **{GIVES: dict(given, show=bool(shown))})


def remove(project, clip_id):
    """``clip_id`` without a matte; a source nobody else uses is an ordinary layer again."""
    clip = _clips(project)[clip_id][1]
    stored = use_of(clip.effects)
    _put(clip, **{USES: None})
    if stored:
        _let_go(project, stored['source'])


def _let_go(project, token):
    clips = [clip for _track, clip in _clips(project).values()]
    if any((use_of(clip.effects) or {}).get('source') == token for clip in clips):
        return
    for clip in clips:
        if (source_of(clip.effects) or {}).get('id') == token:
            _put(clip, **{GIVES: None})


def after_copy(clones):
    """Clips just copied, with their originals still on the timeline. A matte copied together with a layer
    it cuts gets a token of its own, so the copied pair belongs together; a matte copied alone is an
    ordinary layer; a layer copied alone shares its matte with the original."""
    given = {source['id'] for clip in clones if (source := source_of(clip.effects))}
    taken = {use['source'] for clip in clones if (use := use_of(clip.effects))}
    fresh = {token: 'matte-' + uuid.uuid4().hex[:12] for token in given & taken}
    for clip in clones:
        source, use = source_of(clip.effects), use_of(clip.effects)
        if source is not None:
            _put(clip, **{GIVES: dict(source, id=fresh[source['id']]) if source['id'] in fresh else None})
        if use is not None and use['source'] in fresh:
            _put(clip, **{USES: dict(use, source=fresh[use['source']])})


def for_nest(project, clip_ids, start, end):
    """What a nest of these clips (``start`` to ``end`` on the timeline) does to mattes, as a dict:

    ``bring``  (index of the track, track, clip) copies of outside mattes that cut a layer inside, trimmed
    ``remove`` those of them nothing outside needs: they leave the timeline with the nested clips
    ``keep``   nested clips that stay on the timeline too, because they cut layers both inside and outside
    ``token``  what the nest's own clip carries: it is the matte of the outside layers the clip inside was
    ``free``   the mattes inside that are ordinary layers in there, the nest being the matte now

    ``ValueError`` when a matte would have to leave a track that must not change."""
    from .studio_clip_edit import video_track_locked
    from .studio_media_pool import primary_video_track_id
    ids = {str(identity) for identity in clip_ids}
    found = Links(project.video_tracks)
    result = dict(bring=[], remove=set(), keep=set(), token='', free=set())
    if not found:
        return result
    waiting, needed = [found.uses[identity]['source'] for identity in ids if identity in found.uses], set()
    while waiting:
        for identity in found.sources.get(waiting.pop(), ()):
            if identity not in ids and identity not in needed:
                needed.add(identity)
                if identity in found.uses:
                    waiting.append(found.uses[identity]['source'])
    for token in found.used & tokens_given([clip for _track, clip in _clips(project).values() if clip.id in ids]):
        users = set(found.users(token))
        given = {identity for identity in found.sources[token] if identity in ids}
        if not users - ids:
            continue
        if users & (ids | needed) or result['token']:
            result['keep'] |= given
        else:
            result['token'], result['free'] = token, given
    primary = primary_video_track_id(project)
    for index, track in enumerate(project.video_tracks):
        for clip in track.clips:
            if clip.id not in needed:
                continue
            given = source_of(clip.effects)
            if not given['show'] and set(found.users(given['id'])) <= ids | needed:
                if track.id == primary or video_track_locked(project, track):
                    raise ValueError('这些图层的遮罩在主录像轨或锁定的轨道上，不能一起嵌套；请先去掉遮罩')
                result['remove'].add(clip.id)
            if copied := _trimmed(clip, start, end):
                _put(copied, **{GIVES: dict(given, show=False)})
                result['bring'].append((index, track, copied))
    return result


def _trimmed(clip, start, end):
    """A copy of ``clip`` with only what lies between ``start`` and ``end``, or None when nothing does."""
    first, last = max(start, clip.timeline_in_ms), min(end, clip.timeline_out_ms)
    if first >= last:
        return None
    from .grade_cut import carried
    rate = (clip.source_out_ms - clip.source_in_ms) / max(1, clip.timeline_out_ms - clip.timeline_in_ms)
    copied = copy.deepcopy(clip)
    copied.source_in_ms = clip.source_in_ms + round((first - clip.timeline_in_ms) * rate)
    copied.source_out_ms = clip.source_out_ms - round((clip.timeline_out_ms - last) * rate)
    copied.timeline_in_ms, copied.timeline_out_ms = first, last
    if first > clip.timeline_in_ms:
        copied.effects = carried(copied.effects, first - clip.timeline_in_ms)
    return copied


def gift(token):
    """The effects of a clip that gives the matte ``token``; nothing for no token."""
    return {GIVES: dict(v=VERSION, id=token, show=False)} if token else {}


def tokens_given(clips):
    return {given['id'] for clip in clips if (given := source_of(_get(clip, 'effects')))}
