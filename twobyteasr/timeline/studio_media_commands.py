"""Undoable media-pool and multi-track project commands."""

from __future__ import annotations

import copy
from collections.abc import Callable

from PySide6.QtGui import QUndoCommand

from ..projects.studio_project import SubtitleProject
from ..projects.studio_runtime_state import DirtyDomain, state_for


MediaMutation = Callable[[SubtitleProject], None]
_GRAPH = ('media_pool', 'video_tracks', 'audio_tracks', 'av_track_groups')
_TRACKS = ('video_tracks', 'audio_tracks')


def _copy_tracks(tracks):
    from .studio_clip_edit import _copy_clip
    result = []
    for track in tracks:
        if vars(track).keys() - type(track).__dataclass_fields__.keys():
            result.append(copy.deepcopy(track))
        else:
            shell = copy.copy(track)
            shell.clips = [_copy_clip(clip) for clip in track.clips]
            result.append(shell)
    return result


def _working_graph(project, working):
    # The mutation callback is free to edit any clip in place, including
    # nested effect lists. Only the draft ever needs a private whole graph.
    for name in _GRAPH:
        source = getattr(project, name)
        setattr(working, name, _copy_tracks(source) if name in _TRACKS else [copy.deepcopy(row) for row in source])


def _graph_stamp(project):
    """Reject even a stale *unchanged* sibling before projecting a delta."""
    from hashlib import sha256
    import orjson
    graph = [getattr(project, name) for name in _GRAPH]
    try:
        raw = orjson.dumps(graph, option=orjson.OPT_SORT_KEYS)
    except TypeError:
        # Extension-owned values outside the JSON schema are rare. Keep the
        # original equality test for them rather than accepting a lossy repr.
        return copy.deepcopy(graph)
    return sha256(raw).digest()


class _RowEdit:
    """Order plus owned changed assets or AV groups, addressed by stable ID."""

    def __init__(self, key, rows, changed):
        self.key = key
        self.order = tuple(getattr(row, key) for row in rows)
        self.rows = {getattr(row, key): copy.deepcopy(row) for row in rows if getattr(row, key) in changed}

    @classmethod
    def pair(cls, key, before, after):
        old = {getattr(row, key): row for row in before}
        new = {getattr(row, key): row for row in after}
        if len(old) != len(before) or len(new) != len(after):
            raise ValueError('媒体对象编号重复')
        changed = {k for k in old.keys() | new.keys() if old.get(k) != new.get(k)}
        return cls(key, before, changed), cls(key, after, changed)

    def resolve(self, live):
        current = {getattr(row, self.key): row for row in live}
        current.update(self.rows)
        return [current[k] for k in self.order]



class MediaPoolAssetsCommand(QUndoCommand):
    """Asset ingestion never owns tracks, sequence timing or transport state."""

    def __init__(self, project, after):
        super().__init__('添加素材到媒体池')
        self.project=project
        self.before=copy.deepcopy(project.media_pool)
        self.after=copy.deepcopy(after)

    def journal_delta(self, project, changes):
        from ..projects.studio_project import borrowed_record
        records = []
        changes(borrowed_record(self.before), borrowed_record(self.after), ['media_pool'], records)
        return copy.deepcopy(records)

    def _apply(self, pool):
        with state_for(self.project).transaction(self.project, action_id='media_pool_import',
                dirty=DirtyDomain.ASSET_CATALOG | DirtyDomain.AUTOSAVE,snapshot_cues=False):
            self.project.media_pool=copy.deepcopy(pool)

    def redo(self):self._apply(self.after)

    def undo(self):self._apply(self.before)


def media_pool_import_command(project, mutate):
    from ..projects.save_ownership import access
    from ..projects.document_read import read_fields
    with access(project):
        working = copy.copy(project)
    _working_graph(project, working)
    # The temporary AV graph reads lane ownership and gain only. Iterating
    # all studio fields would release the managed caption directory.
    state = read_fields(project, 'studio_state')
    working.studio_state = {key: state[key] for key in
                            ('primary_video_track_id', 'audio_master_track_id', 'audio_track_gain_db')
                            if key in state}
    mutate(working)
    if working.media_pool==project.media_pool:return None
    return MediaPoolAssetsCommand(project,working.media_pool)


