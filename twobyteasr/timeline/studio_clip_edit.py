"""Atomic video-lane edits over the existing graph and primary sequence.

Times are integer project milliseconds. Captions are independent project-time
objects; their immutable source archive and acoustic receipts remain available.
A ripple resolves one range and applies it once to eligible video, linked audio,
and unlocked caption tracks in one undo transaction.
"""
from __future__ import annotations

import copy
import marshal
import uuid
from dataclasses import replace
from fractions import Fraction

from PySide6.QtGui import QUndoCommand

from . import further_sounds, grade_cut, nest_sound
from ..playback.chapter_progress_bar import follow_film
from .selection_scope import kept_selection
from .studio_edit_sequence import EditSequenceRuntime, VideoSegment, sequence_of, replace_runtime_sequence
from .studio_media_pool import primary_video_track_id, track_by_id, asset_by_id
from ..projects.studio_project import AudioClip, VideoClip, normalize_clip_effects, span_fits_speed, sync_linked_av_contract
from ..projects.studio_runtime_state import DirtyDomain as D, state_for, _json_snapshot, encode_snapshot


_MEDIA_EDIT_DIRTY = (D.VIDEO_TRACKS | D.AUDIO_TRACKS | D.MEDIA_TIMING | D.VIDEO_COMPOSITION |
                     D.SEQUENCE_STRUCTURE | D.TIMELINE_INDEX | D.TIMELINE_PIXELS | D.QC | D.AUTOSAVE)
_CAPTION_EDIT_DIRTY = (_MEDIA_EDIT_DIRTY | D.CUE_MODEL | D.CUE_CONTENT | D.CUE_TIMING |
                       D.NATIVE_SUBTITLE | D.ADVANCED_PREVIEW | D.PROJECT_METADATA)


def _rate(clip):
    return Fraction(str(clip.playback_rate or 1.0))


def media_edit_limit(asset):
    """GIF cycles repeat (and a picture or a made layer holds) within an explicitly finite, undoable clip span."""
    from .held_pictures import ENDLESS, held
    return ENDLESS if held(asset) else asset.duration_ms


def trim_bounds(clip, asset_duration, asset=None):
    """Where the clip's edges may be pulled to. ``asset``: a held picture has no beginning to stop at."""
    from .held_pictures import head_room
    rate = _rate(clip)
    return (0 if asset is not None and head_room(clip, asset) else max(0, clip.timeline_in_ms - int(Fraction(clip.source_in_ms) / rate)),
            clip.timeline_out_ms + int(Fraction(max(0, asset_duration - clip.source_out_ms)) / rate))


def lane_gap(project, track_id, time_ms):
    """Only bounded leading/interior gaps; never the infinite tail viewport."""
    cursor = 0
    track = next((t for t in project.audio_tracks if t.id == track_id), None)
    if track is None:
        track = track_by_id(project, track_id)
    for clip in sorted(track.clips, key=lambda c: (c.timeline_in_ms, c.id)):
        if cursor <= time_ms < clip.timeline_in_ms:
            return cursor, clip.timeline_in_ms
        if clip.timeline_in_ms <= time_ms < clip.timeline_out_ms:
            return None
        cursor = max(cursor, clip.timeline_out_ms)
    return None


def _editable(project, track_id, *, clip_ids=None):
    track = track_by_id(project, track_id)
    if video_track_locked(project, track):
        raise ValueError(f'视频轨 {track.id}（{track.name or track.id}）已锁定，请先解锁')
    for group in project.av_track_groups:
        if group.linked and group.video_track_id == track_id:
            sound = next((a for a in project.audio_tracks if a.id == group.audio_track_id), None)
            involved = set(clip_ids) if clip_ids is not None else {c.id for c in track.clips}
            touches_audio = sound is not None and any(c.linked_video_clip_id in involved for c in sound.clips)
            if sound and sound.locked and touches_audio:
                raise ValueError(f'关联音轨 {sound.id}（{sound.name or sound.id}）已锁定，请先解锁')
    return track


def video_track_locked(project, track):
    from ..projects.field_flags import flag
    return flag(track.locked)


_PICTURE_FIELDS = frozenset({'transform', 'effects'})


def _picture_only(before, after):
    """True when ``after`` is ``before`` with only its picture changed (effects, transform): its linked sound stays."""
    if after is None or type(after) is not type(before):
        return False
    old, new = vars(before), vars(after)
    return old.keys() == new.keys() and all(old[key] == new[key] for key in old if key not in _PICTURE_FIELDS)


def _split_preserves_captions(project):
    return (project.render_settings.get("_cue_domain") == "timeline"
            and not project.studio_state.get("link_imports"))


def _settings_now(project, root):
    """``studio_state`` without its caption fields, as it is now. ``root.light`` is from when the project was opened."""
    bank = getattr(vars(project).get('_formal_owner'), 'banks', {}).get('studio_state')
    if bank is None:
        return marshal.loads(root.light)
    from ..projects.edit_journal import KEY as journal
    from .studio_caption_timeline import KEY
    return {key: bank.peek(key) for key in bank if key not in (KEY, 'term_word_overrides', 'cue_statuses', journal)}


def _working_copy(project, *, independent=True, preserve_captions=False, ripple_receipts=False):
    working = copy.copy(project)
    # The draft has a separately prepared edit sequence. Any state lookup
    # during preflight must also be scoped to the draft.
    if hasattr(working, "_studio_state_runtime"):
        del working._studio_state_runtime
    # A draft may only be a look at a drag: what it notes on the sources stays with it until it is committed.
    working.media_pool = [further_sounds.own_notes(asset) for asset in project.media_pool]
    # studio_state/render_settings are JSON-shaped; the marshal round trip is
    # ~4x faster than deepcopy for thousands of caption receipts.
    from ..projects.document_read import state_copy
    from .studio_caption_timeline import KEY
    receipts = project.studio_state.get(KEY)
    if preserve_captions and not ripple_receipts:
        working.studio_state = _json_snapshot(state_copy(project.studio_state, without=(KEY,)))
        if receipts is not None:
            working.studio_state[KEY] = receipts
        working._media_only_captions = True
    elif ripple_receipts and isinstance(receipts,dict) and isinstance(receipts.get('instances'),dict):
        # Canonical ripple replaces every receipt it changes. The original
        # source archive and the untouched word lists remain read-only.
        working.studio_state = _json_snapshot(state_copy(project.studio_state, without=(KEY,)))
        working.studio_state[KEY] = dict(receipts, instances=dict(receipts['instances']))
    else:
        working.studio_state = _json_snapshot(project.studio_state)
    if not preserve_captions:
        working.cues = copy.deepcopy(project.cues)
    working.render_settings = _json_snapshot(project.render_settings)
    working.video_tracks, working.audio_tracks, working.av_track_groups, sequence = _snapshot(project)
    # Older hydration may have materialized a clip ID independently from the
    # captured edit-sequence ID. Prove ownership BEFORE changing geometry;
    # after a razor the right child's ancestry cannot recover that relation.
    from ..projects.studio_project import _normalized_media_source
    primary = next((t for t in working.video_tracks if t.id == primary_video_track_id(project)), None)
    if primary:
        normalized_paths = {}

        def source_geometry(source, item):
            if source not in normalized_paths:
                normalized_paths[source] = _normalized_media_source(source)
            return (normalized_paths[source], item.source_in_ms, item.source_out_ms,
                    item.timeline_in_ms, item.timeline_out_ms)

        origins_by_geometry = {}
        for segment in sequence.segments:
            key = source_geometry(segment.source_path or sequence.source_path, segment)
            origins_by_geometry.setdefault(key, []).append(segment.id)
        for clip in primary.clips:
            source = asset_by_id(project, clip.asset_id).canonical_source
            matches = origins_by_geometry.get(source_geometry(source, clip), ())
            if len(matches) == 1 and matches[0] != clip.id:
                origin = matches[0]
                sequence.segment_lineage[clip.id] = list(dict.fromkeys([
                    *sequence.segment_lineage.get(clip.id, []), origin,
                    *sequence.segment_lineage.get(origin, [])]))
    working._edit_sequence_runtime = EditSequenceRuntime(sequence)
    from .studio_caption_timeline import ensure_independent_captions
    if independent:
        ensure_independent_captions(working)
    return working


