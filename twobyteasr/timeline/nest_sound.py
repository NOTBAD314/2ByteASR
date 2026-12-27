"""The sound of a nest goes where its picture goes (user decision, 2026-12-27).

Clips put into a nest leave their sound on the main timeline, as clips of its own (``nested_sequences``). Which of
those belong to a nest is read from the timeline each time and written down nowhere: the sound plays the same moment
of the same file as a picture inside the nest, and most of it lies under that picture. So the project file is what it
was, a nest made by an older version has its sound too, and a sound the user has moved out of step is on its own.
"""
from __future__ import annotations

from bisect import bisect_left
from collections import defaultdict
from fractions import Fraction
from functools import lru_cache
from types import SimpleNamespace

from .nested_sequences import nest_id, record_of, records

IN_STEP_MS = 5      # cuts round to whole milliseconds; a nudge by hand is a frame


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
