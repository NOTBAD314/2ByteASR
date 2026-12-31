"""What the AI knows of the film, so that the user can go on editing while it works (2026-12-23).

The bridge keeps one book. Every answer that gives the AI a revision is entered with the tracks, clips and captions of
that moment. What the user changes later is ``unread`` until an answer has shown it, however many revisions the AI is
given in between: writing once does not tell it what else has changed. A write is compared with the unread changes only
(``Seen.clashes``), so it goes through when the user worked somewhere else; what the AI wrote itself is never among them.

Transitions, styles and the volume curves of a track are not in the book: the tools that touch them look at the project
as it is. In memory only; nothing here is saved, and no Qt.
"""
from __future__ import annotations

import copy
import marshal
import math
from collections import OrderedDict
from types import SimpleNamespace

PARTS = {"transform": "look", "effects": "look", "audio_enabled": "sound", "gain_db": "sound"}     # the rest of a clip is its "place"
TIMES = ("timeline_in_ms", "timeline_out_ms", "source_in_ms", "source_out_ms")
TIMING = ("start", "end", "in", "out")                      # the same in the words of ``edit_ledger``
NAMES = ("id", "linked_video_clip_id", "link_group_id")
CLOSE = .002                    # parts of the frame: two framings this near are the same one
GONE = object()
MOST_PROBES = 40                # moments of one stretch that are looked at
MOST_TOLD = 8
FAR_MS = 100
MANY = 3                        # so many things that moved by the same time are one sentence


# ---------------------------------------------------------------- the film as rows

def _copied(clip):
    mine = copy.copy(clip)
    if hasattr(clip, "transform"):
        mine.transform = copy.copy(clip.transform)
        try:
            mine.effects = marshal.loads(marshal.dumps(clip.effects))       # plain JSON: much quicker than deepcopy
        except ValueError:
            mine.effects = copy.deepcopy(clip.effects)
    return mine


def rows_of(project, last=None) -> dict:
    """``{(kind, id): row}`` of the tracks, clips and captions, as copies. A row that is as it was in ``last`` is that very
    object, so two films are compared with ``is``."""
    from ..projects.document_read import read_records_only
    last, rows = last or {}, {}

    def put(key, row):
        old = last.get(key)
        rows[key] = old if old == row else row
    for kind in ("video", "audio"):
        for track in getattr(project, kind + "_tracks", None) or ():
            put(("track", track.id), (track.name, track.z_index, bool(track.enabled), kind))
            for clip in track.clips:
                old = last.get((kind, clip.id))
                rows[kind, clip.id] = old if old is not None and old[0] == track.id and old[1] == clip else (track.id, _copied(clip))
    for cue in read_records_only(project) or ():
        put(("cue", str(cue.id)), (cue.start_ms, cue.end_ms, cue.text))
    return rows


def _changed(before, after) -> list:
    return [key for key in {**before, **after} if before.get(key) is not after.get(key)]


def _times(key, row) -> tuple:
    """Where a clip or caption is, ``(start, end)``."""
    return row[:2] if key[0] == "cue" else (row[1].timeline_in_ms, row[1].timeline_out_ms)


def _film(project, rows):
    """A project whose tracks are these rows, for the functions that read one."""
    tracks = {key[1]: SimpleNamespace(id=key[1], name=row[0], z_index=row[1], enabled=row[2], kind=row[3], locked=False, clips=[])
              for key, row in rows.items() if key[0] == "track" and row}
    for (kind, _identity), row in rows.items():
        if kind in ("video", "audio") and row and row[0] in tracks:
            tracks[row[0]].clips.append(row[1])
    for track in tracks.values():
        track.clips.sort(key=lambda clip: clip.timeline_in_ms)
    lanes = {kind: [track for track in tracks.values() if track.kind == kind] for kind in ("video", "audio")}
    return SimpleNamespace(media=project.media, media_pool=project.media_pool, studio_state=project.studio_state,
                           video_tracks=lanes["video"], audio_tracks=lanes["audio"])


