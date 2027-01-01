"""Undo commands for video-track razor / ripple / generate / restore."""

from __future__ import annotations

import copy
import inspect
from typing import Callable

from PySide6.QtGui import QUndoCommand

from .studio_edit_sequence import (
    EditSequence,
    HighlightCandidate,
    TimelineMarker,
    accepted_candidates,
    delete_segments,
    delete_timeline_range,
    ensure_edit_sequence,
    identity_sequence,
    next_edit_ms,
    previous_edit_ms,
    remap_cues,
    ripple_cues,
    sequence_from_candidates,
    sequence_of,
    split_at_playhead,
    replace_runtime_sequence,
)
from ..projects.studio_project import StudioCue, SubtitleProject
from ..projects.studio_runtime_state import (
    DirtyDomain,
    notify_legacy_if_unbound,
    state_for,
)


ChangedCallback = Callable[..., None]


def _mapping_signature(sequence: EditSequence) -> tuple[tuple[object, ...], ...]:
    """Collapse split-only boundaries into one source/timeline mapping shape."""

    merged: list[list[object]] = []
    for item in sequence.segments:
        row: list[object] = [
            str(item.source_path),
            int(item.source_in_ms),
            int(item.source_out_ms),
            int(item.timeline_in_ms),
            int(item.timeline_out_ms),
        ]
        if merged:
            previous = merged[-1]
            contiguous = (
                previous[0] == row[0]
                and previous[2] == row[1]
                and previous[4] == row[3]
            )
            if contiguous:
                previous[2] = row[2]
                previous[4] = row[4]
                continue
        merged.append(row)
    if not merged and not sequence.empty_timeline:
        merged.append([
            str(sequence.source_path),
            0,
            int(sequence.source_duration_ms),
            0,
            int(sequence.source_duration_ms),
        ])
    return tuple(tuple(item) for item in merged)


def _clip_status_signature(sequence: EditSequence) -> tuple[object, ...]:
    """Return only the sequence state consumed by the Clip Assistant panel."""

    return (
        tuple(sequence.clip_candidates),
        sequence.in_point_ms,
        sequence.out_point_ms,
        str(sequence.danmaku_path),
    )


def _notify_changed(
    changed: ChangedCallback | None,
    before: EditSequence,
    after: EditSequence,
) -> None:
    if changed is None:
        return
    try:
        parameters = tuple(inspect.signature(changed).parameters.values())
    except (TypeError, ValueError):
        parameters = ()
    accepts_pair = len(parameters) >= 2 or any(
        item.kind is inspect.Parameter.VAR_POSITIONAL for item in parameters
    )
    if accepts_pair:
        changed(copy.deepcopy(before), copy.deepcopy(after))
    else:
        changed()


def _media_pool_signature(project: SubtitleProject) -> tuple[tuple[str, ...], frozenset[str]]:
    """Pool assets and the assets V1 plays: what a waveform rescan depends on."""
    from .studio_media_pool import primary_video_track_id

    track_id = primary_video_track_id(project)
    used = frozenset(
        clip.asset_id
        for track in project.video_tracks if track.id == track_id
        for clip in track.clips
    )
    return tuple(asset.asset_id for asset in project.media_pool), used


