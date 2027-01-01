"""Atomic video-lane edits over the existing graph and primary sequence.

Times are integer project milliseconds. Captions are independent project-time
objects; their immutable source archive and acoustic receipts remain available.
A ripple resolves one range and applies it once to eligible video, linked audio,
and unlocked caption tracks in one undo transaction.
"""
from __future__ import annotations

import copy
from dataclasses import replace
import marshal
import uuid
from fractions import Fraction
from functools import wraps

from PySide6.QtGui import QUndoCommand

from . import rust_edit
from .retime_clock import ClipClock, ORIGINS
from .sequence_history import Ancestors, SequenceEdit, clone_sequence
from .studio_edit_sequence import EditSequenceRuntime, VideoSegment, sequence_of, replace_runtime_sequence
from .studio_media_pool import primary_video_track_id, track_by_id, asset_by_id
from ..projects.studio_project import AudioClip, VideoClip, span_fits_speed, sync_linked_av_contract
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


def _audio_components(project, track_id):
    """Expected link group per companion lane. Extra streams have no group ID."""
    links = {g.audio_track_id: g.id for g in project.av_track_groups
             if g.linked and g.video_track_id == track_id}
    links.update({t.id: '' for t in project.audio_tracks
                  if t.stream_ordinal >= 0 and t.linked_video_track_id == track_id})
    return links


def _editable(project, track_id, *, clip_ids=None):
    track = track_by_id(project, track_id)
    if video_track_locked(project, track):
        raise ValueError(f'视频轨 {track.id}（{track.name or track.id}）已锁定，请先解锁')
    links = _audio_components(project, track_id)
    involved = None if clip_ids is None else set(clip_ids)
    for sound in project.audio_tracks:
        if sound.id in links and sound.locked and any(
                c.linked_video_clip_id and (involved is None or c.linked_video_clip_id in involved)
                for c in sound.clips):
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


def _history_copy(value):
    # Only ordinary JSON records use the fast path. Preserve the legacy
    # conversion for mapping wrappers and other non-marshalable values.
    try:
        return marshal.loads(marshal.dumps(value, 4))
    except (TypeError, ValueError):
        return copy.deepcopy(value)


_CAPTION_STATE = frozenset(('caption_timeline', 'term_word_overrides', 'cue_statuses', 'glossary_proofread_review',
                            'manual_caption_text', 'editor_branch_journal_v1'))


def media_view(project):
    """The project without its captions, for an edit that leaves every caption alone; else None.

    2026-12-23: moving, trimming or deleting a clip asked the published document for its
    caption settings. That borrowed all of them, so this edit and the ones after it copied
    and compared every caption (1.4 s for one deleted clip)."""
    from .caption_revision import current
    from ..projects.document_read import read_fields
    from ..projects.save_ownership import access
    owner = vars(project).get('_formal_owner')
    root = current(project)
    if (root is None or owner is None or owner.legacy or not owner.studio_bound
            or vars(project).get('render_settings', {}).get('_cue_domain') != 'timeline'):
        return None
    with access(project):
        fields = read_fields(project, 'studio_state')
        if fields.get('link_imports'):
            return None             # downloaded captions follow the clips
        state = {key: fields[key] for key in fields if key not in _CAPTION_STATE}
        media = copy.copy(project)
    for name in ('_caption_revision', '_studio_state_runtime'):
        vars(media).pop(name, None)
    media.cues, media.studio_state, media.generation_metadata = [], _json_snapshot(state), {}
    media._caption_extent, media._captions_elsewhere = root.tree.max_end_ms, True
    return media


def captions_stay(prepare):
    """For a command builder that touches no caption: prepared beside them, applied without them."""
    @wraps(prepare)
    def run(project, *args, **kwargs):
        media = media_view(project)
        command = prepare(project if media is None else media, *args, **kwargs)
        command.project = project
        if media is not None:
            command.media_revision = getattr(vars(project).get('_studio_state_runtime'), 'playback_revision', None)
        return command
    return run


def _working_copy(project, *, independent=True, preserve_captions=False, ripple_receipts=False):
    if vars(project).get('_captions_elsewhere'):
        independent, preserve_captions = False, True
    working = copy.copy(project)
    from . import further_sounds
    working.media_pool = [further_sounds.own_notes(asset) for asset in project.media_pool]
    # The draft has a separately prepared edit sequence. Any state lookup
    # during preflight must also be scoped to the draft.
    if hasattr(working, "_studio_state_runtime"):
        del working._studio_state_runtime
    # studio_state/render_settings are JSON-shaped; the marshal round trip is
    # ~4x faster than deepcopy for thousands of caption receipts.
    from .studio_caption_timeline import KEY
    from ..projects.studio_revisions import EDIT_JOURNAL_KEY
    # The history stack publishes its own node after preflight. It is never
    # an editable field of the clip draft, even for an unmanaged document.
    state = {k: project.studio_state[k] for k in project.studio_state if k != EDIT_JOURNAL_KEY}
    receipts = state.get(KEY)
    if preserve_captions and not ripple_receipts:
        working.studio_state = _json_snapshot({k:v for k,v in state.items() if k != KEY})
        if receipts is not None:
            working.studio_state[KEY] = receipts
        working._media_only_captions = True
    elif ripple_receipts and isinstance(receipts,dict) and isinstance(receipts.get('instances'),dict):
        # Canonical ripple replaces every receipt it changes. The original
        # source archive and the untouched word lists remain read-only.
        working.studio_state = _json_snapshot({k:v for k,v in state.items() if k!=KEY})
        working.studio_state[KEY] = dict(receipts, instances=dict(receipts['instances']))
    else:
        working.studio_state = _json_snapshot(state)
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


def _caption_owners_changed(handover):
    # An interior ripple keeps the original id on the left. A caption attached
    # to the right now follows a different clock even though that id survived.
    return handover.handed or any(
        not handover._alike(pieces[0], other, handover.of_clip)
        for pieces in handover.left.values() for other in pieces[1:])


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
    origins = working.studio_state.get(ORIGINS)
    if origins:
        live = set()
        for track in working.video_tracks:
            for clip in track.clips:
                if clip.id in live and clip.id in origins:
                    raise ValueError('片段标识重复，无法唯一匹配变速时间')
                live.add(clip.id)
        for key in origins.keys() - live:
            del origins[key]
    if origins == {}:
        working.studio_state.pop(ORIGINS)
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
        reconcile_transitions(working)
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
    # The commit's validation numbers the picture lanes and puts every lane in time order.
    # The step's history record has to describe that, or it can never be walked back.
    for index, track in enumerate(working.video_tracks):
        track.z_index = index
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
    from .parenting import hand_over
    working._handover = hand_over(working, project)
    if _caption_owners_changed(working._handover) and not getattr(working, '_media_only_captions', False):
        from ..caption_style import caption_parents
        caption_parents.hand_over(working, working._handover)
    command = ClipEditCommand(project, working, label, page, playhead_after, changed, rigid_shifts=rigid_shifts,
                              returning_translations=returning_translations)
    command.handed = working._handover.handed
    return command


