"""Media-pool and multi-video-track operations for Subtitle Studio projects."""

from __future__ import annotations

import hashlib
import uuid
from pathlib import Path
from typing import Any, Mapping

from ..projects.studio_project import (
    AudioClip,
    AudioTrack,
    MediaAsset,
    SubtitleProject,
    VideoClip,
    VideoTrack,
    asset_has_video,
    sync_linked_av_contract,
)


def validate_media_graph(project: SubtitleProject) -> None:
    """Validate the media graph without traversing cues or visual recipes."""

    sync_linked_av_contract(project)
    asset_ids: set[str] = set()
    for asset in project.media_pool:
        asset.validate()
        if asset.asset_id in asset_ids:
            raise ValueError(f"duplicate media asset id {asset.asset_id}")
        asset_ids.add(asset.asset_id)
    track_ids: set[str] = set()
    clip_ids: set[str] = set()
    for index, track in enumerate(project.video_tracks):
        track.validate()
        if track.id in track_ids:
            raise ValueError(f"duplicate video track id {track.id}")
        track_ids.add(track.id)
        track.z_index = index
        for clip in track.clips:
            if clip.id in clip_ids:
                raise ValueError(f"duplicate video clip id {clip.id}")
            if clip.asset_id not in asset_ids:
                raise ValueError(
                    f"video clip {clip.id} references missing asset {clip.asset_id}"
                )
            clip_ids.add(clip.id)
    # A picture that validation has just put back on its own speed takes its linked sound along, as in
    # SubtitleProject.validate. Otherwise the step says one end for the sound and the next look at the project another.
    sync_linked_av_contract(project)
    audio_track_ids: set[str] = set()
    audio_clip_ids: set[str] = set()
    for track in project.audio_tracks:
        track.validate()
        if track.id in audio_track_ids:
            raise ValueError(f"duplicate audio track id {track.id}")
        audio_track_ids.add(track.id)
        for clip in track.clips:
            if clip.id in audio_clip_ids:
                raise ValueError(f"duplicate audio clip id {clip.id}")
            if clip.asset_id not in asset_ids:
                raise ValueError(
                    f"audio clip {clip.id} references missing asset {clip.asset_id}"
                )
            audio_clip_ids.add(clip.id)
    for group in project.av_track_groups:
        group.validate()
        if group.video_track_id and group.video_track_id not in track_ids:
            raise ValueError(f"missing linked video track {group.video_track_id}")
        if group.audio_track_id not in audio_track_ids:
            raise ValueError(f"missing linked audio track {group.audio_track_id}")


def _asset_id(source: str, fingerprint: str = "") -> str:
    identity = str(fingerprint or Path(source).resolve())
    return "asset-" + hashlib.sha1(identity.encode("utf-8", "replace")).hexdigest()[:12]


def asset_by_id(project: SubtitleProject, asset_id: str) -> MediaAsset:
    for asset in project.media_pool:
        if asset.asset_id == asset_id:
            return asset
    raise KeyError(asset_id)


def track_by_id(project: SubtitleProject, track_id: str) -> VideoTrack:
    for track in project.video_tracks:
        if track.id == track_id:
            return track
    raise KeyError(track_id)


def primary_video_track_id(project: SubtitleProject) -> str:
    configured = str(project.studio_state.get("primary_video_track_id") or "")
    ids = {track.id for track in project.video_tracks}
    if configured in ids:
        return configured
    if "V1" in ids:
        return "V1"
    return project.video_tracks[0].id if project.video_tracks else ""


def lowest_new_index(tracks, primary_id: str) -> int:
    """Lowest place in ``tracks`` (bottom first) for a new video track: 1 when the bottom one is
    the main picture, which stays the bottom lane, else 0."""
    return 1 if tracks and tracks[0].id == primary_id else 0


def insert_video_track(tracks, track: VideoTrack, index: int, primary_id: str) -> None:
    """Put ``track`` at ``index`` in ``tracks`` (0 is the bottom; never under the main picture
    ``primary_id``) and number the stacking order again."""
    tracks.insert(max(lowest_new_index(tracks, primary_id), min(int(index), len(tracks))), track)
    for at, item in enumerate(tracks):
        item.z_index = at


def media_graph_duration_ms(project: SubtitleProject) -> int:
    """Return the editable multi-track extent, including disabled clips."""

    # The linked preview has checked *all* clips in both primary lanes,
    # including monotonic ends and equal A/V spans. Never build a plan here
    # (its constructor calls this function), or borrow one mid-transaction.
    state = getattr(project, '_studio_state_runtime', None)
    plan = getattr(state, '_playback_plan', None)
    linked = getattr(plan, 'linked_preview', None)
    if (linked is not None and state._active is None and plan.project_identity == id(project)
            and plan.revision == state.playback_revision
            and len(project.video_tracks) == len(project.audio_tracks) == 1
            and plan.tracks[0][0] is project.video_tracks[0]):
        videos, sounds = project.video_tracks[0].clips, project.audio_tracks[0].clips
        if (videos and len(videos) == len(sounds) == len(linked.records)
                and videos[-1].timeline_out_ms == sounds[-1].timeline_out_ms == plan.graph_duration_ms):
            return int(plan.graph_duration_ms)

    # Linked lanes may also contain independent audio-only inserts. Their
    # tails count even when no video component reaches that project time.
    tracks = list(project.video_tracks) + list(project.audio_tracks)
    return max(
        (
            int(clip.timeline_out_ms)
            for track in tracks
            for clip in track.clips
        ),
        default=0,
    )


