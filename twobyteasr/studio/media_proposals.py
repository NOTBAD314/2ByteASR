"""Submit an already planned media edit without ever running its Qt command.

The old planners own placement, timing and links. Validate a detached AV graph,
including stream lanes created by validation, before comparing it with the
live parent. Only the accepted records may be installed on that parent.
"""
from __future__ import annotations

from contextlib import contextmanager, nullcontext
from copy import deepcopy
import marshal
from types import SimpleNamespace

from ..projects.document_read import read_fields
from ..projects.edit_journal import changes, ROOT_STATE, ROOT_METADATA
from ..projects.project_fields import formal
from ..projects.studio_project import borrowed_record
from ..projects.studio_runtime_state import DirtyDomain as D, state_for
from ..timeline.studio_edit_sequence import EditSequence, replace_runtime_sequence, sequence_of
from ..timeline.studio_media_pool import primary_video_track_id, validate_media_graph

_LANES = ('video_tracks', 'audio_tracks', 'av_track_groups')
_GRAPH = ('media_pool', *_LANES)
_ROUTING = {'audio_keyframes', 'audio_track_gain_db', 'audio_master_track_id', 'primary_video_track_id'}
_MEDIA_STATE = _ROUTING | {'audio_master_mode', 'audio_solo_track_ids', 'clip_transitions',
                           'selected_video_track_id', 'caption_bound_clip_ids'}
_DIRTY = (D.AUTOSAVE | D.TIMELINE_PIXELS | D.TIMELINE_INDEX | D.SEQUENCE_STRUCTURE |
          D.MEDIA_TIMING | D.VIDEO_TRACKS | D.AUDIO_TRACKS | D.VIDEO_COMPOSITION)


def _check(condition):
    if not condition:
        raise ValueError('素材、轨道或时间轴已改变，请重新选择')


def _parent(project, cmd):
    _check(cmd.project is project)
    revision = getattr(cmd, 'media_revision', None)
    if revision is not None:
        _check(revision == state_for(project).playback_revision)


def _subset(state, keys):
    return {k: state[k] for k in keys if k in state}


def _verify_locks(project, draft):
    # Inserting or removing an unrelated track may renumber z values.
    locked_video = {lane.id for lane in project.video_tracks if lane.locked}
    locked_audio = {g.audio_track_id for g in project.av_track_groups
                    if g.linked and g.video_track_id in locked_video}
    for name in _LANES[:2]:
        lanes = {t.id: t for t in getattr(draft, name)}
        for old in getattr(project, name):
            new = lanes.get(old.id)
            locked = old.locked or (name == 'audio_tracks' and old.id in locked_audio)
            if locked and (new is None or old.locked != new.locked or old.clips != new.clips):
                raise ValueError('关联轨道已锁定，请先解锁')


def _graph(project, before, after, pool, dirty, *, state_keys=(), old=None, new=None, detached=False):
    live = sequence_of(project)
    _check(all(getattr(project, k) == v for k, v in zip(_LANES, before)) and live == before[3])
    state = read_fields(project, 'studio_state')
    previous = _subset(state, state_keys)
    # A clip chosen meanwhile moves the selection, not the document.
    fixed = [key for key in state_keys if formal('studio_state', key)]
    _check(_subset(previous, fixed) == _subset(old, fixed))
    updated = _subset(new, state_keys)
    routing = {**_subset(state, _ROUTING.difference(state_keys)), **updated}
    lanes = after[:3] if detached else deepcopy(after[:3])
    draft = SimpleNamespace(studio_state=routing, media_pool=deepcopy(pool), **dict(zip(_LANES, lanes)))
    validate_media_graph(draft)
    _verify_locks(project, draft)
    rows = []
    for field in _GRAPH:
        a, b = getattr(project, field), getattr(draft, field)
        if a != b:
            changes(borrowed_record(a), borrowed_record(b), [field], rows)
            if field == 'media_pool':
                dirty |= D.MEDIA_POOL | D.ASSET_CATALOG
    if before[3] != after[3]:
        # to_dict validates and sorts in place. Never call it on the live sequence.
        changes(deepcopy(before[3]).to_dict(), deepcopy(after[3]).to_dict(), ['edit_sequence'], rows)
    if previous != updated:
        changes(previous, updated, ['studio_state'], rows)
        dirty |= D.PROJECT_METADATA
    return deepcopy(rows), dirty