def _run(film) -> list:
    """How the main track and the recording run, ``[[asset, source in, source out, timeline in, rate]]``; a cut nobody
    sees or hears is not in it."""
    from ..timeline.edit_ledger import SLACK_MS, recording_spans
    from ..timeline.studio_media_pool import primary_video_track_id
    main = primary_video_track_id(film)
    pieces = [(clip.asset_id, clip.source_in_ms, clip.source_out_ms, clip.timeline_in_ms, clip.playback_rate or 1.)
              for track in film.video_tracks if track.id == main for clip in track.clips]
    result = []
    for asset, first, last, at, rate in [*pieces, *(("", *span) for span in recording_spans(film))]:
        before = result[-1] if result else None
        if (before and (before[0], before[4]) == (asset, rate) and abs(first - before[2]) <= SLACK_MS
                and abs(at - before[3] - (before[2] - before[1]) / rate) <= SLACK_MS):
            before[2] = last
        else:
            result.append([asset, first, last, at, rate])
    return result


def _runs_alike(one, other) -> bool:
    from ..timeline.edit_ledger import SLACK_MS
    return len(one) == len(other) and all((a[0], a[4]) == (b[0], b[4]) and all(
        abs(x - y) <= SLACK_MS for x, y in zip(a[1:4], b[1:4])) for a, b in zip(one, other))


def _alike(one, other, but=()) -> bool:
    """Two clips show and sound the same but for their time (and the values ``but``); a razor makes such a pair."""
    skip = {*NAMES, *TIMES, *but}
    return ({name: value for name, value in vars(one).items() if name not in skip}
            == {name: value for name, value in vars(other).items() if name not in skip})


def _there(film, start, end) -> list:
    """What is where on the tracks between two times, ``[[track, from, to, source at from, clip]]``; a razored clip is one."""
    from ..timeline.edit_ledger import SLACK_MS
    result = []
    for track in (*film.video_tracks, *film.audio_tracks):
        for clip in track.clips:
            first, last = max(start, clip.timeline_in_ms), min(end, clip.timeline_out_ms)
            if last <= first:
                continue
            source, before = clip.source_in_ms + (first - clip.timeline_in_ms) * clip.playback_rate, result[-1] if result else None
            if (before and (before[0], before[2]) == (track.id, first) and _alike(before[4], clip, PARTS)
                    and abs(before[3] + (first - before[1]) * clip.playback_rate - source) <= SLACK_MS):
                before[2] = last
            else:
                result.append([track.id, first, last, source, clip])
    return result


def _same_there(one, other) -> bool:
    from ..timeline.edit_ledger import SLACK_MS
    return len(one) == len(other) and all(a[0] == b[0] and _alike(a[4], b[4], PARTS) and all(
        abs(x - y) <= SLACK_MS for x, y in zip(a[1:4], b[1:4])) for a, b in zip(one, other))


def _seen_at(film, spans, ms, clip_id="", track_id="", look=True) -> tuple:
    """``(clip, its asset, numbers)``: the picture people see at a time, or the one on the track of ``clip_id`` or
    ``track_id``. The numbers: the moment of the file and of the recording and, with ``look``, how it is framed."""
    from ..timeline.edit_ledger import to_source
    from ..timeline.held_pictures import held
    from .production_effects import _seen, _Shot
    if clip_id or track_id:
        found = next(((track, clip) for track in film.video_tracks if track.id == track_id or any(
            clip.id == clip_id for clip in track.clips) for clip in track.clips
            if clip.enabled and clip.timeline_in_ms <= ms < clip.timeline_out_ms), None)
    else:
        found = _seen(film, ms)
    spoken = to_source(spans, ms)
    if found is None:
        return None, "", (spoken,)
    track, clip = found
    asset = next((asset for asset in film.media_pool if asset.asset_id == clip.asset_id), None)
    source = None if asset is not None and held(asset) else clip.source_in_ms + (ms - clip.timeline_in_ms) * clip.playback_rate
    if not look:
        return clip, clip.asset_id, (spoken, source)
    shot = _Shot(film, track, clip)
    pose = shot.pose(ms, modifiers=True)
    return clip, clip.asset_id, (spoken, source, *shot.matrix(ms, pose), pose["opacity"], *shot.seen)