def sync_primary_video_track_from_sequence(project: SubtitleProject, sequence) -> None:
    """Keep the legacy V1 edit surface and the media graph structurally aligned.

    EditSequence remains the compatibility truth for Razor/ripple operations.
    The primary VideoTrack is its project-schema projection; secondary tracks
    remain independent and are never rewritten here.
    """

    track_id = primary_video_track_id(project)
    if not track_id:
        return
    track = track_by_id(project, track_id)
    source_keys: dict[str, str] = {}

    def source_key(source: str) -> str:
        key = source_keys.get(source)
        if key is None:
            try:
                key = str(Path(source).resolve())
            except (OSError, ValueError):
                key = source
            source_keys[source] = key
        return key

    assets_by_source: dict[str, MediaAsset] = {}
    for asset in project.media_pool:
        assets_by_source[source_key(str(asset.canonical_source))] = asset

    originals = {clip.id: clip for clip in track.clips}
    projected: list[VideoClip] = []
    for segment in sequence.segments:
        source = str(segment.source_path or project.media.path or "")
        key = source_key(source)
        asset = assets_by_source.get(key)
        if asset is None:
            asset = add_media_asset(
                project,
                source,
                duration_ms=max(
                    int(sequence.source_duration_ms),
                    int(segment.source_out_ms),
                ),
            )
            assets_by_source[key] = asset
        import copy
        original = originals.get(segment.id)
        if original is None:
            original = next((originals[key] for key in sequence.segment_lineage.get(segment.id, []) if key in originals), None)
        clip = copy.deepcopy(original) if original else VideoClip(id=str(segment.id), asset_id=asset.asset_id)
        clip.id, clip.asset_id = str(segment.id), asset.asset_id
        clip.source_in_ms, clip.source_out_ms = int(segment.source_in_ms), int(segment.source_out_ms)
        clip.timeline_in_ms, clip.timeline_out_ms = int(segment.timeline_in_ms), int(segment.timeline_out_ms)
        if segment.duration_ms > 0:
            clip.playback_rate = segment.source_duration_ms / segment.duration_ms
        # else: the zero-length placeholder of media nobody could read yet says nothing about
        # speed. Writing 0 here survived the later probe (it only stretches the clip), so every
        # position mapped to source 0 and playback waited for sound until it gave up.
        projected.append(clip)
    track.clips = projected
    track.locked = bool(sequence.video_track_locked)
    sync_linked_av_contract(project)


class MediaAssetLookup:
    """Import-local lookup preserving the first path or fingerprint match."""
    def __init__(self, pool):
        self.pool = pool
        self.sources = {}
        self.fingerprints = {}
        self.next_index = 0
        for asset in pool:
            self.add(asset)

    def add(self, asset):
        entry = self.next_index, asset
        self.next_index += 1
        try:
            key = 'resolved', Path(asset.canonical_source).resolve()
        except (OSError, ValueError):
            key = 'raw', asset.canonical_source
        self.sources.setdefault(key, entry)
        if asset.fingerprint:
            self.fingerprints.setdefault(asset.fingerprint, entry)

    def find(self, canonical, fingerprint):
        matches = [self.sources.get(('resolved', Path(canonical))),
                   self.sources.get(('raw', canonical))]
        if fingerprint:
            matches.append(self.fingerprints.get(fingerprint))
        matches = [entry for entry in matches if entry is not None]
        return min(matches, key=lambda entry:entry[0])[1] if matches else None


def add_media_asset(
    project: SubtitleProject,
    source: str | Path,
    *,
    fingerprint: str = "",
    duration_ms: int = 0,
    video_metadata: Mapping[str, Any] | None = None,
    audio_metadata: Mapping[str, Any] | None = None,
    proxy_identity: str = "",
    materialize_audio: bool = True,
    lookup: MediaAssetLookup | None = None,
) -> MediaAsset:
    canonical = str(Path(source).resolve())
    if lookup is not None:
        if lookup.pool is not project.media_pool:
            raise ValueError('素材查找索引不属于当前导入')
        existing = lookup.find(canonical, fingerprint)
        if existing is not None:
            return existing
    else:
        for existing in project.media_pool:
            if fingerprint and existing.fingerprint == fingerprint:
                return existing
            try:
                same_source = Path(existing.canonical_source).resolve() == Path(canonical)
            except (OSError, ValueError):
                same_source = existing.canonical_source == canonical
            if same_source:
                return existing
    asset = MediaAsset(
        asset_id=_asset_id(canonical, fingerprint),
        canonical_source=canonical,
        display_name=Path(canonical).name,
        fingerprint=fingerprint,
        duration_ms=duration_ms,
        video_metadata=dict(video_metadata or {}),
        audio_metadata=dict(audio_metadata or {}),
        proxy_identity=proxy_identity,
        offline=not Path(canonical).is_file(),
    )
    asset.validate()
    project.media_pool.append(asset)
    if lookup is not None:
        lookup.add(asset)
    sync_linked_av_contract(project, materialize_unreferenced_audio={asset.asset_id} if materialize_audio else False)
    return asset


def next_video_track_id(project: SubtitleProject) -> str:
    number = len(project.video_tracks) + 1
    existing = {track.id.casefold() for track in project.video_tracks}
    # A source gives its further sound streams a lane only once per video track. The number of a track that is
    # gone without clearing that note (its last clip was taken away) would leave those streams without a lane.
    existing.update(str(track).casefold() for asset in project.media_pool for track in asset.audio_metadata.get('stream_lanes_for') or ())
    while f"v{number}" in existing:
        number += 1
    return f"V{number}"


def create_video_track(
    project: SubtitleProject,
    name: str | None = None,
    *,
    enabled: bool = True,
    muted: bool = False,
    locked: bool = False,
    synchronize: bool = True,
) -> VideoTrack:
    track_id = next_video_track_id(project)
    track = VideoTrack(
        id=track_id,
        name=str(name or track_id),
        enabled=enabled,
        muted=muted,
        locked=locked,
        z_index=len(project.video_tracks),
    )
    project.video_tracks.append(track)
    if synchronize:
        sync_linked_av_contract(project)
    return track


def rename_video_track(project: SubtitleProject, track_id: str, name: str) -> None:
    if track_by_id(project, track_id).locked:
        raise ValueError('视频轨道已锁定，请先解锁')
    clean = str(name or "").strip()
    if not clean:
        raise ValueError("track name cannot be empty")
    track_by_id(project, track_id).name = clean


SOUND_LOCKED = '音轨或关联视频轨已锁定，请先解锁'


