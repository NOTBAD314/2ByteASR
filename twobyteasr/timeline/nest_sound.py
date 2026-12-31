"""The sound of a nest goes where its picture goes (user decision, 2026-12-27).

Clips put into a nest leave their sound on the main timeline, as clips of its own (``nested_sequences``). Which of
those belong to a nest is read from the timeline each time and written down nowhere: the sound plays the same moment
of the same file as a picture inside the nest, and most of it lies under that picture. So the project file is what it
was, a nest made by an older version has its sound too, and a sound the user has moved out of step is on its own.
"""
from __future__ import annotations

import copy
from bisect import bisect_left
from collections import defaultdict
from fractions import Fraction
from functools import lru_cache
from types import SimpleNamespace

from .nested_sequences import nest_id, record_of, records

IN_STEP_MS = 5      # cuts round to whole milliseconds; a nudge by hand is a frame


# ---------------------------------------------------------------- putting clips into a nest

def _shared(project, clip_ids):
    """``(lane, sounds of these clips, whether it has other sounds)`` of the lanes with the further sounds of a file."""
    for lane in project.audio_tracks:
        going = [sound for sound in lane.clips if sound.linked_video_clip_id in clip_ids] if lane.stream_ordinal >= 0 else ()
        if going:
            yield lane, going, len(going) < len(lane.clips)


def _locked_lanes(project, ids):
    return [lane for lane in project.audio_tracks if lane.locked
            and any(sound.linked_video_clip_id in ids for sound in lane.clips)]


def _locked_mix(project, ids):
    """Actual audible ranges, clips, pitch, stream, gain and envelopes on protected lanes."""
    from ..playback.audio_graph import capture_audio_graph
    layers = capture_audio_graph(project)["segments"]
    fields = ("audio_clip_id", "asset_id", "source_path", "stream_index", "stream_start_ms",
              "timeline_in_ms", "timeline_out_ms", "source_in_ms", "source_out_ms",
              "playback_rate", "gain_db", "project_gain_db", "audio_envelopes", "effects")
    rows = [tuple(item.get(k) for k in fields) for item in layers if item["audio_clip_id"] in ids]
    return sorted(rows, key=lambda item: (item[0], item[5], item[6]))


def verify_locked(original, working, pictures):
    """A whole lane can lose only its link to removed pictures. Reject even a silent change."""
    lanes = _locked_lanes(original, pictures)
    if not lanes:
        return
    expected = copy.deepcopy(lanes)
    sound_ids = set()
    for lane in expected:
        if lane.stream_ordinal >= 0:
            lane.stream_ordinal, lane.linked_video_track_id = -1, ""
        for sound in lane.clips:
            sound_ids.add(sound.id)
            sound.linked_video_clip_id = sound.link_group_id = ""
    protected = {lane.id for lane in expected}
    kept = [lane for lane in working.audio_tracks if lane.id in protected]
    if kept != expected or _locked_mix(original, sound_ids) != _locked_mix(working, sound_ids):
        raise ValueError("嵌套会改变已锁定音轨的内容或声音，请先解锁")


def _known_locked_source(asset, sound):
    """The automatic first stream is not proof of a locked clip's source.

    Before a linked picture moves into a nest, require an unambiguous
    stream mapping. The mixer can fall back to stream zero for playback
    and omits offline files, so comparing two mix plans alone is insufficient.
    """
    from ..media.audio_streams import asset_streams

    if asset is None or asset.offline or (asset.audio_metadata or {}).get("has_audio") is False:
        return False
    streams = asset_streams(asset)
    matches = [row for row in streams if row["ordinal"] == sound.stream_index]
    if len(matches) != 1 or not matches[0]["decodable"]:
        return False
    return sum(row["index"] == matches[0]["index"] for row in streams) == 1