def _insert(project, cmd, pool):
    _parent(project, cmd)
    _check(cmd.source_primary == primary_video_track_id(project))
    _check(any(a == cmd.source_asset for a in pool))
    if cmd.caption_after is not None:
        return None  # First migration from the legacy caption clock.
    return _graph(project, cmd.before, cmd.after, pool, _DIRTY)


def _drop(project, cmd):
    _parent(project, cmd)
    a, b = cmd.before, cmd.after
    _check(project.media == a['media'] and project.media_pool == a['media_pool'])

    def snapshot(data):
        return tuple(data[k] for k in (*_LANES, 'sequence'))

    rows, dirty = _graph(project, snapshot(a), snapshot(b), b['media_pool'], _DIRTY | D.MEDIA_POOL,
                         state_keys=set(cmd._state), old=a['selection'], new=b['selection'])
    if a['media'] != b['media']:
        first = []
        changes(borrowed_record(a['media']), borrowed_record(b['media']), ['media'], first)
        rows, dirty = deepcopy(first) + rows, dirty | D.PROJECT_METADATA
    return rows, dirty


def _caption_changes(project, cmd):
    """A managed ripple owns both immutable caption roots, including clocks."""
    from ..timeline.caption_revision import current, ChangedIds
    from ..timeline.caption_locks import locked_ids
    from ..projects.edit_journal import CaptionChange
    before, after = cmd.caption_roots
    _check(current(project) is before)
    if before.tree.original_ranks is not None:
        return None
    locked = locked_ids(project, cmd.page)
    changed = ChangedIds(before.tree, after.tree)
    if any(key in changed for key in locked):
        raise ValueError('字幕已锁定，未修改')
    return CaptionChange(before, after, marshal.dumps(({}, {}), 2)).records()


def _held_captions(project,cmd):
    from ..projects.document_read import read_cues
    from ..timeline.caption_locks import locked_ids
    old=read_cues(project)
    _check(tuple(c.id for c in old)==cmd.before_cues)
    _check(not locked_ids(project,cmd.page,cmd.affected_cues))
    result=[]
    for rank,row in enumerate(old):
        if row.id not in cmd.affected_cues:
            continue
        if row.id in cmd.cue_shifts:
            start,end,by=cmd.cue_shifts[row.id]
            _check((row.start_ms,row.end_ms)==(start,end))
            for name,v in (('start_ms',start),('end_ms',end)):
                changes(v,v+by,['cues',rank,name],result)
        else:
            _check(row==cmd.before_cue_rows[row.id])
            changes(borrowed_record(row),borrowed_record(cmd.after_cue_rows[row.id]),['cues',rank],result)
    return result


def _edit(project, cmd, *, pool=None):
    _parent(project, cmd)
    allowed=_MEDIA_STATE if pool is None else _MEDIA_STATE|{'caption_timeline','term_word_overrides'}
    if (cmd.changed is not None or cmd.before_settings is not None or (pool is None and cmd.receipt_patch is not None)
            or cmd.state_keys - allowed or cmd.caption_translations is not None):
        return None
    captions = []
    dirty = _DIRTY | D.QC
    if cmd.before_cues is not None:
        if pool is not None and cmd.before_cues==cmd.after_cues:
            captions=_held_captions(project,cmd)
        elif not getattr(cmd, 'caption_roots', None):
            return None
        else:
            captions = _caption_changes(project, cmd)
        if captions is None:
            return None
        dirty |= D.CUE_MODEL | D.CUE_CONTENT | D.CUE_TIMING | D.NATIVE_SUBTITLE | D.ADVANCED_PREVIEW | D.PROJECT_METADATA
    try:
        # A read-only parent needs only the saved changed rows and clip order.
        videos, audios, groups, sequence = cmd._before
        before = (videos.resolve(project.video_tracks), audios.resolve(project.audio_tracks),
                  groups, sequence.resolve(sequence_of(project)))
        after = cmd.after
    except KeyError as exc:
        raise ValueError('所选片段已改变，请重新选择') from exc
    keys=cmd.state_keys
    if cmd.receipt_patch is not None:
        from ..timeline.studio_caption_timeline import KEY
        patch=cmd.receipt_patch
        keys=keys-{KEY}
        prior,proposed=marshal.loads(patch.before),marshal.loads(patch.after)
        instances=read_fields(project,'studio_state')[KEY]['instances']
        _check({k:instances[k] for k in prior.keys()|proposed.keys() if k in instances}==prior)
        changes(prior,proposed,['studio_state',KEY,'instances'],captions)
    rows, dirty = _graph(project, before, after, project.media_pool if pool is None else pool, dirty, detached=True, state_keys=keys,
                         old={k: marshal.loads(v) for k, v in cmd.before_state.items()},
                         new={k: marshal.loads(v) for k, v in cmd.after_state.items()})
    if cmd.page is not None:
        _check(cmd.page.project is project)
        cmd._media_view = clip_view(cmd)
    return rows + captions, dirty