def linked_sound_locked(project: SubtitleProject, track_id: str, clip_id: str = "") -> bool:
    """The sound that goes with this video track, or with one clip of it, is on a locked track.

    What would change that sound together with its picture is refused then, as on a locked video track."""
    lanes = {g.audio_track_id for g in project.av_track_groups if g.linked and g.video_track_id == track_id}
    return any(lane.locked and (lane.id in lanes or lane.stream_ordinal >= 0 and lane.linked_video_track_id == track_id)
               and (not clip_id or any(sound.linked_video_clip_id == clip_id for sound in lane.clips))
               for lane in project.audio_tracks)


def add_video_clip(
    project: SubtitleProject,
    track_id: str,
    asset_id: str,
    *,
    timeline_in_ms: int | None = None,
    source_in_ms: int = 0,
    source_out_ms: int | None = None,
    audio_enabled: bool = True,
) -> VideoClip:
    """``audio_enabled=False`` (2026-10-25): the picture only, no linked audio clip."""
    track = track_by_id(project, track_id)
    if track.locked:
        raise ValueError(f"track {track_id} is locked")
    asset = asset_by_id(project, asset_id)
    if audio_enabled and asset_has_audio(asset) and linked_sound_locked(project, track_id):
        raise ValueError(SOUND_LOCKED)
    from .studio_clip_edit import media_edit_limit
    source_in = max(0, int(source_in_ms))
    source_out = asset.duration_ms if source_out_ms is None else int(source_out_ms)
    source_out = min(media_edit_limit(asset) or source_out, max(source_in, source_out))
    if source_out <= source_in:
        raise ValueError("clip source range is empty")
    if timeline_in_ms is None:
        timeline_in = max((clip.timeline_out_ms for clip in track.clips), default=0)
    else:
        timeline_in = max(0, int(timeline_in_ms))
    clip = VideoClip(
        id="clip-" + uuid.uuid4().hex[:12],
        asset_id=asset.asset_id,
        source_in_ms=source_in,
        source_out_ms=source_out,
        timeline_in_ms=timeline_in,
        timeline_out_ms=timeline_in + source_out - source_in,
        audio_enabled=audio_enabled,
    )
    if asset.video_metadata.get('nestedSequence'):
        from .nested_graph import placement
        clip.effects.update(placement(project, asset, track_id))
        clip.audio_enabled = False
    clip.validate()
    track.clips.append(clip)
    track.clips.sort(key=lambda item: (item.timeline_in_ms, item.id))
    sync_linked_av_contract(project)
    return clip


# 2026-10-25 (user: "像 Premiere 一样分别拖视频或音频进轨道"): audio placed on
# its own is an AudioClip without a video owner. The A/V contract keeps such
# clips on any ordinary lane and the audio graph plays them as standalone.

def asset_has_audio(asset: MediaAsset) -> bool:
    from ..projects.studio_project import _asset_has_audio
    return _asset_has_audio(asset)


def audio_lane_is_free(project: SubtitleProject, track_id: str, start_ms: int, end_ms: int) -> bool:
    """An ordinary, unlocked A lane with nothing in [start, end)."""
    track = next((item for item in project.audio_tracks if item.id == track_id), None)
    if track is None or track.locked or track.stream_ordinal >= 0:
        return False
    return not any(clip.timeline_in_ms < end_ms and start_ms < clip.timeline_out_ms for clip in track.clips)


def free_sound_lane(project: SubtitleProject, start_ms: int, end_ms: int) -> AudioTrack | None:
    """The first A lane not linked to a video track that is free from start to end: where a sound
    file dragged in from outside goes (None: on a new lane). Drags from the media pool follow
    ``source_selection.resolve_insert_targets`` instead (the lane under the pointer first)."""
    linked = {group.audio_track_id for group in project.av_track_groups if group.linked}
    return next((lane for lane in project.audio_tracks if lane.id not in linked
                 and audio_lane_is_free(project, lane.id, start_ms, end_ms)), None)


def create_audio_track(project: SubtitleProject) -> AudioTrack:
    """A standalone A lane (no video track of its own), added below the others."""
    from ..projects.studio_project import _next_audio_track_id
    track_id = _next_audio_track_id(project)
    track = AudioTrack(id=track_id, name=track_id, z_index=len(project.audio_tracks))
    project.audio_tracks.append(track)
    sync_linked_av_contract(project)
    return track


def add_audio_clip(
    project: SubtitleProject,
    track_id: str,
    asset_id: str,
    *,
    timeline_in_ms: int,
    source_in_ms: int = 0,
    source_out_ms: int | None = None,
) -> AudioClip:
    """Place a source's sound on an A lane by itself (its default stream)."""
    from ..projects.studio_project import _primary_stream_of
    asset = asset_by_id(project, asset_id)
    if not asset_has_audio(asset):
        raise ValueError("这个素材没有音频")
    source_in = max(0, int(source_in_ms))
    source_out = asset.duration_ms if source_out_ms is None else int(source_out_ms)
    source_out = min(asset.duration_ms or source_out, max(source_in, source_out))
    if source_out <= source_in:
        raise ValueError("clip source range is empty")
    timeline_in = max(0, int(timeline_in_ms))
    timeline_out = timeline_in + source_out - source_in
    if not audio_lane_is_free(project, track_id, timeline_in, timeline_out):
        raise ValueError(f"音频轨 {track_id} 在这段时间已有片段或已锁定")
    track = next(item for item in project.audio_tracks if item.id == track_id)
    clip = AudioClip(
        id="audio-" + uuid.uuid4().hex[:12],
        asset_id=asset.asset_id,
        source_in_ms=source_in,
        source_out_ms=source_out,
        timeline_in_ms=timeline_in,
        timeline_out_ms=timeline_out,
        stream_index=_primary_stream_of(asset),
    )
    clip.validate()
    track.clips.append(clip)
    track.clips.sort(key=lambda item: (item.timeline_in_ms, item.id))
    sync_linked_av_contract(project)
    return clip


PLACEMENT_PARTS = ("both", "video", "audio")


