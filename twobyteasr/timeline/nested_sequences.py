"""Nested sequences (嵌套 / 预合成), 2026-12-09.

A nest is a small sequence of video tracks, kept in ``project.studio_state['nestedSequences'][id]``::

    {'version': 1, 'id': 'nest-…', 'name': '嵌套序列 1', 'duration_ms': 4000,
     'video_tracks': [VideoTrack as a dict, its clips timed from 0],
     'clip_transitions': [the transitions between its clips],
     'render': {'digest': …, 'path': …, 'width': …, 'height': …, 'fps': …}}

On the main timeline the nest is an ordinary video clip whose media is the nest drawn into one
lossless video with transparency (``exports.nested_render``). Every painter, the saved frame and the
film therefore show it with the code they already have, and an older version of the app shows the
same picture. The clip says what it is in ``clip.effects['nestedSequence'] = {'id': …}``, its media
in ``video_metadata['nestedSequence']``. Nothing else in the project format changes.

The inner clips keep their ids and their media stays in the project's media pool. Their sound stays
on the main timeline and goes where the nest goes (``nest_sound``). Clips on the recording track are
not nested: that track is the captions' clock.
An adjustment layer inside a nest changes only what is below it in the nest.
"""
from __future__ import annotations

import copy
import uuid
from dataclasses import asdict

from .code_clips import KEY as CODE

KEY = "nestedSequences"
CLIP_KEY = "nestedSequence"
VERSION = 1
LABEL = "嵌套序列"
EDIT_LABEL = "编辑嵌套序列"
TRANSITIONS = "clip_transitions"


def records(project):
    raw = (project.studio_state or {}).get(KEY)
    return raw if isinstance(raw, dict) else {}


def record_of(project, sequence_id):
    record = records(project).get(str(sequence_id))
    return record if isinstance(record, dict) and record.get("version") == VERSION else None


def nest_id(effects):
    raw = (effects or {}).get(CLIP_KEY)
    return str(raw.get("id") or "") if isinstance(raw, dict) else ""


def picture_ids(project):
    return {a.asset_id: sid for a in getattr(project, 'media_pool', ())
            if (sid := (a.video_metadata or {}).get(CLIP_KEY))}


def host_id(project, clip, pictures=None):
    """Earlier pool insertions retained only the media marker. Reading them must not edit the file."""
    if clip is None:
        return ''
    explicit = nest_id(clip.effects)
    if explicit:
        return explicit
    if pictures is None:
        pictures = picture_ids(project)
    return pictures.get(clip.asset_id, '')


def host_clips(project, sequence_id):
    pictures = picture_ids(project)
    return [(t, c) for t in project.video_tracks for c in t.clips if host_id(project, c, pictures) == sequence_id]


def _located(project, clip_ids):
    wanted = {str(identity) for identity in clip_ids}
    found = [(index, track, clip) for index, track in enumerate(project.video_tracks) for clip in track.clips
             if clip.id in wanted]
    return found, wanted - {clip.id for _index, _track, clip in found}


def refusal(project, clip_ids):
    """'' when these clips can become one nest, else why not (shown to the user as it is)."""
    from .studio_clip_edit import video_track_locked
    from .studio_media_pool import primary_video_track_id
    if not clip_ids:
        return "先选中要嵌套的视频片段"
    found, missing = _located(project, clip_ids)
    if missing or not found:
        return "有片段已经不在时间轴上了"
    primary = primary_video_track_id(project)
    if any(track.id == primary for _index, track, _clip in found):
        return "主录像轨上的片段决定字幕时间，不能嵌套；请先把它们移到其他轨道"
    if any(video_track_locked(project, track) for _index, track, _clip in found):
        return "轨道已锁定，请先解锁"
    from .nest_sound import cannot_stay
    if reason := cannot_stay(project, clip_ids):
        return reason
    from .nested_instances import boundary_reason
    return boundary_reason(project, found)


def _working(project):
    """The same isolated copy of the media graph ``media_graph_command`` edits."""
    working = copy.copy(project)
    working.media_pool = copy.deepcopy(project.media_pool)
    working.video_tracks = copy.deepcopy(project.video_tracks)
    working.audio_tracks = copy.deepcopy(project.audio_tracks)
    working.av_track_groups = copy.deepcopy(project.av_track_groups)
    working.studio_state = copy.deepcopy(project.studio_state)
    return working