def _finalize_edit(project, working, label, *, page=None, playhead_after=None,
                   locked_speakers=(), changed=None, rigid_shifts=None, returning_translations=None):
    """Validate the complete result, including changes made by AV materialization."""
    sequence = sequence_of(working)
    primary_id = primary_video_track_id(working)
    primary = next((t for t in working.video_tracks if t.id == primary_id), None)
    if primary:
        sequence.segments = [VideoSegment(c.id, asset_by_id(working, c.asset_id).canonical_source,
            c.source_in_ms, c.source_out_ms, c.timeline_in_ms, c.timeline_out_ms) for c in primary.clips]
        sequence.empty_timeline = not sequence.segments
        sequence.video_track_locked = primary.locked
    sequence.validate()
    working._edit_sequence_runtime.reindex(validate=False)
    if project.studio_state.get("link_imports"):
        from .link_timing import remap_download_captions
        remap_download_captions(project, working)
        if returning_translations is not None:
            from .studio_caption_timeline import note_followed_pieces
            note_followed_pieces(working)
    sync_linked_av_contract(working)
    try:
        from .studio_transitions import reconcile_transitions
    except ImportError:
        pass
    else:
        reconcile_transitions(working, project)
    for original in project.video_tracks:
        after = next((t for t in working.video_tracks if t.id == original.id), None)
        if after is None:
            _editable(project, original.id)
            continue
        if original != after:
            after_clips = {c.id:c for c in after.clips}
            # 2026-12-10 (user: Looks 确定 did nothing): a change to a clip's picture only (effects, transform)
            # leaves its linked sound where it is, so a locked sound track no longer refuses it (as on the 视频
            # page). A clip moved, trimmed, retimed or removed still asks; a change to a locked sound track is
            # refused below either way.
            affected = {c.id for c in original.clips if c != after_clips.get(c.id)
                        and not _picture_only(c, after_clips.get(c.id))}
            _editable(project, original.id, clip_ids=affected)
            _check_collisions(original, after)
    from .studio_media_pool import prune_emptied_tracks
    occupied = {t.id for tracks in (project.video_tracks, project.audio_tracks) for t in tracks if t.clips}
    if any(t.id in occupied and not t.clips for tracks in (working.video_tracks, working.audio_tracks) for t in tracks):
        prune_emptied_tracks(working, occupied)
    sounds = {t.id: t for t in working.audio_tracks}
    for original in project.audio_tracks:
        if original.locked and original != sounds.get(original.id):
            raise ValueError(f'关联音轨 {original.name or original.id} 已锁定，请先解锁')
    # The commit's validation numbers the picture lanes, puts every lane in time order and
    # writes out the effects a new clip does not say.
    # The step's history record has to describe that, or it can never be walked back.
    for index, track in enumerate(working.video_tracks):
        track.z_index = index
        for clip in track.clips:
            clip.effects = normalize_clip_effects(clip.effects)
    for track in (*working.video_tracks, *working.audio_tracks):
        track.clips.sort(key=lambda c: (c.timeline_in_ms, c.timeline_out_ms, c.id))
    from .studio_edit_sequence import timeline_duration_ms
    duration = timeline_duration_ms(working)
    for name in ('in_point_ms', 'out_point_ms'):
        value = getattr(sequence, name)
        if value is not None:
            setattr(sequence, name, min(max(0, value), duration))
    if sequence.in_point_ms is not None and sequence.out_point_ms is not None and sequence.out_point_ms <= sequence.in_point_ms:
        sequence.in_point_ms = sequence.out_point_ms = None
    from ..caption_style.caption_parents import hand_over
    from .parenting import hand_over as hand_over_layers
    working._handover = hand_over_layers(working, project)
    hand_over(working, working._handover)
    command = ClipEditCommand(project, working, label, page, playhead_after, changed, rigid_shifts=rigid_shifts,
                              returning_translations=returning_translations)
    command.handed = working._handover.handed
    return command


def playhead_edit_command(project, action, time_ms, *, page=None, locked_speakers=(), target_track_id=''):
    command, _ = _prepare_playhead_edit(project, action, time_ms, page, locked_speakers, target_track_id)
    return command


def push_playhead_edit(stack, project, action, time_ms, *, page=None):
    """Consume the preflight result only inside this immediate undo-stack push."""
    command, draft = _prepare_playhead_edit(project, action, time_ms, page, (), '')
    if draft is None:
        stack.push(command)
    else:
        command._first_draft = draft
        try:
            stack.push(command)
        finally:
            command._first_draft = None


def _prepare_playhead_edit(project, action, time_ms, page, locked_speakers, target_track_id):
    """Split all covering video; Q/W resolve only one interval before ripple."""
    point = int(time_ms)
    tracks = [t for t in project.video_tracks if not video_track_locked(project, t)]
    if action == 'split':
        targets = [(t.id, c.id) for t in tracks for c in t.clips
                   if c.timeline_in_ms < point < c.timeline_out_ms]
        if not targets:
            raise ValueError('播放头没有可切开的未锁定视频片段，或已在剪辑边界')
        from .razor_splice import RazorSplice
        pairs = [(track, clip) for track in tracks for clip in track.clips if clip.timeline_in_ms < point < clip.timeline_out_ms]
        for track, clip in pairs:
            _editable(project, track.id, clip_ids=(clip.id,))
        sounds = nest_sound.cut_by(project, {clip.id for _track, clip in pairs}, point)
        command = None if sounds else RazorSplice.prepare_many(project, pairs, point, page)
        if command is not None:
            return command, None
        from .caption_revision import current
        root=current(project)
        if root is not None and getattr(vars(project).get('_formal_owner'),'studio_bound',False):
            from ..projects.save_ownership import access
            with access(project):
                media=copy.copy(project)
            vars(media).pop('_caption_revision',None)
            vars(media).pop('_studio_state_runtime',None)
            media.cues,media.studio_state,media.generation_metadata=[],_settings_now(project,root),{}
            media._caption_extent=root.tree.max_end_ms
            command,draft=_prepare_playhead_edit(media,action,time_ms,page,locked_speakers,target_track_id)
            command.project=project
            command._preserved_caption_root=root
            return command,draft
        working = _working_copy(project, independent=False, preserve_captions=_split_preserves_captions(project))
        for track_id, clip_id in targets:
            _editable(project, track_id, clip_ids=(clip_id,))
            track = track_by_id(working, track_id)
            _split(working, track, next(c for c in track.clips if c.id == clip_id), point)
            track.clips.sort(key=lambda c: (c.timeline_in_ms, c.id))
        _split_sounds(working, sounds, point)
        return _finalize_edit(project, working, '拆分视频片段', page=page,
                              locked_speakers=locked_speakers), None
    if action not in {'ripple_start', 'ripple_end'}:
        raise ValueError('未知播放头编辑操作')
    from .studio_ripple_target import resolve
    target = resolve(project, point, action == 'ripple_start',
                     timeline=page.timeline if page else None, track_id=target_track_id, locked_speakers=locked_speakers)
    start, end = target.start, target.end
    return _prepare_ripple_ranges(project, [(start, end)], page=page,
        locked_speakers=locked_speakers, video_ids=target.video_ids,
        empty_project_gap=target.gap, include_independent_audio=target.independent_audio,
        label=f'{"Q" if action == "ripple_start" else "W"} 波纹删除 {start / 1000:.3f}–{end / 1000:.3f} 秒')


def merge_ranges(ranges):
    merged = []
    for a, b in sorted((max(0, int(a)), int(b)) for a, b in ranges if int(b) > max(0, int(a))):
        if merged and a <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(b, merged[-1][1]))
        else:
            merged.append((a, b))
    return merged


def sound_piece(sequence, clip):
    """The second piece of a sound cut on its own: a copy with its own ID that remembers what it was cut from."""
    piece = copy.copy(clip)
    piece.id = 'audio-' + uuid.uuid4().hex[:12]
    sequence.segment_lineage[piece.id] = list(dict.fromkeys([clip.id, *sequence.segment_lineage.get(clip.id, ())]))
    return piece


def _close(value, a, b):
    """Where a moment lies once ``[a, b)`` is cut out."""
    return value if value < a else a if value < b else value - (b - a)


def _ripple_markers(sequence, a, b):
    """A marker goes with the picture it points at; one inside ``[a, b)`` ends up at the cut."""
    sequence.markers = [replace(mark, time_ms=_close(mark.time_ms, a, b)) if mark.time_ms > a else mark for mark in sequence.markers]


def _rippled_sound(project, video_ids, independent, gap):
    """``(moving, apart)``: the audio lanes that move with a ripple, and those whose stand-alone clips it slices.

    A separated voice stands in for the lane it was made from, so it goes, or stays, with that lane."""
    owners = {g.audio_track_id: g.video_track_id for g in project.av_track_groups if g.linked and g.video_track_id}
    owners.update((t.id, t.linked_video_track_id) for t in project.audio_tracks if t.stream_ordinal >= 0)
    free = [t for t in project.audio_tracks if not t.locked]
    moving = {t.id for t in free if gap or (owners[t.id] in video_ids if t.id in owners else independent)}
    apart = {t.id for t in free if independent and t.stream_ordinal < 0}
    known = {t.id for t in project.audio_tracks}
    for row in project.studio_state.get('audio_stem_replacements', ()):
        if row['source'] in moving:
            moving.update(row['lanes'])
            if not gap:
                apart.update(row['lanes'])
        elif row['source'] in known:
            moving.difference_update(row['lanes'])
            apart.difference_update(row['lanes'])
    return moving, apart