def placement_plan(
    project: SubtitleProject,
    asset_id: str,
    part: str = "both",
    *,
    timeline_in_ms: int,
    video_track_id: str = "",
    audio_track_id: str = "",
    selected_video_track_id: str = "",
) -> dict[str, Any]:
    """Where a media-pool source lands when dropped (also drawn while dragging).

    ``part`` is both / video (picture only) / audio (sound only). Pictures go
    to the track under the pointer when it is free there, else the selected
    track, else the first free upper track, else a new one; V1 is kept by the
    main edit, as in 「加入所选轨道」. Sound alone goes to the A lane under
    the pointer when that time is free there, else to a new audio track.
    """
    asset = asset_by_id(project, asset_id)
    has_video, has_audio = asset_has_video(asset), asset_has_audio(asset)
    if part not in PLACEMENT_PARTS:
        raise ValueError(part)
    picture_only = part == "video"
    if part == "both":
        part = "video" if not has_audio else "audio" if not has_video else "both"
    if part == "video" and not has_video:
        raise ValueError("这个素材没有画面")
    if part == "audio" and not has_audio:
        raise ValueError("这个素材没有音频")
    start = max(0, int(timeline_in_ms))
    from .still_length import placed_ms
    end = start + max(1, placed_ms(asset))
    plan: dict[str, Any] = {"asset_id": asset.asset_id, "part": part, "timeline_in_ms": start,
                            "timeline_out_ms": end, "video_track_id": "", "audio_track_id": "",
                            "new_video_track": False, "new_audio_track": False,
                            "audio_enabled": not picture_only}
    if part == "audio":
        if audio_track_id and audio_lane_is_free(project, audio_track_id, start, end):
            plan["audio_track_id"] = audio_track_id
        else:
            plan["new_audio_track"] = True
        return plan
    primary = primary_video_track_id(project)
    groups = {g.video_track_id: g.audio_track_id for g in project.av_track_groups if g.linked}

    def usable(track_id: str) -> bool:
        track = next((t for t in project.video_tracks if t.id == track_id), None)
        if track is None or track.id == primary or track.locked:
            return False
        if any(c.timeline_in_ms < end and start < c.timeline_out_ms for c in track.clips):
            return False
        lane = groups.get(track.id)
        return part == "video" or not lane or audio_lane_is_free(project, lane, start, end)

    ordered = [video_track_id, selected_video_track_id, *(t.id for t in project.video_tracks)]
    plan["video_track_id"] = next((track_id for track_id in ordered if track_id and usable(track_id)), "")
    plan["new_video_track"] = not plan["video_track_id"]
    return plan


def apply_placement(project: SubtitleProject, plan: Mapping[str, Any]) -> str:
    """Carry out a ``placement_plan``; returns the new clip's id."""
    start = int(plan["timeline_in_ms"])
    if plan["part"] == "audio":
        track_id = create_audio_track(project).id if plan["new_audio_track"] else str(plan["audio_track_id"])
        return add_audio_clip(project, track_id, str(plan["asset_id"]), timeline_in_ms=start).id
    from .still_length import placed_ms
    asset = asset_by_id(project, str(plan["asset_id"]))
    track_id = (create_video_track(project, synchronize=asset_has_audio(asset)).id if plan["new_video_track"]
                else str(plan["video_track_id"]))
    return add_video_clip(project, track_id, str(plan["asset_id"]), timeline_in_ms=start,
                          source_out_ms=placed_ms(asset),
                          audio_enabled=bool(plan.get("audio_enabled", True))).id


PLACEMENT_LABELS = {"both": "添加媒体片段", "video": "添加仅视频片段", "audio": "添加仅音频片段"}


def linked_audio_clip(project: SubtitleProject, track_id: str, clip_id: str) -> AudioClip | None:
    """The audio clip that follows a video clip on its track's A lane, if any."""
    group = next((g for g in project.av_track_groups if g.linked and g.video_track_id == track_id), None)
    lane = next((t for t in project.audio_tracks if group is not None and t.id == group.audio_track_id), None)
    return next((c for c in (lane.clips if lane else ()) if c.linked_video_clip_id == clip_id), None)


def can_detach_clip_audio(project: SubtitleProject, track_id: str, clip_id: str) -> str:
    """'' when the clip's sound can become its own clip, else the reason."""
    track = track_by_id(project, track_id)
    if track.locked:
        return "轨道已锁定"
    clip = next((item for item in track.clips if item.id == clip_id), None)
    if clip is None or linked_audio_clip(project, track_id, clip_id) is None:
        return "这个片段没有连着的音频"
    if linked_sound_locked(project, track_id, clip_id):
        return "轨道已锁定"
    from ..media.audio_streams import asset_streams
    if len(asset_streams(asset_by_id(project, clip.asset_id))) > 1:
        return "多音轨素材暂不支持分离音频"
    return ""


def detach_clip_audio(project: SubtitleProject, track_id: str, clip_id: str) -> AudioClip:
    """Split a video clip into picture and sound (2026-10-25, 「分离音频」).

    The video clip keeps playing silently; its sound stays where it was as an
    independent clip (same range, stream and gain) that moves on its own.
    """
    reason = can_detach_clip_audio(project, track_id, clip_id)
    if reason:
        raise ValueError(reason)
    clip = next(item for item in track_by_id(project, track_id).clips if item.id == clip_id)
    sound = linked_audio_clip(project, track_id, clip_id)
    # Until the split, preview and delivery use the video's pitch. Freeze
    # that one setting on the component that will now play independently.
    from copy import deepcopy
    from ..playback.clip_pitch import KEY as pitch_key
    if pitch_key in clip.effects:
        sound.effects[pitch_key] = deepcopy(clip.effects[pitch_key])
    else:
        sound.effects.pop(pitch_key, None)
    clip.audio_enabled = False
    release_sound(project, sound)
    sync_linked_av_contract(project)
    return sound


def switch_sounds_on(project: SubtitleProject, clip_ids) -> None:
    """Let these sound clips be heard again: a nest keeps the sound of what was switched off, and keeps it silent."""
    for lane in project.audio_tracks:
        for sound in lane.clips:
            if sound.id in clip_ids:
                sound.enabled = True


