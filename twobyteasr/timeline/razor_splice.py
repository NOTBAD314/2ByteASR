"""Reversible local splice for canonical unit-rate V1 and its linked sound."""
from copy import copy, deepcopy
from dataclasses import replace
from uuid import uuid4

from PySide6.QtGui import QUndoCommand

from . import rust_edit
from .sequence_history import Ancestors
from ..projects.studio_runtime_state import DirtyDomain as D, media_state_for
from .studio_edit_sequence import replace_runtime_sequence, sequence_of


def _splice(rows, index, expected, inserts):
    if tuple(rows[index:index + len(expected)]) != expected:
        raise ValueError("剪辑范围已改变，请重新选择切点")
    return rows[:index] + [deepcopy(row) for row in inserts] + rows[index + len(expected):]


class RazorSplice(QUndoCommand):
    @classmethod
    def prepare(cls, project, track, clip, point, page):
        return cls.prepare_many(project, [(track, clip)], point, page)

    @classmethod
    def prepare_many(cls, project, targets, point, page):
        from .grade_cut import has_keys
        from .studio_media_pool import primary_video_track_id
        seq = sequence_of(project)
        if (not targets or len({t.id for t, _ in targets}) != len(targets)
                or project.render_settings.get('_cue_domain') != 'timeline'
                or project.studio_state.get('link_imports') or project.studio_state.get('clip_transitions')
                or getattr(vars(project).get('_studio_state_runtime'), '_active', None) is not None):
            return None
        from .clip_speed import grade_goes_on
        primary = primary_video_track_id(project)
        bounds = ('timeline_in_ms', 'timeline_out_ms', 'source_in_ms', 'source_out_ms')
        parts, families, native = [], [], None
        for track, clip in targets:
            if (track.locked or has_keys(clip) or not clip.timeline_in_ms < point < clip.timeline_out_ms or clip.playback_rate != 1
                    or clip.source_out_ms-clip.source_in_ms != clip.timeline_out_ms-clip.timeline_in_ms):
                return None
            i = track.clips.index(clip)
            if (i and track.clips[i-1].timeline_out_ms > clip.timeline_in_ms
                    or i+1 < len(track.clips) and clip.timeline_out_ms > track.clips[i+1].timeline_in_ms):
                return None
            vi = project.video_tracks.index(track)
            rows = [(['video_tracks', vi, 'clips'], track.id, i, clip)]
            if track.id == primary:
                if len(seq.segments) != len(track.clips):
                    return None
                seg = seq.segments[i]
                asset = next((a for a in project.media_pool if a.asset_id == clip.asset_id), None)
                if (not asset or seg.id != clip.id or (seg.source_path or seq.source_path) != asset.canonical_source
                        or any(getattr(seg,k) != getattr(clip,k) for k in bounds)):
                    return None
                rows.append((['edit_sequence','segments'], '', i, seg))
            # The project mirrors secondary streams on validation, but the writer only
            # sees this command's journal. Include their two halves in the same splice.
            linked = []
            for group in project.av_track_groups:
                if not group.linked or group.video_track_id != track.id:
                    continue
                audio = next((a for a in project.audio_tracks if a.id == group.audio_track_id), None)
                if audio is None or audio.stream_ordinal >= 0 or audio.locked:
                    return None
                linked.append((audio, group.id))
            for audio in project.audio_tracks:
                if audio.stream_ordinal >= 0 and audio.linked_video_track_id == track.id:
                    if audio.locked:
                        return None
                    linked.append((audio, ""))
            for audio, group_id in linked:
                sounds = [(j, a) for j, a in enumerate(audio.clips) if a.linked_video_clip_id == clip.id]
                if len(sounds) != 1:
                    return None
                j, sound = sounds[0]
                # Other sound may overlap: then the halves need not lie next to each other in the lane's order of time.
                if (j and (audio.clips[j-1].timeline_in_ms, audio.clips[j-1].timeline_out_ms) >= (sound.timeline_in_ms, point)
                        or j+1 < len(audio.clips) and audio.clips[j+1].timeline_in_ms <= point):
                    return None
                if (sound.asset_id != clip.asset_id or sound.link_group_id != group_id or sound.playback_rate != 1
                        or (audio.stream_ordinal >= 0 and sound.stream_index != audio.stream_ordinal)
                        or any(getattr(sound,k) != getattr(clip,k) for k in bounds)):
                    return None
                rows.append((['audio_tracks', project.audio_tracks.index(audio), 'clips'], audio.id, j, sound))
            child = 'clip-' + uuid4().hex
            families.append((track.id, clip.id, child, Ancestors.child(seq.segment_lineage, clip.id)))
            source = None
            if len(targets) == 1:
                native, source = rust_edit.split(track, clip, point, child)
            if source is None:
                source = clip.source_in_ms + point - clip.timeline_in_ms
            for path, lane_id, index, row in rows:
                left, right = deepcopy(row), deepcopy(row)
                left.source_out_ms, left.timeline_out_ms = source, point
                right.id, right.source_in_ms, right.timeline_in_ms = child, source, point
                if path[0] == 'audio_tracks':
                    ordinal = project.audio_tracks[path[1]].stream_ordinal
                    right.id = f"audio-{child}-a{ordinal}" if ordinal >= 0 else 'audio-' + uuid4().hex
                    right.linked_video_clip_id = child
                elif path[0] == 'video_tracks':
                    grade_goes_on(right, point - row.timeline_in_ms)
                left.validate()
                right.validate()
                parts.append((path, lane_id, index, (deepcopy(row),), (left, right)))
        command = cls(project, page, point, parts, families)
        command._rust_edit = native
        return command

    def __init__(self, project, page, point, parts, families):
        super().__init__('拆分视频片段')
        self.project, self.page, self.point = project, page, point
        self.parts, self.families = parts, families
        self.selection = {key: deepcopy(getattr(page.timeline, key)) for key in (
            'selected_video_track_id', 'selected_video_clip_id', 'selected_segment_id', 'selected_segment_ids'
        )} if page else {}

    def journal_delta(self, project, changes):
        from ..projects.studio_project import borrowed_record
        result = [[path, [borrowed_record(r) for r in old], [borrowed_record(r) for r in new], index]
                  for path, _, index, old, new in self.parts]
        result.extend([['edit_sequence', 'segment_lineage', child], [], [list(ancestors)]]
                      for _, _, child, ancestors in self.families)
        return result

    def _apply(self, forward):
        project = self.project
        state = media_state_for(project)
        old_plan = state._playback_plan
        seq = copy(sequence_of(project))
        seq.segment_lineage = dict(seq.segment_lineage)
        tracks = dict(video_tracks=list(project.video_tracks), audio_tracks=list(project.audio_tracks))
        live_removed = None
        for path, lane_id, index, old, new in self.parts:
            expected, insert = (old, new) if forward else (new, old)
            if path[0] == 'edit_sequence':
                seq.segments = _splice(seq.segments, index, expected, insert)
            else:
                lane = tracks[path[0]][path[1]]
                if lane.id != lane_id or forward and any(r.id == new[1].id for r in lane.clips):
                    raise ValueError('剪辑轨道或子片段身份已改变')
                if path[0] == 'video_tracks':
                    live_removed = lane.clips[index:index+len(expected)]
                tracks[path[0]][path[1]] = replace(lane, clips=_splice(lane.clips, index, expected, insert))
        for _, _, child, ancestors in self.families:
            if forward:
                seq.segment_lineage[child] = ancestors
            else:
                seq.segment_lineage.pop(child, None)
        ids = tuple(k for _, parent, child, _ in self.families for k in (parent, child))
        with state.transaction(project, action_id='razor_splice', replace_media=True, affected_sequence_ids=ids,
                               affected_ranges=((self.point,self.point+1),),
                               dirty=D.VIDEO_TRACKS | D.AUDIO_TRACKS | D.SEQUENCE_STRUCTURE
                                     | D.TIMELINE_INDEX | D.TIMELINE_PIXELS | D.AUTOSAVE) as txn:
            project.video_tracks, project.audio_tracks = tracks['video_tracks'], tracks['audio_tracks']
            replace_runtime_sequence(project, seq, validate=False)
            txn.retained_razor = True
            from .caption_revision import current
            txn.preserved_captions = current(project)
            if (len(self.parts) == 3 and len(project.video_tracks) == len(project.audio_tracks) == 1
                    and self.parts[-1][0][0] == 'audio_tracks' and self.parts[-1][2] == self.parts[0][2]
                    and old_plan is not None and old_plan.project_identity == id(project)
                    and old_plan.revision == state.playback_revision):
                _, _, i, old, new = self.parts[0]
                txn.retained_playback_plan = old_plan.splice_linked_razor(i, live_removed,
                    project.video_tracks[0], project.audio_tracks[0], 2 if forward else 1)
        rust_edit.travel(self, forward)
        if (show := self.on_screen()) is not None:
            show(not forward)

    def on_screen(self):
        page, project, selection, families = self.page, self.project, self.selection, self.families

        def show(_undone):
            if page.project is not project:
                return
            for key, value in selection.items():
                setattr(page.timeline, key, deepcopy(value))
            page.timeline.selected_gap = None
            track, parent, child, _ = next((f for f in families
                if f[0] == getattr(page, '_active_video_preview_track_id', '')), families[0])
            publish = getattr(page, '_sync_retained_video_partition', None)
            if publish:
                publish(page.timeline.playhead_ms, track, (parent, child))
            else:
                page._sync_multitrack_preview_at(page.timeline.playhead_ms)
        return show if page is not None else None

    def redo(self):
        self._apply(True)

    def undo(self):
        self._apply(False)