def _ripple_sound_settings(working, a, b, moving):
    """Volume curves and the ranges of separated voices are kept in project time: cut the same time out of them."""
    from .audio_keyframes import KEY, KINDS, GainCurve
    state = working.studio_state
    for lane, record in state.get(KEY, {}).items():
        if lane in moving:
            record.update({kind: GainCurve.from_rows(record[kind]).without(a, b).rows() for kind in KINDS if kind in record})
    if rows := state.get('audio_stem_replacements'):
        moved = [{**row, 'start': _close(row['start'], a, b), 'end': _close(row['end'], a, b)}
                 if row['source'] in moving else row for row in rows]
        state['audio_stem_replacements'] = [row for row in moved if row['start'] < row['end']]


def _ripple_independent_audio(working, a, b, lanes, only=None):
    """Linked streams are rebuilt from picture. Slice only stand-alone sound here, or only these clips of it (a piece cut off one joins them)."""
    linked = {g.id for g in working.av_track_groups if g.linked}
    for track in working.audio_tracks:
        if track.id not in lanes:
            continue
        kept = []
        for clip in track.clips:
            start, end = clip.timeline_in_ms, clip.timeline_out_ms
            if end <= a or (clip.linked_video_clip_id and clip.link_group_id in linked) or (only is not None and clip.id not in only):
                kept.append(clip)
                continue
            if start >= b:
                _shift(clip, a - b)
                kept.append(clip)
                continue
            if start < a:
                left = copy.copy(clip)
                left.timeline_out_ms = a
                left.source_out_ms = clip.source_in_ms + round((a - start) * _rate(clip))
                if left.source_out_ms > left.source_in_ms:
                    kept.append(left)
            if end > b:
                right = sound_piece(sequence_of(working), clip) if start < a else copy.copy(clip)
                right.source_in_ms = _settled_cut(clip.source_in_ms + round((b - start) * _rate(clip)),
                    (end - b, lambda cut: clip.source_out_ms - cut, float(clip.playback_rate or 1.0)))
                right.timeline_in_ms, right.timeline_out_ms = a, end + a - b
                if right.source_out_ms > right.source_in_ms:
                    kept.append(right)
                    if only is not None:
                        only.add(right.id)
        track.clips = kept


def ripple_ranges_command(project, ranges, *, page=None, locked_speakers=(), label='压缩口播停顿', empty_project_gap=False,
                          include_independent_audio=False):
    command, _ = _prepare_ripple_ranges(project, ranges, page=page, locked_speakers=locked_speakers,
                                        label=label, empty_project_gap=empty_project_gap,
                                        include_independent_audio=include_independent_audio)
    return command


from ..projects.save_ownership import reads_owned_project


@reads_owned_project
def _prepare_ripple_ranges(project, ranges, *, page=None, locked_speakers=(), label, empty_project_gap=False,
                           include_independent_audio=False, video_ids=None, set_aside=None):
    ranges = merge_ranges(ranges)
    if not ranges:
        raise ValueError('没有可删除的有效区间')
    from . import set_aside_captions
    if set_aside is None:
        set_aside = set_aside_captions.waiting(project)
    from .caption_revision import available
    before = available(project)
    if before is not None:
        from .studio_caption_timeline import DISABLED_KEY
        light = _settings_now(project, before)
        locked = set(locked_speakers) | set(light.get('locked_speakers', ())) | set(light.get(DISABLED_KEY, ()))
        if page is not None:
            locked.update(getattr(page.timeline, 'locked_speakers', ()))
        after = before
        for a, b in reversed(ranges):
            after = after.cut(a, b, locked)
        after.bind_translations(before)
        from .managed_handoffs import after_cut
        after = after_cut(project, before, after, locked)
        media = copy.copy(project)
        vars(media).pop('_caption_revision', None)
        media.cues, media.studio_state, media.generation_metadata = [], light, {}
        media._caption_extent = after.tree.max_end_ms
        command, draft = _prepare_ripple_ranges(media, ranges, page=page, locked_speakers=locked_speakers,
                                               label=label, empty_project_gap=empty_project_gap,
                                               include_independent_audio=include_independent_audio,
                                               video_ids=video_ids, set_aside=set_aside)
        from ..caption_style.caption_parents import handed_over
        after = handed_over(after, draft._handover)
        command.project = project
        command.caption_roots = before, after
        command.before_cues, command.after_cues = before.tree, after.tree
        command.root_ranges = tuple((a, max(b,before.tree.max_end_ms)) for a,b in ranges)
        _hand_typed_after_cut(command, before, after)
        command.skipped_caption_speakers = frozenset(locked.intersection(before.tree.lanes))
        return command, draft
    shared_cues = _split_preserves_captions(project)
    working = _working_copy(project, preserve_captions=shared_cues, ripple_receipts=shared_cues)
    track_ids = ([t.id for t in project.video_tracks if not video_track_locked(project, t)]
                 if video_ids is None else video_ids)
    if not track_ids and not include_independent_audio and not empty_project_gap:
        raise ValueError('视频轨道均已锁定，请先解锁')
    point = int(page.timeline.playhead_ms) if page else None
    sequence = sequence_of(working)
    from .studio_caption_timeline import ripple_caption_range, locked_caption_speakers
    locked = locked_caption_speakers(project, page, locked_speakers)
    set_aside_captions.note(working.studio_state, set_aside, 'cut', locked=locked, ranges=[[a, b] for a, b in ranges])
    skipped = set()
    # A single canonical cut has exactly one old interval and offset for
    # each rigidly shifted row. A compound or legacy edit uses the full diff.
    rigid_shifts = {} if shared_cues and len(ranges) == 1 else None
    moving, apart = _rippled_sound(project, track_ids, include_independent_audio, empty_project_gap)
    main_clips = [clip for track in project.video_tracks if track.id == primary_video_track_id(project) for clip in track.clips]
    # The sound of a nest, where the stand-alone sound around it stays. Pieces cut off it join the set.
    nested = set() if empty_project_gap else nest_sound.going_with(
        project, (clip.id for track in project.video_tracks if track.id in track_ids for clip in track.clips))
    # Descending original-time intervals keep every yet-to-apply timestamp valid.
    for a, b in reversed(ranges):
        skipped.update(ripple_caption_range(working, a, b, locked=locked, shared_cues=shared_cues,
                                           rigid_shifts=rigid_shifts))
        for track_id in track_ids:
            track = track_by_id(working, track_id)
            if not any(c.timeline_out_ms > a for c in track.clips):
                continue
            _editable(project, track_id, clip_ids=None if video_ids is None else
                      (c.id for c in track.clips if c.timeline_out_ms > a))
            for clip in list(track.clips):
                if clip.timeline_in_ms < a < clip.timeline_out_ms:
                    _split(working, track, clip, a)
            for clip in list(track.clips):
                if clip.timeline_in_ms < b < clip.timeline_out_ms:
                    _split(working, track, clip, b)
            track.clips = [c for c in track.clips if not (a <= c.timeline_in_ms and c.timeline_out_ms <= b)]
            for clip in track.clips:
                if clip.timeline_in_ms >= b:
                    _shift(clip, a - b)
            track.clips.sort(key=lambda c: (c.timeline_in_ms, c.id))
        if apart:
            _ripple_independent_audio(working, a, b, apart)
        elif empty_project_gap:
            for track in working.audio_tracks:
                for clip in track.clips:
                    if clip.timeline_in_ms >= b:
                        _shift(clip, a-b)
        alone = set()
        if nested:
            later = {track.id: {clip.id for clip in track.clips if clip.timeline_out_ms > a}
                     for track in working.audio_tracks if track.id not in apart}
            alone = {track_id for track_id, clips in later.items() if clips and clips <= nested}
            _ripple_independent_audio(working, a, b, later, nested)
        _ripple_sound_settings(working, a, b, moving | alone)
        if point is not None:
            point = _close(point, a, b)
        if primary_video_track_id(working) in track_ids:
            for name in ('in_point_ms', 'out_point_ms'):
                value = getattr(sequence, name)
                if value is not None:
                    setattr(sequence, name, _close(value, a, b))
        # Markers and chapters stay only with a main picture that stays: a locked one that goes on after the cut.
        if primary_video_track_id(working) in track_ids or not any(clip.timeline_out_ms > a for clip in main_clips):
            _ripple_markers(sequence, a, b)
            follow_film(working.studio_state, lambda time: _close(time, a, b))
    command = _finalize_edit(project, working, label, page=page, playhead_after=point,
                             locked_speakers=locked_speakers, rigid_shifts=rigid_shifts)
    command.skipped_caption_speakers = frozenset(skipped)
    return command, working if shared_cues else None