def release_sound(project, sound):
    """Make this sound of a video clip a clip of its own: it no longer goes, or is lost, with the picture."""
    from .studio_transitions import rename_sound
    owned, sound.id = sound.id, "audio-" + uuid.uuid4().hex[:12]
    sound.linked_video_clip_id = ""
    sound.link_group_id = ""
    rename_sound(project, owned, sound.id)


def prune_emptied_tracks(project, occupied):
    """Remove only lanes emptied by this edit, with their orphaned empty AV companions."""
    state = project.studio_state
    protected = {"V1", "A1", primary_video_track_id(project), state.get("audio_master_track_id")}
    protected.update(state.get("audio_track_gain_db") or {})
    protected.update(state.get("audio_keyframes") or {})      # drawn before the lane had any sound
    def protect_references(value):
        if isinstance(value, dict):
            for key, child in value.items():
                if key in {"track_id", "trackId", "video_track_id", "audio_track_id"} and isinstance(child, str):
                    protected.add(child)
                if key in occupied:
                    protected.add(key)
                protect_references(child)
        elif isinstance(value, (list, tuple)):
            for item in value:
                protect_references(item)

    for key, value in state.items():
        if "nested" in key.lower() or "keyframe" in key.lower():
            protect_references(value)

    def removable(t):
        return not t.clips and not t.locked and t.id not in protected
    videos = {t.id for t in project.video_tracks
              if t.id in occupied and removable(t) and t.kind == "video"}
    sounds = {t.id: t for t in project.audio_tracks}
    pairs = {(g.video_track_id, g.audio_track_id) for g in project.av_track_groups}
    pairs.update((t.linked_video_track_id, t.id) for t in sounds.values() if t.linked_video_track_id)
    videos.difference_update(v for v, a in pairs if a in sounds and not removable(sounds[a]))
    retained = {a for v, a in pairs if v not in videos}
    candidates = occupied | {a for v, a in pairs if v in videos}
    audio = {a for a in candidates - retained if a in sounds and removable(sounds[a])}
    if videos or audio:
        from ..projects.settings_by_id import state_without_tracks
        state.update(state_without_tracks(state, videos | audio))
        project.video_tracks = [t for t in project.video_tracks if t.id not in videos]
        project.audio_tracks = [t for t in project.audio_tracks if t.id not in audio]
        project.av_track_groups = [g for g in project.av_track_groups
                                   if g.video_track_id not in videos and g.audio_track_id not in audio]


def remove_video_clip(project: SubtitleProject, track_id: str, clip_id: str, *, prune: bool = True) -> None:
    """``prune=False`` leaves the track there when this empties it: for a caller that still counts tracks
    or puts something back on it, and calls ``prune_emptied_tracks`` itself when it is done."""
    track = track_by_id(project, track_id)
    if track.locked:
        raise ValueError(f"track {track_id} is locked")
    if linked_sound_locked(project, track_id, clip_id):
        raise ValueError(SOUND_LOCKED)
    before = len(track.clips)
    track.clips = [clip for clip in track.clips if clip.id != clip_id]
    if len(track.clips) == before:
        raise KeyError(clip_id)
    sync_linked_av_contract(project)
    if prune:
        prune_emptied_tracks(project, {track_id})


def move_video_clip(project: SubtitleProject, track_id: str, clip_id: str, timeline_in_ms: int) -> None:
    track = track_by_id(project, track_id)
    if track.locked:
        raise ValueError(f"track {track_id} is locked")
    clip = next((item for item in track.clips if item.id == clip_id), None)
    if clip is None:
        raise KeyError(clip_id)
    if linked_sound_locked(project, track_id, clip_id):
        raise ValueError(SOUND_LOCKED)
    duration = clip.timeline_out_ms - clip.timeline_in_ms
    clip.timeline_in_ms = max(0, int(timeline_in_ms))
    clip.timeline_out_ms = clip.timeline_in_ms + duration
    track.clips.sort(key=lambda item: (item.timeline_in_ms, item.id))
    sync_linked_av_contract(project)


def reassign_video_clip(
    project: SubtitleProject,
    source_track_id: str,
    target_track_id: str,
    clip_id: str,
    *,
    timeline_in_ms: int | None = None,
    collision_policy: str = "reject",
) -> None:
    """Move a video clip between lanes and migrate its linked audio group."""
    from .studio_clip_edit import reassign_clips_command
    if str(collision_policy or 'reject') != 'reject':
        raise ValueError('unsupported video-track collision policy')
    source = track_by_id(project, source_track_id)
    clip = next((c for c in source.clips if c.id == clip_id), None)
    if clip is None:
        raise KeyError(clip_id)
    command = reassign_clips_command(project, source_track_id, target_track_id, [clip_id],
        start=clip.timeline_in_ms if timeline_in_ms is None else timeline_in_ms)
    # This older mutation API retains references held by its caller; it still
    # uses the same validated graph/sequence as the undoable Studio operation.
    video, audio, _, sequence = command.after
    for original, after in ((project.video_tracks, video), (project.audio_tracks, audio)):
        clips = {c.id: c for t in original for c in t.clips}
        for track, result in zip(original, after):
            track.clips = []
            for value in result.clips:
                item = clips.get(value.id, value)
                item.__dict__.update(value.__dict__)
                track.clips.append(item)
    from .studio_edit_sequence import replace_runtime_sequence
    replace_runtime_sequence(project, sequence)
    if 'caption_bound_clip_ids' in command.after_state:
        project.studio_state['caption_bound_clip_ids'] = list(command.after_state['caption_bound_clip_ids'])