def cannot_stay(project, clip_ids):
    """'' when the sounds of these clips can stay on the timeline without their pictures, else why not."""
    clip_ids = {str(identity) for identity in clip_ids}
    locked = _locked_lanes(project, clip_ids)
    if not locked:
        return ""
    assets = {asset.asset_id: asset for asset in project.media_pool}
    pictures = {clip.id: clip for track in project.video_tracks for clip in track.clips if clip.id in clip_ids}
    for lane in locked:
        if any(clip.linked_video_clip_id not in clip_ids for clip in lane.clips):
            return f"声音轨 {lane.name} 已锁定，上面还有其他片段的声音；请先解锁再嵌套"
        for sound in lane.clips:
            picture = pictures.get(sound.linked_video_clip_id)
            if (picture is None or picture.asset_id != sound.asset_id
                    or not _known_locked_source(assets.get(sound.asset_id), sound)):
                return f"声音轨 {lane.name} 已锁定，无法确认关联的原始音频流。请先核对素材或手动解锁"
    return ""


def stay(working, clip_ids):
    """Every sound of these clips becomes a clip of its own where it is, before the pictures leave the timeline.

    The first sound of a file is on the lane of its video track, any further one on a lane that repeats what is on
    that video track. Such a lane becomes an ordinary one; if other clips have sound on it as well, the sounds that
    stay without a picture get a lane like it. ``ValueError`` when that lane is locked."""
    from .studio_media_pool import linked_audio_clip, release_sound
    if reason := cannot_stay(working, clip_ids):
        raise ValueError(reason)
    further = defaultdict(list)
    for lane, going, others in list(_shared(working, clip_ids)):
        for sound in going:
            further[sound.linked_video_clip_id].append(sound)
        if others:
            _part_lane(working, lane, going)
        else:
            lane.stream_ordinal, lane.linked_video_track_id = -1, ""
    fixed = {c.id for lane in _locked_lanes(working, clip_ids) for c in lane.clips}
    muted = {sound.id: lane.muted for lane in working.audio_tracks for sound in lane.clips}
    for track in working.video_tracks:
        leaving = [clip for clip in track.clips if clip.id in clip_ids]
        for clip in leaving:
            first = linked_audio_clip(working, track.id, clip.id)
            heard = track.enabled and clip.enabled and (clip.audio_enabled or first is None)
            for sound in (*([first] if first else ()), *further[clip.id]):
                # What was silent stays silent. The mute of the video track is one of its first sound only.
                sound.enabled = bool(sound.enabled and heard and not (sound is first and track.muted and not muted[sound.id]))
                # Independent audio must keep the exact pitch it was playing.
                from ..playback.clip_pitch import KEY as pitch_key
                if pitch_key in clip.effects:
                    sound.effects[pitch_key] = copy.deepcopy(clip.effects[pitch_key])
                else:
                    sound.effects.pop(pitch_key, None)
                if sound.id in fixed:
                    # Keep IDs and transition references. Do not free the
                    # lane for editing or stamp an unlocked copy over it.
                    sound.linked_video_clip_id = sound.link_group_id = ""
                else:
                    release_sound(working, sound)
                clip.audio_enabled = False
        # A file that is put on this track again is new there: it gets the lanes for its further sounds once more.
        gone = {clip.asset_id for clip in leaving} - {clip.asset_id for clip in track.clips if clip.id not in clip_ids}
        for asset in working.media_pool:
            made = (asset.audio_metadata or {}).get("stream_lanes_for")
            if made and track.id in made and asset.asset_id in gone:
                asset.audio_metadata = {**asset.audio_metadata, "stream_lanes_for": [key for key in made if key != track.id]}


def _settings(project, lane):
    """What makes this lane sound the way it does, apart from its clips."""
    from .audio_keyframes import KEY as CURVES
    state = project.studio_state
    return (lane.enabled, lane.muted, lane.soloed, lane.id in (state.get("audio_solo_track_ids") or ()),
            (state.get("audio_track_gain_db") or {}).get(lane.id), (state.get(CURVES) or {}).get(lane.id))


