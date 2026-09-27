"""Atomic video-lane edits over the existing graph and primary sequence.

Times are integer project milliseconds. Source cues are never rewritten;
their existing instance/lineage projection follows the edited primary graph.
Independent lanes do not participate in a lane-local ripple.
"""
from __future__ import annotations

import copy
import uuid
from fractions import Fraction

from PySide6.QtGui import QUndoCommand

from .studio_edit_sequence import EditSequenceRuntime, VideoSegment, sequence_of, replace_runtime_sequence
from .studio_media_pool import primary_video_track_id, track_by_id, asset_by_id
from .studio_project import sync_linked_av_contract
from .studio_runtime_state import DirtyDomain as D, state_for


def _rate(clip):
    return Fraction(str(clip.playback_rate or 1.0))


def trim_bounds(clip, asset_duration):
    rate = _rate(clip)
    return (max(0, clip.timeline_in_ms - int(Fraction(clip.source_in_ms) / rate)),
            clip.timeline_out_ms + int(Fraction(max(0, asset_duration - clip.source_out_ms)) / rate))


def lane_gap(project, track_id, time_ms):
    """Only bounded leading/interior gaps; never the infinite tail viewport."""
    cursor = 0
    for clip in sorted(track_by_id(project, track_id).clips, key=lambda c: (c.timeline_in_ms, c.id)):
        if cursor <= time_ms < clip.timeline_in_ms:
            return cursor, clip.timeline_in_ms
        if clip.timeline_in_ms <= time_ms < clip.timeline_out_ms:
            return None
        cursor = max(cursor, clip.timeline_out_ms)
    return None


def _editable(project, track_id):
    track = track_by_id(project, track_id)
    if track.locked or (track.id == primary_video_track_id(project) and sequence_of(project).video_track_locked):
        raise ValueError(f'{track.name or track.id} 轨道已锁定，请先解锁')
    for group in project.av_track_groups:
        if group.linked and group.video_track_id == track_id:
            sound = next((a for a in project.audio_tracks if a.id == group.audio_track_id), None)
            if sound and sound.locked:
                raise ValueError(f'关联音轨 {sound.name or sound.id} 已锁定，请先解锁')
    return track


def _trim(clip, start, end, asset_duration):
    low, high = trim_bounds(clip, asset_duration)
    start, end = int(start), int(end)
    if start < low or end > high or end <= start:
        raise ValueError('裁切超出可用素材范围或片段时长为空')
    # Interpolate inside the two committed endpoints, avoiding cumulative
    # half-millisecond rounding when repeatedly trimming a speed-adjusted clip.
    # Restoration outside those endpoints uses the unchanged requested rate.
    rate = Fraction(clip.source_out_ms-clip.source_in_ms, clip.timeline_out_ms-clip.timeline_in_ms)
    source_start = clip.source_in_ms + round((start - clip.timeline_in_ms) * (rate if start >= clip.timeline_in_ms else _rate(clip)))
    source_end = clip.source_out_ms + round((end - clip.timeline_out_ms) * (rate if end <= clip.timeline_out_ms else _rate(clip)))
    if not 0 <= source_start < source_end <= asset_duration:
        raise ValueError('裁切超出可用素材范围')
    clip.source_in_ms, clip.source_out_ms = source_start, source_end
    clip.timeline_in_ms, clip.timeline_out_ms = start, end


def _shift(clip, delta):
    clip.timeline_in_ms += delta
    clip.timeline_out_ms += delta


def _split(project, track, clip, time_ms):
    if not clip.timeline_in_ms < time_ms < clip.timeline_out_ms:
        raise ValueError('切点必须位于片段内部')
    source = clip.source_in_ms + round(Fraction((time_ms-clip.timeline_in_ms) *
        (clip.source_out_ms-clip.source_in_ms), clip.timeline_out_ms-clip.timeline_in_ms))
    if not clip.source_in_ms < source < clip.source_out_ms:
        raise ValueError('切点过于贴近片段边界')
    right = copy.deepcopy(clip)
    right.id = 'clip-' + uuid.uuid4().hex[:12]
    right.source_in_ms, right.timeline_in_ms = source, time_ms
    clip.source_out_ms, clip.timeline_out_ms = source, time_ms
    sequence = sequence_of(project)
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