def _delete(project, cmd):
    _parent(project, cmd)
    if not cmd.media_only or cmd.state_keys - _MEDIA_STATE:
        return None

    def snapshot(bank, sequence):
        return tuple(bank[k] for k in _LANES) + (sequence,)

    state = read_fields(project, 'studio_state')
    _check(_subset(state, _MEDIA_STATE - {'selected_video_track_id', 'caption_bound_clip_ids'}) == cmd.before_state)
    result = _graph(project, snapshot(cmd.before, cmd.before_sequence), snapshot(cmd.after, cmd.after_sequence),
                    project.media_pool, cmd.dirty, state_keys=cmd.state_keys, old=cmd.before_state, new=cmd.after_state)
    if cmd.page is not None:
        _check(cmd.page.project is project)
        cmd._media_view = clip_view(cmd)
    return result


def clip_view(cmd):
    """Where an edit of clips leaves the playhead and the selection; None for any other command."""
    from ..timeline.studio_clip_edit import ClipEditCommand
    from ..timeline.studio_track_delete import DeleteTrackCommand
    if getattr(cmd, 'page', None) is None:
        return None
    if isinstance(cmd, ClipEditCommand):
        return dict(kind='clip', before=cmd.playhead_before, after=cmd.playhead_after,
                    selection=deepcopy(cmd.selection), split=cmd.text() == '拆分视频片段',
                    clipboard=deepcopy(getattr(cmd, 'clipboard_selection', None)),
                    skipped=bool(cmd.skipped_caption_speakers))
    if isinstance(cmd, DeleteTrackCommand):
        return dict(kind='delete', before=cmd.playhead_before, after=cmd.playhead_before,
                    selection=deepcopy(cmd.ui_before), cue=cmd.selected_before)
    return None


def prepare(project, cmd):
    """Only the exact built-in planners have these snapshot and UI contracts."""
    if getattr(project, '_caption_preview_active', False):
        return None
    name = type(cmd).__name__
    if name=='HoldCommand':
        from ..timeline.frame_hold import HoldCommand
        from ..timeline.studio_clip_edit import ClipEditCommand
        if type(cmd) is HoldCommand and type(cmd.edit) is ClipEditCommand:
            _check(cmd.project is project and not any(a.asset_id==cmd.asset.asset_id for a in project.media_pool))
            plan=_edit(project,cmd.edit,pool=[*project.media_pool,cmd.asset])
            if plan is not None:
                cmd._media_view=getattr(cmd.edit,'_media_view',None)
            return plan
    if name == 'ClipEditCommand':
        from ..timeline.studio_clip_edit import ClipEditCommand
        if type(cmd) is ClipEditCommand:
            return _edit(project, cmd)
    elif name == 'DeleteTrackCommand':
        from ..timeline.studio_track_delete import DeleteTrackCommand
        if type(cmd) is DeleteTrackCommand:
            return _delete(project, cmd)
    elif name in ('MediaDropCommand', 'PlacedMediaDropCommand', 'MediaContractCommand'):
        from .studio_media_drop import MediaContractCommand, MediaDropCommand, PlacedMediaDropCommand
        if type(cmd) in (MediaDropCommand, PlacedMediaDropCommand, MediaContractCommand):
            return _drop(project, cmd)
    elif name == 'SourceInsertCommand':
        from ..timeline.source_selection import SourceInsertCommand
        if type(cmd) is SourceInsertCommand:
            return _insert(project, cmd, project.media_pool)
    elif name == 'FreezeFrameCommand':
        from ..timeline.freeze_frame import FreezeFrameCommand
        if type(cmd) is FreezeFrameCommand:
            _parent(project, cmd)
            return _insert(project, cmd.insertion, [*project.media_pool, cmd.asset])
    elif name in ('VaultInsert', 'LibraryDropCommand'):
        from .asset_vault_ui import VaultInsert
        from .studio_media_drop import LibraryDropCommand
        if type(cmd) in (VaultInsert, LibraryDropCommand):
            if cmd.pool is not None:
                _parent(project, cmd.pool)
                _check(project.media_pool == cmd.pool.before)
            return _insert(project, cmd.insert, cmd.pool.after if cmd.pool is not None else project.media_pool)
    return None


