"""Versioned Studio proposals and projection of Rust checkout receipts.

Only the Qt cursor owns UI information. Neither it nor the dispatch queue
retains a reversible command once the writer has accepted a change.
"""
from __future__ import annotations

from copy import deepcopy

from ..projects.document_read import read_fields
from ..projects.edit_journal import changes
from ..projects.save_ownership import access
from ..projects.studio_runtime_state import DirtyDomain as D, state_for

_VISUAL = D.NATIVE_SUBTITLE | D.ADVANCED_PREVIEW | D.TIMELINE_PIXELS
_STATE = 'studio_state'
_META = 'generation_metadata'
_TRACKS = {'video_tracks', 'audio_tracks'}


def _cue_proposal(project, command):
    from ..timeline.managed_caption_fields import managed_root, reviewed_inputs
    from ..timeline.studio_commands import _field_domains, MutationOrigin
    from ..timeline.caption_revision import editable
    root = managed_root(project)
    if (root is None or root.tree.original_ranks is not None or not command.after or
            command.after.keys() - {'text', 'appearance_override', 'style_id', 'base_preset_id', 'effect_id'}):
        return None
    current = root.tree.get_by_id(command.source_cue_id)
    if current is None:
        raise ValueError('字幕已改变，未覆盖当前内容')
    old = editable(current)
    if any(getattr(old, k) != v for k, v in command.before.items()):
        raise ValueError('字幕已改变，未覆盖当前内容')
    # Overlapping rows can have editorial handoffs. Their planner owns the
    # full neighbourhood and submits all changes as a single batch.
    if (old.transform.get('display_handoff') or any(
            row.id != old.id for row in root.tree.query_range(max(0, old.start_ms-200), old.end_ms+200))):
        return None
    new = deepcopy(old)
    for field, value in command.after.items():
        setattr(new, field, deepcopy(value))
    if command.after.keys() & {'appearance_override', 'style_id', 'base_preset_id', 'effect_id'}:
        new.appearance_generation += 1
    new.validate()
    from ..projects.studio_project import borrowed_record
    result = []
    changes(borrowed_record(old), borrowed_record(new), ['cues', root.tree.row_number(old.id)], result)
    state = read_fields(project, _STATE)
    updates = reviewed_inputs(project)
    if 'text' in command.after:
        if command.origin in {MutationOrigin.ASR, MutationOrigin.LLM} and old.id in (state.get('manual_caption_text') or {}):
            return None
        updates['manual_caption_text'] = command._manual_texts(command.after)
    for key, updated in updates.items():
        if key in state:
            changes(state[key], updated, [_STATE, key], result)
        else:
            result.append([[_STATE, key], [], [updated]])
    dirty = _field_domains(command.after)
    if command._alignment_marker_only:
        dirty &= ~(D.CUE_STYLE | D.TRANSFORM)
    return result, dirty