def lane_like(working, lane):
    """An empty lane that sounds like this one: switches, solo and volume. The caller puts it in its place."""
    from ..projects.studio_project import _next_audio_track_id
    state, new = working.studio_state, copy.copy(lane)
    new.id = _next_audio_track_id(working)
    new.name = new.id if lane.name == lane.id else lane.name
    new.clips = []
    if lane.id in (state.get("audio_solo_track_ids") or ()):
        state["audio_solo_track_ids"] = [*state["audio_solo_track_ids"], new.id]
    if lane.id in (state.get("audio_track_gain_db") or {}):
        state["audio_track_gain_db"] = {**state["audio_track_gain_db"], new.id: state["audio_track_gain_db"][lane.id]}
    return new


def _part_lane(working, lane, going):
    """Take these sounds off a lane onto an ordinary one that sounds the same: one made this way before, or a new one."""
    from .audio_keyframes import KEY as CURVES
    from .studio_transitions import part_sounds
    state, names = working.studio_state, {sound.id for sound in going}
    replaced = [row for row in state.get("audio_stem_replacements") or () if row["source"] == lane.id
                and any(row["start"] < sound.timeline_out_ms and sound.timeline_in_ms < row["end"] for sound in going)]
    owned = {group.audio_track_id for group in working.av_track_groups}
    playing = {(sound.asset_id, sound.stream_index) for sound in going}
    target = None if replaced else next((other for other in working.audio_tracks if other.clips and not other.locked
        and other.stream_ordinal < 0 and other.id not in owned and _settings(working, other) == _settings(working, lane)
        and {(clip.asset_id, clip.stream_index) for clip in other.clips} <= playing
        and not any(clip.linked_video_clip_id or clip.timeline_in_ms < sound.timeline_out_ms
                    and sound.timeline_in_ms < clip.timeline_out_ms for clip in other.clips for sound in going)), None)
    if target is None:
        target = lane_like(working, lane)
        target.stream_ordinal, target.linked_video_track_id = -1, ""
        working.audio_tracks.insert(working.audio_tracks.index(lane) + 1, target)
        if lane.id in (state.get(CURVES) or {}):
            state[CURVES] = {**state[CURVES], target.id: copy.deepcopy(state[CURVES][lane.id])}
        if replaced:
            state["audio_stem_replacements"] = [*state["audio_stem_replacements"],
                                                *({**copy.deepcopy(row), "source": target.id} for row in replaced)]
    lane.clips = [clip for clip in lane.clips if clip.id not in names]
    target.clips = sorted([*target.clips, *going], key=lambda clip: (clip.timeline_in_ms, clip.id))
    part_sounds(working, lane.id, target.id, names)


# ---------------------------------------------------------------- editing with a nest


@lru_cache(maxsize=256)
def _exact(rate):
    return Fraction(str(rate))


def _rate(clip):
    return _exact(clip.playback_rate or 1.0)


def _pictures(project, clip, speed=Fraction(1), offset=Fraction(0), inside=()):
    """``(asset_id, speed, offset, start, end)`` of each picture in this nest and in the nests within it.

    The picture shows ``speed * t + offset`` of its file at the time ``t`` of the main timeline, from ``start`` to
    ``end`` if nothing is trimmed off the nest."""
    record = record_of(project, nest_id(clip.effects))
    if record is None or record['id'] in inside:
        return
    rate = _rate(clip)
    speed, offset = rate * speed, clip.source_in_ms + rate * (offset - clip.timeline_in_ms)
    for track in record.get('video_tracks') or ():
        for row in track.get('clips') or ():
            inner = SimpleNamespace(**row)
            if nest_id(inner.effects):
                yield from _pictures(project, inner, speed, offset, (*inside, record['id']))
                continue
            rate = _rate(inner)
            yield (inner.asset_id, rate * speed, inner.source_in_ms + rate * (offset - inner.timeline_in_ms),
                   (inner.timeline_in_ms - offset) / speed, (inner.timeline_out_ms - offset) / speed)