@contextmanager
def _protect_banks(project, root, keys):
    # StateTransaction restores the caption root pointer on a failed graph
    # validation. Its lazy directories also need rebinding to that pointer.
    previous = _subset(read_fields(project, 'studio_state'), keys)
    try:
        yield
    except Exception:
        if vars(project).get('_caption_revision') is root:
            for bank in vars(project)['_formal_owner'].banks.values():
                bank.bind(root)
            for key in keys:
                if key in previous:
                    project.studio_state[key] = previous[key]
                else:
                    project.studio_state.pop(key, None)
        raise


def project_media(project, patches, dirty):
    """Replay mixed media/sequence receipts without thawing unrelated settings.

    Include the current audio routing and the empty sequence marker in decoding.
    Otherwise loading just an empty graph can synthesize a new V1 or A1.
    """
    from .field_projection import _updates
    from .history_drawer_ui import _decode, _plain, _replay
    keys = {'studio_state': set(), 'generation_metadata': set()}
    fields = set()
    for record, _ in _updates(patches):
        path = record[0]
        field = path[0]
        if field in keys and len(path) >= 2:
            keys[field].add(path[1])
        elif field not in (*_GRAPH, 'edit_sequence', 'cues'):
            return False
        fields.add(field)
    if (not fields.intersection(_LANES) or not fields.difference(_GRAPH)
            or keys['studio_state'] - _MEDIA_STATE - set(ROOT_STATE)
            or keys['generation_metadata'] - set(ROOT_METADATA)):
        return False
    root = None
    if 'cues' in fields or keys['studio_state'].intersection(ROOT_STATE) or keys['generation_metadata']:
        from ..timeline.managed_caption_fields import managed_root
        root = managed_root(project)
        if root is None or root.tree.original_ranks is not None:
            return False
    data = {field: _plain(project, field) for field in fields - keys.keys() - {'cues'}}
    if root is not None:
        # Rebuild a managed root from the accepted rows, never a mutable cue
        # loan. Evidence is an immutable PackedRows and attachments stay lazy.
        data['cues'] = [row.to_dict() for row in root.tree]
        data['studio_state'] = root.field('studio_state', history=False)
        data['generation_metadata'] = root.field('generation_metadata', lazy=True)
    for name, entries in keys.items():
        if entries or name == 'studio_state':
            names = entries | _ROUTING if name == 'studio_state' else entries
            if root is not None:
                names = names - set(ROOT_STATE if name == 'studio_state' else ROOT_METADATA)
                for key in names:
                    data[name].pop(key, None)
            data.setdefault(name, {}).update(deepcopy(_subset(read_fields(project, name), names)))
    if 'edit_sequence' not in data:
        data['edit_sequence'] = {'empty_timeline': sequence_of(project).empty_timeline}
    for record, reverse in _updates(patches):
        _replay(data, record, reverse)
    replacements = _decode(project, {k: data[k] for k in (*_GRAPH, 'edit_sequence') if k in data} |
                           {'studio_state': _subset(data['studio_state'], _ROUTING)})
    switch = None
    if root is not None:
        from ..timeline.caption_revision import CaptionRevision
        from ..projects.studio_project import StudioCue
        rows = [StudioCue(**value) for value in data['cues']]
        for row in rows:
            row.validate(owned=True)
        after = CaptionRevision.capture(SimpleNamespace(cues=rows, studio_state=data['studio_state'],
            generation_metadata=data['generation_metadata'], asr_evidence=root.evidence,
            render_settings=project.render_settings), journal_blob=False)
        if after is None:
            return False
        switch = root, after
        keys['studio_state'].difference_update(ROOT_STATE)
        keys['generation_metadata'].difference_update(ROOT_METADATA)
    if 'edit_sequence' in fields:
        sequence = EditSequence.from_dict(data['edit_sequence'], media=project.media)
    state_keys, meta_keys = keys.values()
    domains = (dirty or (_DIRTY | D.QC | D.MEDIA_POOL | D.ASSET_CATALOG | D.AUDIO_GAIN)) | D.AUTOSAVE
    if state_keys or meta_keys:
        domains |= D.PROJECT_METADATA
    if 'cues' in fields:
        domains |= D.CUE_MODEL | D.CUE_CONTENT | D.CUE_TIMING | D.NATIVE_SUBTITLE | D.ADVANCED_PREVIEW | D.QC
    guard = _protect_banks(project, root, state_keys) if switch else nullcontext()
    with guard, state_for(project).transaction(project, action_id='history_checkout', dirty=domains,
            replace_media=True, snapshot_cues=False, replace_cues=bool(switch), caption_switch=switch,
            studio_state_keys=state_keys, replace_state_keys=state_keys,
            generation_metadata_keys=meta_keys, replace_generation_keys=meta_keys):
        for field in fields.intersection(_GRAPH):
            setattr(project, field, replacements[field])
        if 'edit_sequence' in fields:
            replace_runtime_sequence(project, sequence)
        for name, entries in keys.items():
            for key in entries:
                if key in data[name]:
                    getattr(project, name)[key] = data[name][key]
                else:
                    getattr(project, name).pop(key, None)
        if switch:
            after.install(project, previous=root)
    return True