def proposal(project, command):
    """Return a fully prepared delta only for commands with no other writes."""
    kind = type(command)
    name = kind.__name__
    module = kind.__module__.rsplit('.', 1)[-1]
    if getattr(command, 'project', project) is not project:
        raise ValueError('工程已切换，未执行过期命令')
    if (module,name)==('durable_proposal','DurableProposal'):
        return command.prepare(project)
    if (module, name) == ('studio_commands', 'SetCueFieldsCommand'):
        return _cue_proposal(project, command)
    if (module, name) == ('studio_media_commands', 'TrackStateCommand'):
        # Unlocking an empty default sound lane retires the lane and its link.
        # Tell the writer about that structural change before publishing it.
        if any(name == 'audio_tracks' and not track.clips and track.id == key
               for name, key, *_ in command.edits for track in project.audio_tracks):
            from ..timeline.studio_media_commands import detached
            from ..projects.studio_project import sync_linked_av_contract, borrowed_record
            trial = detached(project, captions=False)
            for name, key, field, old, new in command.edits:
                track = next(row for row in getattr(trial, name) if row.id == key)
                if getattr(track, field) != old:
                    raise ValueError('轨道已改变，操作未提交')
                setattr(track, field, new)
            sync_linked_av_contract(trial)
            if len(trial.audio_tracks) != len(project.audio_tracks):
                records = command.journal_delta(project, changes)
                # Record the explicit unlock before retiring the empty auto-link.
                # Reverse playback restores the empty row first, then its lock.
                for field in ('audio_tracks','av_track_groups'):
                    before = borrowed_record(getattr(project, field))
                    if field == 'audio_tracks':
                        for path, _, values in records:
                            if path[0] == field:
                                before[path[1]][path[2]] = values[0]
                    changes(before, borrowed_record(getattr(trial, field)), [field], records)
                return records, command.dirty | D.AUDIO_TRACKS | D.TIMELINE_INDEX
    if (module, name) in {('unified_caption_lock', '_SetCaptionLocks'),
                          ('studio_media_commands', 'TrackStateCommand')}:
        return command.journal_delta(project, changes), getattr(command, 'dirty', D.AUTOSAVE)
    if (module, name) == ('studio_track_gain', 'TrackGainCommand'):
        values = [('audio_track_gain_db', command.before, command.after, {})]
        dirty = D.AUDIO_GAIN | D.TIMELINE_PIXELS
    elif (module, name) == ('studio_caption_timeline', 'SetCaptionRippleCommand'):
        values = [('caption_ripple_disabled_speakers', command.before, command.after, [])]
        dirty = D.PROJECT_METADATA | D.TIMELINE_PIXELS
    else:
        if (module, name) == ('studio_bilingual', 'SetBilingualDisplayCommand'):
            values = [(k, old, new, None) for k, old, new in
                      zip(('bilingual', 'bilingual_mode'), command.before, command.after)]
            dirty = _VISUAL
        elif (module, name) == ('studio_punctuation', 'SetMathFormulasCommand'):
            values = [(command.key, command.before, command.after, None)]
            dirty = _VISUAL
        elif (module, name) == ('speaker_name_controls', 'SetSpeakerNamesCommand'):
            from ..caption_style.speaker_names import KEY
            values = [(KEY, command.before, command.after, None)]
            dirty = _VISUAL
        elif (module, name) in {('canvas_background_ui', 'CanvasBackgroundCommand'),
                                ('chapter_bar_ui', 'ChapterBarCommand')}:
            key = 'chapter_bar' if name == 'ChapterBarCommand' else 'canvas_background'
            values = [(key, command.before, command.after, None)]
            dirty = D.VIDEO_COMPOSITION
        elif (module, name) == ('studio_sound_events', 'SoundEventsCommand'):
            values = [('sound_event_notes', command.before, command.after, None)]
            dirty = D.TIMELINE_PIXELS
        else:
            from ..projects.rust_native_commands import prepare as native_fields
            prepared = native_fields(project, command)
            if prepared is not None:
                return prepared
            from .field_batches import prepare
            return prepare(project, command)
        # Keep the old review evidence initialization on the first edit.
        from ..timeline.managed_caption_fields import reviewed_inputs
        if reviewed_inputs(project):
            return None
    records = []
    state = read_fields(project, _STATE)
    for key, old, new, default in values:
        if state.get(key, default) != old:
            raise ValueError('属性已改变，请重新选择')
        current = [old] if key in state else []
        if current != [new]:
            records.append([[_STATE, key], current, [new]])
    return records, dirty | D.AUTOSAVE


def _updates(patches):
    for patch in patches:
        records = patch['delta']
        reverse = patch['reverse']
        for item in reversed(records) if reverse else records:
            yield item, reverse


