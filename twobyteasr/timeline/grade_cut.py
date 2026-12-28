"""The keys of a colour grade count from the start of their clip, so a piece that starts later takes the curve on from there."""
from fractions import Fraction

GRADE = 'colorGradeV1'
KEY = 'cut_grades'                      # studio_state: {clip id: [ms cut off its start, the keys as they were before]}


def has_keys(clip) -> bool:
    grade = (clip.effects or {}).get(GRADE)
    return isinstance(grade, dict) and bool(grade.get('keyframes'))


def _read(keys):
    from ..playback.color_grading_engine import grade_spec
    return grade_spec({'keyframes': keys})['keyframes']


def _starting(keys, ms):
    """``keys`` for a clip that starts ``ms`` later than the one they were made for (earlier when negative)."""
    from ..playback.color_grading_engine import at_time
    now, rows = at_time({'keyframes': keys}, ms), {}
    for name, points in keys.items():
        rows[name] = [[stamp - ms, value] for stamp, value in points if stamp > ms]
        if len(rows[name]) < len(points):
            rows[name].insert(0, [0., now[name]])
    return rows


def carried(effects, ms):
    """``effects`` for a piece that starts ``ms`` later than the clip they belong to. The given ones are left alone."""
    try:
        return {**effects, GRADE: {**effects[GRADE], 'keyframes': _starting(_read(effects[GRADE]['keyframes']), ms)}}
    except (ValueError, TypeError, KeyError, AttributeError):
        return effects


def media_time(clip, source_ms):
    """How long ``source_ms`` of the clip's film last on the timeline."""
    time = Fraction(source_ms) / Fraction(clip.playback_rate or 1).limit_denominator(100_000)
    return int(time) if time.denominator == 1 else float(time)


def begin_later(project, clip, origin_id, ms):
    """``clip`` still has the grade of the clip ``origin_id`` and starts ``ms`` later: every picture keeps its colour.

    The keys before the cut are remembered next to the clip, for when the complete recording comes back.
    Keys that this version cannot read are left alone."""
    known = project.studio_state.get(KEY) or {}
    earlier = known.get(origin_id)
    if not has_keys(clip) or not ms and (earlier is None or origin_id == clip.id):
        return
    try:
        keys = _read(clip.effects[GRADE]['keyframes'])
        if earlier:
            cut, whole = earlier[0], _read(earlier[1])
            if _starting(whole, cut) == keys:           # nobody changed them since
                keys, ms = whole, cut + ms
        clip.effects[GRADE] = {**clip.effects[GRADE], 'keyframes': _starting(keys, ms)}
    except (ValueError, TypeError, KeyError, AttributeError):
        return
    known = {name: row for name, row in known.items() if name != clip.id}
    if ms > 0:
        known[clip.id] = [ms, keys]
    if known:
        project.studio_state[KEY] = known
    else:
        project.studio_state.pop(KEY, None)


def follow_sequence(project, before, lineage):
    """The clips of the main track were made anew from ``before``: give each the part of the grade it shows."""
    from .studio_media_pool import primary_video_track_id, track_by_id
    origins = {clip.id: clip for clip in before}
    for clip in track_by_id(project, primary_video_track_id(project)).clips:
        origin = next((origins[name] for name in (clip.id, *lineage.get(clip.id, ())) if name in origins), None)
        if origin is not None and origin.asset_id == clip.asset_id:
            begin_later(project, clip, origin.id, media_time(origin, clip.source_in_ms - origin.source_in_ms))
    if known := project.studio_state.get(KEY):
        here = {clip.id for track in project.video_tracks for clip in track.clips}
        project.studio_state[KEY] = {name: row for name, row in known.items() if name in here}