class EditSequenceCommand(QUndoCommand):
    """One undo step covering the video sequence and every affected cue."""

    def __init__(
        self,
        project: SubtitleProject,
        after_sequence: EditSequence,
        after_cues: list[StudioCue] | None = None,
        text: str = "Edit video",
        changed: ChangedCallback | None = None,
    ) -> None:
        super().__init__(text)
        self.project = project
        self.before_sequence = copy.deepcopy(sequence_of(project))
        self.after_sequence = copy.deepcopy(after_sequence)
        # Sequence-only operations (Razor, marker/lock changes, no-op deletes)
        # must not retain and clone the entire cue list twice per undo command.
        # ``None`` is an explicit structural-sharing marker: _apply leaves the
        # project's canonical cues untouched on both redo and undo.
        from ..projects.document_read import caption_list
        held = caption_list(project) if after_cues is not None else None
        cues_changed = after_cues is not None and after_cues != held
        # Delta undo (2026-12-06): both lists keep their order but own private
        # copies of only the rows that differ; see ``cue_delta``.
        self._cue_delta = None
        if cues_changed:
            from .cue_delta import CueListDelta

            self._cue_delta = CueListDelta(held, after_cues)
        self.before_cues = self._cue_delta.before if cues_changed else None
        self.after_cues = self._cue_delta.after if cues_changed else None
        self.changed = changed
        # Once a segment disappears, projection can no longer find its
        # authored transform, effects or audio by ID. Own only those losses.
        missing = {s.id for s in self.before_sequence.segments}
        missing.difference_update(s.id for s in self.after_sequence.segments)
        self._removed_media = {}
        if missing:
            from .studio_media_pool import primary_video_track_id
            primary = primary_video_track_id(project)
            for video in project.video_tracks:
                if video.id == primary:
                    self._removed_media[('video', primary)] = [
                        (i, copy.deepcopy(c)) for i, c in enumerate(video.clips) if c.id in missing]
            for lane in project.audio_tracks:
                if lane.linked_video_track_id == primary:
                    self._removed_media[('audio', lane.id)] = [
                        (i, copy.deepcopy(c)) for i, c in enumerate(lane.clips)
                        if c.linked_video_clip_id in missing]

    def _restore_removed_media(self):
        for kind, tracks in (('video', self.project.video_tracks), ('audio', self.project.audio_tracks)):
            for track in tracks:
                removed = self._removed_media.get((kind, track.id))
                if removed:
                    present = {c.id for c in track.clips}
                    for index, clip in removed:
                        if clip.id not in present:
                            track.clips.insert(index, copy.deepcopy(clip))

    def _apply(self, sequence: EditSequence, cues: list[StudioCue] | None) -> None:
        before = copy.deepcopy(sequence_of(self.project))
        after = copy.deepcopy(sequence)
        delta = self._cue_delta if (
            cues is not None and self._cue_delta is not None and self._cue_delta.owns(cues)
        ) else None
        if cues is None:
            affected_cues: set[str] = set()
        elif delta is not None:
            affected_cues = delta.affected(cues, self.project.cues)
            after_cue_map = {cue.id for cue in cues}
        else:
            before_cue_map = {cue.id: cue for cue in self.project.cues}
            after_cue_map = {cue.id: cue for cue in cues}
            affected_cues = {
                cue_id for cue_id in set(before_cue_map) | set(after_cue_map)
                if before_cue_map.get(cue_id) != after_cue_map.get(cue_id)
            }
        affected_segments = {
            item.id for item in before.segments
        } | {item.id for item in after.segments}
        ranges = {
            (item.timeline_in_ms, item.timeline_out_ms)
            for item in (*before.segments, *after.segments)
        }
        mapping_changed = _mapping_signature(before) != _mapping_signature(after)
        clip_status_changed = _clip_status_signature(before) != _clip_status_signature(after)
        primary_track_changed = (
            before.video_track_locked != after.video_track_locked
            or before.segments != after.segments
        )
        dirty = (
            DirtyDomain.SEQUENCE_STRUCTURE
            | DirtyDomain.TIMELINE_INDEX
            | DirtyDomain.TIMELINE_PIXELS
            | DirtyDomain.AUTOSAVE
        )
        if clip_status_changed:
            dirty |= DirtyDomain.CLIP_STATUS
        if primary_track_changed:
            # MEDIA_POOL is added below only when the sync really adds an
            # asset or changes which assets V1 uses: it makes the Studio
            # rescan every pool asset for waveforms. Razor / ripple / segment
            # deletes inside one recording never do (2026-12-06 root cause F).
            # VIDEO_TRACKS still snapshots and validates the media graph.
            dirty |= DirtyDomain.VIDEO_TRACKS | DirtyDomain.AUDIO_TRACKS
        # A Razor boundary changes V1 structure but not timeline-to-source
        # mapping or subtitle pixels. Rebuilding/writing/reloading the entire
        # ASS and rescanning cue QC here only creates a delayed interaction tail.
        if mapping_changed or affected_cues:
            dirty |= DirtyDomain.NATIVE_SUBTITLE | DirtyDomain.QC
        if affected_cues:
            dirty |= DirtyDomain.CUE_MODEL | DirtyDomain.CUE_TIMING
        state = state_for(self.project)
        selection_after = state.selected_cue_id
        if cues is not None and selection_after and selection_after not in after_cue_map:
            order = [cue.id for cue in cues]
            selection_after = order[0] if order else ""
        if delta is not None:
            # A new list is built and the previous one stays intact, so this
            # command owns cue rollback: no full-list transaction snapshot.
            from .cue_delta import owned_cue_rollback

            guard = owned_cue_rollback(self.project, delta)
        else:
            from contextlib import nullcontext

            guard = nullcontext()
        with guard, state.transaction(
            self.project,
            action_id=self.text(),
            dirty=dirty,
            affected_cue_ids=affected_cues,
            affected_sequence_ids=affected_segments,
            affected_ranges=ranges,
            selection_after=selection_after,
            snapshot_cues=delta is None,
        ) as transaction:
            replace_runtime_sequence(self.project, after, validate=False)
            if primary_track_changed:
                pool_before = _media_pool_signature(self.project)
                if sequence is self.before_sequence and self._removed_media:
                    self._restore_removed_media()
                _sync_recorded_track(self.project, after)
                if _media_pool_signature(self.project) != pool_before:
                    transaction.mark_dirty(DirtyDomain.MEDIA_POOL)
            if delta is not None:
                self.project.cues = delta.materialize(cues, self.project.cues)
            elif cues is not None:
                self.project.cues = copy.deepcopy(cues)
        if not state.has_subscribers:
            _notify_changed(self.changed, before, copy.deepcopy(after))

    def redo(self) -> None:
        self._apply(self.after_sequence, self.after_cues)

    def undo(self) -> None:
        self._apply(self.before_sequence, self.before_cues)