def trim_video_clip_edges(
    project: SubtitleProject,
    track_id: str,
    clip_id: str,
    *,
    timeline_in_ms: int | None = None,
    timeline_out_ms: int | None = None,
) -> None:
    """Trim on the project timeline while keeping source mapping consistent."""

    from .clip_time_mapper import clip_timing_from, trimmed_left, trimmed_right

    track = track_by_id(project, track_id)
    if track.locked:
        raise ValueError(f"track {track_id} is locked")
    clip = next((item for item in track.clips if item.id == clip_id), None)
    if clip is None:
        raise KeyError(clip_id)
    if linked_sound_locked(project, track_id, clip_id):
        raise ValueError(SOUND_LOCKED)
    timing = clip_timing_from(clip)
    if timeline_in_ms is not None:
        timing = trimmed_left(timing, timeline_in_ms)
    if timeline_out_ms is not None:
        timing = trimmed_right(timing, timeline_out_ms)
    from .grade_cut import begin_later
    begin_later(project, clip, clip.id, timing.timeline_in_ms - clip.timeline_in_ms)
    clip.timeline_in_ms = timing.timeline_in_ms
    clip.timeline_out_ms = timing.timeline_out_ms
    clip.source_in_ms = timing.source_in_ms
    clip.source_out_ms = timing.source_out_ms
    clip.validate()
    sync_linked_av_contract(project)


def trim_video_clip(
    project: SubtitleProject,
    track_id: str,
    clip_id: str,
    *,
    source_in_ms: int,
    source_out_ms: int,
) -> None:
    track = track_by_id(project, track_id)
    if track.locked:
        raise ValueError(f"track {track_id} is locked")
    clip = next((item for item in track.clips if item.id == clip_id), None)
    if clip is None:
        raise KeyError(clip_id)
    if linked_sound_locked(project, track_id, clip_id):
        raise ValueError(SOUND_LOCKED)
    asset = asset_by_id(project, clip.asset_id)
    source_in = max(0, int(source_in_ms))
    from .studio_clip_edit import media_edit_limit
    source_out = min(media_edit_limit(asset) or int(source_out_ms), int(source_out_ms))
    if source_out <= source_in:
        raise ValueError("clip source range is empty")
    from .grade_cut import begin_later, media_time
    begin_later(project, clip, clip.id, media_time(clip, source_in - clip.source_in_ms))
    clip.source_in_ms = source_in
    clip.source_out_ms = source_out
    clip.timeline_out_ms = clip.timeline_in_ms + source_out - source_in
    sync_linked_av_contract(project)


def set_video_clip_enabled(
    project: SubtitleProject,
    track_id: str,
    clip_id: str,
    enabled: bool,
) -> None:
    track = track_by_id(project, track_id)
    if track.locked:
        raise ValueError(f"track {track_id} is locked")
    clip = next((item for item in track.clips if item.id == clip_id), None)
    if clip is None:
        raise KeyError(clip_id)
    if linked_sound_locked(project, track_id, clip_id):
        raise ValueError(SOUND_LOCKED)
    clip.enabled = bool(enabled)
    sync_linked_av_contract(project)


def reorder_video_track(project: SubtitleProject, track_id: str, new_index: int) -> None:
    track = track_by_id(project, track_id)
    old_index=project.video_tracks.index(track)
    new_index=max(0,min(int(new_index),len(project.video_tracks)-1))
    if any(t.locked for t in project.video_tracks[min(old_index,new_index):max(old_index,new_index)+1]):
        raise ValueError('涉及的轨道已锁定，请先解锁')
    project.video_tracks.remove(track)
    project.video_tracks.insert(max(0, min(int(new_index), len(project.video_tracks))), track)
    for index, item in enumerate(project.video_tracks):
        item.z_index = index
    sync_linked_av_contract(project)


def set_video_track_state(
    project: SubtitleProject,
    track_id: str,
    *,
    enabled: bool | None = None,
    muted: bool | None = None,
    soloed: bool | None = None,
    solo: bool | None = None,
    locked: bool | None = None,
) -> None:
    track = track_by_id(project, track_id)
    if track.locked and any(value is not None for value in (enabled,muted,soloed,solo)):
        raise ValueError('视频轨道已锁定，请先解锁')
    if enabled is not None:
        track.enabled = bool(enabled)
    if muted is not None:
        track.muted = bool(muted)
    if solo is not None:
        soloed = solo
    if soloed is not None:
        track.soloed = bool(soloed)
    if locked is not None:
        track.locked = bool(locked)
    group = next(
        (item for item in project.av_track_groups if item.video_track_id == track_id),
        None,
    )
    audio_track = next(
        (item for item in project.audio_tracks if group is not None and item.id == group.audio_track_id),
        None,
    )
    if audio_track is not None and group is not None and group.linked:
        if muted is not None:
            audio_track.muted = bool(muted)
        if soloed is not None:
            audio_track.soloed = bool(soloed)
        if locked is not None:
            audio_track.locked = bool(locked)
    if soloed is not None:
        # Retire the legacy duplicate representation only for the edited lane.
        aliases = {track_id}
        if audio_track is not None and group.linked:
            aliases.add(audio_track.id)
        project.studio_state['audio_solo_track_ids'] = [key for key in (project.studio_state.get('audio_solo_track_ids') or []) if key not in aliases]
    # Commands invalidate once on commit. Standalone API calls have no such
    # commit and must not retain the old video/audio visibility projection.
    runtime = getattr(project, '_studio_state_runtime', None)
    plan = getattr(runtime, '_playback_plan', None)
    if (plan is not None and plan.project_identity == id(project) and runtime._active is None):
        from ..playback.playback_plan import invalidate_playback_plan
        invalidate_playback_plan(project, 'video_track_state')


def active_video_clip(project: SubtitleProject, timeline_ms: int) -> tuple[VideoTrack, VideoClip] | None:
    """Return the topmost enabled clip in the V1 -> Vn composition."""

    matches = active_video_clips(project, timeline_ms)
    return matches[-1] if matches else None