def _video_timing_signature(tracks) -> tuple:
    return tuple(
        (
            str(track.id),
            tuple(
                (
                    str(clip.id),
                    int(clip.timeline_in_ms),
                    int(clip.timeline_out_ms),
                    int(clip.source_in_ms),
                    int(clip.source_out_ms),
                    float(getattr(clip, "playback_rate", 1.0) or 1.0),
                )
                for clip in track.clips
            ),
        )
        for track in tracks
    )


def _video_composition_signature(tracks) -> tuple:
    return tuple(
        (
            str(track.id),
            int(track.z_index),
            bool(track.enabled),
            tuple(
                (
                    str(clip.id),
                    str(clip.asset_id),
                    bool(clip.enabled),
                    repr(getattr(clip, "transform", None)),
                )
                for clip in track.clips
            ),
        )
        for track in tracks
    )


class MediaGraphCommand(QUndoCommand):
    """Replace only the small media graph, never the cue/style project body."""

    def __init__(
        self,
        project: SubtitleProject,
        after_pool,
        after_tracks,
        after_audio_tracks,
        after_av_track_groups,
        text: str,
        after_state=None,
    ) -> None:
        super().__init__(str(text))
        self.project = project
        from .studio_clip_edit import _TrackEdit
        tracks = []
        for rank, track in enumerate(after_tracks):
            if track.z_index != rank:
                track = copy.copy(track)
                track.z_index = rank
            tracks.append(track)
        self._source = _graph_stamp(project)
        self._edits = {}
        for name, target in zip(_GRAPH, (after_pool, tracks, after_audio_tracks, after_av_track_groups)):
            current = getattr(project, name)
            if current == target:
                continue
            if name in _TRACKS:
                self._edits[name] = _TrackEdit.pair(current, target)
            else:
                key = 'asset_id' if name == 'media_pool' else 'id'
                self._edits[name] = _RowEdit.pair(key, current, target)
        self.changed_media_fields = frozenset(self._edits)
        after_state = project.studio_state if after_state is None else after_state
        keys = set() if after_state is project.studio_state else {key for key in project.studio_state.keys() | after_state.keys()
                if project.studio_state.get(key) != after_state.get(key)}
        self.before_state = {key: copy.deepcopy(project.studio_state[key]) for key in keys if key in project.studio_state}
        self.after_state = {key: copy.deepcopy(after_state[key]) for key in keys if key in after_state}
        self.state_keys = keys
        self.relink = self._capture_relink() if 'media_pool' in self._edits else None
        from .studio_edit_sequence import sequence_of
        self.old_primary_lock = sequence_of(project).video_track_locked

    def matches(self, project):
        return self._source == _graph_stamp(project)

    def _view(self, name, forward):
        """For immediate comparison only. Always detach before lending out."""
        current = getattr(self.project, name)
        return self._edits[name][int(forward)].resolve(current) if name in self._edits else current

    def _owned(self, name, forward):
        rows = self._view(name, forward)
        return _copy_tracks(rows) if name in _TRACKS else [copy.deepcopy(row) for row in rows]

    # Legacy compound commands ask for one side of a proposed edit.
    before_pool = property(lambda self: self._owned('media_pool', False))
    after_pool = property(lambda self: self._owned('media_pool', True))
    before_tracks = property(lambda self: self._owned('video_tracks', False))
    after_tracks = property(lambda self: self._owned('video_tracks', True))
    before_audio_tracks = property(lambda self: self._owned('audio_tracks', False))
    after_audio_tracks = property(lambda self: self._owned('audio_tracks', True))
    before_av_track_groups = property(lambda self: self._owned('av_track_groups', False))
    after_av_track_groups = property(lambda self: self._owned('av_track_groups', True))

    def primary_lock_after(self, track_id):
        for lane in self._view('video_tracks', True):
            if lane.id == track_id:
                return bool(lane.locked)
        return self.old_primary_lock

    def video_tracks_after(self):
        return self.after_tracks

    def journal_delta(self, project, changes):
        from ..projects.studio_project import borrowed_record
        from .studio_edit_sequence import sequence_of
        result = []
        for name in ('video_tracks', 'audio_tracks', 'av_track_groups', 'media_pool'):
            if name in self._edits:
                a, b = self._view(name, False), self._view(name, True)
                changes(borrowed_record(a), borrowed_record(b), [name], result)
        changes(self.before_state, self.after_state, ['studio_state'], result)
        if self.relink:
            changes(borrowed_record(self.relink[0][0]), borrowed_record(project.media), ['media'], result)
            changes(self.relink[0][1].to_dict(), sequence_of(project).to_dict(), ['edit_sequence'], result)
        else:
            changes(self.old_primary_lock, sequence_of(project).video_track_locked,
                    ['edit_sequence', 'video_track_locked'], result)
        return result

    def _capture_relink(self):
        from ..projects.studio_project import _normalized_media_source
        from .studio_clip_edit import media_edit_limit
        from .studio_edit_sequence import sequence_of
        from .studio_media_pool import primary_video_track_id

        old = {a.asset_id: a for a in self.before_pool}
        changed = {a.asset_id: a for a in self.after_pool if a.asset_id in old and
                   (a.canonical_source != old[a.asset_id].canonical_source or
                    a.video_metadata.get('projectReference') != old[a.asset_id].video_metadata.get('projectReference') or
                    (a.relink_state == "relinked" and
                     (a.fingerprint, a.duration_ms, a.offline) !=
                     (old[a.asset_id].fingerprint, old[a.asset_id].duration_ms, old[a.asset_id].offline)))}
        if not changed:
            return None
        # A command can be constructed for the same location immediately
        # after it becomes readable. Only that original offline observation
        # is older than the user's choice, not a failure reported afterwards.
        health = getattr(self.project, '_media_availability', {})
        self._prior_offline = {a.canonical_source: health[a.canonical_source] for uid, a in changed.items()
                               if old[uid].offline and not a.offline
                               and old[uid].canonical_source == a.canonical_source
                               and health.get(a.canonical_source, {}).get('status') in
                               ('offline', 'missing', 'unreadable', 'unavailable')}
        before = copy.deepcopy(self.project.media), copy.deepcopy(sequence_of(self.project))
        media, seq = copy.deepcopy(before)
        by_path = {_normalized_media_source(old[k].canonical_source): a for k, a in changed.items()}
        primary = by_path.get(_normalized_media_source(media.path))
        if primary:
            media.path = seq.source_path = primary.canonical_source
            media.duration_ms = seq.source_duration_ms = primary.duration_ms
            media.width = int(primary.video_metadata.get("width") or 0)
            media.height = int(primary.video_metadata.get("height") or 0)
            media.display_name = primary.display_name
            media.fingerprint = primary.fingerprint
        track_id = primary_video_track_id(self.project)
        before_clips = {c.id: c for t in self.before_tracks if t.id == track_id for c in t.clips}
        after_clips = {c.id: c for t in self.after_tracks if t.id == track_id for c in t.clips}
        tail = max((s.timeline_out_ms for s in seq.segments), default=0)
        for segment in list(seq.segments):
            clip = before_clips.get(segment.id)
            asset = changed.get(clip.asset_id) if clip else by_path.get(_normalized_media_source(segment.source_path))
            if asset is None:
                continue
            segment.source_path = asset.canonical_source
            if clip:
                updated = after_clips.get(clip.id)
                if updated is None:
                    seq.segments.remove(segment)
                    continue
                if updated.source_out_ms != clip.source_out_ms:
                    segment.source_out_ms = updated.source_out_ms
                    segment.timeline_out_ms = updated.timeline_out_ms
            elif asset.duration_ms:
                # The rule of relink_media_asset, for a segment whose clip has another id.
                limit = media_edit_limit(asset)
                if segment.source_in_ms >= limit:
                    seq.segments.remove(segment)
                    continue
                end = min(segment.source_out_ms, limit)
                if segment.timeline_out_ms == tail and segment.source_out_ms == old[asset.asset_id].duration_ms:
                    end = max(end, asset.duration_ms)
                scale = segment.duration_ms / max(1, segment.source_duration_ms)
                segment.timeline_out_ms += round((end - segment.source_out_ms) * scale)
                segment.source_out_ms = end
        if primary and primary.duration_ms and seq.segments:
            # Explicit full-length Out follows an untrimmed replacement.
            previous_end = max((s.timeline_out_ms for s in before[1].segments), default=0)
            new_end = max((c.timeline_out_ms for t in (*self.after_tracks, *self.after_audio_tracks)
                           for c in t.clips), default=0)
            if seq.out_point_ms is not None and (seq.out_point_ms == previous_end or seq.out_point_ms > new_end):
                seq.out_point_ms = new_end
            if seq.in_point_ms is not None and seq.in_point_ms >= new_end:
                seq.in_point_ms = None
        seq.empty_timeline = not seq.segments
        return before, (media, seq)

    def _apply(self, forward):
        state = self.after_state if forward else self.before_state
        video_tracks = self._view('video_tracks', forward)
        pool_changed = 'media_pool' in self._edits
        tracks_changed = 'video_tracks' in self._edits
        audio_tracks_changed = bool({'audio_tracks', 'av_track_groups'} & self.changed_media_fields)
        dirty = DirtyDomain.AUTOSAVE | DirtyDomain.TIMELINE_PIXELS
        if self.state_keys:dirty |= DirtyDomain.VIDEO_TRACKS
        if pool_changed:
            dirty |= DirtyDomain.MEDIA_POOL
        if self.relink:
            dirty |= DirtyDomain.MEDIA_TIMING | DirtyDomain.VIDEO_COMPOSITION | DirtyDomain.SEQUENCE_STRUCTURE | DirtyDomain.AUDIO_TRACKS
        if tracks_changed:
            dirty |= DirtyDomain.VIDEO_TRACKS
            if _video_timing_signature(video_tracks) != _video_timing_signature(
                self.project.video_tracks
            ):
                # Timing changes can change the visible base at the current
                # project time, so cached composition ownership is stale too.
                dirty |= DirtyDomain.MEDIA_TIMING | DirtyDomain.VIDEO_COMPOSITION
            if _video_composition_signature(video_tracks) != _video_composition_signature(
                self.project.video_tracks
            ):
                dirty |= DirtyDomain.VIDEO_COMPOSITION
        if audio_tracks_changed:
            dirty |= DirtyDomain.AUDIO_TRACKS
        from .studio_edit_sequence import sequence_of
        from .studio_media_pool import primary_video_track_id

        sequence = sequence_of(self.project)
        primary_id = primary_video_track_id(self.project)
        primary_track = next(
            (track for track in video_tracks if track.id == primary_id),
            None,
        )
        target_primary_lock = (
            bool(primary_track.locked)
            if primary_track is not None
            else bool(sequence.video_track_locked)
        )
        if bool(sequence.video_track_locked) != target_primary_lock:
            dirty |= DirtyDomain.SEQUENCE_STRUCTURE
        with state_for(self.project).transaction(
            self.project,
            action_id="media_relink" if self.relink else self.text(),
            dirty=dirty,
        ) as transaction:
            if self.relink and forward:
                transaction.superseded_media = self._prior_offline
            for name in self._edits:
                setattr(self.project, name, self._owned(name, forward))
            for key in self.state_keys:
                if key in (state or {}):self.project.studio_state[key] = copy.deepcopy(state[key])
                else:self.project.studio_state.pop(key, None)
            if self.relink:
                from .studio_edit_sequence import store_sequence
                media, seq = self.relink[int(forward)]
                # Consumers retain the canonical media and sequence objects.
                vars(self.project.media).update(vars(media))
                sequence.source_path = seq.source_path
                sequence.source_duration_ms = seq.source_duration_ms
                sequence.segments = copy.deepcopy(seq.segments)
                sequence.in_point_ms = seq.in_point_ms
                sequence.out_point_ms = seq.out_point_ms
                sequence.empty_timeline = seq.empty_timeline
                store_sequence(self.project, sequence)
            sequence_of(self.project).video_track_locked = target_primary_lock
        if self.relink:
            self._prior_offline = {}

    def redo(self) -> None:
        self._apply(True)

    def undo(self) -> None:
        self._apply(False)