def _same_picture(one, other) -> bool:
    from ..timeline.edit_ledger import SLACK_MS
    return one[1] == other[1] and len(one[2]) == len(other[2]) and all(
        x == y or None not in (x, y) and abs(x - y) <= (SLACK_MS if place < 2 else CLOSE)
        for place, (x, y) in enumerate(zip(one[2], other[2])))


# ---------------------------------------------------------------- what the AI that holds a revision knows

class Seen:
    """``rows``: the film as it is; ``unread``: ``{key: the row the AI knows}`` for what the user changed and no answer has
    shown, None for what it does not know is there. ``at``: the revision up to which the AI was told of every change."""

    def __init__(self, project_id, revision, rows, unread=None):
        self.project_id, self.revision, self.at, self.rows, self.unread = project_id, revision, revision, rows, dict(unread or {})

    # ---- keeping it up to date
    def catch_up(self, rows, revision=None) -> None:
        """What is different now is the user's doing, unless the project is still at the very ``revision`` the AI read: what
        changes without an undo step has never counted as an edit."""
        for key in _changed(self.rows, rows) if rows is not self.rows else ():
            if revision != self.revision:
                self.unread.setdefault(key, self.rows.get(key))
            if key in self.unread and self.unread[key] == rows.get(key):
                del self.unread[key]                    # as the AI knows it again
        self.rows = rows

    def mine(self, rows, now) -> None:
        """What is different now is the AI's own doing. What it has not read stays so, moved along with a cut. ``now``: a
        time before -> that moment now, None when it was cut away."""
        for key, old in list(self.unread.items()):
            before, after = self.rows.get(key), rows.get(key)
            if before is after:
                if before is None and key[0] != "track":            # the user removed it: only its place moves
                    start = now(_times(key, old)[0])
                    self.unread[key] = None if start is None else _moved(key, old, start - _times(key, old)[0])
            elif after is None:
                self.unread[key] = None
            elif None not in (old, before):
                self.unread[key] = _carried(key, old, before, after)
            if self.unread[key] == after:
                del self.unread[key]
        self.rows = rows

    def shown(self, start, end, parts=("place",), ids=None, sounds=True) -> None:
        """An answer showed these ``PARTS`` of the clips between two times (ms): of all or of those with ``ids``, with the
        sound that belongs to them; ``sounds``: of those that stand on their own too."""
        wholes = [(key[0], old[1]) for key, old in self.unread.items() if old and key[0] in ("video", "audio")]
        for key, old in list(self.unread.items()):
            now = self.rows.get(key)
            if key[0] == "track":
                if "look" in parts:
                    del self.unread[key]
            elif key[0] != "cue":
                picture = key[1] if key[0] == "video" else (now or old)[1].linked_video_clip_id
                first, last = _times(key, now or old)
                if first >= end or last <= start or not (picture or sounds) or ids is not None and (picture or key[1]) not in ids:
                    continue
                if now is None:
                    del self.unread[key]                # it is not there any more
                    continue
                clip = copy.copy(old[1] if old else _begun(key[0], now[1], wholes))
                for name, value in vars(now[1]).items():
                    if PARTS.get(name, "place") in parts:
                        setattr(clip, name, value)
                self.unread[key] = (now[0] if "place" in parts or not old else old[0], clip)
                if self.unread[key] == now:
                    del self.unread[key]

    def listed(self, cue_ids, start, end) -> None:
        """An answer listed these captions, and with them that there are no others between two times (ms)."""
        cue_ids = {str(cue_id) for cue_id in cue_ids}
        for key, old in list(self.unread.items()):
            if key[0] == "cue" and (key[1] in cue_ids or key not in self.rows and start <= old[0] < end):
                del self.unread[key]

    # ---- comparing
    def clashes(self, project, clip_ids=(), spans=(), cut=(), cue_ids=(), cues=False, sound=False, look=True) -> list:
        """What the user changed of the things a write is about to change or goes by, a sentence for each; empty when it may
        go through. Times are ms on the film as it is.

        ``clip_ids``: clips it changes as a whole, with their own ``sound`` or without. ``spans``: ``(start, end, clip id,
        track id)``, times it goes by: the same picture must be there, at the same moment of the file and, with ``look``,
        framed the same. ``cut``: ``(start, end)``, times that are taken out with everything in them. ``cue_ids``: captions
        by their number; ``cues``: the times of all captions and the recording."""
        if not self.unread:
            return []
        found = {}
        self._sort(project)
        then, now = _film(project, {**self.rows, **self.unread}), _film(project, self.rows)
        for clip_id in map(str, clip_ids):
            for key in (("video", clip_id), ("audio", clip_id)):
                if names := self._names(key, sound):
                    found[key] = self._said(project, key, names)
        for span in spans:
            self._compare(project, then, now, look, *span, found=found)
        for start, end in cut:
            self._compare_cut(project, then, now, start, end, found)
        for cue_id in cue_ids:
            key = "cue", str(cue_id).removesuffix("__translation")
            if key in self.unread:
                found[key] = self._said(project, key)
        if cues:
            if not _runs_alike(_run(then), _run(now)):
                found["run"] = "录像用户后来剪过或动过，时间对不上了"
            else:
                found.update({key: self._said(project, key) for key, old in self.unread.items() if key[0] == "cue"
                              and (old is None or key not in self.rows or old[:2] != self.rows[key][:2])})
        return list(dict.fromkeys(found.values()))

    def news(self, project) -> list:
        """What the user changed and the AI has not read, a sentence for each, in the order of the film; first what moved
        together, as after a cut."""
        lines, together, moved = [], [], {}
        self._sort(project)
        for key in dict.fromkeys([*self.unread, *(("video", picture) for picture in self._louder)]):
            old, now = self.unread.get(key), self.rows.get(key)
            if key[0] == "track" or _belongs(key, now or old) or key in self._pieces and self._names(key, True) == {"split"}:
                continue
            start, by = _times(key, now or old)[0], _only_moved(key, old, now) if None not in (old, now) else 0
            if by:
                moved.setdefault(by, []).append((start, key))
            else:
                lines.append((start, self._said(project, key)))
        for by, things in moved.items():
            if len(things) < MANY:
                lines += [(start, self._said(project, key)) for start, key in things]
                continue
            first, captions = min(things)[0], sum(key[0] == "cue" for _start, key in things)
            what = "和 ".join(f"{count} {name}" for count, name in ((len(things) - captions, "个片段"), (captions, "句字幕")) if count)
            together.append((first, f"从 {first / 1000:g} 秒起，{what}因为用户的改动整体{'推后' if by > 0 else '提前'}了 {abs(by) / 1000:g} 秒"))
        lines = list(dict.fromkeys(line for _start, line in (*sorted(together), *sorted(lines))))
        more = len(lines) - MOST_TOLD
        return lines[:MOST_TOLD] + [f"另外还有 {more} 处"] * (more > 0)

    # ---- in words
    def _sort(self, project) -> None:
        """``_pieces``: ``{key of a clip the AI does not know: the key of the one it knows that it was razored from}``;
        ``_louder``: the pictures whose own sound the user set to another volume."""
        from ..timeline.studio_edit_sequence import sequence_of
        lineage, self._pieces, self._louder = sequence_of(project).segment_lineage, {}, set()
        for key, old in self.unread.items():
            now = self.rows.get(key)
            if key[0] == "video" and old is None:
                wholes = [("video", whole) for whole in lineage.get(key[1], ()) if self._knows(("video", whole))]
                self._pieces.update({key: whole for whole in wholes[:1]})
            elif _belongs(key, now or old) and None not in (old, now) and (
                    old[1].gain_db, old[1].enabled) != (now[1].gain_db, now[1].enabled):
                self._louder.add(now[1].linked_video_clip_id)

    def _knows(self, key):
        """The row of a clip as the AI knows it, None when it does not."""
        return self.unread.get(key) if key in self.unread else self.rows.get(key)

    def _names(self, key, sound) -> set:
        """What the user changed of a clip, as ``edit_ledger`` names it; nothing when the AI knows it as it is."""
        old, now = self._knows(self._pieces.get(key, key)), self.rows.get(key)
        found = {"gain"} if sound and key[0] == "video" and key[1] in self._louder else set()
        if key not in self.unread:
            return found
        cut = key in self._pieces or key in self._pieces.values()
        if None in (old, now):
            return {"new"} if old is None else {"split"} if cut else {"gone"}
        was, is_ = _fields(key[0], old), _fields(key[0], now)
        found |= {name for name in {**was, **is_} if was.get(name) != is_.get(name) and (sound or name != "audio")}
        return found - ({*TIMING} if key in self._pieces else {"end", "out"}) | {"split"} if cut else found

    def _said(self, project, key, names=None) -> str:
        """「甲.png」（贴图，2–5 秒）用户后来改过大小"""
        from ..timeline.cut_compile import clip_name
        from ..timeline.edit_ledger import told
        old, now = self.unread.get(key), self.rows.get(key)
        start, end = (f"{ms / 1000:g}" for ms in _times(key, now or old))
        if key[0] == "cue":
            text = f"字幕 {key[1]}「{_short((now or old)[2])}」（{start}–{end} 秒）"
            if None in (old, now):
                return text + ("是用户后来加的" if old is None else "用户后来删掉了")
            did = [f"改过字，你读到的是「{_short(old[2])}」"] * (old[2] != now[2]) + [
                f"改过时间，你读到的是 {old[0] / 1000:g}–{old[1] / 1000:g} 秒"] * (old[:2] != now[:2])
            return f"{text}用户后来{'，也'.join(did)}"
        track, clip = now or old
        lane = next((row[0] for row in (self.rows.get(("track", track)), self.unread.get(("track", track))) if row), track)
        asset = next((asset for asset in project.media_pool if asset.asset_id == clip.asset_id), None)
        names = self._names(key, True) if names is None else names
        text = f"「{clip_name(clip, asset)}」（{lane}，{start}–{end} 秒）"
        if "new" in names:
            return text + "是用户后来放的"
        moved = "" if "start" not in names or old is None else f"，你读到的是从 {_times(key, old)[0] / 1000:g} 秒开始"
        return text + told(names, who="用户") + moved

    # ---- one stretch
    def _near(self, start, end) -> list:
        """What was changed in these times, where it was or where it is; for the sound of a picture, the picture."""
        found = [("video", row[1].linked_video_clip_id) if _belongs(key, row) else key
                 for key, old in self.unread.items() if key[0] != "track" for row in (old, self.rows.get(key)) if row
                 for first, last in (_times(key, row),) if first < end and last > start]
        return [key for key in dict.fromkeys(found) if key in self.unread or key in self.rows]

    def _compare_cut(self, project, then, now, start, end, found):
        """What goes is the same as the AI knows it. A clip that reaches further only loses a piece: there it is enough
        that the piece shows the same, whatever was done to the rest of it."""
        near = self._near(start, end)
        moved = not _same_there(_there(then, start, end), _there(now, start, end))
        for key in near:
            first, last = _times(key, self.rows.get(key) or self.unread[key])
            if key[0] == "cue":
                found[key] = self._said(project, key)
            elif (moved or start <= first and last <= end) and (names := self._names(key, True)):
                found[key] = self._said(project, key, names)
        if moved and not found:
            found[start, end] = f"{start / 1000:g}–{end / 1000:g} 秒里的东西用户后来动过"
        for track in dict.fromkeys((self.rows.get(key) or self.unread[key])[0] for key in near if key[0] == "video"):
            if not found:
                self._compare(project, then, now, True, start, end, "", track, found=found)

    def _compare(self, project, then, now, look, start, end, clip_id="", track_id="", *, found):
        from ..timeline.edit_ledger import recording_spans
        near = self._near(start, max(end, start + 1))
        if not near and not any(key[0] == "track" for key in self.unread):
            return
        films = [(film, recording_spans(film)) for film in (then, now)]
        for ms in self._probes(near, start, end):
            was, is_ = (_seen_at(film, spans, ms, clip_id, track_id, look) for film, spans in films)
            if _same_picture(was, is_):
                continue
            keys = [("video", clip.id) for clip in (was[0], is_[0]) if clip is not None]
            told = [self._said(project, key, names) for key in dict.fromkeys(keys) for names in (self._names(key, False),) if names]
            at = _now(was, *films[1], ms)
            if at is not None and abs(at - ms) > FAR_MS:
                told.append(f"{ms / 1000:g} 秒的画面已经不是你读到的那一刻，那一刻现在在 {at / 1000:g} 秒")
            found[start, end, clip_id, track_id] = "；".join(told or [f"{ms / 1000:g} 秒的画面用户后来动过，和你读到的不一样了"])
            return

    def _probes(self, near, start, end) -> list:
        """The moments of a stretch at which its picture may be another one."""
        from ..timeline.video_keyframes import MOTION
        moments = {start, max(start, end - 1)}
        for key in near:
            for row in (self.unread.get(key), self.rows.get(key)):
                if key[0] == "video" and row:
                    clip = row[1]
                    keys = [point[0] for lane in ((clip.effects or {}).get(MOTION) or {}).values() for point in lane or ()]
                    moments |= {clip.timeline_in_ms, clip.timeline_out_ms, *(
                        round(clip.timeline_in_ms + (at - clip.source_in_ms) / clip.playback_rate) for at in keys)}
        moments = sorted(ms for ms in moments if start <= ms <= max(start, end - 1))
        step = math.ceil(len(moments) / MOST_PROBES)
        return [*moments[::step], moments[-1]]


