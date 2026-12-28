"""The further sounds of a file (game and microphone, say) when its clip goes to another video track.

Each further sound has a lane under every video track its file is on (``studio_project._sync_stream_lanes``). The
file notes in ``audio_metadata["stream_lanes_for"]`` which video tracks were given theirs, so that a lane the user
deletes does not come back.
"""
from __future__ import annotations

import copy

from . import nest_sound
from ..media.audio_streams import asset_streams
from ..projects.studio_project import stream_lane_tracks

NOTES = "stream_lanes_for"


def _noted(asset):
    return (asset.audio_metadata or {}).get(NOTES)


def _notes(asset):
    noted = _noted(asset)
    return list(noted) if isinstance(noted, (list, tuple)) else []


def own_notes(asset):
    """``asset`` itself, or for a file with several sounds a copy whose notes can change without changing the project."""
    if len(asset_streams(asset)) < 2 and not _notes(asset):
        return asset
    asset = copy.copy(asset)
    asset.audio_metadata = dict(asset.audio_metadata)
    return asset


def changed_notes(project, after):
    """``{asset_id: (notes before, notes after)}`` of an edit, as they stand in the file; None where there are none."""
    before = {asset.asset_id: _noted(asset) for asset in project.media_pool}
    return {asset.asset_id: (copy.copy(before[asset.asset_id]), copy.copy(noted)) for asset in after.media_pool
            if asset.asset_id in before and (noted := _noted(asset)) != before[asset.asset_id]}


def put_notes(project, changed, forward):
    for asset in project.media_pool:
        if asset.asset_id in changed:
            noted = changed[asset.asset_id][forward]
            asset.audio_metadata = {**asset.audio_metadata, NOTES: copy.copy(noted)}
            if noted is None:
                del asset.audio_metadata[NOTES]


def take_along(working, source_id, target_id, clip_ids):
    """The further sounds of these clips go with them to ``target_id``, each with its own volume and switches.

    A lane made for that is like the one they come from: what was heard is heard there, what was silent stays silent.
    A sound whose lane the user has deleted does not come back."""
    lanes = {lane.stream_ordinal: lane for lane in stream_lane_tracks(working, target_id)}
    for lane in stream_lane_tracks(working, source_id):
        going = [clip for clip in lane.clips if clip.linked_video_clip_id in clip_ids]
        if not going:
            continue
        target = lanes.get(lane.stream_ordinal)
        if target is None:
            target = lanes[lane.stream_ordinal] = nest_sound.lane_like(working, lane)
            target.linked_video_track_id = target_id
            beside = [track for track in working.audio_tracks if track.linked_video_track_id == target_id]
            working.audio_tracks.insert(working.audio_tracks.index(beside[-1]) + 1 if beside else len(working.audio_tracks), target)
        lane.clips = [clip for clip in lane.clips if clip not in going]
        target.clips.extend(going)
    moved = {clip.asset_id for track in working.video_tracks if track.id == target_id for clip in track.clips if clip.id in clip_ids}
    for asset in working.media_pool:
        notes = _notes(asset)
        if asset.asset_id in moved and source_id in notes and target_id not in notes:
            asset.audio_metadata[NOTES] = [*notes, target_id]