def _command(project, working, label):
    from .studio_media_commands import MediaGraphCommand
    return MediaGraphCommand(project, working.media_pool, working.video_tracks, working.audio_tracks,
                             working.av_track_groups, label, after_state=working.studio_state)


def _default_render(project, record):
    from ..exports.nested_render import render_record
    return render_record(project, record)


def _inner_tracks(found, start):
    tracks, order = {}, []
    for _index, track, clip in found:
        if track.id not in tracks:
            row = asdict(track)
            row.update(clips=[], locked=False, z_index=len(order))
            tracks[track.id] = row
            order.append(track.id)
        moved = asdict(clip)
        moved["timeline_in_ms"] -= start
        moved["timeline_out_ms"] -= start
        tracks[track.id]["clips"].append(moved)
    return [tracks[identity] for identity in order]


def _with_mattes(found, mattes):
    """The nested clips with the mattes that come along (``clip_matte.for_nest``), bottom track first."""
    from dataclasses import replace
    from .clip_matte import GIVES
    rows = [(index, track, replace(clip, effects={key: value for key, value in clip.effects.items() if key != GIVES})
             if clip.id in mattes["free"] else clip) for index, track, clip in found]
    return sorted([*rows, *mattes["bring"]], key=lambda row: row[0])


def _touches(transition, ids):
    return {transition.get("left_clip_id"), transition.get("right_clip_id")} & ids


def _inner_transitions(project, ids):
    """Transitions wholly between nested clips go with them; their times follow the clips."""
    return [copy.deepcopy(item) for item in project.studio_state.get(TRANSITIONS) or ()
            if isinstance(item, dict) and _touches(item, ids)
            and {item.get("left_clip_id"), item.get("right_clip_id")} - {"", None} <= ids]


def _next_name(project):
    taken = {record.get("name") for record in records(project).values() if isinstance(record, dict)}
    number = len(taken) + 1
    while f"嵌套序列 {number}" in taken:
        number += 1
    return f"嵌套序列 {number}"


def _asset(record):
    from ..projects.studio_project import MediaAsset
    render = record["render"]
    return MediaAsset("nest-" + uuid.uuid4().hex[:12], render["path"], record["name"], render["digest"],
                      record["duration_ms"],
                      {"has_video": True, "width": render["width"], "height": render["height"], "fps": render["fps"],
                       CLIP_KEY: record["id"]},
                      {"has_audio": False})


def _place(project, found, start, end):
    """The lowest track the clips came from when it is free there, else a new track just above them."""
    from .studio_media_pool import create_video_track, reorder_video_track
    lowest = min(index for index, _track, _clip in found)
    track = project.video_tracks[lowest]
    if not any(clip.timeline_in_ms < end and start < clip.timeline_out_ms for clip in track.clips):
        return track
    highest = max(index for index, _track, _clip in found)
    track = create_video_track(project)
    reorder_video_track(project, track.id, highest + 1)
    return track


