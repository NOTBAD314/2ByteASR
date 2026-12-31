"""What the user means by 「这里」 and 「这个」, in the numbers the editing tools take (2026-12-23).

``get_status`` and 兔白's chat both read it, so whichever AI is asked means the same moment and the same clip.
"""
from __future__ import annotations

MOST_CLIPS = 5


def _row(track, clip, assets) -> dict:
    from ..timeline.cut_compile import clip_name
    return dict(clip_id=clip.id, name=clip_name(clip, assets.get(clip.asset_id))[:40], track_id=track.id, track=track.name)


def where(page, project) -> dict:
    """The playhead in seconds and the selected pictures; ``selected_total`` counts those left out as well."""
    from .production_layers import _seconds
    timeline = getattr(page, "timeline", None)
    chosen = {*getattr(timeline, "selected_segment_ids", ()), getattr(timeline, "selected_video_clip_id", "")}
    assets = {asset.asset_id: asset for asset in project.media_pool}
    rows = [dict(_row(track, clip, assets), start_s=_seconds(clip.timeline_in_ms), end_s=_seconds(clip.timeline_out_ms))
            for track in project.video_tracks for clip in track.clips if clip.id in chosen]
    return dict(playhead_s=_seconds(getattr(timeline, "playhead_ms", 0)), selected_clips=rows[:MOST_CLIPS], selected_total=len(rows))


def _shot(project, ms, clip_id=""):
    """The picture ``camera_move`` takes at this time, and what it rests at. Raises ``BridgeError`` when nothing can be moved."""
    from ..timeline import edit_ledger
    from .production_layers import _Run
    run = _Run(project, ms)
    shot = run._shot(clip_id, ms)
    run._rest(shot, edit_ledger.read(project), ms)
    return shot


def aimed(project, ms, x, y):
    """A point of the frame as it is seen at this time (0–1), as ``camera_move`` takes it: where it is without any camera
    move. None where that is the same point, or where nothing can be moved."""
    from ..timeline.layer_placement import inverse, point
    from .mcp_bridge import BridgeError
    try:
        shot = _shot(project, ms)
        there = point(shot.matrix(ms, shot.resting(ms)), *point(inverse(shot.matrix(ms, shot.pose(ms))), x * shot.aspect, y))
    except (BridgeError, ValueError):
        return None
    found = round(there[0] / shot.aspect, 3), round(there[1], 3)
    return None if abs(found[0] - x) < .01 and abs(found[1] - y) < .01 else found


def framing(project, ms, clip_id="") -> dict:
    """The picture ``camera_move`` takes at this time, without a cut from start_s to end_s, and how it is framed: zoom
    (1 = its normal framing) and x, y, the point it was pushed into so far, else the middle of what is seen of it.

    Raises ``BridgeError`` with the reason when there is nothing to move."""
    from ..timeline.layer_placement import point
    from .production_effects import COVERS
    from .production_layers import _seconds
    shot = _shot(project, ms, clip_id)
    left, top, right, bottom = shot.seen
    pose, rest = shot.pose(ms), shot.resting(ms)
    zoom = pose["scale_x"] / rest["scale_x"]
    now, normal = (point(shot.matrix(ms, at), (left + right) / 2, (top + bottom) / 2) for at in (pose, rest))
    if abs(zoom - 1) < .01:
        spot = (shot.aspect / 2, .5) if shot.share(ms) >= COVERS else normal
    else:                                                   # the one point that is where it was without the zoom
        spot = [(here - zoom * there) / (1 - zoom) for here, there in zip(now, normal)]
    x, y = (round(min(1., max(0., value)), 2) for value in (spot[0] / shot.aspect, spot[1]))
    return dict(_row(shot.track, shot.clip, {asset.asset_id: asset for asset in project.media_pool}),
                start_s=_seconds(shot.start_ms), end_s=_seconds(shot.stop_ms), zoom=round(zoom, 2), x=x, y=y)