def playhead_edit_command(project, action, time_ms, *, page=None, locked_speakers=(), target_track_id=''):
    command, _ = _prepare_playhead_edit(project, action, time_ms, page, locked_speakers, target_track_id)
    return command


def push_playhead_edit(stack, project, action, time_ms, *, page=None, target_track_id=''):
    """Consume the preflight result only inside this immediate undo-stack push."""
    native=getattr(stack,'native_playhead',None)
    if page is not None and stack is getattr(page,'undo_stack',None) and native and native(action,time_ms,target_track_id):
        return
    command, draft = _prepare_playhead_edit(project, action, time_ms, page, (), target_track_id)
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
        from .retime_audio import check_components
        check_components(project, multistream_only=True)
        from .native_intervals import media
        from .studio_media_pool import linked_sound_locked
        view = getattr(page, 'timeline', None)
        pairs = []
        for track in tracks:
            hits = (media(view, track, point, point + 1)
                    if getattr(view, 'project', None) is project else None)
            pairs.extend((track, c) for c in (track.clips if hits is None else hits)
                         if c.timeline_in_ms < point < c.timeline_out_ms)
        # A picture whose own sound is locked stays whole, as a locked picture does; alone it says why below.
        pairs = [(t, c) for t, c in pairs if not linked_sound_locked(project, t.id, c.id)] or pairs
        if not pairs:
            raise ValueError('播放头没有可切开的未锁定视频片段，或已在剪辑边界')
        from .razor_splice import RazorSplice
        for track, clip in pairs:
            _editable(project, track.id, clip_ids=(clip.id,))
        from . import nest_sound
        sounds = nest_sound.cut_by(project, {clip.id for _track, clip in pairs}, point)
        command = None if sounds else RazorSplice.prepare_many(project, pairs, point, page)
        if command is not None:
            return command, None
        media=media_view(project)
        if media is not None:
            command,draft=_prepare_playhead_edit(media,action,time_ms,page,locked_speakers,target_track_id)
            command.project=project
            return command,draft
        working = _working_copy(project, independent=False, preserve_captions=_split_preserves_captions(project))
        native = None
        for original, item in pairs:
            track_id, clip_id = original.id, item.id
            _editable(project, track_id, clip_ids=(clip_id,))
            track = track_by_id(working, track_id)
            clip = next(c for c in track.clips if c.id == clip_id)
            if len(pairs) == 1:
                native = _single_split(working, track, clip, point)
            else:
                _split(working, track, clip, point)
            track.clips.sort(key=lambda c: (c.timeline_in_ms, c.id))
        _split_nested_sounds(working, sounds, point)
        command = _finalize_edit(project, working, '拆分视频片段', page=page,
                                 locked_speakers=locked_speakers)
        command._rust_edit = native
        return command, None
    if action not in {'ripple_start', 'ripple_end'}:
        raise ValueError('未知播放头编辑操作')
    from .studio_ripple_target import resolve
    target = resolve(project, point, action == 'ripple_start',
                     timeline=page.timeline if page else None, track_id=target_track_id, locked_speakers=locked_speakers)
    start, end = target.start, target.end
    return _prepare_ripple_ranges(project, [(start, end)], page=page,
        locked_speakers=locked_speakers, video_ids=target.video_ids, trim=target.trim_id,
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


def _close_over_sound(working, a, b):
    """Empty picture was taken out. Sound of a lane that plays on across it stays where it is, with all that follows
    on that lane: moving only the later pieces laid them over the one still playing (CF-19, 2026-12-25)."""
    linked = {g.id for g in working.av_track_groups if g.linked}
    along = []
    for track in working.audio_tracks:
        own = {clip.id for clip in track.clips if clip.linked_video_clip_id and clip.link_group_id in linked}
        through = any(clip.id not in own and clip.timeline_in_ms < b and clip.timeline_out_ms > a for clip in track.clips)
        moved = [clip for clip in track.clips if clip.timeline_in_ms >= b and (clip.id in own or not through)]
        for clip in moved:
            _shift(clip, a - b)
        if through and moved:
            row = sorted(track.clips, key=lambda clip: (clip.timeline_in_ms, clip.id))
            if any(one.timeline_out_ms > two.timeline_in_ms for one, two in zip(row, row[1:])):
                raise ValueError('这一轨有音乐接着播，画面的声音前移会压到它，没有删除空隙')
        if not through:
            along.append(track.id)
    return along


def _ripple_independent_audio(working, a, b, *, only=None, lineage=None):
    """Linked streams are rebuilt from picture. Slice only stand-alone sound here; returns the lanes it went through."""
    linked = {g.id for g in working.av_track_groups if g.linked}
    along = []
    for track in working.audio_tracks:
        if track.locked or track.stream_ordinal >= 0:
            continue
        if only is not None and not any(c.id in only for c in track.clips):
            continue
        if only is None or all(c.id in only for c in track.clips):
            along.append(track.id)
        kept = []
        for clip in track.clips:
            start, end = clip.timeline_in_ms, clip.timeline_out_ms
            if (only is not None and clip.id not in only) or end <= a or (clip.linked_video_clip_id and clip.link_group_id in linked):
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
                right = copy.copy(clip)
                if start < a:
                    right.id = 'audio-' + uuid.uuid4().hex[:12]
                    if lineage is not None:         # the fade at its end is found by what it was cut from
                        lineage[right.id] = list(dict.fromkeys([clip.id, *lineage.get(clip.id, ())]))
                    if only is not None:
                        only.add(right.id)
                right.source_in_ms = _settled_cut(clip.source_in_ms + round((b - start) * _rate(clip)),
                    (end - b, lambda cut: clip.source_out_ms - cut, float(clip.playback_rate or 1.0)))
                right.timeline_in_ms, right.timeline_out_ms = a, end + a - b
                if right.source_out_ms > right.source_in_ms:
                    kept.append(right)
        track.clips = kept
    return along


def ripple_ranges_command(project, ranges, *, page=None, locked_speakers=(), label='压缩口播停顿', empty_project_gap=False,
                          include_independent_audio=False, detached_check=None, pinned_captions=None,
                          separate_audio_pass=False, voices_moved=False):
    """``separate_audio_pass``: every sound on its own is cut as well, once and on its original clock (a script cut).
    ``voices_moved``: the caller moves the separated voices itself, with the other sounds."""
    command, _ = _prepare_ripple_ranges(project, ranges, page=page, locked_speakers=locked_speakers,
                                        label=label, empty_project_gap=empty_project_gap,
                                        include_independent_audio=include_independent_audio, detached_check=detached_check,
                                        pinned_captions=pinned_captions, separate_audio_pass=separate_audio_pass,
                                        voices_moved=voices_moved)
    return command


from ..projects.save_ownership import reads_owned_project


@reads_owned_project
def _prepare_ripple_ranges(project, ranges, *, page=None, locked_speakers=(), label, empty_project_gap=False,
                           include_independent_audio=False, video_ids=None, detached_check=None, pinned_captions=None,
                           trim=(), separate_audio_pass=False, voices_moved=False, set_aside=None, parked=None):
    ranges = merge_ranges(ranges)
    if not ranges:
        raise ValueError('没有可删除的有效区间')
    from . import set_aside_captions
    if set_aside is None:
        set_aside = set_aside_captions.waiting(project)
    from .retime_audio import check_components
    check_components(project, multistream_only=True)
    from .caption_revision import CaptionRevision, available
    from ..projects.document_read import read_fields
    from ..projects.save_ownership import access
    # For a detached worker the only valid parent is the GUI's original
    # sealed root. Never use a new root captured from a worker's draft.
    before = available(project) if detached_check is None else pinned_captions
    # A locked subtitle may not be left behind by a retimed main picture.
    # Keep ordinary, independent lane ripples and disabled follow unchanged.
    primary = primary_video_track_id(project)
    from .semantic_recut import put_away, removed_uses
    if parked is None and (video_ids is None or primary in video_ids):
        from .studio_caption_timeline import locked_caption_speakers
        parked = removed_uses(project, ranges=ranges, locked=locked_caption_speakers(project, page, locked_speakers))
    at = ranges[0][0]
    if any(c.playback_rate != 1 and c.timeline_out_ms > at for t in project.video_tracks
           if t.id == primary for c in t.clips):
        from ..projects.document_read import read_records_only, read_value
        from .studio_caption_timeline import locked_caption_speakers
        speakers = locked_caption_speakers(project, page, locked_speakers)
        ids = set(read_value(project, 'studio_state', 'locked_cue_ids') or ())
        if (ids or speakers) and any(c.end_ms > at and (c.id in ids or c.speaker_id in speakers)
                                    for c in read_records_only(project)):
            raise ValueError('受影响的字幕已锁定，不能同步波纹剪辑')
    if before is not None:
        from .studio_caption_timeline import DISABLED_KEY
        # As the project is now. ``before.light`` is what it was when it was opened: a second cut moved the
        # chapters of that moment (2026-12-25).
        with access(project):
            fields = read_fields(project, 'studio_state')
            light = _json_snapshot({key: fields[key] for key in fields if key not in _CAPTION_STATE})
        locked = set(locked_speakers) | set(light.get('locked_speakers', ())) | set(light.get(DISABLED_KEY, ()))
        if page is not None:
            locked.update(getattr(page.timeline, 'locked_speakers', ()))
        after = before
        for a, b in reversed(ranges):
            if detached_check is not None:
                detached_check()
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
                                               video_ids=video_ids, detached_check=detached_check, trim=trim,
                                               separate_audio_pass=separate_audio_pass, voices_moved=voices_moved,
                                               set_aside=set_aside, parked=parked)
        if draft is not None and _caption_owners_changed(draft._handover):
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
    # A legacy owner can prevent revision reuse on the original project.
    # Its detached canonical draft can still batch caption edits. Installing
    # after every cut would thaw the entire state on the next track lookup.
    draft_root = None
    if len(ranges) > 1:
        draft_root = available(working)
        if draft_root is None and working.studio_state.get('link_imports') and len(working.cues) >= 64:
            draft_root = CaptionRevision.capture(working, draft=True)
    draft_base = draft_root
    changed_boundaries = set()
    if draft_root is not None:
        from .studio_caption_timeline import DISABLED_KEY
        excluded = set(locked) | set(working.studio_state.get(DISABLED_KEY, ()))
        skipped.update(set(draft_root.tree.lanes) & excluded)
    from .audio_keyframes import curves_follow, without
    from . import nest_sound
    nested = set() if empty_project_gap or include_independent_audio or separate_audio_pass else nest_sound.going_with(
        project, (clip.id for track in project.video_tracks if track.id in track_ids for clip in track.clips))
    from .cut_clock import after_cut, chapters_follow, stand_ins, voices_follow
    cut_lanes = {track.id for track in working.audio_tracks if track.linked_video_track_id in track_ids}
    if not voices_moved and not empty_project_gap and not separate_audio_pass:
        voices = stand_ins(project, cut_lanes)
        for track in project.audio_tracks if voices else ():
            if track.locked and any(clip.id in voices and clip.timeline_out_ms > ranges[0][0] for clip in track.clips):
                raise ValueError(f'关联音轨 {track.name or track.id} 已锁定，请先解锁')
        nested |= voices
    main = primary_video_track_id(project)
    ends = max((clip.timeline_out_ms for track in project.video_tracks if track.id == main for clip in track.clips), default=0)
    # Markers and chapters stay with a locked main picture, as long as there is some of it after the cut.
    told = ranges if main in track_ids else [(a, b) for a, b in ranges if a >= ends]
    # Descending original-time intervals keep every yet-to-apply timestamp valid.
    for a, b in reversed(ranges):
        if detached_check is not None:
            detached_check()
        if draft_root is not None:
            draft_root = draft_root.cut(a,b,skipped)
            changed_boundaries.update(draft_root.boundaries)
        else:
            skipped.update(ripple_caption_range(working, a, b, locked=locked, shared_cues=shared_cues,
                                               rigid_shifts=rigid_shifts))
        native, sources, offsets = (rust_edit.cut(
            (t for t in working.video_tracks if t.id in track_ids), a, b, trim)
            if len(ranges) == 1 else (None, {}, {}))
        for track_id in track_ids:
            track = track_by_id(working, track_id)
            if not any(c.timeline_out_ms > a for c in track.clips):
                continue
            _editable(project, track_id, clip_ids=None if video_ids is None else
                      (c.id for c in track.clips if c.timeline_out_ms > a))
            temporary = set()
            for clip in list(track.clips):
                if clip.timeline_in_ms < a < clip.timeline_out_ms:
                    child = _split(working, track, clip, a, source=sources.get(((track_id, clip.id), a)))
                    temporary.add(child.id)
                    if ((track_id, clip.id), b) in sources:
                        sources[(track_id, child.id), b] = sources[(track_id, clip.id), b]
            for clip in list(track.clips):
                if clip.timeline_in_ms < b < clip.timeline_out_ms:
                    source = sources.get(((track_id, clip.id), b))
                    # Q discards the complete left side. Retain the surviving
                    # clip's ID and linked audio instead of creating a fresh
                    # descendant (and another copy of every past ancestor).
                    if (native and trim and trim[3] and trim[:2] == (track_id, clip.id)
                            and a == clip.timeline_in_ms and source is not None
                            and not working.studio_state.get('clip_transitions')
                            and not (clip.effects.keys() - {'blendMode', 'chromaKey'})):
                        clip.source_in_ms, clip.timeline_in_ms = source, b
                    else:
                        _split(working, track, clip, b, source=source)
            track.clips = [c for c in track.clips if not (a <= c.timeline_in_ms and c.timeline_out_ms <= b)]
            # A temporary right half cut at a is discarded by this operation.
            # Its surviving descendants already own the complete immutable tail.
            for key in temporary:
                sequence.segment_lineage.pop(key, None)
            for clip in track.clips:
                if clip.timeline_in_ms >= b:
                    _shift(clip, offsets.get(track_id, a - b))
            track.clips.sort(key=lambda c: (c.timeline_in_ms, c.id))
        along = set(cut_lanes)
        if separate_audio_pass:
            along.update(track.id for track in working.audio_tracks)
        elif include_independent_audio:
            along.update(_ripple_independent_audio(working, a, b, lineage=sequence.segment_lineage))
        elif empty_project_gap:
            along.update(_close_over_sound(working, a, b))
        elif nested:
            along.update(_ripple_independent_audio(working, a, b, only=nested, lineage=sequence.segment_lineage))
        cut_lanes |= along
        curves_follow(working, lambda curve: without(curve, a, b), along, picture=empty_project_gap or primary_video_track_id(working) in track_ids)
        def close_time(value):
            return value if value < a else a if value < b else value - (b - a)
        if point is not None:
            point = close_time(point)
        if primary_video_track_id(working) in track_ids:
            for name in ('in_point_ms', 'out_point_ms'):
                value = getattr(sequence, name)
                if value is not None:
                    setattr(sequence, name, close_time(value))
        if (a, b) in told:
            sequence.markers = [replace(mark, time_ms=close_time(mark.time_ms)) for mark in sequence.markers]
    if draft_root is not None and not shared_cues:
        # Migrated and downloaded rows already belong to the draft. Let the
        # normal full diff settle changes to their source clock and links.
        draft_root.install(working)
        working.studio_state = draft_root.field('studio_state')
    elif draft_root is not None:
        owned = draft_root.field('studio_state',
                                 ripple_draft=(draft_base, working.studio_state, working.asr_evidence))
        # Retain caption payload identities exactly as for one rigid edit.
        # Split rows must own their new text, clocks and evidence.
        from .caption_revision import editable
        originals = {c.id: c for c in working.cues}
        rows = []
        rigid_shifts = {}
        for row in draft_root.tree:
            old = originals.get(row.id)
            if old is None or row.id in changed_boundaries:
                rows.append(editable(row))
            elif old.start_ms == row.start_ms and old.end_ms == row.end_ms:
                rows.append(old)
            else:
                delta = row.start_ms - old.start_ms
                if old.end_ms + delta != row.end_ms:
                    raise ValueError("批量剪口改变了未裁切字幕的长度")
                rigid_shifts[row.id] = (old.start_ms, old.end_ms, delta)
                rows.append(old.with_interval(row.start_ms, row.end_ms))
        draft_root.install(working)
        working.studio_state = owned
        working.cues = rows
    if told:
        chapters_follow(working, lambda ms: after_cut(ms, told))
    if not voices_moved:
        voices_follow(working, lambda ms: after_cut(ms, ranges), cut_lanes)
    if separate_audio_pass:
        _cut_loose_sounds(working, ranges)
    put_away(working.studio_state, parked)
    command = _finalize_edit(project, working, label, page=page, playhead_after=point,
                             locked_speakers=locked_speakers, rigid_shifts=rigid_shifts)
    command.skipped_caption_speakers = frozenset(skipped)
    command._rust_edit = native
    return command, working if shared_cues else None