def _belongs(key, row) -> bool:
    """A sound that is part of a picture."""
    return key[0] == "audio" and bool(row[1].linked_video_clip_id)


def _short(text) -> str:
    text = " ".join(str(text or "").split())
    return text[:20] + "…" * (len(text) > 20)


def _fields(kind, row) -> dict:
    from ..projects.studio_project import borrowed_record
    from ..timeline.edit_ledger import fields
    return fields(kind, {"track": row[0], "clip": borrowed_record(row[1])})


def _moved(key, row, by):
    if key[0] == "cue":
        return row[0] + by, row[1] + by, row[2]
    clip = copy.copy(row[1])
    clip.timeline_in_ms, clip.timeline_out_ms = clip.timeline_in_ms + by, clip.timeline_out_ms + by
    return row[0], clip


def _only_moved(key, old, now) -> int:
    """By how much a thing moved when nothing else of it changed, else 0."""
    (first, last), (start, end) = _times(key, old), _times(key, now)
    by = start - first
    if end - last != by:
        return 0
    if key[0] == "cue":
        return by if old[2] == now[2] else 0
    return by if old[0] == now[0] and old[1].source_in_ms == now[1].source_in_ms and _alike(old[1], now[1]) else 0


def _begun(kind, clip, wholes):
    """What the AI takes a clip for that it has just been told of: the piece of the one it knew that this was razored from,
    else one nobody has done anything to."""
    whole = next((was for sort, was in wholes if sort == kind and was.asset_id == clip.asset_id
                  and was.source_in_ms <= clip.source_in_ms and clip.source_out_ms <= was.source_out_ms), None)
    return type(clip)(clip.id, clip.asset_id) if whole is None else whole