def _sparse(project, patches, dirty):
    """Prepare replacements without borrowing unrelated rows or history."""
    from .edit_journal_capture import REVIEW, review_copy
    from .history_drawer_ui import _replay
    from .timing_proposal import project_timing
    if project_timing(project,patches,dirty):
        return True
    from .caption_proposals import project_caption
    if project_caption(project,patches,dirty):
        return True
    keys = {_STATE: set(), _META: set()}
    review_paths = []
    tracks = {}
    cue_ranks = set()
    seq = set()
    for record, _ in _updates(patches):
        path = record[0]
        if len(path) >= 2 and path[0] in keys:
            keys[path[0]].add(path[1])
            if path[0] == _STATE and path[1] == REVIEW:
                review_paths.append(path)
        elif len(path) == 3 and path[0] in _TRACKS and path[2] in {'enabled','locked','muted','soloed','name'}:
            tracks.setdefault(path[0], {}).setdefault(path[1], set()).add(path[2])
        elif len(path)==2 and path[0]=='edit_sequence' and path[1] in ('video_track_locked','danmaku_path'):
            seq.add(path[1])
        elif len(path) >= 3 and path[0] == 'cues' and path[2] not in {'id','start_ms','end_ms','speaker_id'}:
            cue_ranks.add(path[1])
        else:
            return False
    root = None
    if cue_ranks:
        from ..timeline.managed_caption_fields import managed_root
        root = managed_root(project)
        if (root is None or root.tree.original_ranks is not None or tracks or seq or keys[_META]
                or keys[_STATE] - {'manual_caption_text','current_issue_legacy_inputs','caption_group_transform'}):
            return False
    from ..timeline.studio_edit_sequence import sequence_of
    data = {}
    for group, names in keys.items():
        if names:
            current = read_fields(project, group)
            data[group] = {k: (review_copy(current[k], review_paths)
                               if group == _STATE and k == REVIEW else deepcopy(current[k]))
                           for k in names if k in current}
    if seq:
        data['edit_sequence'] = {name:getattr(sequence_of(project),name) for name in seq}
    for group, indices in tracks.items():
        original = getattr(project, group)
        data[group] = {rank: {field: getattr(original[rank], field) for field in names}
                       for rank, names in indices.items()}
    if root is not None:
        data['cues'] = {rank: root.tree[rank].to_dict() for rank in cue_ranks}
    for record, reverse in _updates(patches):
        _replay(data, record, reverse)
    switch = None
    ids = ()
    ranges = ()
    if root is not None:
        from ..projects.studio_project import StudioCue
        from ..timeline.managed_caption_fields import with_rows
        rows = [StudioCue(**row) for row in data['cues'].values()]
        for row in rows:
            row.validate()
        after = with_rows(root, rows)
        after.seal()
        switch = (root, after)
        ids = frozenset(row.id for row in rows)
        ranges = tuple((row.start_ms, row.end_ms) for row in rows)
    if not dirty:
        dirty = D.PROJECT_METADATA | _VISUAL | D.QC | D.AUDIO_GAIN | D.VIDEO_COMPOSITION
        if root is not None:
            dirty |= D.CUE_STYLE | D.CUE_CONTENT
        if seq:
            dirty |= D.SEQUENCE_STRUCTURE
        if tracks:
            dirty |= D.VIDEO_TRACKS | D.AUDIO_TRACKS
    with state_for(project).transaction(
            project, action_id='history_checkout', dirty=dirty | D.AUTOSAVE,
            studio_state_keys=keys[_STATE], replace_state_keys=keys[_STATE],
            generation_metadata_keys=keys[_META], replace_generation_keys=keys[_META] if switch else (),
            media_untouched=not tracks and not seq,
            snapshot_cues=False, caption_switch=switch, replace_cues=switch is not None,
            affected_cue_ids=ids, affected_ranges=ranges) as tx:
        if switch:
            tx.local_caption_state, tx.caption_ids = True, ids
            after.install(project, previous=root)
        for group, names in keys.items():
            for key in names:
                if key in data[group]:
                    getattr(project, group)[key] = data[group][key]
                else:
                    getattr(project, group).pop(key, None)
        for group, indices in tracks.items():
            for rank, names in indices.items():
                for field in names:
                    setattr(getattr(project, group)[rank], field, data[group][rank][field])
        for name in seq:
            setattr(sequence_of(project),name,data['edit_sequence'][name])
        if seq and (owner := vars(project).get('_formal_owner')) is not None:
            owner.exposed.add('_edit_sequence_runtime')     # changed here, so the next comparison reads it again
    return True


def _clip_fields(project, patches, dirty):
    """Prepare each affected clip once before publishing a single revision."""
    from copy import copy
    from .history_drawer_ui import _replay
    rows={}
    data={'video_tracks':{}}
    for record, reverse in _updates(patches):
        p=record[0]
        if len(p)<5 or p[0]!='video_tracks' or p[2]!='clips' or p[4] not in ('effects','transform'):
            return False
        ti,ci=p[1],p[3]
        if (ti,ci) not in rows:
            clip=project.video_tracks[ti].clips[ci]
            rows[ti,ci]=clip
            clips=data['video_tracks'].setdefault(ti,{'clips':{}})['clips']
            clips[ci]=dict(effects=deepcopy(clip.effects),transform=deepcopy(vars(clip.transform)))
        _replay(data,record,reverse)
    if not rows:
        return False
    replacements=[]
    for (ti,ci),clip in rows.items():
        attrs=data['video_tracks'][ti]['clips'][ci]
        candidate=copy(clip)
        candidate.effects=attrs['effects']
        candidate.transform=type(clip.transform)(**attrs['transform'])
        candidate.validate()
        replacements.append((clip,candidate))
    with state_for(project).transaction(project,action_id='video_keyframe',
            dirty=(dirty or D.VIDEO_COMPOSITION)|D.AUTOSAVE,snapshot_cues=False,
            affected_sequence_ids=tuple(c.id for c in rows.values())) as tx:
        tx.clip_composition_before=[(c,c.effects,c.transform) for c in rows.values()]
        if dirty and dirty & D.VIDEO_KEYFRAMES and len(rows)==1:
            clip=replacements[0][0]
            tx.keyframe_change=clip,clip.effects
        for clip,candidate in replacements:
            clip.effects,clip.transform=candidate.effects,candidate.transform
    return True