def razor_video_command(
    project: SubtitleProject,
    playhead_ms: int,
    changed: ChangedCallback | None = None,
) -> EditSequenceCommand:
    before = sequence_of(project)
    # The command's state transaction validates the applied sequence exactly
    # once on every redo and undo.
    after = split_at_playhead(before, playhead_ms, validate=False)
    return EditSequenceCommand(project, after, None, "拆分视频", changed)


def ripple_trim_command(
    project: SubtitleProject,
    edge: str,
    playhead_ms: int,
    changed: ChangedCallback | None = None,
) -> EditSequenceCommand:
    sequence = sequence_of(project)
    if edge not in {'start', 'end'}:
        raise ValueError('Unknown ripple trim edge: ' + str(edge))
    if _primary_video_locked(project) or not 0 <= playhead_ms <= sequence.timeline_duration_ms:
        return EditSequenceCommand(project, sequence, None, '波纹修剪', changed)
    if edge == "start":
        left = previous_edit_ms(sequence, playhead_ms)
        right = int(playhead_ms)
        label = "Q 波纹修剪到播放头"
    else:
        left = int(playhead_ms)
        right = next_edit_ms(sequence, playhead_ms)
        label = "W 波纹修剪到下一剪辑点"
    if left is None or right is None or right - left < 1:
        return EditSequenceCommand(project, sequence, None, label, changed)
    after_sequence = delete_timeline_range(sequence, left, right)
    # Both source cues and recognition-result cues retain their authored clock.
    # projected_cues owns the conversion through the edited sequence.
    return EditSequenceCommand(project, after_sequence, None, label, changed)


def set_video_lock_command(
    project: SubtitleProject,
    locked: bool,
    changed: ChangedCallback | None = None,
) -> EditSequenceCommand:
    sequence = copy.deepcopy(sequence_of(project))
    sequence.video_track_locked = bool(locked)
    label = "锁定视频轨" if locked else "解锁视频轨"
    return EditSequenceCommand(project, sequence, None, label, changed)