def defer_seek(page, view):
    """The media subscriber must not seek to the old time on this transaction."""
    return nullcontext() if view is None else _defer_seek(page)


@contextmanager
def _defer_seek(page):
    previous = getattr(page, '_defer_clip_edit_seek', False)
    page._defer_clip_edit_seek = True
    try:
        yield
    finally:
        page._defer_clip_edit_seek = previous


def publish_view(page, view, undone):
    """FieldCursor keeps only selection/transport hints, never the media graph."""
    from ..timeline.studio_edit_sequence import timeline_duration_ms
    from ..projects.save_ownership import access
    project, timeline = page.project, page.timeline
    with access(project):
        target = view['before' if undone else 'after']
        if target is None:
            target = timeline.playhead_ms
        target = max(0, min(int(target), timeline_duration_ms(project)))
        if view['kind'] == 'delete':
            if not undone:
                timeline.selected_track_header = None
                timeline.selected_video_clip_id = timeline.selected_segment_id = ''
                timeline.selected_segment_ids.clear()
                timeline.drop_gone_clips(project)
            timeline.reindex_project()
            if view['cue']:
                page.select_cue(view['cue'])
            if undone:
                for name, value in view['selection'].items():
                    setattr(timeline, name, deepcopy(value))
                timeline.update()
            page.ensure_active_subtitle_renderer(reason='delete_track_undo' if undone else 'delete_track')
        else:
            timeline.selected_gap = None
            for name, value in view['selection'].items():
                setattr(timeline, name, deepcopy(value))
            timeline.drop_gone_clips(project)
            if getattr(page, '_media_graph_refreshed', None) != (id(project), state_for(project).revision):
                timeline.refresh_media_graph()
        timeline.set_playhead(target)
        rolling = getattr(page, '_resume_after_rolling_edit', False)
        page._resume_after_rolling_edit = False
        if not view.get('split') or rolling:
            page._seek(target / 1000)
            if rolling:
                page.video.set_paused(False)
        elif hasattr(page, '_sync_multitrack_preview_at'):
            page._sync_multitrack_preview_at(target)
        if not undone and view.get('clipboard') is not None:
            timeline.selected_clip_edge = None
            timeline._publish_clip_selection(deepcopy(view['clipboard']))
        if view.get('skipped') and hasattr(page, 'save_state'):
            from ..i18n import tr
            page.save_state.setText(tr('部分字幕轨已锁定或关闭波纹同步，保持原位'))
        if view['kind'] == 'clip' and hasattr(page, 'save_state') and read_fields(project, 'studio_state').get(
                'link_import_clip_review'):
            from ..i18n import tr
            page.save_state.setText(tr('部分下载字幕跨越剪切边界；已保留文字，请重新对齐或检查。'))