def _media(project, patches, dirty):
    """Replacing a media collection must not borrow the entire caption list."""
    from .media_proposals import project_media
    if project_media(project,patches,dirty):
        return True
    from .history_drawer_ui import _decode, _plain, _replay
    data={}
    for record,reverse in _updates(patches):
        field=record[0][0]
        if field not in ('media_pool','audio_tracks','video_tracks','av_track_groups'):
            return False
        if field not in data:
            data[field]=_plain(project,field)
        _replay(data,record,reverse)
    if not data:
        return False
    replacements=_decode(project,data)
    if not dirty:
        dirty=(D.MEDIA_POOL|D.ASSET_CATALOG|D.AUDIO_TRACKS|D.VIDEO_TRACKS|
               D.MEDIA_TIMING|D.VIDEO_COMPOSITION|D.TIMELINE_PIXELS)
    with state_for(project).transaction(project,action_id='media_checkout',dirty=dirty|D.AUTOSAVE,
            snapshot_cues=False, replace_media=True,studio_state_keys=(),generation_metadata_keys=()):
        for field,values in replacements.items():
            setattr(project,field,values)
    return True


def project_records(page, patches, dirty=None):
    """Validate a receipt against the projection, then publish it in one transaction."""
    from .history_drawer_ui import _apply, _decode, _plain, _replay
    from .managed_projection import project_managed
    project = page.project
    with access(project):
        # A managed document takes every caption change as one new view. The routes after it serve
        # settings and media, and a project whose captions are lent out.
        # A track eye refreshes every visible caption, but changes no cue.
        # Keep the immutable caption view or a style refresh would borrow
        # and revalidate the whole document.
        eye = any(r[0][:2] == [_STATE, 'subtitle_track_visibility'] for r, _ in _updates(patches))
        if (not project_managed(project, patches, dirty, captions=not eye)
                and not _sparse(project, patches, dirty) and not _clip_fields(project, patches, dirty)
                and not _media(project, patches, dirty) and not project_managed(project, patches, dirty)):
            data = {}
            for record, reverse in _updates(patches):
                field = record[0][0]
                if field not in data:
                    data[field] = _plain(project, field)
                _replay(data, record, reverse)
            _apply(project, _decode(project, data))
    changed_state = {r[0][1] for r, _ in _updates(patches) if len(r[0]) >= 2 and r[0][0] == _STATE}
    refresh_sync_map(page, changed_state)
    if 'speaker_track_order' in changed_state:
        timeline=getattr(page,'timeline',None)
        if hasattr(timeline,'reindex_project'):
            try:
                timeline.reindex_project()
                timeline.update()
            except Exception as error:
                if hasattr(page,'save_state'):
                    page.save_state.setText(str(error))
    for key in ('canvas_background', 'chapter_bar'):
        if key in changed_state:
            controller = getattr(page, key, None)
            if controller is not None:
                try:
                    controller.stored_changed()
                except Exception as error:
                    # The projection already committed. A panel failure must
                    # not silently move only the writer back to its parent.
                    if hasattr(page, 'save_state'):
                        page.save_state.setText(str(error))


def refresh_sync_map(page, changed_state):
    if 'av_sync_overrides' in changed_state and hasattr(page, '_maybe_apply_av_sync_map'):
        try:
            page._maybe_apply_av_sync_map()
        except Exception as error:
            # Retry the preview on the next tick without reversing a committed edit.
            page._applied_av_sync_map = None
            if hasattr(page, 'save_state'):
                page.save_state.setText(str(error))