class TrackStateCommand(QUndoCommand):
    """Only scalar track switches, names, linked sound and legacy solo aliases."""

    _solo = 'audio_solo_track_ids'
    retired = None

    def __init__(self, project, text, mutate):
        from ..projects.save_ownership import access
        from .studio_edit_sequence import sequence_of
        from .studio_media_pool import primary_video_track_id
        super().__init__(text)
        self.project = project
        with access(project):
            working = copy.copy(project)
            working.video_tracks = [copy.copy(t) for t in project.video_tracks]
            working.audio_tracks = [copy.copy(t) for t in project.audio_tracks]
            self.old_state = {self._solo: copy.deepcopy(project.studio_state[self._solo])} if self._solo in project.studio_state else {}
            working.studio_state = copy.deepcopy(self.old_state)
            mutate(working)
            self.new_state = working.studio_state
            self.edits = []
            self.dirty = DirtyDomain.AUTOSAVE | DirtyDomain.TIMELINE_PIXELS
            for name, domain in (('video_tracks', DirtyDomain.VIDEO_TRACKS), ('audio_tracks', DirtyDomain.AUDIO_TRACKS)):
                for old, new in zip(getattr(project, name), getattr(working, name)):
                    for field in ('enabled', 'locked', 'muted', 'name', 'soloed'):
                        if getattr(old, field) != getattr(new, field):
                            self.edits.append((name, old.id, field, getattr(old, field), getattr(new, field)))
                            self.dirty |= domain
                            if field == 'enabled' and name == 'video_tracks':
                                self.dirty |= DirtyDomain.VIDEO_COMPOSITION
            if self.old_state != self.new_state:
                self.dirty |= DirtyDomain.AUDIO_TRACKS      # S of an older project: no field changes, the sound does
            primary = primary_video_track_id(project)
            self.old_lock = sequence_of(project).video_track_locked
            self.new_lock = next((t.locked for t in working.video_tracks if t.id == primary), self.old_lock)
            if self.old_lock != self.new_lock:
                self.dirty |= DirtyDomain.SEQUENCE_STRUCTURE

    def _apply(self, forward):
        from .studio_edit_sequence import sequence_of
        state = self.new_state if forward else self.old_state
        lanes = (list(self.project.audio_tracks), list(self.project.av_track_groups))
        with state_for(self.project).transaction(self.project, action_id=self.text(), dirty=self.dirty,
                                                  studio_state_keys={self._solo}):
            if not forward and self.retired:
                self.project.audio_tracks, self.project.av_track_groups = map(list, self.retired)
            for name, key, field, old, new in self.edits:
                track = next(t for t in getattr(self.project, name) if t.id == key)
                setattr(track, field, new if forward else old)
            if self.old_state != self.new_state:
                if self._solo in state:
                    self.project.studio_state[self._solo] = copy.deepcopy(state[self._solo])
                else:
                    self.project.studio_state.pop(self._solo, None)
            if self.old_lock != self.new_lock:
                sequence_of(self.project).video_track_locked = self.new_lock if forward else self.old_lock
        if forward:
            # Unlocked or unmuted, an empty lane of silent pictures is a default one again; validation takes it away.
            self.retired = lanes if len(self.project.audio_tracks) != len(lanes[0]) else None

    def redo(self):
        self._apply(True)

    def undo(self):
        self._apply(False)

    def journal_delta(self, project, changes):
        from ..projects.studio_project import borrowed_record
        result = []
        for name, key, field, old, new in self.edits:
            tracks = self.retired[0] if self.retired and name == 'audio_tracks' else getattr(project, name)
            rank = next(i for i, track in enumerate(tracks) if track.id == key)
            changes(old, new, [name, rank, field], result)
        if self.retired:
            for name, before in zip(('audio_tracks', 'av_track_groups'), self.retired):
                changes(borrowed_record(before), borrowed_record(getattr(project, name)), [name], result)
        changes(self.old_state, self.new_state, ['studio_state'], result)
        changes(self.old_lock, self.new_lock, ['edit_sequence', 'video_track_locked'], result)
        return result