def _hand_typed_after_cut(command, before, after):
    """A ripple through a caption with typed text: what is left of it, on either side, stays typed."""
    from .hand_typed import HandedOn, is_typed, typed_texts, KEY as TYPED
    manual = typed_texts(command.project)
    if not manual:
        return
    steps, node = [], after
    while node is not before:
        steps.append(node)
        node = node.parent
    owners = {}             # a caption made by these cuts: the one it was before them
    for step in reversed(steps):
        for key, packed in step.wire_geometry.items():
            for row in marshal.loads(packed):
                owners[row['id']] = owners.get(key, key)
    pairs = [((before.tree.get_by_id(origin),), (row,)) for key, origin in owners.items()
             if is_typed(manual, origin) and (row := after.tree.get_by_id(key)) is not None]
    typed = HandedOn(command.project, pairs, typed=True)
    if typed:
        command.state_keys = command.state_keys | {TYPED}
        command.before_state[TYPED] = encode_snapshot(dict(manual))
        command.after_state[TYPED] = encode_snapshot(typed.values(manual, True))


def reassign_clips_command(project, source_track_id, target_track_id, clip_ids, *,
                           start=None, append=False, page=None, locked_speakers=(), new_track_index=None):
    """Move clips to another track. ``new_track_index`` (2026-12-09, user: dragging up or down onto a
    taken spot should make a track as Premiere does) puts them on a new track made at that place in
    ``video_tracks`` (0 is the bottom); ``target_track_id`` is then not read."""
    source = _editable(project, source_track_id)
    target = _editable(project, target_track_id) if new_track_index is None else None
    ids = set(clip_ids)
    selected = [c for c in source.clips if c.id in ids]
    if not selected or {c.id for c in selected} != ids:
        raise ValueError('所选片段已改变，请重新选择')
    origin = min(c.timeline_in_ms for c in selected)
    start = max((c.timeline_out_ms for c in target.clips if c.id not in ids), default=0) if append else int(start)
    if start < 0:
        raise ValueError('片段不能移动到负时间')
    working = _working_copy(project)
    if new_track_index is not None:
        from .studio_media_pool import create_video_track
        made = create_video_track(working, synchronize=False)
        working.video_tracks.remove(made)
        # The main picture stays the bottom lane.
        low = 1 if working.video_tracks and working.video_tracks[0].id == primary_video_track_id(project) else 0
        working.video_tracks.insert(max(low, min(int(new_track_index), len(working.video_tracks))), made)
        for index, track in enumerate(working.video_tracks):
            track.z_index = index
        target_track_id = made.id
        # Still empty, it gets an audio row for clips that bring sound; a silent track loses it in _finalize_edit.
        sync_linked_av_contract(working)
    source, target = track_by_id(working, source_track_id), track_by_id(working, target_track_id)
    if working.render_settings.get('_cue_domain') != 'timeline' and source_track_id == primary_video_track_id(project) and target_track_id != source_track_id:
        # Record proven instance ownership before it leaves the legacy V1 view.
        working.studio_state['caption_bound_clip_ids'] = sorted(set(
            working.studio_state.get('caption_bound_clip_ids', [])) | ids)
    moving = [c for c in source.clips if c.id in ids]
    source.clips = [c for c in source.clips if c.id not in ids]
    for clip in moving:
        _shift(clip, start - origin)
    nest_sound.shift(working, nest_sound.going_with(project, ids), start - origin)
    target.clips.extend(moving)
    target.clips.sort(key=lambda c: (c.timeline_in_ms, c.id))
    if source_track_id != target_track_id:
        groups = {g.video_track_id: g for g in working.av_track_groups}
        source_group, target_group = groups.get(source_track_id), groups.get(target_track_id)
        if source_group and source_group.linked:
            if not target_group or not target_group.linked:
                raise ValueError('目标轨道音频已解除链接，无法保持原音视频关系')
            source_audio = next(t for t in working.audio_tracks if t.id == source_group.audio_track_id)
            target_audio = next(t for t in working.audio_tracks if t.id == target_group.audio_track_id)
            audio_clips = [c for c in source_audio.clips if c.linked_video_clip_id in ids]
            source_audio.clips = [c for c in source_audio.clips if c.linked_video_clip_id not in ids]
            for clip in audio_clips:
                clip.link_group_id = target_group.id
            target_audio.clips.extend(audio_clips)
        further_sounds.take_along(working, source_track_id, target_track_id, ids)
    return _finalize_edit(project, working, '移到 V1 并接在末尾' if append else
                          '移到新建的视频轨' if new_track_index is not None else '视频片段换轨',
                          page=page, locked_speakers=locked_speakers)


def preview_clip_edit(project, drag, locked_speakers=()):
    """Use the commit preflight without publishing state or touching undo history.

    The returned snapshot owns both video and audio geometry. Source peaks and
    decoded media are deliberately absent: they remain in their existing caches.
    """
    source = drag['track_id']
    target = drag.get('target_track_id') or source
    ids = set(drag.get('group_intervals', {})) | {drag['clip_id']}
    if drag['mode'] == 'move' and drag.get('new_track_index') is not None:
        # Checked like the commit, but the lanes are not redrawn until the drop: a lane that
        # appeared under the pointer would change what the pointer is over.
        earliest = min((a for a, b in drag.get('group_intervals', {}).values()), default=drag['origin_in'])
        reassign_clips_command(project, source, '', ids, start=drag['preview_in'] - (drag['origin_in'] - earliest),
                               locked_speakers=locked_speakers, new_track_index=drag['new_track_index'])
        return None
    if drag['mode'] == 'move' and target != source:
        earliest = min((a for a, b in drag.get('group_intervals', {}).values()), default=drag['origin_in'])
        command = reassign_clips_command(project, source, target, ids,
            start=drag['preview_in'] - (drag['origin_in'] - earliest), locked_speakers=locked_speakers)
        return command.after
    # Pointer motion owns only media geometry. Building a QUndoCommand here
    # copied all caption receipts three times and projected the whole project
    # for every mouse event. The actual release still uses the full preflight.
    _editable(project, source)
    working = copy.copy(project)
    from ..projects.document_read import state_copy
    working.studio_state = state_copy(project.studio_state)
    videos, audios, groups, sequence = _snapshot(project)
    working.video_tracks, working.audio_tracks, working.av_track_groups = videos, audios, groups
    working._edit_sequence_runtime = EditSequenceRuntime(sequence)
    track = track_by_id(working, source)
    clip = next(c for c in track.clips if c.id == drag['clip_id'])
    if drag['mode'] == 'move':
        delta = drag['preview_in'] - drag['origin_in']
        for item in track.clips:
            if item.id in ids:
                _shift(item, delta)
        nest_sound.shift(working, nest_sound.going_with(project, ids), delta)
    else:
        trim_picture(working, clip, drag['preview_in'], drag['preview_out'], asset_by_id(project, clip.asset_id))
    track.clips.sort(key=lambda c: (c.timeline_in_ms, c.id))
    _check_collisions(track_by_id(project, source), track)
    if source == primary_video_track_id(project):
        sequence.segments = [VideoSegment(c.id, asset_by_id(project, c.asset_id).canonical_source,
            c.source_in_ms, c.source_out_ms, c.timeline_in_ms, c.timeline_out_ms) for c in track.clips]
    sync_linked_av_contract(working)
    sounds = {t.id: t for t in audios}
    for original in project.audio_tracks:
        if original.locked and original != sounds.get(original.id):
            raise ValueError(f'关联音轨 {original.name or original.id} 已锁定，请先解锁')
    return videos, audios, groups, sequence


def _trim(clip, start, end, asset):
    from .held_pictures import begin_earlier, head_room
    asset_duration = media_edit_limit(asset)
    low, high = trim_bounds(clip, asset_duration, asset)
    start, end = int(start), int(end)
    if start < low or end > high or end <= start:
        raise ValueError('裁切超出可用素材范围或片段时长为空')
    if start < clip.timeline_in_ms and head_room(clip, asset):
        begin_earlier(clip, asset, round((clip.timeline_in_ms - start) * _rate(clip)) - clip.source_in_ms)
    # Interpolate inside the two committed endpoints, avoiding cumulative
    # half-millisecond rounding when repeatedly trimming a speed-adjusted clip.
    # Restoration outside those endpoints uses the unchanged requested rate,
    # measured from the other end of the clip: measured from the edge itself,
    # forty pulls of a millisecond would each round on their own.
    # A clip can already end past its file (a project saved with too long a film, read again since):
    # its start can still be trimmed; ``high`` above keeps its end from going any further.
    last = max(asset_duration, clip.source_out_ms)
    rate = Fraction(clip.source_out_ms-clip.source_in_ms, clip.timeline_out_ms-clip.timeline_in_ms)
    source_start = clip.source_in_ms + round((start - clip.timeline_in_ms) * rate)
    source_end = clip.source_out_ms + round((end - clip.timeline_out_ms) * rate)
    if start < clip.timeline_in_ms:
        source_start = max(0, min(clip.source_in_ms, clip.source_out_ms - round((clip.timeline_out_ms - start) * _rate(clip))))
    if end > clip.timeline_out_ms:
        source_end = min(last, max(clip.source_out_ms, clip.source_in_ms + round((end - clip.timeline_in_ms) * _rate(clip))))
    # Both edges past the same end: nothing of the old span is left to interpolate in.
    if end <= clip.timeline_in_ms:
        source_end = source_start + round((end - start) * _rate(clip))
    elif start >= clip.timeline_out_ms:
        source_start = source_end - round((end - start) * _rate(clip))
    speed = float(clip.playback_rate or 1.0)
    if start > clip.timeline_in_ms:
        source_start = _settled_cut(source_start, (end - start, lambda cut: source_end - cut, speed))
    elif end < clip.timeline_out_ms:
        source_end = _settled_cut(source_end, (end - start, lambda cut: cut - source_start, speed))
    elif start < clip.timeline_in_ms and end > clip.timeline_out_ms:
        source_end = min(last, _settled_cut(source_end, (end - start, lambda cut: cut - source_start, speed)))
    if not 0 <= source_start < source_end <= last:
        raise ValueError('裁切超出可用素材范围')
    clip.source_in_ms, clip.source_out_ms = source_start, source_end
    clip.timeline_in_ms, clip.timeline_out_ms = start, end