def nest_command(project, clip_ids, *, name="", playhead_ms=0, render=None):
    """One undo step that turns these clips into a nest and puts the nest where they were.

    Returns ``(command, {'sequence_id', 'track_id', 'clip_id'})``. ValueError when they cannot be nested.
    """
    from ..projects.studio_project import VideoClip
    from . import clip_matte, nest_sound, parenting
    from .studio_media_pool import prune_emptied_tracks, remove_video_clip, sync_linked_av_contract
    reason = refusal(project, clip_ids)
    if reason:
        raise ValueError(reason)
    working = _working(project)
    found, _missing = _located(working, clip_ids)
    ids = {clip.id for _index, _track, clip in found}
    start = min(clip.timeline_in_ms for _index, _track, clip in found)
    end = max(clip.timeline_out_ms for _index, _track, clip in found)
    mattes = clip_matte.for_nest(working, ids, start, end)          # 轨道遮罩: what cuts these layers goes in with them
    if mattes["remove"]:
        from .nested_instances import caption_lock_reason
        reason = caption_lock_reason(project, mattes["remove"])
        if reason:
            raise ValueError(reason)
    leaving = ids | mattes["remove"]
    nest_sound.stay(working, leaving)
    family = parenting.Family.of(working)
    for _index, _track, clip in found:
        ref = family.parent_of(clip.id)
        inside = [one for one in parenting.each_of(ref) if one["clip_id"] in ids] if ref is not None else []
        if inside and ref != parenting.one_of(inside):
            clip.effects = {**clip.effects, parenting.KEY: parenting.one_of(inside)}
        elif ref is not None and not inside:
            parenting.release(working, clip.id, playhead_ms)        # a parent outside the nest: stay where it is
    for _index, _track, clip in mattes["bring"]:
        ref = parenting.ref_of((clip.effects or {}).get(parenting.KEY))
        if ref is not None and ref["clip_id"] not in ids:
            parenting._let_go(clip, family.rig(ref), playhead_ms, parenting.canvas_aspect(working))
    found, _missing = _located(working, clip_ids)
    sequence_id = "nest-" + uuid.uuid4().hex[:12]
    record = dict(version=VERSION, id=sequence_id, name=str(name or "").strip()[:60] or _next_name(working),
                  duration_ms=end - start, video_tracks=_inner_tracks(_with_mattes(found, mattes), start),
                  clip_transitions=_inner_transitions(working, ids))
    for turn in record[TRANSITIONS]:
        for key in ('start_ms', 'end_ms'):
            if key in turn:
                turn[key] -= start
    from .nested_graph import check
    check(working, sequence_id, overrides={sequence_id: record},
          forbidden=((working.studio_state.get('nestedEditor') or {}).get('sequence_id'),))
    nest_sound.verify_locked(project, working, leaving)
    record["render"] = (render or _default_render)(working, record)
    before, left = parenting.Family.of(working), set()
    for _index, track, clip in [*found, *(_located(working, mattes["remove"])[0])]:
        if clip.id not in mattes["keep"]:
            remove_video_clip(working, track.id, clip.id, prune=False)      # ``found`` counts tracks: none may go yet
            left.add(track.id)
    working.studio_state[TRANSITIONS] = [item for item in working.studio_state.get(TRANSITIONS) or ()
                                         if not (isinstance(item, dict) and _touches(item, ids))]
    parenting.release_orphans(working, before, playhead_ms)        # layers that followed a nested clip stay put
    asset = _asset(record)
    working.media_pool.append(asset)
    track = _place(working, found, start, end)
    host = VideoClip(id="clip-" + uuid.uuid4().hex[:12], asset_id=asset.asset_id, source_in_ms=0,
                     source_out_ms=end - start, timeline_in_ms=start, timeline_out_ms=end, audio_enabled=False,
                     effects={CLIP_KEY: {"id": sequence_id}, **clip_matte.gift(mattes["token"])})
    host.validate()
    track.clips.append(host)
    track.clips.sort(key=lambda item: (item.timeline_in_ms, item.id))
    sync_linked_av_contract(working)
    prune_emptied_tracks(working, left)                            # the tracks the nest left empty, now that it has its own
    working.studio_state[KEY] = {**records(working), sequence_id: record}
    nest_sound.verify_locked(project, working, leaving)
    return _command(project, working, LABEL), dict(sequence_id=sequence_id, track_id=track.id, clip_id=host.id)


# ---------------------------------------------------------------- editing a nest

def tracks_from(rows):
    from ..projects.studio_project import VideoClip, VideoTrack, VideoTransform
    return [VideoTrack(**{**dict(row), "clips": [VideoClip(**{**dict(clip), "transform": VideoTransform(**dict(clip.get("transform") or {}))})
                                                 for clip in row.get("clips") or ()]})
            for row in rows]