def active_video_clips(
    project: SubtitleProject,
    timeline_ms: int,
) -> list[tuple[VideoTrack, VideoClip]]:
    """Return active clips in stable bottom-to-top z-order."""

    import copy
    from .studio_transitions import transition_windows,transition_records
    windows = transition_windows(project, 'video')
    transitions = transition_records(project,'video')
    time_ms = max(0, int(timeline_ms))
    assets = {asset.asset_id: asset for asset in project.media_pool}
    matches = []
    for track in sorted(project.video_tracks, key=lambda item: item.z_index):
        if not track.enabled:
            continue
        track_matches = []
        for original in track.clips:
            asset = assets.get(original.asset_id)
            window = windows.get((track.id,original.id), windows.get(original.id))
            clip = original
            if window:
                clip = copy.copy(original)
                for key in ('source_in_ms','source_out_ms','timeline_in_ms','timeline_out_ms'):
                    setattr(clip,key,window[key])
            if clip.enabled and asset is not None and not asset.offline and clip.timeline_in_ms <= time_ms < clip.timeline_out_ms:
                track_matches.append((track, clip))
        # Retain the existing topmost-overlap rule except for both endpoints
        # of a currently sampled seam transition.
        seam_ids={c for item in transitions if item.get('track_id')==track.id
            and item.get('edge')=='seam' and item['start_ms']<=time_ms<item['end_ms']
            for c in (item['left_clip_id'],item['right_clip_id'])}
        seam_matches=[pair for pair in track_matches if pair[1].id in seam_ids]
        matches.extend(seam_matches if seam_matches else track_matches[-1:])
    return matches


def update_video_clip_transform(
    project: SubtitleProject,
    track_id: str,
    clip_id: str,
    values: Mapping[str, Any],
) -> None:
    """Update composition only; source timing is intentionally untouched."""

    track = track_by_id(project, track_id)
    from .studio_clip_edit import video_track_locked
    if video_track_locked(project, track):
        raise ValueError(f"track {track_id} is locked")
    clip = next((item for item in track.clips if item.id == clip_id), None)
    if clip is None:
        raise KeyError(clip_id)
    allowed = {
        "position_x", "position_y", "scale_x", "scale_y", "rotation",
        "opacity", "anchor_x", "anchor_y", "fit_mode",
    }
    import math
    for name, value in values.items():
        if name in allowed and name != 'fit_mode' and not math.isfinite(float(value)):
            raise ValueError(f'{name} must be finite')
    for name, value in values.items():
        if name in allowed:
            setattr(clip.transform, name, value)
    clip.transform.validate()


def set_video_clip_effects(project: SubtitleProject, track_id: str, clip_id: str, effects: Mapping[str, object]) -> None:
    """ADR-0005（四十五轮）：写入素材效果（混合模式/绿幕抠像）。"""
    from ..projects.studio_project import normalize_clip_effects

    track = track_by_id(project, track_id)
    if track.locked:
        raise ValueError('轨道已锁定，请先解锁')
    clip = next((item for item in track.clips if item.id == clip_id), None)
    if clip is None:
        raise KeyError(clip_id)
    clip.effects = merged_clip_effects(clip.effects, effects)


def merged_clip_effects(current: Mapping[str, object], update: Mapping[str, object]) -> dict:
    """Panel values replace their keys; keys the panel does not own survive.

    The blend/key panel writes only ``blendMode`` and ``chromaKey``; without
    the merge, committing it would erase the clip's redaction boxes.
    """
    from ..projects.studio_project import normalize_clip_effects

    merged = dict(current or {})
    merged.update(dict(update or {}))
    return normalize_clip_effects(merged)


def set_clip_effect_keys(project: SubtitleProject, track_id: str, clip_id: str, values: Mapping[str, object]) -> None:
    """Write some keys of ``clip.effects``; a value of None removes the key (2026-12-09)."""
    track = track_by_id(project, track_id)
    if track.locked:
        raise ValueError('轨道已锁定，请先解锁')
    clip = next((item for item in track.clips if item.id == clip_id), None)
    if clip is None:
        raise KeyError(clip_id)
    effects = dict(clip.effects or {})
    for key, value in values.items():
        if value is None:
            effects.pop(key, None)
        else:
            effects[key] = value
    clip.effects = effects


def set_video_clip_redactions(project: SubtitleProject, track_id: str, clip_id: str, boxes) -> None:
    """2026-11-30：写入片段的打码框列表（空列表 = 删除该键）。"""
    track = track_by_id(project, track_id)
    if track.locked:
        raise ValueError('轨道已锁定，请先解锁')
    clip = next((item for item in track.clips if item.id == clip_id), None)
    if clip is None:
        raise KeyError(clip_id)
    clip.effects = merged_clip_effects(clip.effects, {"redactions": list(boxes or [])})


def set_video_clip_audio_enabled(
    project: SubtitleProject,
    track_id: str,
    clip_id: str,
    enabled: bool,
) -> None:
    track = track_by_id(project, track_id)
    if track.locked:
        raise ValueError(f"track {track_id} is locked")
    clip = next((item for item in track.clips if item.id == clip_id), None)
    if clip is None:
        raise KeyError(clip_id)
    if linked_sound_locked(project, track_id):       # switched on it may get its sound only now
        raise ValueError(SOUND_LOCKED)
    clip.audio_enabled = bool(enabled)
    sync_linked_av_contract(project)


_AUDIO_MASTER_MODES = {"follow_active_video", "manual", "mix_all"}


def audio_master_track_id(project: SubtitleProject) -> str:
    # Only an explicitly persisted manual choice has legacy exclusive meaning.
    # Automatic/default follow-video fields never become user Solo intent.
    if audio_master_mode(project) != 'manual':
        return ''
    return str(project.studio_state.get('audio_master_track_id') or '')


def audio_master_mode(project: SubtitleProject) -> str:
    return 'manual' if project.studio_state.get('audio_master_mode') == 'manual' else 'mix_all'


def set_audio_master_mode(project: SubtitleProject, mode: str) -> None:
    value = str(mode or "")
    if value not in _AUDIO_MASTER_MODES:
        raise ValueError(f"unsupported audio master mode: {mode}")
    project.studio_state["audio_master_mode"] = value


def effective_audio_master_track_id(
    project: SubtitleProject,
    visible_track_ids: list[str] | tuple[str, ...],
    *,
    selected_track_id: str = "",
) -> str:
    if audio_master_mode(project) == "mix_all":
        return ""
    if audio_master_mode(project) == "manual":
        return audio_master_track_id(project)
    visible = [str(item) for item in visible_track_ids if str(item)]
    selected = str(selected_track_id or "")
    if selected and selected in visible:
        return selected
    if visible:
        return visible[0]
    return audio_master_track_id(project)