def trim_picture(project, clip, start, end, asset):
    """``_trim`` for a clip with a picture: every picture that stays keeps its colour."""
    before = clip.timeline_in_ms
    _trim(clip, start, end, asset)
    grade_cut.begin_later(project, clip, clip.id, clip.timeline_in_ms - before)


def _shift(clip, delta):
    clip.timeline_in_ms += delta
    clip.timeline_out_ms += delta


def _settled_cut(source, *spans):
    """``source`` or the nearest one that leaves every span its length.

    ``spans`` give (timeline length, source length for a cut, rate) of what is
    kept. Each cut rounds once more; after a few the source no longer matches
    the speed, and validation would move the clip's other end to make it so."""
    return next((cut for cut in (source, source - 1, source + 1, source - 2, source + 2)
                 if all(span_fits_speed(length, material(cut), rate) for length, material, rate in spans)), source)


def _cut_between(clip, point, source):
    rate = float(clip.playback_rate or 1.0)
    return _settled_cut(source, (point - clip.timeline_in_ms, lambda cut: cut - clip.source_in_ms, rate),
                        (clip.timeline_out_ms - point, lambda cut: clip.source_out_ms - cut, rate))


def split_origin(project, track, clip):
    """Read-only continuous map, shared by the hover resolver and commit."""
    sequence = sequence_of(project)
    # Retain the original affine map across successive razors. Interpolating
    # an already rounded child introduces a second source-ms rounding shift.
    from .studio_edit_sequence import caption_continuous_segments
    lane_sequence = copy.copy(sequence)
    lane_sequence.segments = [VideoSegment(c.id, asset_by_id(project, c.asset_id).canonical_source,
        c.source_in_ms,c.source_out_ms,c.timeline_in_ms,c.timeline_out_ms)
        for c in sorted(track.clips,key=lambda c:(c.timeline_in_ms,c.id))]
    return next((s for s in caption_continuous_segments(lane_sequence)
        if (s.id == clip.id or s.id in sequence.segment_lineage.get(clip.id, []))
        and s.timeline_in_ms <= clip.timeline_in_ms < clip.timeline_out_ms <= s.timeline_out_ms
        and s.source_in_ms <= clip.source_in_ms < clip.source_out_ms <= s.source_out_ms), clip)


def split_source(project, track, clip, time_ms):
    """The source millisecond a razor at ``time_ms`` cuts the clip at."""
    origin = split_origin(project, track, clip)
    source = origin.source_in_ms + round(Fraction((time_ms-origin.timeline_in_ms) *
        (origin.source_out_ms-origin.source_in_ms), origin.timeline_out_ms-origin.timeline_in_ms))
    return _cut_between(clip, time_ms, source)


def _split(project, track, clip, time_ms):
    if not clip.timeline_in_ms < time_ms < clip.timeline_out_ms:
        raise ValueError('切点必须位于片段内部')
    sequence = sequence_of(project)
    source = split_source(project, track, clip, time_ms)
    if not clip.source_in_ms < source < clip.source_out_ms:
        raise ValueError('切点过于贴近片段边界')
    right = copy.deepcopy(clip)
    right.id = 'clip-' + uuid.uuid4().hex[:12]
    right.source_in_ms, right.timeline_in_ms = source, time_ms
    grade_cut.begin_later(project, right, clip.id, time_ms - clip.timeline_in_ms)
    clip.source_out_ms, clip.timeline_out_ms = source, time_ms
    sequence.segment_lineage[right.id] = list(dict.fromkeys([clip.id, *sequence.segment_lineage.get(clip.id, [])]))
    track.clips.append(right)
    # Keep per-clip audio settings when materializing the right linked half.
    for group in project.av_track_groups:
        if not group.linked or group.video_track_id != track.id:
            continue
        sound = next((a for a in project.audio_tracks if a.id == group.audio_track_id), None)
        if sound:
            original = next((a for a in sound.clips if a.linked_video_clip_id == clip.id), None)
            if original:
                sibling = copy.deepcopy(original)
                sibling.id = 'audio-' + uuid.uuid4().hex[:12]
                sibling.linked_video_clip_id = right.id
                sound.clips.append(sibling)
    return right


def split_audio_command(project, track_id, clip_id, time_ms, *, page=None):
    """Split one independent audio clip. Linked audio is routed to its video.

    No new samples are generated; both children still address the same source.
    """
    track = next(t for t in project.audio_tracks if t.id == track_id)
    if track.locked:
        raise ValueError(f'{track.name or track.id} 音轨已锁定')
    clip = next(c for c in track.clips if c.id == clip_id)
    if any(g.linked and g.audio_track_id == track_id for g in project.av_track_groups) and clip.linked_video_clip_id:
        raise ValueError('链接音频请使用对应视频的分割操作')
    point = int(time_ms)
    if not clip.timeline_in_ms < point < clip.timeline_out_ms:
        raise ValueError('切点必须位于音频片段内部')
    if not clip.source_in_ms < _source_at(clip, point) < clip.source_out_ms:
        raise ValueError('切点过于贴近片段边界')
    working = _working_copy(project, independent=False, preserve_captions=_split_preserves_captions(project))
    _split_sounds(working, {clip_id}, point)
    return _finalize_edit(project, working, '拆分音频片段', page=page)


def _source_at(clip, time_ms):
    source = clip.source_in_ms + round(Fraction((time_ms - clip.timeline_in_ms) * (clip.source_out_ms - clip.source_in_ms),
                                              clip.timeline_out_ms - clip.timeline_in_ms))
    return _cut_between(clip, time_ms, source)


def _split_sounds(working, sound_ids, time_ms):
    """Cut these stand-alone sounds in two; one that would leave an empty piece stays whole."""
    for lane in working.audio_tracks if sound_ids else ():
        for left in [clip for clip in lane.clips if clip.id in sound_ids]:
            source = _source_at(left, time_ms)
            if left.source_in_ms < source < left.source_out_ms:
                right = sound_piece(sequence_of(working), left)
                left.timeline_out_ms, left.source_out_ms = time_ms, source
                right.timeline_in_ms, right.source_in_ms = time_ms, source
                lane.clips.append(right)
        lane.clips.sort(key=lambda c: (c.timeline_in_ms, c.id))


class ClipCollision(ValueError):
    """The spot is taken on that track (a drag may then offer a new track instead)."""


def _check_collisions(before, after):
    old = {c.id: c for c in before.clips}
    clips = sorted(after.clips, key=lambda c: (c.timeline_in_ms, c.id))
    for i, clip in enumerate(clips):
        if clip.timeline_in_ms < 0 or clip.timeline_out_ms <= clip.timeline_in_ms:
            raise ValueError('片段时间范围无效')
        for position in range(i + 1, len(clips)):
            other = clips[position]
            if other.timeline_in_ms >= clip.timeline_out_ms:
                break
            a, b = old.get(clip.id), old.get(other.id)
            previous = max(0, min(a.timeline_out_ms, b.timeline_out_ms) - max(a.timeline_in_ms, b.timeline_in_ms)) if a and b else 0
            overlap = min(clip.timeline_out_ms, other.timeline_out_ms) - max(clip.timeline_in_ms, other.timeline_in_ms)
            if overlap > previous:
                raise ClipCollision('同轨已有片段，不能重叠；请先移开或裁切')


def _copy_clip(clip):
    # Only these record types have the documented scalar/transform/effects
    # layout. Preserve any extension-owned attributes on the general path.
    if type(clip) not in (VideoClip, AudioClip) or len(vars(clip)) != len(type(clip).__dataclass_fields__):
        return copy.deepcopy(clip)
    item=copy.copy(clip)
    if type(clip) is VideoClip:
        item.transform=copy.copy(clip.transform)
        item.effects=_json_snapshot(clip.effects)
    return item