def delete_video_segments_command(
    project: SubtitleProject,
    segment_ids: list[str],
    changed: ChangedCallback | None = None,
) -> EditSequenceCommand:
    before = sequence_of(project)
    if before.video_track_locked:
        return EditSequenceCommand(project, before, None, "删除视频片段", changed)
    after = delete_segments(before, segment_ids)
    # 非破坏式（2026-09-19 P0）：字幕由活动序列投影，删除段内的字幕
    # 自然从视图消失，源全集保持不变。
    return EditSequenceCommand(project, after, None, "删除视频片段", changed)


def _primary_video_locked(project: SubtitleProject) -> bool:
    """The editor's lock rule: the V1 track's own lock or the legacy sequence lock."""
    from .studio_clip_edit import video_track_locked
    from .studio_media_pool import primary_video_track_id, track_by_id

    track_id = primary_video_track_id(project)
    if not track_id:
        return bool(sequence_of(project).video_track_locked)
    return video_track_locked(project, track_by_id(project, track_id))


def _refuse_locked_sound(project: SubtitleProject) -> None:
    """For the commands below that write a whole sequence: the main picture's sound changes with it."""
    from .studio_media_pool import SOUND_LOCKED, linked_sound_locked, primary_video_track_id
    if linked_sound_locked(project, primary_video_track_id(project)):
        raise ValueError(SOUND_LOCKED)


def _inherit_clip_lineage(before: EditSequence, after: EditSequence) -> None:
    """Name the old V1 piece each new segment cuts from (keeps its clip settings)."""
    from ..projects.studio_project import _normalized_media_source

    for segment in after.segments:
        path = _normalized_media_source(segment.source_path or after.source_path)
        same = [old for old in before.segments
                if _normalized_media_source(old.source_path or before.source_path) == path]
        origin = max(same, default=None, key=lambda old: (
            old.source_in_ms <= segment.source_in_ms and segment.source_out_ms <= old.source_out_ms,
            min(old.source_out_ms, segment.source_out_ms) - max(old.source_in_ms, segment.source_in_ms)))
        if origin is not None and min(origin.source_out_ms, segment.source_out_ms) > max(
                origin.source_in_ms, segment.source_in_ms):
            after.segment_lineage[segment.id] = list(dict.fromkeys(
                [origin.id, *before.segment_lineage.get(origin.id, [])]))
            continue
        # The last cut did not play this part. It is still known by the clip of the whole recording.
        whole = {names[-1]: None for old in same if (names := before.segment_lineage.get(old.id))}
        if names := [name for name in whole if name not in {old.id for old in before.segments}]:
            after.segment_lineage[segment.id] = names


def _sync_recorded_track(project, sequence) -> None:
    """Make the clips of the main track anew from ``sequence``; each keeps the part of its colour grade it shows."""
    from .grade_cut import follow_sequence
    from .studio_media_pool import primary_video_track_id, sync_primary_video_track_from_sequence, track_by_id

    if track_id := primary_video_track_id(project):
        clips = list(track_by_id(project, track_id).clips)
        sync_primary_video_track_from_sequence(project, sequence)
        follow_sequence(project, clips, sequence.segment_lineage)


def _replace_primary_sequence(project, after, label, *, page=None, locked_speakers=(),
                              playhead_after=0, whole_recording=False, primary_track_id="", before_sequence=None, use_keys=()):
    """Independent captions: one atomic clip edit moving V1, linked audio and captions."""
    from .semantic_recut import carry_through_edit
    from .studio_caption_timeline import locked_caption_speakers
    from .studio_clip_edit import _finalize_edit, _working_copy

    working = _working_copy(project)
    # Returning captions may bring a speaker back or move to another one: the command reads that here.
    working.generation_metadata = dict(project.generation_metadata)
    working._owns_speaker_metadata = True
    if primary_track_id:
        working.studio_state['primary_video_track_id']=primary_track_id
    sequence = sequence_of(working)
    before = copy.deepcopy(before_sequence if before_sequence is not None else sequence)
    sequence.source_path=after.source_path
    sequence.source_duration_ms=after.source_duration_ms
    sequence.video_track_locked=after.video_track_locked
    sequence.segments = copy.deepcopy(after.segments)
    sequence.segment_lineage = copy.deepcopy(after.segment_lineage)
    sequence.empty_timeline = not sequence.segments
    sequence.selected_segment_id = ""
    sequence.in_point_ms = sequence.out_point_ms = None
    working._edit_sequence_runtime.reindex()
    _sync_recorded_track(working, sequence)
    locked = locked_caption_speakers(project, page, locked_speakers)
    skipped, dropped, translations = carry_through_edit(
        working, before, sequence, locked=locked, whole_recording=whole_recording, keys=use_keys, source_project=project)
    from .set_aside_captions import note_sequence, waiting
    note_sequence(working, waiting(project), before, sequence, restore=whole_recording, locked=locked)
    command = _finalize_edit(project, working, label, page=page, playhead_after=playhead_after,
                             locked_speakers=locked_speakers, returning_translations=translations)
    command.skipped_caption_speakers = frozenset(skipped)
    command.left_out_captions = len(dropped)
    return command