def _cut_loose_sounds(working, cuts):
    """Cut ``cuts`` (merged, in order) out of every sound that is not rebuilt from its picture, once and from its
    original clock: one cut after the other adds up what each of them rounds."""
    from bisect import bisect_right
    from ..studio.ai_rough_cut import _subtract_intervals
    lineage = sequence_of(working).segment_lineage
    detached = {group.audio_track_id for group in working.av_track_groups if not group.linked}
    ends, shifts = [b for _, b in cuts], [0]
    for a, b in cuts:
        shifts.append(shifts[-1] + b - a)
    for lane in working.audio_tracks:
        kept = []
        for clip in lane.clips:
            start, end = clip.timeline_in_ms, clip.timeline_out_ms
            if (clip.linked_video_clip_id and lane.id not in detached) or end <= cuts[0][0]:
                kept.append(clip)
                continue
            if end <= start:
                raise ValueError(f"音轨 {lane.name} 含无效片段，未执行粗剪")
            scale = Fraction(clip.source_out_ms - clip.source_in_ms, end - start)
            for index, (a, b) in enumerate(_subtract_intervals([(start, end)], cuts)):
                shift = shifts[bisect_right(ends, a)]
                piece = replace(clip, source_in_ms=clip.source_in_ms + round((a - start) * scale),
                                source_out_ms=clip.source_in_ms + round((b - start) * scale),
                                timeline_in_ms=a - shift, timeline_out_ms=b - shift)
                if index:               # remembers what it was cut from: the fade at the end is on the last piece
                    piece.id, piece.linked_video_clip_id = 'audio-' + uuid.uuid4().hex[:12], ''
                    lineage[piece.id] = list(dict.fromkeys([clip.id, *lineage.get(clip.id, ())]))
                piece.validate()
                if piece.source_out_ms <= piece.source_in_ms or piece.timeline_out_ms != b - shift:
                    raise ValueError(f"音轨 {lane.name} 的变速切点无法精确对齐，未执行粗剪")
                kept.append(piece)
        lane.clips = sorted(kept, key=lambda clip: (clip.timeline_in_ms, clip.timeline_out_ms, clip.id))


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