def state_to_change(project) -> dict:
    """A copy of ``studio_state`` for a step to change. The undo history in it is the project's own: no step touches it,
    and after some dozens of cuts in a long film a copy took seconds (2026-12-23)."""
    from ..projects.document_read import EDIT_JOURNAL_KEY
    state = project.studio_state
    return {key: state[key] if key == EDIT_JOURNAL_KEY else copy.deepcopy(state[key]) for key in list(state)}


def detached(project, captions=True):
    """A copy to try steps on: its own media graph and state, none of the project's runtime objects. ``captions``: the
    steps change those too."""
    import dataclasses
    from ..projects.document_read import EDIT_JOURNAL_KEY
    from .studio_edit_sequence import EditSequenceRuntime, sequence_of
    trial = copy.copy(project)
    fields = {item.name for item in dataclasses.fields(project)} if dataclasses.is_dataclass(project) else set()
    trial.generation_metadata                               # of a film just opened it is read out of the captions'
    for name in [name for name in vars(trial) if name.startswith('_') and name not in (*fields, '_external_asr')]:
        delattr(trial, name)                                # compact form, which goes here; the evidence is read when asked for
    _working_graph(project, trial)
    trial.studio_state = state_to_change(project)
    trial.studio_state.pop(EDIT_JOURNAL_KEY, None)          # a cut writes the state out and reads it again: without it
    trial.cues = copy.deepcopy(project.cues) if captions else list(project.cues)
    trial._edit_sequence_runtime = EditSequenceRuntime(copy.deepcopy(sequence_of(project)))     # with the cuts since the last save
    return trial