def _copy_media_snapshot(video_tracks, audio_tracks, groups, sequence):
    # Track, audio clip and group fields are scalar, apart from each track's
    # clip list. Video clips additionally own a transform and effect JSON.
    videos = []
    for track in video_tracks:
        cloned = copy.copy(track)
        cloned.clips = [_copy_clip(clip) for clip in track.clips]
        videos.append(cloned)
    audios = []
    for track in audio_tracks:
        cloned = copy.copy(track)
        cloned.clips = [_copy_clip(clip) for clip in track.clips]
        audios.append(cloned)
    return videos, audios, [copy.copy(group) for group in groups], copy.deepcopy(sequence)


def _snapshot(project):
    return _copy_media_snapshot(project.video_tracks, project.audio_tracks,
                                project.av_track_groups, sequence_of(project))


def _locked_caption_ranges(project, speakers):
    from .studio_edit_sequence import projected_cues, source_cue_id_of
    # Merge contiguous split projections: a harmless razor is not a retime.
    result = {}
    for cue in projected_cues(project):
        if cue.speaker_id in speakers:
            result.setdefault(source_cue_id_of(cue.id), []).append((cue.start_ms, cue.end_ms))
    for key, ranges in result.items():
        merged = []
        for a, b in sorted(ranges):
            if merged and a <= merged[-1][1]:
                merged[-1] = (merged[-1][0], max(merged[-1][1], b))
            else:
                merged.append((a, b))
        result[key] = merged
    return result


class _TrackEdit:
    """Track order and owned versions of just the changed clip IDs."""
    def __init__(self, tracks, changed):
        self.tracks = []
        self.rows = {}
        for track in tracks:
            shell = copy.copy(track)
            shell.clips = []
            self.tracks.append((shell, tuple(clip.id for clip in track.clips)))
            for clip in track.clips:
                if (track.id, clip.id) in changed:
                    self.rows[track.id, clip.id] = _copy_clip(clip)

    @classmethod
    def pair(cls, before, after):
        old = {(t.id, c.id): c for t in before for c in t.clips}
        new = {(t.id, c.id): c for t in after for c in t.clips}
        changed = {key for key in old.keys() | new.keys() if old.get(key) != new.get(key)}
        return cls(before, changed), cls(after, changed)

    def resolve(self, live):
        current = {(t.id, c.id): c for t in live for c in t.clips}
        current.update(self.rows)
        result = []
        for shell, order in self.tracks:
            track = copy.copy(shell)
            track.clips = [current[track.id, key] for key in order]
            result.append(track)
        return result