def set_audio_master_track(project: SubtitleProject, track_id: str) -> None:
    track_by_id(project, track_id)
    project.studio_state["audio_master_track_id"] = str(track_id)
    # This legacy setter is an explicit user/command choice. Import and
    # hydration never call it; their default remains mix_all.
    project.studio_state["audio_master_mode"] = "manual"


def media_usage(project: SubtitleProject) -> dict[str, bool]:
    used = {
        clip.asset_id for track in project.video_tracks for clip in track.clips
    } | {
        clip.asset_id for track in project.audio_tracks for clip in track.clips
    }
    if project.studio_state.get('nestedSequences'):
        from .nested_graph import inner_assets
        used.update(inner_assets(project))
    return {asset.asset_id: asset.asset_id in used for asset in project.media_pool}


def _locked_spans(project):
    return {(kind, track.id): [(c.id, c.timeline_in_ms, c.timeline_out_ms, c.source_in_ms, c.source_out_ms) for c in track.clips]
            for kind, tracks in (("video", project.video_tracks), ("audio", project.audio_tracks))
            for track in tracks if track.locked}


def relink_media_asset(
    project: SubtitleProject,
    asset_id: str,
    source: str | Path,
    *,
    fingerprint: str = "",
    identity: Mapping[str, Any] | None = None,
) -> MediaAsset:
    asset = asset_by_id(project, asset_id)
    from ..projects.studio_project import _normalized_media_source, _set_asset_probe_metadata, media_time_mapping
    if asset.video_metadata.get('projectReference'):
        raise ValueError('跨工程引用需在媒体池右键「预览引用更新…」确认，不能直接替换')
    locked = _locked_spans(project)
    old_duration = asset.duration_ms
    new_duration = max(0, int(identity.get("duration_ms") or 0)) if identity is not None else 0
    from ..media.animated_gif import is_frame_image
    from .held_pictures import made_layer
    held = is_frame_image(str(source)) or made_layer(asset)
    if new_duration and new_duration != old_duration and not held:
        # Another length trims or extends the clips below; not on a locked lane.
        def refitted(track):
            end = max((c.timeline_out_ms for c in track.clips), default=0)
            return {c.id for c in track.clips if c.asset_id == asset_id and (c.source_out_ms > new_duration
                    or (new_duration > old_duration and c.source_out_ms == old_duration and c.timeline_out_ms == end))}
        pictures = {key for track in project.video_tracks for key in refitted(track)}
        for track in (*project.video_tracks, *project.audio_tracks):
            changed = refitted(track) if track.locked else ()
            # Linked sound goes with its picture, wherever that ends.
            if track.locked and any(c.linked_video_clip_id in pictures if getattr(c, "linked_video_clip_id", "")
                                    else c.id in changed for c in track.clips):
                raise ValueError("新素材会改动已锁定轨道上的片段，请先解锁")
    primary = _normalized_media_source(asset.canonical_source) == _normalized_media_source(project.media.path)
    asset.canonical_source = str(Path(source).absolute())
    if fingerprint or identity is not None:
        asset.fingerprint = str(fingerprint or identity.get("fingerprint") or "")
    asset.display_name = Path(asset.canonical_source).name
    # UI callers validate the candidate asynchronously before this mutation.
    asset.offline = False
    asset.relink_state = "relinked"
    asset.proxy_identity = ''
    if identity is not None:
        asset.duration_ms = max(0, int(identity.get("duration_ms") or 0))
        old_streams = asset.audio_metadata.get("streams", [])
        # A replacement owns a new stream inventory, including an empty one.
        _set_asset_probe_metadata(asset, {**identity, "audio_streams": identity.get("audio_streams", [])})
        if old_streams != asset.audio_metadata["streams"]:
            asset.audio_metadata.pop("stream_lanes_for", None)
        if primary:
            project.studio_state["media_time_mapping"] = media_time_mapping(identity, asset.duration_ms)
        if asset.duration_ms:
            # The new file's end as editing sees it: a picture is held and a GIF repeats for as long as its
            # clip is, so relinking to one cuts nothing.
            from .studio_clip_edit import media_edit_limit
            limit = media_edit_limit(asset)
            for track in (*project.video_tracks, *project.audio_tracks):
                track_end = max((c.timeline_out_ms for c in track.clips), default=0)
                for clip in list(track.clips):
                    if clip.asset_id != asset_id:
                        continue
                    if clip.source_in_ms >= limit:
                        track.clips.remove(clip)
                        continue
                    end = min(clip.source_out_ms, limit)
                    if not held and clip.source_out_ms == old_duration and clip.timeline_out_ms == track_end:
                        end = max(end, asset.duration_ms)
                    if end != clip.source_out_ms:
                        clip.source_out_ms = end
                        span = max(1, round((end - clip.source_in_ms) / clip.playback_rate))
                        clip.timeline_out_ms = clip.timeline_in_ms + span
        from ..media.audio_streams import asset_streams, primary_ordinal
        ordinals = {row["ordinal"] for row in asset_streams(asset)}
        for track in project.audio_tracks:
            for clip in track.clips:
                if clip.asset_id == asset_id and ordinals and clip.stream_index not in ordinals:
                    clip.stream_index = primary_ordinal(asset_streams(asset))
        sync_linked_av_contract(project)
    # A file of another length trims or extends its clips, and the sound that goes with them: not on a locked lane.
    after = _locked_spans(project)
    if any(after.get(lane) != spans for lane, spans in locked.items()):
        raise ValueError("新素材会改动已锁定轨道上的片段，请先解锁")
    return asset


def remove_unused_media(project: SubtitleProject) -> list[str]:
    usage = media_usage(project)
    removed = [asset.asset_id for asset in project.media_pool if not usage[asset.asset_id]]
    project.media_pool = [asset for asset in project.media_pool if usage[asset.asset_id]]
    sync_linked_av_contract(project)
    return removed