def media_graph_command(
    project: SubtitleProject,
    text: str,
    mutate: MediaMutation,
) -> MediaGraphCommand:
    """Build one command by mutating an isolated copy of the media graph."""

    working = copy.copy(project)
    _working_graph(project, working)
    working.studio_state = state_to_change(project)
    mutate(working)
    from ..projects.studio_project import sync_linked_av_contract
    sync_linked_av_contract(working)        # as reading the project completes it: else the step and the screen differ,
    for track in (*working.video_tracks, *working.audio_tracks):
        track.clips.sort(key=lambda c: (c.timeline_in_ms, c.timeline_out_ms, c.id))
    return MediaGraphCommand(               # and undo finds a list "changed outside the history"
        project,
        working.media_pool,
        working.video_tracks,
        working.audio_tracks,
        working.av_track_groups,
        text,
        after_state=working.studio_state,
    )


class CompositeMediaCommand(QUndoCommand):
    """One undo step over pre-built child commands.

    2026-09-06（四图反馈·图二）：V1↔V2 跨轨拖拽同时改 EditSequence 与
    video_tracks——两个域各有专属命令（EditSequenceCommand / media_graph），
    组合命令让用户按一次 Ctrl+Z 完整回退。子命令必须先构建（各自的 before
    快照在构建时捕获），redo 按序、undo 逆序。
    """

    def __init__(self, text: str, children: list[QUndoCommand]) -> None:
        super().__init__(str(text))
        self._children = [item for item in children if item is not None]

    def redo(self) -> None:
        for command in self._children:
            command.redo()

    def undo(self) -> None:
        for command in reversed(self._children):
            command.undo()