def subproject(project, sequence_id):
    """The nest as a project of its own, for the nested editor: its tracks, the media pool, no captions."""
    from ..projects.studio_project import SubtitleProject
    record = record_of(project, sequence_id)
    if record is None:
        raise KeyError(sequence_id)
    from .nested_graph import check
    editor = project.studio_state.get('nestedEditor') or {}
    ancestors = list(editor.get('ancestors', ()))
    if editor.get('sequence_id'):
        ancestors.append(editor['sequence_id'])
    check(project, sequence_id, forbidden=ancestors)
    payload = project.to_dict()
    opened = {key: _digest_of(value) for key, value in records(project).items()}      # to see later what changed inside
    state = {KEY: copy.deepcopy(records(project)), TRANSITIONS: copy.deepcopy(record.get(TRANSITIONS) or []),
             "nestedEditor": {"sequence_id": record["id"], "name": record["name"], "opened": opened, "ancestors": ancestors}}
    for key in ("canvas_background", "project_name", CODE):
        if key in project.studio_state:
            state[key] = copy.deepcopy(project.studio_state[key])
    payload.update(cues=[], audio_tracks=[], av_track_groups=[], video_tracks=copy.deepcopy(record["video_tracks"]),
                   studio_state=state, project_id="nested-" + uuid.uuid4().hex,   # its own autosave, never the main one's
                   edit_sequence={})                        # the main recording track's cuts are not the nest's
    inner = SubtitleProject.from_dict(payload)
    inner.validate()
    return inner


def write_back_command(project, sequence_id, edited, *, render=None, label=EDIT_LABEL):
    """One undo step that takes the edited nest back into the main sequence and draws it again."""
    if (edited.studio_state.get("nestedEditor") or {}).get("sequence_id") != sequence_id:
        raise ValueError("工程不属于当前嵌套序列，未写回")
    record = record_of(project, sequence_id)
    if record is None:
        raise KeyError(sequence_id)
    working = _working(project)
    known = {asset.asset_id for asset in working.media_pool}
    working.media_pool.extend(copy.deepcopy(asset) for asset in edited.media_pool if asset.asset_id not in known)
    # Nests made or edited inside this one (their own windows wrote them into ``edited``): their records and
    # pictures come along, before this nest is drawn again with them.
    inside = changed_inside(edited, sequence_id)
    newer = {asset.asset_id: asset for asset in edited.media_pool}
    for asset in working.media_pool:
        source = newer.get(asset.asset_id)
        if source is not None and (asset.video_metadata or {}).get(CLIP_KEY) in inside:
            asset.canonical_source, asset.fingerprint, asset.duration_ms = (source.canonical_source, source.fingerprint,
                                                                            source.duration_ms)
    working.studio_state[KEY] = {**records(working), **inside}
    if edited.studio_state.get(CODE):                             # clips drawn from code inside: what they were drawn from
        working.studio_state[CODE] = {**(working.studio_state.get(CODE) or {}), **copy.deepcopy(edited.studio_state[CODE])}
    tracks = [asdict(track) for track in edited.video_tracks if track.clips]
    duration = max((clip["timeline_out_ms"] for track in tracks for clip in track["clips"]), default=0)
    if duration <= 0:
        raise ValueError("嵌套序列里没有片段了")
    updated = dict(copy.deepcopy(record), video_tracks=tracks, duration_ms=duration,
                   clip_transitions=copy.deepcopy(edited.studio_state.get(TRANSITIONS) or []))
    from .nested_instances import validate_write, refresh_parents
    parents, lengths = validate_write(project, working, edited, updated, inside)
    updated["render"] = (render or _default_render)(working, updated)
    for asset in working.media_pool:
        if (asset.video_metadata or {}).get(CLIP_KEY) == sequence_id:
            asset.canonical_source, asset.fingerprint, asset.duration_ms = (updated["render"]["path"],
                                                                            updated["render"]["digest"], duration)
    # An edited descendant can also have instances on the main timeline.
    for sid, end in lengths.items():
        for _track, clip in host_clips(working, sid):
            if clip.source_out_ms > end:
                clip.source_out_ms = end
                clip.timeline_out_ms = clip.timeline_in_ms + round((end - clip.source_in_ms) / clip.playback_rate)
    working.studio_state[KEY] = {**records(working), sequence_id: updated}
    refresh_parents(working, parents)
    return _command(project, working, label)


def changed_inside(edited, sequence_id):
    """Nests made or redrawn in the nest editor since it opened (besides the nest itself), as copies."""
    opened = ((edited.studio_state or {}).get("nestedEditor") or {}).get("opened") or {}
    return {key: copy.deepcopy(value) for key, value in records(edited).items()
            if key != sequence_id and _digest_of(value) != opened.get(key)}


def _digest_of(record):
    return str(((record or {}).get("render") or {}).get("digest") or "") if isinstance(record, dict) else ""
