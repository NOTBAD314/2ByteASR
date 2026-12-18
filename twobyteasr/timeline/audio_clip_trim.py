"""The length of a sound clip on its own lane (2026-12-17).

User, 12-17: a sound could not be made longer or shorter with the mouse, and Q / W with a sound
selected cut the video track with a ripple instead. Sound that follows a picture (a linked A / V
pair, an extra stream of a video) is still trimmed with its picture, as one thing; every other
sound clip is trimmed here: only its own edge moves, nothing on another lane does.
"""
from __future__ import annotations

from .studio_clip_edit import (_check_collisions, _finalize_edit, _snapshot, _split_preserves_captions, _trim,
                               _working_copy, media_edit_limit, trim_bounds)
from .studio_media_pool import asset_by_id


def find(project, clip_id):
    """(track, clip) of a sound clip, or (None, None)."""
    return next(((track, clip) for track in project.audio_tracks for clip in track.clips if clip.id == clip_id),
                (None, None))


def owner(project, clip_id):
    """(video track, video clip) this sound follows, or None when it stands alone."""
    track, clip = find(project, clip_id)
    if clip is None or not clip.linked_video_clip_id:
        return None
    linked = {group.id for group in project.av_track_groups if group.linked}
    if clip.link_group_id not in linked and track.stream_ordinal < 0:
        return None
    return next(((lane, picture) for lane in project.video_tracks for picture in lane.clips
                 if picture.id == clip.linked_video_clip_id), None)


def room(project, track, clip):
    """(earliest start, latest end): its material, and the clips beside it on the lane."""
    asset = asset_by_id(project, clip.asset_id)
    low, high = trim_bounds(clip, media_edit_limit(asset), asset)
    for other in track.clips:
        if other.id == clip.id:
            continue
        if other.timeline_out_ms <= clip.timeline_in_ms:
            low = max(low, other.timeline_out_ms)
        elif other.timeline_in_ms >= clip.timeline_out_ms:
            high = min(high, other.timeline_in_ms)
    return low, high


def _cut(project, tracks, edits):
    """Give the clips in ``tracks`` (a working copy) their new ends: {clip id: (start, end)}."""
    for track in tracks:
        touched = [clip for clip in track.clips if clip.id in edits]
        if not touched:
            continue
        before = next(lane for lane in project.audio_tracks if lane.id == track.id)
        if before.locked:
            raise ValueError(f'{before.name or before.id} 音轨已锁定，请先解锁')
        for clip in touched:
            _trim(clip, *edits[clip.id], asset_by_id(project, clip.asset_id))
        track.clips.sort(key=lambda clip: (clip.timeline_in_ms, clip.id))
        _check_collisions(before, track)


def trim_command(project, edits, *, page=None):
    """One undo step for {clip id: (start, end)}; raises ValueError when an edge cannot go there."""
    if not edits or any(find(project, key)[1] is None for key in edits):
        raise ValueError('目标片段已不存在，请重新选择')
    if any(owner(project, key) for key in edits):
        raise ValueError('这段声音跟画面链接在一起，请调整画面的长度，或先解除链接')
    working = _working_copy(project, independent=False, preserve_captions=_split_preserves_captions(project))
    _cut(project, working.audio_tracks, edits)
    return _finalize_edit(project, working, '调整音频片段长度', page=page)


def preview(project, drag):
    """What the lanes look like during a drag (nothing is published): videos, audios, groups, sequence."""
    videos, audios, groups, sequence = _snapshot(project)
    _cut(project, audios, {drag['clip_id']: (drag['preview_in'], drag['preview_out'])})
    return videos, audios, groups, sequence


def to_playhead(project, clip_ids, edge, point):
    """({clip id: (start, end)}, note): the clips' start ('start') or end moved to ``point``.

    Longer as well as shorter, as Q / W do with a caption. With several clips chosen only the ones
    under the playhead change. ``note`` says why an edge stopped before the playhead."""
    point = int(point)
    rows = [(track, clip) for track, clip in (find(project, key) for key in clip_ids) if clip is not None]
    if len(rows) > 1:
        rows = [row for row in rows if row[1].timeline_in_ms < point < row[1].timeline_out_ms]
        if not rows:
            raise ValueError('播放头不在所选音频片段上')
    edits, note = {}, ''
    for track, clip in rows:
        low, high = room(project, track, clip)
        if edge == 'start':
            start, end = max(low, point), clip.timeline_out_ms
            stopped = start > point
        else:
            start, end = clip.timeline_in_ms, min(high, point)
            stopped = end < point
        if end <= start:
            raise ValueError('播放头在片段的另一头之外，这样会没有声音留下')
        if stopped:
            note = '已到素材尽头或相邻片段，不能再长'
        if (start, end) != (clip.timeline_in_ms, clip.timeline_out_ms):
            edits[clip.id] = start, end
    return edits, note