class AudioMasterCommand(QUndoCommand):
    """Set or cancel the exclusive Audio Master track.

    2026-09-06（四图反馈·图二）：``mode="mix_all"`` 表示取消唯一 master
    （皇冠再点一次）——全部未静音轨混音输出。undo 恢复原 (track, mode)。
    """

    def __init__(self, project: SubtitleProject, track_id: str, *, mode: str = "manual") -> None:
        from .studio_media_pool import audio_master_mode, audio_master_track_id, track_by_id

        mode = str(mode or "manual")
        if mode == "manual":
            track_by_id(project, str(track_id))
        super().__init__(
            "取消 Audio Master（全轨混音）" if mode == "mix_all" else "设置 Audio Master Track"
        )
        self.project = project
        self.before_mode = audio_master_mode(project)
        # mix_all 态下 audio_master_track_id() 返回空；undo 回 manual 时需要
        # 恢复的是 studio_state 里仍保存的原始轨，故先切回 raw 读取。
        self.before_track = self._raw_master(project)
        self.after_mode = mode
        self.after_track = str(track_id) if mode == "manual" else self._raw_master(project)

    @staticmethod
    def _raw_master(project: SubtitleProject) -> str:
        return str(project.studio_state.get("audio_master_track_id") or "")

    def _apply(self, track_id: str, mode: str) -> None:
        from .studio_media_pool import set_audio_master_mode, set_audio_master_track

        with state_for(self.project).transaction(
            self.project,
            action_id=self.text(),
            dirty=DirtyDomain.AUTOSAVE | DirtyDomain.VIDEO_TRACKS,
        ):
            if track_id:
                set_audio_master_track(self.project, track_id)
            set_audio_master_mode(self.project, mode)

    def redo(self) -> None:
        self._apply(self.after_track, self.after_mode)

    def undo(self) -> None:
        self._apply(self.before_track, self.before_mode)