def _check_collisions(before, after):
    old = {c.id: c for c in before.clips}
    clips = sorted(after.clips, key=lambda c: (c.timeline_in_ms, c.id))
    for i, clip in enumerate(clips):
        if clip.timeline_in_ms < 0 or clip.timeline_out_ms <= clip.timeline_in_ms:
            raise ValueError('片段时间范围无效')
        for other in clips[i + 1:]:
            if other.timeline_in_ms >= clip.timeline_out_ms:
                break
            a, b = old.get(clip.id), old.get(other.id)
            previous = max(0, min(a.timeline_out_ms, b.timeline_out_ms) - max(a.timeline_in_ms, b.timeline_in_ms)) if a and b else 0
            overlap = min(clip.timeline_out_ms, other.timeline_out_ms) - max(clip.timeline_in_ms, other.timeline_in_ms)
            if overlap > previous:
                raise ValueError('同轨已有片段，不能重叠；请先移开或裁切')


def _snapshot(project):
    return (copy.deepcopy(project.video_tracks), copy.deepcopy(project.audio_tracks),
            copy.deepcopy(project.av_track_groups), copy.deepcopy(sequence_of(project)))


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


class ClipEditCommand(QUndoCommand):
    def __init__(self, project, after, label, page=None, playhead_after=None, changed=None):
        super().__init__(label)
        self.project, self.page, self.changed = project, page, changed
        self.before, self.after = _snapshot(project), _snapshot(after)
        self.selection = {name: copy.deepcopy(getattr(page.timeline, name)) for name in (
            'selected_video_track_id', 'selected_video_clip_id', 'selected_segment_id', 'selected_segment_ids') } if page else {}
        self.playhead_before = int(page.timeline.playhead_ms) if page else None
        self.playhead_after = playhead_after

    def _apply(self, snapshot, playhead):
        project = self.project
        before_sequence = copy.deepcopy(sequence_of(project))
        dirty = (D.VIDEO_TRACKS | D.AUDIO_TRACKS | D.MEDIA_TIMING | D.VIDEO_COMPOSITION |
                 D.SEQUENCE_STRUCTURE | D.TIMELINE_INDEX | D.TIMELINE_PIXELS |
                 D.CUE_TIMING | D.NATIVE_SUBTITLE | D.ADVANCED_PREVIEW | D.AUTOSAVE)
        page = self.page
        if page:
            page._defer_clip_edit_seek = True
        try:
            with state_for(project).transaction(project, action_id=self.text(), dirty=dirty):
                videos, audios, groups, sequence = copy.deepcopy(snapshot)
                project.video_tracks, project.audio_tracks, project.av_track_groups = videos, audios, groups
                replace_runtime_sequence(project, sequence)
            if not state_for(project).has_subscribers and self.changed:
                self.changed(before_sequence, copy.deepcopy(sequence_of(project)))
        finally:
            if page:
                page._defer_clip_edit_seek = False
        page = self.page
        if page and page.project is project:
            from .studio_edit_sequence import timeline_duration_ms
            page.timeline.selected_gap = None
            for name, value in self.selection.items():
                setattr(page.timeline, name, copy.deepcopy(value))
            ids = {c.id for t in project.video_tracks for c in t.clips}
            page.timeline.selected_segment_ids.intersection_update(ids)
            if page.timeline.selected_video_clip_id not in ids:
                page.timeline.selected_video_clip_id = ''
            if page.timeline.selected_segment_id not in ids:
                page.timeline.selected_segment_id = ''
            page.timeline.refresh_media_graph()
            target = min(max(0, int(page.timeline.playhead_ms if playhead is None else playhead)), timeline_duration_ms(project))
            page.timeline.set_playhead(target)
            # A razor leaves the media frame intact. For any timing edit the
            # graph/clock must be resubmitted even when the project time stays.
            if self.text() != '拆分视频片段':
                page._seek(target / 1000.0)

    def redo(self):
        self._apply(self.after, self.playhead_after)

    def undo(self):
        self._apply(self.before, self.playhead_before)