def _guard_split_story_audio(project):
    # The legacy whole-recording command rebuilds V1 and linked audio only.
    # Its detached J/L sound would stay behind, playing against the wrong picture.
    seq = sequence_of(project)
    if (any(c.id.startswith("story-split-") and not c.linked_video_clip_id
            for lane in project.audio_tracks for c in lane.clips)
            or any(name.startswith("story-split-") for seg in seq.segments
                   for name in (seg.id, *seq.segment_lineage.get(seg.id, ())))):
        raise ValueError("导演草案含独立的声画剪口，请从历史记录撤销采纳，再生成高光或返回完整录播。")


def generate_edit_command(
    project: SubtitleProject,
    candidates: list[HighlightCandidate] | None = None,
    changed: ChangedCallback | None = None,
    *,
    page=None,
    locked_speakers=(),
):
    """Cut V1 (and linked audio) to the bin's kept ranges, in bin order.

    Returns ``None`` when the timeline already is exactly that edit, so a
    repeated click never stacks a duplicate undo step. Raises ``ValueError``
    with the reason when nothing can be generated.
    """
    from .studio_caption_timeline import independent_captions
    from .studio_edit_sequence import MIN_SEGMENT_MS

    _guard_split_story_audio(project)
    current = sequence_of(project)
    from .studio_edit_sequence import recording_sequence
    from .studio_media_pool import primary_video_track_id
    target_track_id,current_view=recording_sequence(project)
    adopt=target_track_id!=primary_video_track_id(project)
    wanted = candidates if candidates is not None else accepted_candidates(current)
    if not wanted:
        raise ValueError("剪辑候选箱是空的：先在候选上点「加入剪辑」")
    from ..media.danmaku_binding import analysis_media
    media = analysis_media(project)
    duration = int(media.duration_ms or 0)
    usable = [item for item in wanted if item.clip_range
              and min(item.source_duration_ms or duration or item.source_out_ms, item.source_out_ms)
              - max(0, item.source_in_ms) >= MIN_SEGMENT_MS]
    if len(usable) != len(wanted):
        raise ValueError("候选箱里有超出录播时长或过短的区间，未生成；请移除后重试")
    after = sequence_from_candidates(media, wanted, locked=current.video_track_locked)
    from .semantic_recut import candidate_keys, follows_task, same_uses
    use_keys = candidate_keys(wanted)
    if not adopt and _mapping_signature(after) == _mapping_signature(current) and same_uses(project, use_keys):
        return None
    if (current_view.video_track_locked if adopt else _primary_video_locked(project)):
        raise ValueError("主视频轨已锁定，未生成剪辑；请先解锁视频轨")
    _inherit_clip_lineage(current_view, after)
    after.clip_candidates = copy.deepcopy(current.clip_candidates)
    after.markers = copy.deepcopy(current.markers)
    after.danmaku_path = current.danmaku_path
    if adopt:
        from ..projects.studio_project import _normalized_media_source
        from .studio_caption_timeline import KEY
        paths={_normalized_media_source(c.source_path or media.path) for c in wanted}
        receipts=(project.studio_state.get(KEY) or {}).get('instances') or {}
        for cue in project.cues:
            receipt=receipts.get(cue.id) or {}
            owners={_normalized_media_source(row.get('source_path','')) for row in (receipt.get('source_spans') or [])
                    if isinstance(row,dict) and row.get('source_path')}
            if not owners:owners={_normalized_media_source(receipt.get('source_path') or project.media.path)}
            if not owners<=paths:
                raise ValueError("字幕来源与当前录播不一致，请先确认字幕归属后再生成。")
        after.video_track_locked=current_view.video_track_locked
        return _replace_primary_sequence(project,after,"根据候选生成剪辑",page=page,
            locked_speakers=locked_speakers,primary_track_id=target_track_id,before_sequence=current_view, use_keys=use_keys)
    if independent_captions(project) and follows_task(project):
        # Captions live in project time here: they move with the cut through
        # source time (word-exact) in the same undo step as V1 and its audio.
        return _replace_primary_sequence(project, after, "根据候选生成剪辑", page=page,
                                         locked_speakers=locked_speakers, use_keys=use_keys)
    # 2026-09-19 P0：非破坏式——project.cues 保持全集+源时间，剪辑只是
    # 视图投影（列表/时间轴/ASS/导出按活动序列派生）。此前 remap_cues
    # 物理丢弃区间外字幕，"返回完整录播"永远只能拿回幸存子集，且自动
    # 保存把片段子集写成了完整工程数据（用户实测 496→15 条）。
    _refuse_locked_sound(project)
    return EditSequenceCommand(project, after, None, "根据候选生成剪辑", changed)