def _merged(old, before, after):
    """``old`` with what became of ``before`` in ``after``: values, keys and list entries one by one, so that a zoom of the
    AI's joins the lanes it knows without the one the user put on them."""
    if before == after:
        return old
    if old == before:
        return after
    kind = type(after if old is GONE else old)
    old, before, after = (kind() if value is GONE and kind in (dict, list) else value for value in (old, before, after))
    if kind not in (dict, list) or not all(isinstance(value, kind) for value in (before, after)):
        return after
    if kind is dict:
        merged = {key: _merged(*(value.get(key, GONE) for value in (old, before, after))) for key in {**old, **after}}
        return {key: value for key, value in merged.items() if value is not GONE}
    merged = [item for item in old if item in after or item not in before] + [
        item for item in after if item not in before and item not in old]
    keyed = all(isinstance(item, list) and item and isinstance(item[0], (int, float)) for item in merged)
    return sorted(merged, key=lambda item: item[0]) if keyed else merged


def _carried(key, old, before, after):
    """The row the AI knows after a write of its own turned ``before`` into ``after``: moved by as much, and with the
    values it gave where the user had changed nothing."""
    if key[0] in ("cue", "track"):
        times = 2 if key[0] == "cue" else 0
        return tuple(was + new - now if place < times else new if was == now else was
                     for place, (was, now, new) in enumerate(zip(old, before, after)))
    clip = copy.copy(old[1])
    for name, new in vars(after[1]).items():
        was, now = getattr(clip, name), getattr(before[1], name)
        if name in TIMES:
            setattr(clip, name, was + new - now)
        elif name == "transform":
            clip.transform = copy.copy(was)
            vars(clip.transform).update(_merged(vars(was), vars(now), vars(new)))
        else:
            setattr(clip, name, _merged(was, now, new))
    return after[0] if old[0] == before[0] else old[0], clip


