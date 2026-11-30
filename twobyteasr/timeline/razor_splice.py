"""Reversible local splice for canonical unit-rate V1 and its linked sound."""
from copy import copy, deepcopy
from dataclasses import replace
from uuid import uuid4

from PySide6.QtGui import QUndoCommand

from ..projects.studio_runtime_state import DirtyDomain as D, state_for
from .studio_edit_sequence import replace_runtime_sequence, sequence_of


def _splice(rows, index, expected, inserts):
    if tuple(rows[index:index + len(expected)]) != expected:
        raise ValueError("剪辑范围已改变，请重新选择切点")
    return rows[:index] + [deepcopy(row) for row in inserts] + rows[index + len(expected):]


class RazorSplice(QUndoCommand):
    @classmethod
    def prepare(cls, project, track, clip, point, page):
        sequence = sequence_of(project)
        if (len(project.video_tracks) != 1 or project.render_settings.get("_cue_domain") != "timeline"
                or project.studio_state.get("link_imports") or project.studio_state.get("clip_transitions")
                or clip.playback_rate != 1 or clip.id in sequence.segment_lineage
                or len(project.audio_tracks) != 1 or len(project.av_track_groups) != 1
                or len(sequence.segments) != len(track.clips)
                or getattr(getattr(project,'_studio_state_runtime',None),'_active',None) is not None):
            return None
        audio = project.audio_tracks[0]
        group = project.av_track_groups[0]
        if (not group.linked or group.video_track_id != track.id or group.audio_track_id != audio.id
                or audio.locked or audio.stream_ordinal >= 0 or len(audio.clips) != len(track.clips)):
            return None
        i = track.clips.index(clip)
        segment = sequence.segments[i]
        sound = audio.clips[i]
        asset = next((item for item in project.media_pool if item.asset_id == clip.asset_id), None)
        bounds = ("source_in_ms", "source_out_ms", "timeline_in_ms", "timeline_out_ms")
        if (asset is None or (segment.source_path or sequence.source_path) != asset.canonical_source
                or segment.id != clip.id or sound.linked_video_clip_id != clip.id
                or sound.asset_id != clip.asset_id or sound.link_group_id != group.id
                or sound.playback_rate != 1 or clip.source_out_ms-clip.source_in_ms != clip.timeline_out_ms-clip.timeline_in_ms
                or any(getattr(row, key) != getattr(clip, key) for row in (sound, segment) for key in bounds)):
            return None
        return cls(project, i, clip, sound, segment, point, page)

    def __init__(self, project, index, clip, sound, segment, point, page):
        super().__init__("拆分视频片段")
        self.project, self.page, self.index = project, page, index
        self.track_ids = (project.video_tracks[0].id, project.audio_tracks[0].id)
        source = clip.source_in_ms + point - clip.timeline_in_ms
        right_id = "clip-" + uuid4().hex
        audio_id = "audio-" + uuid4().hex
        self.splices = []
        for row, child_id in ((clip, right_id), (sound, audio_id), (segment, right_id)):
            left = deepcopy(row)
            right = deepcopy(row)
            left.source_out_ms, left.timeline_out_ms = source, point
            right.id, right.source_in_ms, right.timeline_in_ms = child_id, source, point
            if row is sound:
                right.linked_video_clip_id = right_id
            for item in (left, right):
                item.validate()
            self.splices.append(((deepcopy(row),), (left, right)))
        self.child_id = right_id
        self.parent_id = clip.id
        self.point = point
        self.selection = {key: deepcopy(getattr(page.timeline, key)) for key in (
            "selected_video_track_id", "selected_video_clip_id", "selected_segment_id", "selected_segment_ids"
        )} if page else {}

    def _apply(self, forward):
        project, i = self.project, self.index
        state = state_for(project)
        video, audio = project.video_tracks[0], project.audio_tracks[0]
        if (video.id, audio.id) != self.track_ids:
            raise ValueError("剪辑轨道已改变")
        old_seq = sequence_of(project)
        old_plan = getattr(state,'_playback_plan',None)
        removed = video.clips[i:i+(1 if forward else 2)]
        lists = []
        for rows, pair in zip((video.clips, audio.clips, old_seq.segments), self.splices):
            old, new = pair if forward else pair[::-1]
            if forward and any(row.id == new[1].id for row in rows):
                raise ValueError("拆分子片段身份重复")
            lists.append(_splice(rows, i, old, new))
        seq = copy(old_seq)
        seq.segments = lists[2]
        seq.segment_lineage = dict(old_seq.segment_lineage)
        if forward:
            seq.segment_lineage[self.child_id] = [self.parent_id]
        else:
            seq.segment_lineage.pop(self.child_id, None)
        page = self.page if getattr(self.page, "project", None) is project else None
        if page is not None:
            page._defer_clip_edit_seek = True
        try:
            with state.transaction(project, action_id="razor_splice", replace_media=True,
                                   affected_sequence_ids=(self.parent_id,self.child_id),
                                   affected_ranges=((self.point,self.point+1),),
                                   dirty=D.VIDEO_TRACKS | D.AUDIO_TRACKS | D.SEQUENCE_STRUCTURE
                                         | D.TIMELINE_INDEX | D.TIMELINE_PIXELS | D.AUTOSAVE) as txn:
                project.video_tracks = [replace(video, clips=lists[0])]
                project.audio_tracks = [replace(audio, clips=lists[1])]
                replace_runtime_sequence(project, seq, validate=False)
                txn.retained_razor = True
                if (old_plan is not None and old_plan.project_identity==id(project)
                        and old_plan.revision==state.playback_revision):
                    txn.retained_playback_plan = old_plan.splice_linked_razor(
                        i, removed, project.video_tracks[0], project.audio_tracks[0], 2 if forward else 1)
        finally:
            if page is not None:
                page._defer_clip_edit_seek = False
        if page is not None:
            for key, value in self.selection.items():
                setattr(page.timeline, key, deepcopy(value))
            page.timeline.selected_gap = None
            publish=getattr(page,'_sync_retained_video_partition',None)
            if publish is None:
                page._sync_multitrack_preview_at(page.timeline.playhead_ms)
            else:
                publish(page.timeline.playhead_ms,self.track_ids[0],(self.parent_id,self.child_id))

    def redo(self):
        self._apply(True)

    def undo(self):
        self._apply(False)