class ClipEditCommand(QUndoCommand):
    def __init__(self, project, after, label, page=None, playhead_after=None, changed=None, *, rigid_shifts=None,
                 returning_translations=None):
        super().__init__(label)
        self.project, self.page, self.changed = project, page, changed
        old_video, new_video = _TrackEdit.pair(project.video_tracks, after.video_tracks)
        old_audio, new_audio = _TrackEdit.pair(project.audio_tracks, after.audio_tracks)
        self._before = (old_video, old_audio, copy.deepcopy(project.av_track_groups),
                        copy.deepcopy(sequence_of(project)))
        self._after = (new_video, new_audio, after.av_track_groups, sequence_of(after))
        # A media-only razor of a timeline-domain project leaves the canonical
        # caption list and its view index in place, including across undo/redo.
        self.before_cues = self.after_cues = None
        self.before_cue_rows = self.after_cue_rows = None
        self.cue_shifts = {} if rigid_shifts is None else rigid_shifts
        self.affected_cues = frozenset()
        self.caption_translations = None
        # Set by an edit that replaces the whole sequence (``_replace_primary_sequence``): captions that
        # come back from an earlier one can change who is in the project.
        self.speakers, self.speaker_metadata = None, {}
        if getattr(after, '_owns_speaker_metadata', False):
            if after.speakers != project.speakers:
                self.speakers = tuple(copy.deepcopy(side.speakers) for side in (project, after))
            for key in ('speaker_organization', 'speaker_recovery'):
                sides = project.generation_metadata.get(key), after.generation_metadata.get(key)
                if sides[0] is not sides[1] and sides[0] != sides[1]:
                    self.speaker_metadata[key] = copy.deepcopy(sides)
        if not getattr(after, '_media_only_captions', False) and after.cues is not project.cues:
            from .caption_translation_splice import RemovedTranslations, TranslationSplice
            old = {cue.id: cue for cue in project.cues}
            new = {cue.id: cue for cue in after.cues}
            removed = old.keys() - new.keys()
            added = new.keys() - old.keys()
            legacy_view = project.generation_metadata.get("translations")
            returning = returning_translations or {}
            if (removed and not added and not returning and "translation_records" not in project.generation_metadata
                    and isinstance(legacy_view, dict)):
                self.caption_translations = RemovedTranslations(legacy_view, removed)
            elif removed or added or returning:
                self.caption_translations = TranslationSplice(project,
                    [cue for cue in project.cues if cue.id not in new or cue.id in returning],
                    [cue for cue in after.cues if cue.id not in old or cue.id in returning],
                    returning=returning)
            shared = old.keys() & new.keys()
            remaining = shared - self.cue_shifts.keys()
            changed_rows = {key for key in remaining if old[key] is not new[key] and old[key] != new[key]}
            self.affected_cues = frozenset(removed | added | changed_rows | self.cue_shifts.keys())
            if self.affected_cues or tuple(old) != tuple(new):
                self.before_cues, self.after_cues = tuple(old), tuple(new)
                # ripple_caption_range shallow-copies the shifted suffix. A
                # rigid move owns its time interval only. Keep detached full
                # records for partial trims, removed rows and new children.
                infer_shifts = changed_rows if rigid_shifts is None else ()
                for key in infer_shifts:
                    a, b = old[key], new[key]
                    delta = b.start_ms - a.start_ms
                    if delta and b.end_ms - a.end_ms == delta and type(a) is type(b):
                        before_fields, after_fields = vars(a), vars(b)
                        if (before_fields.keys() == after_fields.keys() and
                                all(before_fields[name] is after_fields[name] for name in before_fields
                                    if name not in ('start_ms','end_ms'))):
                            self.cue_shifts[key] = (a.start_ms, a.end_ms, delta)
                full = self.affected_cues.difference(self.cue_shifts)
                self.before_cue_rows = {key: copy.deepcopy(old[key]) for key in full & old.keys()}
                self.after_cue_rows = {key: copy.deepcopy(new[key]) for key in full & new.keys()}
        settings_changed = project.render_settings != after.render_settings
        self.before_settings = encode_snapshot(project.render_settings) if settings_changed else None
        self.after_settings = encode_snapshot(after.render_settings) if settings_changed else None
        from ..projects.document_read import read_value_of
        self.state_keys = {key for key in project.studio_state.keys() | after.studio_state.keys()
                           if key not in project.studio_state or key not in after.studio_state
                           or read_value_of(project.studio_state, key) != read_value_of(after.studio_state, key)}
        from .studio_caption_timeline import CaptionReceiptSplice, KEY
        self.receipt_patch = (CaptionReceiptSplice.capture(project.studio_state.get(KEY),after.studio_state.get(KEY))
                              if KEY in self.state_keys else None)
        snapshot_keys=self.state_keys-{KEY} if self.receipt_patch is not None else self.state_keys
        self.before_state = {key: encode_snapshot(project.studio_state[key]) for key in snapshot_keys if key in project.studio_state}
        self.after_state = {key: encode_snapshot(after.studio_state[key]) for key in snapshot_keys if key in after.studio_state}
        self.sound_notes = further_sounds.changed_notes(project, after)
        self.skipped_caption_speakers = frozenset()
        self.handed = frozenset()       # clips that are gone while pieces of them play on (parenting.Handover)
        self.selection = {name: copy.deepcopy(getattr(page.timeline, name)) for name in (
            'selected_video_track_id', 'selected_video_clip_id', 'selected_segment_id', 'selected_segment_ids',
            'selected_audio_track_id', 'selected_audio_clip_ids', '_unified_selection') if hasattr(page.timeline, name)} if page else {}
        self.playhead_before = int(page.timeline.playhead_ms) if page else None
        self.playhead_after = playhead_after

    def video_tracks_after(self):
        return self._after[0].resolve(self.project.video_tracks)

    def journal_before(self, project):
        # For a ripple that really edits captions, capture its caption inputs
        # only. A pure media edit takes this branch without reading any cue.
        if self.before_cues is None and self.receipt_patch is None and not self.speaker_metadata:
            return {}
        roots = getattr(self, 'caption_roots', None)
        from .caption_revision import current
        if roots and current(project) is roots[0]:
            return self._root_state(project)
        from ..projects.document_read import read_cues, read_fields
        from ..projects.studio_project import borrowed_record
        from ..projects.save_ownership import access
        fields = {}
        with access(project):
            if self.before_cues is not None:
                fields['cues'] = [copy.deepcopy(borrowed_record(c)) for c in read_cues(project)]
            if self.speakers:
                fields['speakers'] = [copy.deepcopy(borrowed_record(s)) for s in project.speakers]
            for name, keys in (('studio_state', self.state_keys | {'intentional_empty_sources', 'caption_timeline',
                                  'cue_statuses', 'term_word_overrides', 'review_confirmations'}),
                               ('generation_metadata', {'translations', 'translation_records'}
                                | self.speaker_metadata.keys())):
                view = read_fields(project, name)
                fields[name] = {k: copy.deepcopy(view[k]) for k in keys if k in view}
        return fields

    def _root_state(self, project):
        """The small state beside the caption roots; the roots hold everything else a ripple changes."""
        from ..projects.document_read import read_fields
        from ..projects.edit_journal import ROOT_STATE
        from ..projects.save_ownership import access
        with access(project):
            view = read_fields(project, 'studio_state')
            return {'small': marshal.dumps({key: view[key] for key in
                    (self.state_keys | {'intentional_empty_sources', 'review_confirmations'}) - set(ROOT_STATE)
                    if key in view}, 2)}

    def journal_delta(self, project, changes):
        from ..projects.studio_project import borrowed_record
        result = []
        for i, name in enumerate(('video_tracks', 'audio_tracks')):
            left, right = self._before[i], self._after[i]
            live = getattr(project, name)
            if [shell.id for shell, _ in left.tracks] != [shell.id for shell, _ in right.tracks]:
                # A track was made (or its audio row retired): the lanes no longer pair up one to one.
                changes(borrowed_record(left.resolve(live)), borrowed_record(right.resolve(live)), [name], result)
                continue
            for ti, ((old_track, old_ids), (new_track, new_ids)) in enumerate(zip(left.tracks, right.tracks)):
                path = [name, ti]
                changes(borrowed_record(old_track), borrowed_record(new_track), path, result)
                # Shared clip objects never enter the diff. An insertion owns
                # only its inserted records, even in a lane with many cuts.
                from difflib import SequenceMatcher
                unchanged = {c.id: c for c in live[ti].clips}
                def row(side, key):
                    return borrowed_record(side.rows.get((old_track.id, key), unchanged.get(key)))
                for kind, a, b, c, d in SequenceMatcher(None, old_ids, new_ids, autojunk=False).get_opcodes():
                    if kind == 'equal':
                        for j in range(c, d):
                            key = new_ids[j]
                            if (new_track.id, key) in right.rows:
                                changes(row(left, key), row(right, key), path + ['clips', j], result)
                    else:
                        result.append([path + ['clips'], [row(left, key) for key in old_ids[a:b]],
                                       [row(right, key) for key in new_ids[c:d]], c])
        changes(borrowed_record(self._before[2]), borrowed_record(self._after[2]), ['av_track_groups'], result)
        changes(self._before[3].to_dict(), self._after[3].to_dict(), ['edit_sequence'], result)
        if self.before_settings is not None:
            changes(marshal.loads(self.before_settings), marshal.loads(self.after_settings), ['render_settings'], result)
        inputs = getattr(self, '_journal_inputs', None)
        if inputs and 'small' in inputs:
            from ..projects.edit_journal import CaptionChange, JournalRecords
            from .caption_revision import current
            before, after = self.caption_roots
            del self._journal_inputs
            if current(project) is after:
                captions = CaptionChange(before, after, marshal.dumps(
                    (marshal.loads(inputs['small']), marshal.loads(self._root_state(project)['small'])), 2))
                return JournalRecords.of(result, captions)
            # An older holder of caption rows kept its own edits across the switch: compare with what is there.
            previous = CaptionChange.fields(before, marshal.loads(inputs['small']))
            after = self.journal_before(project)
            for name, old in previous.items():
                changes(old, after[name], [name], result)
        elif inputs:
            after = self.journal_before(project)
            for name, previous in self._journal_inputs.items():
                changes(previous, after[name], [name], result)
            del self._journal_inputs
        else:
            changes({k: marshal.loads(v) for k, v in self.before_state.items()},
                    {k: marshal.loads(v) for k, v in self.after_state.items()}, ['studio_state'], result)
        return result

    def _materialize(self, snapshot):
        videos, audios, groups, sequence = snapshot
        return _copy_media_snapshot(videos.resolve(self.project.video_tracks),
                                    audios.resolve(self.project.audio_tracks), groups, sequence)

    @property
    def after(self):
        # Hover preflight and legacy pool callers request a detached graph.
        return self._materialize(self._after)

    @property
    def before(self):
        return self._materialize(self._before)

    def _selection_after(self, state, cues, switch):
        """A caption that this edit takes away does not stay the selected one: the next edit would look for it."""
        selected = state.selected_cue_id
        if not selected or cues is None and switch is None:
            return selected
        if switch is None:
            return kept_selection(selected, [cue.id for cue in self.project.cues], cues)
        before, after = (root.tree for root in switch)
        if after.get_by_id(selected) is not None:
            return selected
        place = before.row_number(selected) if before.get_by_id(selected) is not None else 0
        return after.at_rank(min(place, len(after)-1)).id if len(after) else ''

    def _apply(self, snapshot, playhead, cues, settings, edited_state):
        project = self.project
        state = state_for(project)
        roots = getattr(self, 'caption_roots', None)
        switch = (roots if snapshot is self._after else roots[::-1]) if roots else None
        draft = getattr(self, '_first_draft', None) if snapshot is self._after and state._active is None else None
        self._first_draft = None
        notify_legacy = self.changed and not state.has_subscribers
        before_sequence = copy.deepcopy(sequence_of(project)) if notify_legacy else None
        dirty = _CAPTION_EDIT_DIRTY if cues is not None else _MEDIA_EDIT_DIRTY
        if cues is None and (self.state_keys or self.before_settings != self.after_settings):
            dirty |= D.PROJECT_METADATA
        page = self.page
        playing = None
        if page is not None and self.text() != '拆分视频片段':
            from ..studio.edit_continuity import continuity_of
            playing = continuity_of(page)
            if playing is not None and not playing.begin():
                playing = None
        # Only looked at when this edit changes them: reading lends the list and marks it as possibly edited.
        speakers, committed = project.speakers if self.speakers else None, False
        if page:
            page._defer_clip_edit_seek = True
            page._resume_after_rolling_edit = False
        if switch and self.state_keys:
            project.studio_state, project.generation_metadata       # both banks exist before the switch
        try:
            replacement = state._active is None
            scoped_metadata = self.state_keys | {"intentional_empty_sources"} if self.before_settings == self.after_settings else None
            translation_keys = self.caption_translations.fields if self.caption_translations else ()
            generation_keys = (*translation_keys, *self.speaker_metadata)
            replace_translations = replacement and cues is not None and scoped_metadata is not None
            with state.transaction(project, action_id=self.text(), dirty=dirty, replace_media=replacement,
                                   replace_cues=replacement and cues is not None,
                                   caption_switch=switch, affected_ranges=self.root_ranges if switch else (),
                                   affected_cue_ids=self.affected_cues,
                                   selection_after=self._selection_after(state, cues, switch),
                                   studio_state_keys=scoped_metadata if dirty & D.PROJECT_METADATA else (),
                                   replace_state_keys=self.state_keys if replacement and scoped_metadata is not None else (),
                                   generation_metadata_keys=generation_keys,
                                   replace_generation_keys=translation_keys if replace_translations else ()) as transaction:
                transaction.preserved_captions=getattr(self,'_preserved_caption_root',None)
                if replacement and self.cue_shifts:
                    transaction.timing_only_cue_ids = frozenset(self.cue_shifts)
                if draft is None:
                    videos, audios, groups, sequence = self._materialize(snapshot)
                else:
                    videos, audios = draft.video_tracks, draft.audio_tracks
                    # These two records are also held by the inverse operation.
                    groups, sequence = copy.deepcopy(draft.av_track_groups), copy.deepcopy(sequence_of(draft))
                project.video_tracks, project.audio_tracks, project.av_track_groups = videos, audios, groups
                if self.sound_notes:
                    further_sounds.put_notes(project, self.sound_notes, snapshot is self._after)
                if switch:
                    switch[1].install(project, previous=switch[0])
                elif cues is not None and draft is not None:
                    project.cues = draft.cues
                elif cues is not None:
                    rows = self.after_cue_rows if snapshot is self._after else self.before_cue_rows
                    current = {cue.id: cue for cue in project.cues}
                    rebuilt = [copy.deepcopy(rows[key]) if key in rows else current[key] for key in cues]
                    if self.cue_shifts:
                        forward = snapshot is self._after
                        for i, cue in enumerate(rebuilt):
                            move = self.cue_shifts.get(cue.id)
                            if move is not None:
                                start, end, delta = move
                                rebuilt[i] = cue.with_interval(start+delta,end+delta) if forward else cue.with_interval(start,end)
                    project.cues = rebuilt
                if cues is not None and self.caption_translations:
                    self.caption_translations.apply(project, snapshot is self._after,
                                                    replace_containers=replace_translations)
                if self.speakers:
                    project.speakers = copy.deepcopy(self.speakers[snapshot is self._after])
                for key, sides in self.speaker_metadata.items():
                    value = copy.deepcopy(sides[snapshot is self._after])
                    if value is None:
                        project.generation_metadata.pop(key, None)
                    else:
                        project.generation_metadata[key] = value
                if self.before_settings != self.after_settings:
                    project.render_settings = marshal.loads(settings)
                for key in self.state_keys:
                    if draft is not None and key in draft.studio_state:
                        project.studio_state[key] = draft.studio_state[key]
                    elif key == 'caption_timeline' and self.receipt_patch is not None:
                        self.receipt_patch.apply(project,snapshot is self._after)
                    elif key in edited_state:
                        project.studio_state[key] = marshal.loads(edited_state[key])
                    else:
                        project.studio_state.pop(key, None)
                replace_runtime_sequence(project, sequence, validate=False)
            committed = True
            if notify_legacy:
                self.changed(before_sequence, copy.deepcopy(sequence_of(project)))
        except BaseException:
            if self.speakers and not committed:
                project.speakers = speakers         # a transaction does not own the speakers
            raise
        finally:
            if page:
                page._defer_clip_edit_seek = False
        page = self.page
        if self.speakers and page and page.project is project:
            page._populate_speakers()
        if page and page.project is project:
            from .studio_edit_sequence import timeline_duration_ms
            page.timeline.selected_gap = None
            for name, value in self.selection.items():
                setattr(page.timeline, name, copy.deepcopy(value))
            ids = {c.id for t in project.video_tracks for c in t.clips}
            page.timeline.selected_segment_ids.intersection_update(ids)
            if hasattr(page.timeline, 'selected_audio_clip_ids'):
                page.timeline.selected_audio_clip_ids.intersection_update(c.id for t in project.audio_tracks for c in t.clips)
            if page.timeline.selected_video_clip_id not in ids:
                page.timeline.selected_video_clip_id = ''
            if page.timeline.selected_segment_id not in ids:
                page.timeline.selected_segment_id = ''
            owner = next((t for t in project.video_tracks if any(c.id == page.timeline.selected_video_clip_id for c in t.clips)), None)
            if owner:
                page.timeline.selected_video_track_id = owner.id
            if getattr(page, '_media_graph_refreshed', None) != (id(project), state.revision):
                page.timeline.refresh_media_graph()
            target = min(max(0, int(page.timeline.playhead_ms if playhead is None else playhead)), timeline_duration_ms(project))
            moved = target != int(page.timeline.playhead_ms)
            if playing is not None:
                was = self.playhead_before if snapshot is self._after else self.playhead_after
                playing.edited(target, None if playhead is None or was is None else was)
            page.timeline.set_playhead(target)
            # A razor leaves the media frame intact. For any timing edit the
            # graph/clock must be resubmitted even when the project time stays.
            resume_rolling = getattr(page, '_resume_after_rolling_edit', False)
            page._resume_after_rolling_edit = False
            if switch and getattr(page,'_after_caption_paint',None) is not None:
                if moved and page._playhead_centered():
                    # 2026-12-10: the playhead staying put leaves the view where it is ("-14 s"); see _seek.
                    page.timeline.center_playhead(target,force=True)
                page._published_seek = (id(project),state.revision,target,resume_rolling)
                # Show the edit before the player, the table and the panels take their turn.
                page.timeline.repaint()
            elif self.text() != '拆分视频片段' or resume_rolling:
                page._seek(target / 1000.0)
                if resume_rolling:
                    page.video.set_paused(False)
            elif hasattr(page, '_sync_multitrack_preview_at'):
                page._sync_multitrack_preview_at(target)
            if self.skipped_caption_speakers and hasattr(page, 'save_state'):
                from ..i18n import tr
                page.save_state.setText(tr('部分字幕轨已锁定或关闭波纹同步，保持原位'))
            if project.studio_state.get("link_import_clip_review") and hasattr(page, "save_state"):
                from ..i18n import tr
                page.save_state.setText(tr("部分下载字幕跨越剪切边界；已保留文字，请重新对齐或检查。"))

    def redo(self):
        self._apply(self._after, self.playhead_after, self.after_cues, self.after_settings, self.after_state)
        if getattr(self, 'clipboard_selection', None) is not None and self.page and self.page.project is self.project:
            self.page.timeline.selected_clip_edge = None
            self.page.timeline._publish_clip_selection(self.clipboard_selection)

    def undo(self):
        self._apply(self._before, self.playhead_before, self.before_cues, self.before_settings, self.before_state)


