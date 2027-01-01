"""Cross-track clip selection and one atomic, rigid group move."""
from __future__ import annotations
from dataclasses import dataclass, field
from . import rust_edit

@dataclass
class ClipSelection:
    video_ids: set[str] = field(default_factory=set)
    audio_ids: set[str] = field(default_factory=set)
    cue_ids: set[str] = field(default_factory=set)
    subtitle_layer: str = 'original'
    # Alt+click (2026-12-18): only the clicked picture or sound, its linked partner stays where it is.
    alone: bool = False

    @property
    def count(self):
        return len(self.video_ids)+len(self.audio_ids)+len(self.cue_ids)


def expand_linked_selection(project, selection):
    from .studio_clip_edit import video_track_locked
    video = {c.id:(t,c) for t in project.video_tracks for c in t.clips}
    audio = {c.id:(t,c) for t in project.audio_tracks for c in t.clips}
    linked_groups = {g.id for g in project.av_track_groups if g.linked}
    selection.video_ids = {key for key in selection.video_ids if key in video and not video_track_locked(project,video[key][0])}
    if selection.alone:
        selection.audio_ids = {key for key in selection.audio_ids if key in audio and not audio[key][0].locked}
        return selection
    # Follower streams have a clip reference but deliberately no link_group_id.
    # Resolve owners before partners so clicking the last stream also selects the first.
    partners = {c.id: c.linked_video_clip_id for track, c in audio.values()
                if not track.locked and (c.link_group_id in linked_groups or track.stream_ordinal >= 0)
                and c.linked_video_clip_id in video}
    selection.audio_ids = {key for key in selection.audio_ids if key in audio and not audio[key][0].locked}
    selection.video_ids.update(partners[key] for key in selection.audio_ids if key in partners)
    selection.video_ids = {key for key in selection.video_ids if not video_track_locked(project, video[key][0])}
    selection.audio_ids.difference_update(key for key, owner in partners.items() if owner not in selection.video_ids)
    selection.audio_ids.update(key for key, owner in partners.items() if owner in selection.video_ids)
    return selection


def remove_linked_selection(project,selection,media,clip_id):
    """Deselect an editable AV group as the same unit used by its move."""
    getattr(selection,{'video':'video_ids','audio':'audio_ids','subtitle':'cue_ids'}[media]).discard(clip_id)
    if media=='subtitle':return selection
    linked_groups={g.id for g in project.av_track_groups if g.linked}
    audio=[c for t in project.audio_tracks for c in t.clips if c.link_group_id in linked_groups or t.stream_ordinal >= 0]
    video_id=clip_id if media=='video' else next((c.linked_video_clip_id for c in audio if c.id==clip_id),'')
    if video_id:
        selection.video_ids.discard(video_id)
        selection.audio_ids.difference_update(c.id for c in audio if c.linked_video_clip_id==video_id)
    return selection


def forward_selection(project, start_ms, *, lane=None, locked_speakers=()):
    from .studio_clip_edit import video_track_locked
    from .studio_edit_sequence import projected_cues
    result = ClipSelection()
    start_ms = int(start_ms)
    for track in project.video_tracks:
        if (lane is None or lane == ('video',track.id)) and not video_track_locked(project,track):
            result.video_ids.update(c.id for c in track.clips if c.timeline_out_ms > start_ms)
    for track in project.audio_tracks:
        if (lane is None or lane == ('audio',track.id)) and not track.locked:
            result.audio_ids.update(c.id for c in track.clips if c.timeline_out_ms > start_ms)
    result.cue_ids.update(c.id for c in projected_cues(project) if c.end_ms > start_ms
                          and c.speaker_id not in locked_speakers
                          and (lane is None or lane == ('subtitle',c.speaker_id)))
    # Shift single-track is intentionally literal; linked partners are moved
    # by the edit core, but are not added to another visible lane's selection.
    return expand_linked_selection(project,result) if lane is None else result