def clip_edit_command(project, track_id, action, *, clip_id='', start=None, end=None,
                      time_ms=None, page=None, locked_speakers=(), changed=None, clip_ids=()):
    """Preflight all linked locks and collisions before publishing one change."""
    original_track = _editable(project, track_id)
    working = copy.copy(project)
    working.video_tracks, working.audio_tracks, working.av_track_groups, sequence = _snapshot(project)
    working._edit_sequence_runtime = EditSequenceRuntime(sequence)
    track = track_by_id(working, track_id)
    clip = next((c for c in track.clips if c.id == clip_id), None)
    removed = None
    playhead_after = int(page.timeline.playhead_ms) if page else None
    if action == 'gap':
        gap = lane_gap(working, track_id, int(start))
        if gap != (int(start), int(end)):
            raise ValueError('所选空白已改变，请重新选择')
        removed = gap
    else:
        if clip is None:
            raise ValueError('目标片段已不存在，请重新选择')
        if action == 'move':
            if int(start) < 0:
                raise ValueError('片段不能移动到负时间')
            delta = int(start) - clip.timeline_in_ms
            for item in track.clips:
                if item.id in set(clip_ids) | {clip.id}:
                    _shift(item, delta)
        elif action == 'trim':
            _trim(clip, start, end, asset_by_id(working, clip.asset_id).duration_ms)
        elif action == 'split':
            _split(working, track, clip, int(time_ms))
        elif action in {'ripple_start', 'ripple_end'}:
            point = int(time_ms)
            if not clip.timeline_in_ms <= point <= clip.timeline_out_ms:
                raise ValueError('播放头不在目标片段内，未波纹裁切')
            removed = (clip.timeline_in_ms, point) if action == 'ripple_start' else (point, clip.timeline_out_ms)
            if removed[0] == removed[1]:
                raise ValueError('播放头已在剪辑边界')
            if removed == (clip.timeline_in_ms, clip.timeline_out_ms):
                track.clips.remove(clip)
            else:
                a, b = (point, clip.timeline_out_ms) if action == 'ripple_start' else (clip.timeline_in_ms, point)
                _trim(clip, a, b, asset_by_id(working, clip.asset_id).duration_ms)
        else:
            raise ValueError(f'未知编辑操作：{action}')
    if removed:
        a, b = removed
        for item in track.clips:
            if item.timeline_in_ms >= b:
                _shift(item, a - b)
        def close_time(value):
            return value if value < a else a if value < b else value - (b - a)
        if playhead_after is not None:
            playhead_after = close_time(playhead_after)
        # Range markers are project-time values; adjust for the edited primary
        # only. Secondary-lane ripple does not retime unrelated project marks.
        if track_id == primary_video_track_id(working):
            for name in ('in_point_ms', 'out_point_ms'):
                value = getattr(sequence, name)
                if value is not None:
                    setattr(sequence, name, close_time(value))
    track.clips.sort(key=lambda c: (c.timeline_in_ms, c.id))
    _check_collisions(original_track, track)
    if track_id == primary_video_track_id(working):
        sequence.segments = [VideoSegment(c.id, asset_by_id(working, c.asset_id).canonical_source,
            c.source_in_ms, c.source_out_ms, c.timeline_in_ms, c.timeline_out_ms) for c in track.clips]
        sequence.empty_timeline = not sequence.segments
        sequence.video_track_locked = track.locked
    sequence.validate()
    working._edit_sequence_runtime.reindex()
    sync_linked_av_contract(working)
    from .studio_edit_sequence import timeline_duration_ms
    duration = timeline_duration_ms(working)
    for name in ('in_point_ms', 'out_point_ms'):
        value = getattr(sequence, name)
        if value is not None:
            setattr(sequence, name, min(max(0, value), duration))
    if sequence.in_point_ms is not None and sequence.out_point_ms is not None and sequence.out_point_ms <= sequence.in_point_ms:
        sequence.in_point_ms = sequence.out_point_ms = None
    locked = set(locked_speakers) | (set(page.timeline.locked_speakers) if page else set())
    if locked and _locked_caption_ranges(project, locked) != _locked_caption_ranges(working, locked):
        raise ValueError('关联字幕轨道已锁定，请先解锁；此次编辑未提交')
    labels = {'move':'移动视频片段', 'trim':'裁切视频边缘', 'split':'拆分视频片段',
              'ripple_start':'Q 波纹裁切片段前部', 'ripple_end':'W 波纹裁切片段后部', 'gap':'删除轨道间隙'}
    return ClipEditCommand(project, working, labels[action], page, playhead_after, changed)
