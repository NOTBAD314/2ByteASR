"""How long a single picture is when it is first put on the timeline: one rule for every way in.

2026-12-23 (user): 「抠为静态图片」 laid the picture down for one frame, which could hardly be seen or
taken hold of, while a dropped PNG got five seconds and a library sticker three. Every way in now asks
here: cut-outs, freeze frames on a track above, dropped, pasted and library pictures, those an AI places.
The length is 「设置 → Studio 与维护 → 静态图片默认时长」, three seconds until it is changed.

It is the length of the *clip*. A picture file keeps its nominal ``STILL_IMAGE_DURATION_MS`` in the pool
(``is_one_picture`` knows it by that) and a freeze frame its hour; neither limits the clip, which is pulled
out as far as wanted at both ends (``held_pictures``). Deliberate lengths of their own: Premiere's two
seconds of 「插入定格」, a hold 「直到片段结束」, a range marked in the source monitor, a length an AI names.
"""
from __future__ import annotations

import json
import math

DEFAULT_STILL_MS = 3_000
SHORTEST_STILL_MS, LONGEST_STILL_MS = 100, 3_600_000
SETTING = 'still_duration_seconds'          # in studio_preferences
_seen = (None, DEFAULT_STILL_MS)            # (the settings file as last read, its answer): a drag asks at every move


def usable_ms(seconds) -> int:
    """A stored or typed number of seconds as a length; the default when it is not one."""
    try:
        value = float(seconds)
    except (TypeError, ValueError):
        return DEFAULT_STILL_MS
    if isinstance(seconds, bool) or not math.isfinite(value) or value <= 0:
        return DEFAULT_STILL_MS
    return max(SHORTEST_STILL_MS, min(LONGEST_STILL_MS, round(value * 1000)))


def default_still_ms() -> int:
    global _seen
    from ..projects.studio_project import studio_settings_path
    path = studio_settings_path()
    try:
        stat = path.stat()
    except OSError:
        return DEFAULT_STILL_MS
    stamp = str(path), stat.st_mtime_ns, stat.st_size
    if _seen[0] != stamp:
        try:
            payload = json.loads(path.read_text(encoding='utf-8'))
            _seen = stamp, usable_ms((payload.get('studio_preferences') or {}).get(SETTING, DEFAULT_STILL_MS / 1000))
        except (OSError, ValueError, AttributeError):
            return DEFAULT_STILL_MS
    return _seen[1]


def placed_file_ms(path, duration_ms, fps=None) -> int:
    """The length a file gets on the timeline: the default for one picture, its own for a film, GIF or sound."""
    from ..media.animated_gif import is_one_picture
    return default_still_ms() if is_one_picture(path, duration_ms, fps) else int(duration_ms or 0)


def one_picture(asset) -> bool:
    """A picture file with one frame, or the picture of a freeze frame or cut-out. Not a layer the program
    draws (text, shapes, colour): those are made with a length of their own."""
    from ..media.animated_gif import is_one_picture
    metadata = asset.video_metadata or {}
    if generator := metadata.get('generator'):
        return generator.get('kind') == 'freeze'
    return is_one_picture(asset.canonical_source, asset.duration_ms, metadata.get('fps'))


def placed_ms(asset) -> int:
    """The length an asset of the pool gets when it is put on the timeline without a range."""
    return default_still_ms() if one_picture(asset) else int(asset.duration_ms or 0)


# ---------------------------------------------------------------- longer, by a command

def room(track, clip) -> tuple:
    """(the end of what is before the clip on its lane, the start of what is after it or None)."""
    others = [other for other in track.clips if other.id != clip.id]
    return (max((other.timeline_out_ms for other in others if other.timeline_out_ms <= clip.timeline_in_ms), default=0),
            min((other.timeline_in_ms for other in others if other.timeline_in_ms >= clip.timeline_out_ms), default=None))


def reaching(clip, at_ms) -> tuple | None:
    """The clip's span once it reaches ``at_ms``, by its end or by its start; None when it is there already."""
    at = max(0, int(at_ms))
    if at > clip.timeline_out_ms:
        return clip.timeline_in_ms, at
    if at < clip.timeline_in_ms:
        return at, clip.timeline_out_ms
    return None


def next_stop(project, track, clip) -> int | None:
    """Where 「延长到下一个片段」 ends: the next clip on the lane, else the next cut in the lanes under it (a
    picture laid over the film is most often alone on its lane, and then the film's next cut is meant)."""
    _before, after = room(track, clip)
    if after is not None:
        return after if after > clip.timeline_out_ms else None
    cuts = {time for lane in project.video_tracks if lane.id != track.id and lane.z_index < track.z_index
            for other in lane.clips for time in (other.timeline_in_ms, other.timeline_out_ms)}
    return min((time for time in cuts if time > clip.timeline_out_ms), default=None)