@captions_stay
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
    from . import nest_sound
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
        from . import further_sounds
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
    # A/V sync only looks up track settings. Iterating the mutable directory
    # would lend caption records and retire the Rust projection before release.
    from ..projects.document_read import read_fields
    working.studio_state = read_fields(project, "studio_state")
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
        from . import nest_sound
        nest_sound.shift(working, nest_sound.going_with(project, ids), delta)
    else:
        working.studio_state = dict(working.studio_state)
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


def trim_picture(project, clip, start, end, asset):
    _trim(clip, start, end, asset, project=project)


def _trim(clip, start, end, asset, *, project=None):
    from .held_pictures import begin_earlier, cover_ends, covered_ends, head_room, held
    asset_duration = media_edit_limit(asset)
    low, high = trim_bounds(clip, asset_duration, asset)
    start, end = int(start), int(end)
    if start < low or end > high or end <= start:
        raise ValueError('裁切超出可用素材范围或片段时长为空')
    covers = covered_ends(clip) if held(asset) else {}
    if start < clip.timeline_in_ms and head_room(clip, asset):
        begin_earlier(clip, asset, round((clip.timeline_in_ms - start) * _rate(clip)) - clip.source_in_ms)
    # Interpolate inside the two committed endpoints, avoiding cumulative
    # half-millisecond rounding when repeatedly trimming a speed-adjusted clip.
    # Restoration outside those endpoints uses the unchanged requested rate,
    # measured from the other end of the clip: measured from the edge itself,
    # forty pulls of a millisecond would each round on their own.
    rate = Fraction(clip.source_out_ms-clip.source_in_ms, clip.timeline_out_ms-clip.timeline_in_ms)
    source_start = clip.source_in_ms + round((start - clip.timeline_in_ms) * rate)
    source_end = clip.source_out_ms + round((end - clip.timeline_out_ms) * rate)
    if project is not None and clip.playback_rate != 1:
        # Round the absolute source boundary. A local half tie would change
        # parity after a previous trim committed an odd integer source-in.
        clock = ClipClock.read(project, clip)
        if start != clip.timeline_in_ms:
            source_start = round(clip.source_in_ms + clock.source(start - clip.timeline_in_ms))
        if end != clip.timeline_out_ms:
            source_end = round(clip.source_in_ms + clock.source(end - clip.timeline_in_ms))
    if start < clip.timeline_in_ms:
        source_start = max(0, min(clip.source_in_ms, clip.source_out_ms - round((clip.timeline_out_ms - start) * _rate(clip))))
    if end > clip.timeline_out_ms:
        source_end = min(asset_duration, max(clip.source_out_ms, clip.source_in_ms + round((end - clip.timeline_in_ms) * _rate(clip))))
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
        source_end = min(asset_duration, _settled_cut(source_end, (end - start, lambda cut: cut - source_start, speed)))
    if not 0 <= source_start < source_end <= max(asset_duration, clip.source_out_ms):
        raise ValueError('裁切超出可用素材范围')
    if project is not None:
        from .grade_cut import begin_later
        begin_later(project, clip, clip.id, start - clip.timeline_in_ms)
    else:
        from .clip_speed import grade_goes_on
        grade_goes_on(clip, start - clip.timeline_in_ms)
    clip.source_in_ms, clip.source_out_ms = source_start, source_end
    clip.timeline_in_ms, clip.timeline_out_ms = start, end
    if covers:
        cover_ends(clip, covers)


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
    lane = sorted(track.clips,key=lambda c:(c.timeline_in_ms,c.id))
    # Only pieces that go on in time and in source can belong to one map.
    # Rejoining the whole lane for each of 1466 razors was most of a 733-cut
    # edit (2026-12-22). Clips that overlap this one still need the whole lane.
    def goes_on(a, b):
        return a.timeline_out_ms == b.timeline_in_ms and a.source_out_ms == b.source_in_ms
    first = last = next(i for i, c in enumerate(lane) if c is clip)
    while first and goes_on(lane[first-1], lane[first]):
        first -= 1
    while last+1 < len(lane) and goes_on(lane[last], lane[last+1]):
        last += 1
    if not (any(c.timeline_out_ms > clip.timeline_in_ms for c in lane[:first])
            or any(c.timeline_in_ms < clip.timeline_out_ms for c in lane[last+1:last+2])):
        lane = lane[first:last+1]
    lane_sequence = copy.copy(sequence)
    lane_sequence.segments = [VideoSegment(c.id, asset_by_id(project, c.asset_id).canonical_source,
        c.source_in_ms,c.source_out_ms,c.timeline_in_ms,c.timeline_out_ms) for c in lane]
    return next((s for s in caption_continuous_segments(lane_sequence)
        if (s.id == clip.id or s.id in sequence.segment_lineage.get(clip.id, []))
        and s.timeline_in_ms <= clip.timeline_in_ms < clip.timeline_out_ms <= s.timeline_out_ms
        and s.source_in_ms <= clip.source_in_ms < clip.source_out_ms <= s.source_out_ms), clip)