def _under(sound, start, end):
    return min(sound.timeline_out_ms, end) - max(sound.timeline_in_ms, start)


class _Played:
    """The pictures that play one file at one speed, found by the time at which they are shown."""

    def __init__(self, rows):
        self.rows = sorted(((float(start), float(end), float(offset), host) for host, offset, start, end in rows),
                           key=lambda row: row[:3])
        self.starts = [row[0] for row in self.rows]
        self.longest = max(end - start for start, end, _offset, _host in self.rows)

    def over(self, sound, rate):
        """The nest clips with a picture that most of this sound lies under, in step with it."""
        offset, half = sound.source_in_ms - float(rate * sound.timeline_in_ms), (sound.timeline_out_ms - sound.timeline_in_ms)/2
        first, limit = bisect_left(self.starts, sound.timeline_in_ms - self.longest), IN_STEP_MS*float(rate) + 1e-6
        return [host for start, end, other, host in self.rows[first:bisect_left(self.starts, sound.timeline_out_ms)]
                if abs(offset - other) <= limit and _under(sound, start, end) > half]


def owners(project):
    """``{sound clip id: ids of the nest clips it belongs to}``: more than one if a nest was cut and its sound was not."""
    if not records(project):
        return {}
    pictures = defaultdict(list)
    for track in project.video_tracks:
        for clip in track.clips:
            for asset_id, speed, *play in _pictures(project, clip):
                pictures[asset_id, speed].append((clip, *play))
    pictures = {key: _Played(rows) for key, rows in pictures.items()}
    linked = {group.id for group in project.av_track_groups if group.linked}
    found = {}
    for lane in project.audio_tracks:
        if lane.stream_ordinal >= 0:
            continue
        for sound in lane.clips:
            if sound.linked_video_clip_id and sound.link_group_id in linked:
                continue
            played = pictures.get((sound.asset_id, _rate(sound)))
            hosts = played.over(sound, _rate(sound)) if played else ()
            shown = [host for host in hosts if _under(sound, host.timeline_in_ms, host.timeline_out_ms) > 0]
            if hosts:
                found[sound.id] = {host.id for host in shown or hosts}
    return found


def going_with(project, clip_ids):
    """The sounds, not on a locked track, whose nest is moved whole when these video clips move."""
    if not records(project):
        return set()
    clip_ids = set(clip_ids)
    free = {sound.id for lane in project.audio_tracks if not lane.locked for sound in lane.clips}
    return {sound_id for sound_id, hosts in owners(project).items() if hosts <= clip_ids and sound_id in free}


def shift(working, sound_ids, delta):
    """Move these sounds. What would start before the beginning of the timeline loses that part of its head."""
    for lane in working.audio_tracks if sound_ids else ():
        for sound in lane.clips:
            if sound.id not in sound_ids or sound.timeline_out_ms + delta <= 0:
                continue
            sound.timeline_in_ms += delta
            sound.timeline_out_ms += delta
            if sound.timeline_in_ms < 0:
                sound.source_in_ms -= round(sound.timeline_in_ms * _rate(sound))
                sound.timeline_in_ms = 0
        lane.clips.sort(key=lambda sound: (sound.timeline_in_ms, sound.id))


def cut_by(project, clip_ids, time_ms):
    """The sounds that have to be cut in two with these video clips, so that each piece of a nest keeps its own."""
    if not records(project):
        return set()
    clip_ids, belongs = set(clip_ids), owners(project)
    return {sound.id for lane in project.audio_tracks if not lane.locked for sound in lane.clips
            if sound.timeline_in_ms < time_ms < sound.timeline_out_ms and clip_ids & belongs.get(sound.id, set())}