def move_selection_command(project, selection, delta_ms, *, page=None, locked_speakers=()):
    from .semantic_recut import with_source_captions
    selection = with_source_captions(project, expand_linked_selection(project, selection), page, locked_speakers)
    from .studio_caption_timeline import independent_captions
    if independent_captions(project) and not selection.video_ids and not selection.audio_ids:
        # A caption-only move already has a typed timing transaction. Avoid a
        # complete AV edit snapshot and structural model reset for unchanged
        # video/audio, while keeping word clocks and one undo step.
        from .studio_commands import BatchTimingCommand
        from ..projects.document_read import read_cue_by_id
        targets = []
        for cid in selection.cue_ids:
            try: row=read_cue_by_id(project,cid)
            except KeyError: continue
            if row.speaker_id not in locked_speakers: targets.append(row)
        if not targets:
            raise ValueError('没有可移动的未锁定片段')
        delta = max(-min(c.start_ms for c in targets), int(delta_ms))
        from .managed_caption_splice import prepare_intervals
        native, moved = rust_edit.caption_shift(targets, delta)
        if moved is None:
            moved = {c.id:(c.start_ms+delta,c.end_ms+delta) for c in targets}
        cmd=prepare_intervals(project,{c.id:(*moved[c.id], c.speaker_id) for c in targets},
                              '移动选中片段',getattr(page,'_changed',None))
        if cmd is None:
            cmd = BatchTimingCommand(project, moved, text='移动选中片段', changed=getattr(page, '_changed', None))
        cmd._rust_edit = native
        return cmd
    if not selection.cue_ids:
        from .studio_clip_edit import captions_stay
        return captions_stay(_move_selection)(project, selection, delta_ms, page, locked_speakers)
    from .semantic_splice import local_command
    scoped = local_command(project, selection.cue_ids, lambda draft:
                           _move_selection(draft, selection, delta_ms, page, locked_speakers))
    if scoped is not None:
        return scoped
    return _move_selection(project, selection, delta_ms, page, locked_speakers)


def _move_selection(project, selection, delta_ms, page, locked_speakers):
    from .studio_clip_edit import _finalize_edit, _split_preserves_captions, _working_copy, video_track_locked
    from .studio_caption_timeline import ensure_independent_captions, shift_caption
    media_only = vars(project).get('_captions_elsewhere')
    local = _split_preserves_captions(project)
    working = _working_copy(project, independent=not local, preserve_captions=local)
    if local and selection.cue_ids:
        from copy import deepcopy
        from .studio_caption_timeline import KEY
        ids=selection.cue_ids
        working._media_only_captions=False
        working.cues=[deepcopy(c) if c.id in ids else c for c in project.cues]
        source=project.studio_state.get(KEY)
        if source is not None:
            rows=source.get('instances',{})
            working.studio_state[KEY]=dict(source,instances={**rows,**{k:deepcopy(rows[k]) for k in ids if k in rows}})
    if not media_only:
        ensure_independent_captions(working)
    intervals = [(c.timeline_in_ms,c.timeline_out_ms) for t in working.video_tracks for c in t.clips if c.id in selection.video_ids]
    intervals += [(c.timeline_in_ms,c.timeline_out_ms) for t in working.audio_tracks for c in t.clips if c.id in selection.audio_ids]
    intervals += [(c.start_ms,c.end_ms) for c in working.cues if c.id in selection.cue_ids and c.speaker_id not in locked_speakers]
    if not intervals:
        raise ValueError('没有可移动的未锁定片段')
    delta = max(-min(a for a,b in intervals),int(delta_ms))
    moving = _editable_media(project, working, selection)
    native = rust_edit.move(moving, delta)
    if selection.video_ids and not selection.alone:
        from . import nest_sound
        pictures = selection.video_ids & {clip.id for _, clip in moving}
        nest_sound.shift(working, nest_sound.going_with(project, pictures) - selection.audio_ids, delta)
    for cue in working.cues:
        if cue.id in selection.cue_ids and cue.speaker_id not in locked_speakers:
            shift_caption(working,cue,delta)
    command = _finalize_edit(project,working,'移动选中片段',page=page,locked_speakers=locked_speakers)
    command._rust_edit = native
    return command


def _editable_media(project, working, selection):
    from .studio_clip_edit import video_track_locked
    video = [(t, c) for t in working.video_tracks if not video_track_locked(project, t)
             for c in t.clips if c.id in selection.video_ids]
    audio = [(t, c) for t in working.audio_tracks if not t.locked
             for c in t.clips if c.id in selection.audio_ids]
    return video + audio


def delete_selection_command(project, selection, *, page=None, locked_speakers=()):
    from .semantic_recut import with_source_captions
    selection = with_source_captions(project, expand_linked_selection(project, selection), page, locked_speakers)
    if not selection.video_ids and not selection.audio_ids:
        from .studio_commands import delete_cues_command
        from ..projects.document_read import read_selected
        targets = {c.id for c in read_selected(project, selection.cue_ids) if c.speaker_id not in locked_speakers}
        if not targets:
            raise ValueError('没有可删除的未锁定字幕')
        return delete_cues_command(project, targets, getattr(page, '_changed', None))
    if not selection.cue_ids:
        from .studio_clip_edit import captions_stay
        return captions_stay(_delete_selection)(project, selection, page, locked_speakers)
    from .semantic_splice import local_command
    scoped = local_command(project, selection.cue_ids, lambda draft:
                           _delete_selection(draft, selection, page, locked_speakers))
    if scoped is not None:
        return scoped
    return _delete_selection(project, selection, page, locked_speakers)