def clip_edit_command(project, track_id, action, *, clip_id='', start=None, end=None,
                      time_ms=None, page=None, locked_speakers=(), changed=None, clip_ids=()):
    """Preflight all linked locks and collisions before publishing one change."""
    audio = next((t for t in project.audio_tracks if t.id == track_id), None) if action == 'gap' else None
    if audio is not None and audio.locked:
        raise ValueError('音频轨道已锁定，请先解锁')
    original_track = audio if audio is not None else _editable(project, track_id, clip_ids=(clip_id,) if clip_id else clip_ids or None)
    if action == 'split':
        from .razor_splice import RazorSplice
        target = next((c for c in original_track.clips if c.id == clip_id), None)
        sounds = nest_sound.cut_by(project, {clip_id}, int(time_ms))
        if target is not None and not sounds:
            command = RazorSplice.prepare(project, original_track, target, int(time_ms), page)
            if command is not None:
                return command
    if action in {'ripple_start', 'ripple_end', 'gap'}:
        if action == 'gap':
            gap = lane_gap(project, track_id, int(start))
            if gap != (int(start), int(end)):
                raise ValueError('所选空白已改变，请重新选择')
            removed = gap
            # A lane hole is not permission to erase content in another lane.
            # Project ripple is atomic: an affected locked lane blocks it.
            a, b = gap
            for tracks in (project.video_tracks, project.audio_tracks):
                for other in tracks:
                    if any(c.timeline_in_ms < b and c.timeline_out_ms > a for c in other.clips):
                        raise ValueError(f'{other.name or other.id} 在所选空隙内有素材，不能删除这段工程时间')
                    locked = video_track_locked(project, other) if tracks is project.video_tracks else other.locked
                    if locked and any(c.timeline_out_ms > a for c in other.clips):
                        raise ValueError(f'{other.name or other.id} 已锁定，不能同步闭合工程空隙')
            from .studio_caption_timeline import locked_caption_speakers
            locks = locked_caption_speakers(project, page, locked_speakers)
            if any(c.end_ms > a and c.speaker_id in locks for c in project.cues):
                raise ValueError('受影响的字幕轨道已锁定，不能同步闭合工程空隙')
            disabled=set(project.studio_state.get('caption_ripple_disabled_speakers', ()))
            if any(c.end_ms>a and c.speaker_id in disabled for c in project.cues):
                raise ValueError('受影响的字幕轨关闭了波纹同步，不能同步闭合工程空隙')
        else:
            target = next((c for c in original_track.clips if c.id == clip_id), None)
            if target is None:
                raise ValueError('目标片段已不存在，请重新选择')
            point = int(time_ms)
            if not target.timeline_in_ms <= point <= target.timeline_out_ms:
                raise ValueError('播放头不在目标片段内，未波纹裁切')
            removed = (target.timeline_in_ms, point) if action == 'ripple_start' else (point, target.timeline_out_ms)
        return ripple_ranges_command(project, [removed], page=page, locked_speakers=locked_speakers,
                                     empty_project_gap=action == 'gap',
                                     label='删除轨道间隙' if action == 'gap' else ('Q 波纹裁切片段前部' if action == 'ripple_start' else 'W 波纹裁切片段后部'))
    working = _working_copy(project, independent=action != 'split',
                            preserve_captions=_split_preserves_captions(project))
    sequence = sequence_of(working)
    track = track_by_id(working, track_id)
    clip = next((c for c in track.clips if c.id == clip_id), None)
    playhead_after = int(page.timeline.playhead_ms) if page else None
    if clip is None:
        raise ValueError('目标片段已不存在，请重新选择')
    if action == 'move':
        if int(start) < 0:
            raise ValueError('片段不能移动到负时间')
        delta = int(start) - clip.timeline_in_ms
        ids = set(clip_ids) | {clip.id}
        for item in track.clips:
            if item.id in ids:
                _shift(item, delta)
        nest_sound.shift(working, nest_sound.going_with(project, ids), delta)
    elif action == 'trim':
        trim_picture(working, clip, start, end, asset_by_id(working, clip.asset_id))
    elif action == 'split':
        _split(working, track, clip, int(time_ms))
        _split_sounds(working, sounds, int(time_ms))
    else:
        raise ValueError(f'未知编辑操作：{action}')
    track.clips.sort(key=lambda c: (c.timeline_in_ms, c.id))
    labels = {'move':'移动视频片段', 'trim':'裁切视频边缘', 'split':'拆分视频片段'}
    return _finalize_edit(project, working, labels[action], page=page, playhead_after=playhead_after,
                          locked_speakers=locked_speakers, changed=changed)