def _now(was, film, spans, ms):
    """Where the moment the AI knew at a time is now; None when it is not on the timeline, or a picture that stands still."""
    from ..timeline.edit_ledger import from_source
    (clip, asset, (spoken, *numbers)) = was
    places = [from_source(spans, spoken)]
    if clip is not None and numbers[0] is not None and spoken is None:
        places = [piece.timeline_in_ms + (numbers[0] - piece.source_in_ms) / piece.playback_rate for track in film.video_tracks
                  for piece in track.clips if piece.asset_id == asset and piece.source_in_ms <= numbers[0] < piece.source_out_ms]
    return min((round(at) for at in places if at is not None), key=lambda at: abs(at - ms), default=None)


# ---------------------------------------------------------------- the book

class RevisionBook:
    def __init__(self, limit=16):
        self.limit, self.entries, self.rows = limit, OrderedDict(), {}

    def look(self, project) -> dict:
        """The film now. Quick when little changed since the last look."""
        self.rows = rows_of(project, self.rows)
        return self.rows

    def known(self, project_id, revision) -> Seen | None:
        return self.entries.get((project_id, revision)) if type(revision) is int else None

    def enter(self, seen) -> Seen:
        self.entries[seen.project_id, seen.revision] = seen
        while len(self.entries) > self.limit:
            self.entries.popitem(last=False)
        return seen

    def _newest(self, project_id):
        return next((seen for seen in reversed(self.entries.values()) if seen.project_id == project_id), None)

    def read(self, project, revision) -> Seen:
        """An answer gives the AI ``revision``. That alone shows it nothing: call ``shown`` and ``listed`` for the rest."""
        if (seen := self.known(project.project_id, revision)) is None:
            rows, last = self.look(project), self._newest(project.project_id)
            seen = Seen(project.project_id, revision, last.rows, last.unread) if last else Seen(project.project_id, revision, rows)
            seen.catch_up(rows)
            self.enter(seen)
        return seen

    def wrote(self, project, old, new, before) -> None:
        """A call of the AI's with revision ``old`` made ``new`` out of ``before`` (``look`` just before it)."""
        from ..timeline.edit_ledger import from_source, recording_spans, to_source
        after, project_id = self.look(project), project.project_id
        seen = self.known(project_id, old) or self._newest(project_id) or Seen(project_id, new, before)
        films = [_film(project, rows) for rows in (before, after)]
        spans = [recording_spans(film) for film in films]
        moved = not _runs_alike(*map(_run, films)) or any(
            key[0] == "cue" and key in after and after[key][:2] != row[:2] for key, row in before.items())

        def now(ms):
            source = to_source(spans[0], ms) if moved else None
            return ms if source is None else from_source(spans[1], source)
        for known in {id(item): item for item in (seen, *self.entries.values()) if item.project_id == project_id}.values():
            known.catch_up(before)
            known.mine(after, now)
            known.at = new
        if moved:               # the times it read are no longer those of the film: it must use the ones it got with this
            for key in [key for key in self.entries if key[0] == project_id]:
                del self.entries[key]
        self.enter(Seen(project_id, new, after, seen.unread))