def split_source(project, track, clip, time_ms):
    """Use the same exact source clock as the razor, including a retimed parent."""
    if time_ms == clip.timeline_in_ms:
        return clip.source_in_ms
    if time_ms == clip.timeline_out_ms:
        return clip.source_out_ms
    if clip.playback_rate != 1 and clip.id in project.studio_state.get(ORIGINS, {}):
        clock = ClipClock.read(project, clip)
        source = round(clip.source_in_ms + clock.source(time_ms - clip.timeline_in_ms))
    else:
        from .media_edit_time import source_at
        source = round(source_at(split_origin(project, track, clip), time_ms))
    return _cut_between(clip, time_ms, source)


def _single_split(project, track, clip, point):
    child_id = 'clip-' + uuid.uuid4().hex[:12]
    native, source = None, None
    if (clip.timeline_in_ms < point < clip.timeline_out_ms and
            all(c.playback_rate == 1 and c.source_out_ms - c.source_in_ms ==
                c.timeline_out_ms - c.timeline_in_ms for c in track.clips)):
        native, source = rust_edit.split(track, clip, point, child_id)
    _split(project, track, clip, point, source=source, child_id=child_id)
    return native


def _split(project, track, clip, time_ms, *, source=None, child_id=None):
    if not clip.timeline_in_ms < time_ms < clip.timeline_out_ms:
        raise ValueError('切点必须位于片段内部')
    sequence = sequence_of(project)
    clock = ClipClock.read(project, clip) if clip.playback_rate != 1 else None
    if source is None or (clock and clip.id in project.studio_state.get(ORIGINS, {})):
        source = split_source(project, track, clip, time_ms)
    else:
        source = _cut_between(clip, time_ms, source)
    if not clip.source_in_ms < source < clip.source_out_ms:
        raise ValueError('切点过于贴近片段边界')
    right = copy.deepcopy(clip)
    right.id = child_id or 'clip-' + uuid.uuid4().hex[:12]
    right.source_in_ms, right.timeline_in_ms = source, time_ms
    from .grade_cut import begin_later
    begin_later(project, right, clip.id, time_ms - clip.timeline_in_ms)
    clip.source_out_ms, clip.timeline_out_ms = source, time_ms
    if clock:
        clock.store(project, clip)
        clock.child(time_ms - clip.timeline_in_ms, source - clip.source_in_ms).store(project, right)
    sequence.segment_lineage[right.id] = Ancestors.child(sequence.segment_lineage, clip.id)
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
    # Stream followers have no AV group. Carry the exact parent's edits
    # before sync rebuilds their geometry using the new video ID. Never
    # borrow from another occurrence of the same asset or an independent lane.
    from ..projects.studio_project import stream_lane_tracks
    for lane in stream_lane_tracks(project, track.id):
        original = next((a for a in lane.clips
                         if a.linked_video_clip_id == clip.id
                         and a.asset_id == right.asset_id
                         and a.stream_index == lane.stream_ordinal
                         and a.source_in_ms < right.source_out_ms
                         and right.source_in_ms < a.source_out_ms), None)
        if original is not None:
            sibling = copy.deepcopy(original)
            sibling.id = f"audio-{right.id}-a{lane.stream_ordinal}"
            sibling.linked_video_clip_id = right.id
            lane.clips.append(sibling)
    return right


