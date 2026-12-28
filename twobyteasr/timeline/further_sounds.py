"""The further sounds of a file (game and microphone, say) when its clip goes to another video track.

Each further sound has a lane under every video track its file is on (``studio_project._sync_stream_lanes``). The
file notes in ``audio_metadata["stream_lanes_for"]`` which video tracks were given theirs, so that a lane the user
deletes does not come back.
"""
from __future__ import annotations

import copy

from . import nest_sound
from ..projects.studio_project import stream_lane_tracks

NOTES = "stream_lanes_for"


def _notes(asset):
    return list((asset.audio_metadata or {}).get(NOTES) or ())


def own_notes(asset):
    """``asset`` itself, or for a file with several sounds a copy whose notes can change without changing the project."""
    if len((asset.audio_metadata or {}).get("streams") or ()) < 2:
        return asset
    asset = copy.copy(asset)
    asset.audio_metadata = dict(asset.audio_metadata)
    return asset


def changed_notes(project, after):
    """``{asset_id: (notes before, notes after)}`` of an edit."""
    before = {asset.asset_id: _notes(asset) for asset in project.media_pool}
    return {asset.asset_id: (before[asset.asset_id], notes) for asset in after.media_pool
            if asset.asset_id in before and (notes := _notes(asset)) != before[asset.asset_id]}


def put_notes(project, changed, forward):
    for asset in project.media_pool:
        if asset.asset_id in changed:
            asset.audio_metadata = {**asset.audio_metadata, NOTES: list(changed[asset.asset_id][forward])}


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