def _delete_selection(project, selection, page, locked_speakers):
    from .studio_clip_edit import _working_copy, _finalize_edit, video_track_locked
    from .semantic_recut import put_away, removed_uses
    packets = (removed_uses(project, ids=selection.cue_ids, locked=locked_speakers)
               if selection.video_ids and not selection.alone else {})
    working=_working_copy(project)
    put_away(working.studio_state, packets)
    if selection.alone:
        _release_kept_partners(working, selection)
    items = _editable_media(project, working, selection)
    native, removed = rust_edit.delete(items)
    if removed is None:
        removed = {(t.id, c.id) for t, c in items}
    removed_objects = {id(c) for t, c in items if (t.id, c.id) in removed}
    for track in (*working.video_tracks, *working.audio_tracks):
        track.clips = [c for c in track.clips if id(c) not in removed_objects]
    working.cues=[c for c in working.cues if c.id not in selection.cue_ids or c.speaker_id in locked_speakers]
    command = _finalize_edit(project,working,'删除选中片段',page=page,locked_speakers=locked_speakers)
    command._rust_edit = native
    return command


def _release_kept_partners(working, selection):
    """Deleting one half of a linked clip keeps the other half as its own clip, as 「分离音频」 would."""
    import uuid
    linked_groups = {g.id for g in working.av_track_groups if g.linked}
    videos = {c.id: c for t in working.video_tracks for c in t.clips}
    for track in working.audio_tracks:
        for sound in track.clips:
            owner = videos.get(sound.linked_video_clip_id)
            if owner is None or (sound.link_group_id not in linked_groups and track.stream_ordinal < 0):
                continue
            keep_sound = owner.id in selection.video_ids and sound.id not in selection.audio_ids
            keep_picture = sound.id in selection.audio_ids and owner.id not in selection.video_ids
            if not (keep_sound or keep_picture):
                continue
            if track.stream_ordinal >= 0 or any(t.stream_ordinal >= 0 and any(
                    c.linked_video_clip_id == owner.id for c in t.clips) for t in working.audio_tracks):
                raise ValueError('多音轨素材暂不支持只删画面或只删声音')
            owner.audio_enabled = False
            if keep_sound:
                sound.id = 'audio-' + uuid.uuid4().hex[:12]
                sound.linked_video_clip_id = ''
                sound.link_group_id = ''


def copy_selection_command(project, selection, delta_ms, *, page=None, locked_speakers=()):
    """Duplicate a rigid selection with fresh IDs and remapped linked audio."""
    import copy
    from .studio_clip_edit import _working_copy
    from .studio_caption_timeline import locked_caption_speakers

    locked_speakers = locked_caption_speakers(project, page, locked_speakers)

    from .semantic_recut import with_source_captions
    selection = expand_linked_selection(project, copy.deepcopy(selection))
    selection = with_source_captions(project, selection, page, locked_speakers, copying=True)
    from .semantic_splice import local_command
    local = local_command(project, selection.cue_ids, lambda draft: copy_selection_command(
        draft, selection, delta_ms, page=page, locked_speakers=locked_speakers))
    if local is not None:
        return local
    working = _working_copy(project)
    videos = [(t, c) for t in working.video_tracks for c in t.clips if c.id in selection.video_ids]
    audios = [(t, c) for t in working.audio_tracks for c in t.clips if c.id in selection.audio_ids]
    cues = [c for c in working.cues if c.id in selection.cue_ids and c.speaker_id not in locked_speakers]
    return _duplicate(project, working, videos, audios, cues, delta_ms, page, locked_speakers)