def _split_nested_sounds(working, ids, point):
    """Leave a shared ancestor intact if the sound has no interior source sample."""
    for lane in working.audio_tracks if ids else ():
        for left in [clip for clip in lane.clips if clip.id in ids]:
            source = left.source_in_ms + round(Fraction((point - left.timeline_in_ms) *
                (left.source_out_ms - left.source_in_ms), left.timeline_out_ms - left.timeline_in_ms))
            if not left.source_in_ms < source < left.source_out_ms:
                continue
            source = _cut_between(left, point, source)
            right = copy.deepcopy(left)
            right.id = 'audio-' + uuid.uuid4().hex[:12]
            left.timeline_out_ms, left.source_out_ms = point, source
            right.timeline_in_ms, right.source_in_ms = point, source
            lane.clips.append(right)
        lane.clips.sort(key=lambda item: (item.timeline_in_ms, item.id))


@captions_stay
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
    source = clip.source_in_ms + round(Fraction((point - clip.timeline_in_ms) *
        (clip.source_out_ms - clip.source_in_ms), clip.timeline_out_ms - clip.timeline_in_ms))
    source = _cut_between(clip, point, source)
    if not clip.source_in_ms < source < clip.source_out_ms:
        raise ValueError('切点过于贴近片段边界')
    working = _working_copy(project, independent=False, preserve_captions=_split_preserves_captions(project))
    sound = next(t for t in working.audio_tracks if t.id == track_id)
    left = next(c for c in sound.clips if c.id == clip_id)
    right = copy.deepcopy(left)
    right.id = 'audio-' + uuid.uuid4().hex[:12]
    left.timeline_out_ms, left.source_out_ms = point, source
    right.timeline_in_ms, right.source_in_ms = point, source
    sound.clips.append(right)
    sound.clips.sort(key=lambda c: (c.timeline_in_ms, c.id))
    return _finalize_edit(project, working, '拆分音频片段', page=page)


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
    # Both VideoClip and AudioClip own mutable effect metadata.
    item.effects = _json_snapshot(clip.effects) if clip.effects else {}
    return item