def restore_full_sequence_command(
    project: SubtitleProject,
    changed: ChangedCallback | None = None,
    *,
    page=None,
    locked_speakers=(),
):
    """Return to the full recording; ``None`` when it is already shown."""
    from .generated_cut_captions import captions_to_return
    from .studio_caption_timeline import independent_captions, locked_caption_speakers

    _guard_split_story_audio(project)
    current = sequence_of(project)
    from ..media.danmaku_binding import analysis_media
    after = identity_sequence(analysis_media(project))
    after.video_track_locked = current.video_track_locked
    after.clip_candidates = copy.deepcopy(current.clip_candidates)
    after.markers = copy.deepcopy(current.markers)
    after.danmaku_path = current.danmaku_path
    if _mapping_signature(after) == _mapping_signature(current) and not captions_to_return(
            project, after.source_path, locked=locked_caption_speakers(project, page, locked_speakers)):
        return None
    _inherit_clip_lineage(current, after)
    info = project.generation_metadata.get("timeline_recognition")
    from .semantic_recut import follows_task
    if independent_captions(project) and follows_task(project, restore=True):
        if _primary_video_locked(project):
            raise ValueError("主视频轨已锁定，未返回完整录播；请先解锁视频轨")
        mapped = None
        if page is not None:
            from .studio_sequence_mapper import timeline_to_source
            mapped = timeline_to_source(current, int(page.timeline.playhead_ms))
        return _replace_primary_sequence(project, after, "返回完整录播", page=page,
                                         locked_speakers=locked_speakers, whole_recording=True,
                                         playhead_after=mapped.source_ms if mapped is not None else 0)
    # 同上：非破坏式。全集从未离开 project.cues，恢复即切回 identity 视图。
    original_cues = None
    if info:
        original_cues = [StudioCue(**row) for row in info.get("original_cues", [])]
    _refuse_locked_sound(project)
    command = EditSequenceCommand(project, after, original_cues, "返回完整录播", changed)
    if info:
        from ..projects.studio_project import StudioSpeaker

        class RestoreRecognitionSource(QUndoCommand):
            def __init__(self):
                super().__init__("返回完整录播")
                self.speakers = copy.deepcopy(project.speakers)
                self.metadata_keys=tuple(info.get('caption_metadata_keys') or ())
                self.caption_metadata={key:copy.deepcopy(project.generation_metadata[key])
                    for key in self.metadata_keys if key in project.generation_metadata}
                self.asr_evidence=copy.deepcopy(project.asr_evidence)

            def _metadata(self,value):
                for key in self.metadata_keys:project.generation_metadata.pop(key,None)
                project.generation_metadata.update(copy.deepcopy(value))

            def redo(self):
                with state_for(project).transaction(project,action_id=self.text(),dirty=DirtyDomain.PROJECT_METADATA):
                    project.generation_metadata.pop("timeline_recognition", None)
                    project.speakers = [StudioSpeaker(**s) for s in info.get("original_speakers", [])]
                    if 'original_caption_metadata' in info:self._metadata(info['original_caption_metadata'])
                    if 'original_asr_evidence' in info:project.asr_evidence=copy.deepcopy(info['original_asr_evidence'])
                    command.redo()

            def undo(self):
                with state_for(project).transaction(project,action_id=self.text(),dirty=DirtyDomain.PROJECT_METADATA):
                    project.generation_metadata["timeline_recognition"] = copy.deepcopy(info)
                    project.speakers = copy.deepcopy(self.speakers)
                    if self.metadata_keys:self._metadata(self.caption_metadata)
                    project.asr_evidence=copy.deepcopy(self.asr_evidence)
                    command.undo()

        return RestoreRecognitionSource()
    return command