def _duplicate(project, working, videos, audios, cues, delta_ms, page, locked_speakers, snapshot=None):
    # Drag-copy and clipboard paste share ID remapping, caption receipts and
    # a single validated undo record. A clipboard does not follow live edits.
    import copy
    import uuid
    from .studio_clip_edit import _finalize_edit
    from .studio_caption_timeline import KEY, shift_caption
    starts = [c.timeline_in_ms for t, c in videos + audios] + [c.start_ms for c in cues]
    if not starts:
        raise ValueError('没有可复制的未锁定片段')
    delta = max(-min(starts), int(delta_ms))
    video_ids = {c.id: f'clip-{uuid.uuid4().hex[:12]}' for t, c in videos}
    from .retime_clock import ORIGINS, translate
    copied = ClipSelection()
    for track, clip in videos:
        clone = copy.deepcopy(clip)
        clone.id = video_ids[clip.id]
        origins = snapshot.origins if snapshot is not None else working.studio_state.get(ORIGINS, {})
        if clip.id in origins:
            working.studio_state.setdefault(ORIGINS, {})[clone.id] = copy.deepcopy(origins[clip.id])
        clone.timeline_in_ms += delta
        clone.timeline_out_ms += delta
        track.clips.append(clone)
        copied.video_ids.add(clone.id)
    for track, clip in audios:
        clone = copy.deepcopy(clip)
        clone.id = f'audio-{uuid.uuid4().hex[:12]}'
        clone.linked_video_clip_id = video_ids.get(clip.linked_video_clip_id, '')
        if not clone.linked_video_clip_id:
            clone.link_group_id = ''
        clone.timeline_in_ms += delta
        clone.timeline_out_ms += delta
        track.clips.append(clone)
        copied.audio_ids.add(clone.id)
    from . import parenting
    for track in working.video_tracks:
        for clone in track.clips:
            if clone.id in copied.video_ids and (ref := (clone.effects or {}).get(parenting.KEY)):
                clone.effects.update(parenting.remap({parenting.KEY: ref}, video_ids))
    from . import clip_matte
    clip_matte.after_copy([clip for track in working.video_tracks for clip in track.clips if clip.id in copied.video_ids])
    receipts = working.studio_state.get(KEY, {}).get('instances', {})
    from .semantic_recut import copy_annotations, take_cut_identity
    from .studio_media_pool import primary_video_track_id
    primary = primary_video_track_id(working)
    copied_cues = {}
    live = {row.id for row in working.cues} if snapshot and cues else set()
    for cue in cues:
        clone = copy.deepcopy(cue)
        if not take_cut_identity(working.studio_state, snapshot, cue, live):
            clone.id = f'cue-{uuid.uuid4().hex[:12]}'
        source_receipts = snapshot.receipts if snapshot is not None else receipts
        if cue.id in source_receipts:
            receipts[clone.id] = copy.deepcopy(source_receipts[cue.id])
            translate(receipts[clone.id], 0, copy_ids=(cue.id, clone.id))
            receipts[clone.id].update(parenting.remap({parenting.KEY: receipts[clone.id].get(parenting.KEY)}, video_ids))
        manual = working.studio_state.get('manual_caption_text', {})
        if cue.id in (snapshot.manual_ids if snapshot is not None else manual):
            working.studio_state.setdefault('manual_caption_text', {})[clone.id] = clone.text
        terms = snapshot.terms if snapshot is not None else working.studio_state.get('term_word_overrides', {})
        if cue.id in terms:
            working.studio_state.setdefault('term_word_overrides', {})[clone.id] = copy.deepcopy(terms[cue.id])
        owner = next((video_ids[c.id] for track, c in videos
                      if track.id == primary and c.timeline_in_ms <= cue.start_ms
                      and cue.end_ms <= c.timeline_out_ms), None)
        copy_annotations(working.studio_state, cue.id, clone.id, owner,
                         snapshot=snapshot.annotations.get(cue.id, {}) if snapshot is not None else None)
        shift_caption(working, clone, delta)
        working.cues.append(clone)
        copied_cues[cue.id] = clone.id
        copied.cue_ids.add(clone.id)
    # In the order of a committed lane: another one would count as a change of a locked lane.
    for track in working.video_tracks + working.audio_tracks:
        track.clips.sort(key=lambda c: (c.timeline_in_ms, c.timeline_out_ms, c.id))
    working.cues.sort(key=lambda c: (c.start_ms, c.id))
    label = '粘贴选中片段' if snapshot is not None else '复制选中片段'
    if snapshot is not None:
        from .studio_clip_edit import _check_collisions
        for track in working.audio_tracks:
            before = next((a for a in project.audio_tracks if a.id == track.id), None)
            if before is not None:
                _check_collisions(before, track)
    command = _finalize_edit(project, working, label, page=page, locked_speakers=locked_speakers)
    if copied_cues:
        from ..subtitle_rules.subtitle_translation import _migrated_container
        from .caption_copy_command import _remap
        records = (snapshot.translations if snapshot is not None else
                   (_migrated_container(project.generation_metadata, project.cues)[0] or {}).get('records', {}))
        splice = command.caption_translations
        for parent, clone in copied_cues.items():
            if parent in records:
                splice.after[clone] = _remap(records[parent], copied_cues)
                splice.after_view[clone] = records[parent].get('text') or None
                splice.active = True
    command.copied_selection = copied
    return command