def _copy_media_snapshot(video_tracks, audio_tracks, groups, sequence, *, live=None):
    # A snapshot owns its clip list, effect metadata and video transforms.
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
    detached = clone_sequence(sequence) if live is None else sequence.resolve(live)
    return videos, audios, [copy.copy(group) for group in groups], detached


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
    def __init__(self, tracks, changed, prior=None):
        self.tracks = []
        self.rows = {}
        for track in tracks:
            shell = copy.copy(track)
            shell.clips = []
            self.tracks.append((shell, tuple(clip.id for clip in track.clips)))
            for clip in track.clips:
                if (track.id, clip.id) in changed:
                    key = track.id, clip.id
                    previous = prior.rows.get(key) if prior is not None else None
                    # A rigid move or trim owns one copy of the keyframes.
                    # Neither history side is lent to a live project: the
                    # materializer detaches them again before publication.
                    if (type(clip) is VideoClip and type(previous) is VideoClip
                            and len(vars(clip)) == len(VideoClip.__dataclass_fields__)
                            and (clip.timeline_in_ms, clip.timeline_out_ms) !=
                                (previous.timeline_in_ms, previous.timeline_out_ms)
                            and clip.effects == previous.effects):
                        owned = copy.copy(clip)
                        owned.effects, owned.transform = previous.effects, copy.copy(clip.transform)
                        self.rows[key] = owned
                    else:
                        self.rows[key] = _copy_clip(clip)

    @classmethod
    def pair(cls, before, after):
        old = {(t.id, c.id): c for t in before for c in t.clips}
        new = {(t.id, c.id): c for t in after for c in t.clips}
        changed = {key for key in old.keys() | new.keys() if old.get(key) != new.get(key)}
        left = cls(before, changed)
        return left, cls(after, changed, left)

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
        self.media_revision = getattr(vars(project).get('_studio_state_runtime'), 'playback_revision', None)
        old_video, new_video = _TrackEdit.pair(project.video_tracks, after.video_tracks)
        old_audio, new_audio = _TrackEdit.pair(project.audio_tracks, after.audio_tracks)
        old_sequence, new_sequence = SequenceEdit.pair(sequence_of(project), sequence_of(after))
        self._before = (old_video, old_audio, copy.deepcopy(project.av_track_groups), old_sequence)
        self._after = (new_video, new_audio, copy.deepcopy(after.av_track_groups), new_sequence)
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
        from ..projects.studio_revisions import EDIT_JOURNAL_KEY
        self.state_keys = {key for key in (project.studio_state.keys() | after.studio_state.keys()) - {EDIT_JOURNAL_KEY}
                           if key not in project.studio_state or key not in after.studio_state
                           or project.studio_state[key] != after.studio_state[key]}
        from .studio_caption_timeline import CaptionReceiptSplice, KEY
        self.receipt_patch = (CaptionReceiptSplice.capture(project.studio_state.get(KEY),after.studio_state.get(KEY))
                              if KEY in self.state_keys else None)
        snapshot_keys=self.state_keys-{KEY} if self.receipt_patch is not None else self.state_keys
        from . import further_sounds
        self.sound_notes = further_sounds.changed_notes(project, after)
        self.before_state = {key: encode_snapshot(project.studio_state[key]) for key in snapshot_keys if key in project.studio_state}
        self.after_state = {key: encode_snapshot(after.studio_state[key]) for key in snapshot_keys if key in after.studio_state}
        self.skipped_caption_speakers = frozenset()
        self.selection = {name: copy.deepcopy(getattr(page.timeline, name)) for name in (
            'selected_video_track_id', 'selected_video_clip_id', 'selected_segment_id', 'selected_segment_ids',
            'selected_audio_track_id', 'selected_audio_clip_ids', '_unified_selection') if hasattr(page.timeline, name)} if page else {}
        self.playhead_before = int(page.timeline.playhead_ms) if page else None
        self.playhead_after = playhead_after

    def video_tracks_after(self):
        return self._after[0].resolve(self.project.video_tracks)

    def retain_linked_selection(self, timeline):
        """Keep a validated retime selection paired when the playhead is remapped.

        Publish only after acceptance, including Rust checkout. Neither the
        history cursor nor its callback needs to keep a page or document alive.
        """
        from weakref import ref
        audio = frozenset(getattr(timeline, 'selected_audio_clip_ids', ()))
        video = frozenset(timeline.selected_segment_ids)
        if not audio or not video or getattr(timeline, 'project', None) is not self.project:
            return
        target, owner = ref(timeline), ref(self.project)
        binding = getattr(timeline, '_selection_binding', None)
        focus, segment = timeline.selected_video_clip_id, timeline.selected_segment_id

        def restore(_undone):
            view = target()
            if (view is None or owner() is None or view.project is not owner()
                    or getattr(view, '_selection_binding', None) is not binding
                    or view.selected_video_clip_id != focus or view.selected_audio_clip_ids != audio
                    or view.selected_segment_ids == video or len(view.selected_segment_ids) > 1
                    or view.selected_track_header or view.selected_gap or view.selected_transition_id):
                return
            # _sequence_changed follows one playhead segment but leaves its
            # companion set intact. Never infer video IDs from loose audio.
            view.selected_segment_ids = set(video)
            view.selected_segment_id = segment
            view.selection_count_changed.emit(view.clip_selection().count)
            view.update()

        self._linked_view = restore

    def on_screen(self):
        return getattr(self, '_linked_view', None)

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
                fields['cues'] = _history_copy([borrowed_record(c) for c in read_cues(project)])
            if self.speakers:
                fields['speakers'] = [copy.deepcopy(borrowed_record(s)) for s in project.speakers]
            for name, keys in (('studio_state', self.state_keys | {'intentional_empty_sources', 'caption_timeline',
                                  'cue_statuses', 'term_word_overrides', 'review_confirmations'}),
                               ('generation_metadata', {'translations', 'translation_records'}
                                | self.speaker_metadata.keys())):
                view = read_fields(project, name)
                fields[name] = {k: _history_copy(view[k]) for k in keys if k in view}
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
        """What this edit changed, against the project as it is now: the check that follows an edit puts the
        clips of a lane and the lanes themselves in order. Written down in the order the edit made them, a clip
        moved past another was looked for in the other's place, and no jump went back over it (2026-12-24)."""
        from ..projects.studio_project import borrowed_record
        result = []
        if self.sound_notes or getattr(self, 'curve_asset', None):
            from . import further_sounds
            pool = project.media_pool
            if getattr(self, 'curve_asset', None):
                pool = self.curve_asset.without(pool)
            before = copy.copy(project)
            before.media_pool = [copy.copy(asset) for asset in pool]
            further_sounds.put_notes(before, self.sound_notes, False)
            changes(borrowed_record(before.media_pool), borrowed_record(project.media_pool),
                    ['media_pool'], result)
        for i, name in enumerate(('video_tracks', 'audio_tracks')):
            left, live = self._before[i], getattr(project, name)
            if [shell.id for shell, _ in left.tracks] != [track.id for track in live]:
                # A track was made (or its audio row retired): the lanes no longer pair up one to one.
                changes(borrowed_record(left.resolve(live)), borrowed_record(live), [name], result)
                continue
            for ti, ((old_track, old_ids), new_track) in enumerate(zip(left.tracks, live)):
                path = [name, ti]
                new_ids = tuple(clip.id for clip in new_track.clips)
                shell = copy.copy(new_track)
                shell.clips = []
                changes(borrowed_record(old_track), borrowed_record(shell), path, result)
                # Shared clip objects never enter the diff. An insertion owns
                # only its inserted records, even in a lane with many cuts.
                from difflib import SequenceMatcher
                now = {c.id: c for c in new_track.clips}
                def before(key):
                    return borrowed_record(left.rows.get((old_track.id, key), now.get(key)))
                for kind, a, b, c, d in SequenceMatcher(None, old_ids, new_ids, autojunk=False).get_opcodes():
                    if kind == 'equal':
                        for j in range(c, d):
                            key = new_ids[j]
                            if (old_track.id, key) in left.rows:
                                changes(before(key), borrowed_record(now[key]), path + ['clips', j], result)
                    else:
                        result.append([path + ['clips'], [before(key) for key in old_ids[a:b]],
                                       [borrowed_record(now[key]) for key in new_ids[c:d]], c])
        changes(borrowed_record(self._before[2]), borrowed_record(project.av_track_groups), ['av_track_groups'], result)
        live = sequence_of(project)
        changes(self._before[3].journal_view(live), self._after[3].journal_view(live, live), ['edit_sequence'], result)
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
                                    audios.resolve(self.project.audio_tracks), groups, sequence,
                                    live=sequence_of(self.project))

    @property
    def after(self):
        # Hover preflight and legacy pool callers request a detached graph.
        return self._materialize(self._after)

    @property
    def before(self):
        return self._materialize(self._before)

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
        assets = getattr(self, 'curve_asset', None)
        if assets or self.sound_notes:
            dirty |= D.ASSET_CATALOG
        if cues is None and (self.state_keys or self.before_settings != self.after_settings):
            dirty |= D.PROJECT_METADATA
        page = self.page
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
                                   studio_state_keys=scoped_metadata if dirty & D.PROJECT_METADATA else (),
                                   replace_state_keys=self.state_keys if replacement and scoped_metadata is not None else (),
                                   generation_metadata_keys=generation_keys,
                                   replace_generation_keys=translation_keys if replace_translations else ()) as transaction:
                if cues is None and not switch and not self.state_keys & _CAPTION_STATE:
                    # Asked now, not when the command was made: an undo may find the captions
                    # borrowed and taken back since. None while they are borrowed.
                    from .caption_revision import current
                    transaction.preserved_captions = current(project)
                if replacement and self.cue_shifts:
                    transaction.timing_only_cue_ids = frozenset(self.cue_shifts)
                if draft is None:
                    videos, audios, groups, sequence = self._materialize(snapshot)
                else:
                    videos, audios = draft.video_tracks, draft.audio_tracks
                    # History owns detached deltas. Transfer the one-shot draft directly.
                    groups, sequence = draft.av_track_groups, sequence_of(draft)
                if assets:
                    assets.apply(project, snapshot is self._after)
                if self.sound_notes:
                    from . import further_sounds
                    project.media_pool = [copy.copy(asset) if asset.asset_id in self.sound_notes else asset
                                          for asset in project.media_pool]
                    further_sounds.put_notes(project, self.sound_notes, snapshot is self._after)
                project.video_tracks, project.audio_tracks, project.av_track_groups = videos, audios, groups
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
            rust_edit.travel(self, snapshot is self._after)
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
            page.timeline.drop_gone_clips(project)
            if getattr(page, '_media_graph_refreshed', None) != (id(project), state.revision):
                page.timeline.refresh_media_graph()
            target = min(max(0, int(page.timeline.playhead_ms if playhead is None else playhead)), timeline_duration_ms(project))
            moved = target != int(page.timeline.playhead_ms)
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

        if (show := self.on_screen()) is not None:
            show(snapshot is self._before)

    def redo(self):
        self._apply(self._after, self.playhead_after, self.after_cues, self.after_settings, self.after_state)
        if getattr(self, 'clipboard_selection', None) is not None and self.page and self.page.project is self.project:
            self.page.timeline.selected_clip_edge = None
            self.page.timeline._publish_clip_selection(self.clipboard_selection)

    def undo(self):
        self._apply(self._before, self.playhead_before, self.before_cues, self.before_settings, self.before_state)