def replace_candidates_command(
    project: SubtitleProject,
    candidates: list[HighlightCandidate],
    text: str = "更新剪辑候选",
    changed: ChangedCallback | None = None,
    *, preserve_decisions: bool = False,
) -> EditSequenceCommand:
    sequence = copy.deepcopy(sequence_of(project))
    # 2026-09-19 P1：重新分析不得丢掉用户已做的取舍——同时间范围（重叠
    # 过半）的旧候选 status/origin 延续到新候选，未匹配的按新结果。
    def _overlap(a: HighlightCandidate, b: HighlightCandidate) -> bool:
        ai=a.signal_in_ms if a.signal_in_ms is not None else a.source_in_ms
        ao=a.signal_out_ms if a.signal_out_ms is not None else a.source_out_ms
        bi=b.signal_in_ms if b.signal_in_ms is not None else b.source_in_ms
        bo=b.signal_out_ms if b.signal_out_ms is not None else b.source_out_ms
        shared = max(0, min(ao,bo)-max(ai,bi))
        shorter = min(ao-ai,bo-bi)
        return shorter > 0 and shared * 2 >= shorter

    fresh_items = copy.deepcopy(candidates)
    if preserve_decisions:
        from ..media.danmaku_binding import normalized_source
        matched = set()
        reconciled = []
        for fresh in fresh_items:
            old = next((item for item in sequence.clip_candidates
                        if item.id == fresh.id or (
                            normalized_source(item.source_path or sequence.source_path) == normalized_source(fresh.source_path)
                            and _overlap(item, fresh))), None)
            if old is None:
                reconciled.append(fresh)
                continue
            if old.id in matched:
                continue
            matched.add(old.id)
            fresh.id = old.id
            fresh.status = old.status
            if old.user_adjusted or old.user_confirmed or old.origin == "manual":
                fresh.source_in_ms, fresh.source_out_ms = old.source_in_ms, old.source_out_ms
                fresh.range_status = old.range_status
                fresh.user_adjusted, fresh.user_confirmed = old.user_adjusted, old.user_confirmed
                fresh.key_moment_ms, fresh.key_moment_ref = old.key_moment_ms, old.key_moment_ref
            reconciled.append(fresh)
        fresh_items = reconciled
        # Re-analysis may omit an event. Human choices remain recoverable,
        # including ignored rows; never silently re-create them as suggestions.
        fresh_items.extend(copy.deepcopy(item) for item in sequence.clip_candidates
                           if item.id not in matched and (item.status in {"accepted", "ignored"}
                                                        or item.user_adjusted or item.origin == "manual"))
    sequence.clip_candidates = fresh_items
    return EditSequenceCommand(project, sequence, None, text, changed)


def add_marker_command(
    project: SubtitleProject,
    marker: TimelineMarker,
    changed: ChangedCallback | None = None,
) -> EditSequenceCommand:
    from .timeline_markers import marker_command
    return marker_command(project, marker, changed)


def ensure_project_sequence(project: SubtitleProject) -> EditSequence:
    return ensure_edit_sequence(project)