def clip_edit_command(project, track_id, action, **values):
    """Preflight all linked locks and collisions before publishing one change."""
    # A primary clip can own ASR sentences. The group command moves all of them in this step.
    if action == 'move':
        from .semantic_recut import with_source_captions
        from .studio_selection import ClipSelection, move_selection_command
        keys = set(values.get('clip_ids') or ()) | {values.get('clip_id')}
        track = next((t for t in project.video_tracks if t.id == track_id), None)
        item = next((c for c in track.clips if c.id == values.get('clip_id')), None) if track else None
        locked = values.get('locked_speakers', ())
        if item and not video_track_locked(project, track) and int(values['start']) >= 0:
            group = with_source_captions(project, ClipSelection(video_ids=keys), values.get('page'), locked)
            if group.cue_ids:
                delta = int(values['start']) - item.timeline_in_ms
                if any(c.timeline_in_ms + delta < 0 for c in track.clips if c.id in keys):
                    raise ValueError('片段不能移动到负时间')
                command = move_selection_command(project, group, delta,
                                                 page=values.get('page'), locked_speakers=locked)
                command.changed = values.get('changed')
                return command
    if action in {'ripple_start', 'ripple_end', 'gap'}:
        return _clip_edit_command(project, track_id, action, **values)
    if action in {'split', 'trim'}:
        from .retime_audio import check_components
        check_components(project, multistream_only=True)
    if action == 'trim' and track_id == primary_video_track_id(project):
        from .semantic_recut import with_source_captions
        from .studio_selection import ClipSelection
        group = with_source_captions(project, ClipSelection(video_ids={values.get('clip_id')}),
                                     values.get('page'), values.get('locked_speakers', ()))
        if group.cue_ids:
            return _clip_edit_command(project, track_id, action, **values, followers=group.cue_ids)
    return (_razor(project, track_id, **values) if action == 'split' else None) or \
        captions_stay(_clip_edit_command)(project, track_id, action, **values)


def _razor(project, track_id, *, clip_id='', clip_ids=(), time_ms=None, page=None, **_values):
    from .razor_splice import RazorSplice
    track = _editable(project, track_id, clip_ids=(clip_id,) if clip_id else clip_ids or None)
    target = next((c for c in track.clips if c.id == clip_id), None)
    from . import nest_sound
    if nest_sound.cut_by(project, {clip_id}, int(time_ms)):
        return None
    return RazorSplice.prepare(project, track, target, int(time_ms), page) if target is not None else None


def _clip_edit_command(project, track_id, action, *, clip_id='', start=None, end=None,
                       time_ms=None, page=None, locked_speakers=(), changed=None, clip_ids=(), followers=()):
    audio = next((t for t in project.audio_tracks if t.id == track_id), None) if action == 'gap' else None
    if audio is not None and audio.locked:
        raise ValueError('音频轨道已锁定，请先解锁')
    original_track = audio if audio is not None else _editable(project, track_id, clip_ids=(clip_id,) if clip_id else clip_ids or None)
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
                            preserve_captions=not followers and _split_preserves_captions(project))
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
        native = rust_edit.move([(track, item) for item in track.clips if item.id in ids], delta)
        from . import nest_sound
        nest_sound.shift(working, nest_sound.going_with(project, ids), delta)
    elif action == 'trim':
        clock = ClipClock.read(working, clip)
        source, begins = clip.source_in_ms, clip.timeline_in_ms
        _trim(clip, start, end, asset_by_id(working, clip.asset_id), project=working)
        if clip.playback_rate != 1:
            clock.child(clip.timeline_in_ms - begins, clip.source_in_ms - source).store(working, clip)
        if followers:
            from .semantic_recut import trim_followers
            trim_followers(project, working, followers, clip)
    elif action == 'split':
        from . import nest_sound
        native = _single_split(working, track, clip, int(time_ms))
        _split_nested_sounds(working, nest_sound.cut_by(project, {clip_id}, int(time_ms)), int(time_ms))
    else:
        raise ValueError(f'未知编辑操作：{action}')
    track.clips.sort(key=lambda c: (c.timeline_in_ms, c.id))
    labels = {'move':'移动视频片段', 'trim':'裁切视频边缘', 'split':'拆分视频片段'}
    command = _finalize_edit(project, working, labels[action], page=page, playhead_after=playhead_after,
                             locked_speakers=locked_speakers, changed=changed)
    if action in {'move', 'split'}:
        command._rust_edit = native
    return command
