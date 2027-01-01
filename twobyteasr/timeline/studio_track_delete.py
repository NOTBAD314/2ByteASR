"""Undoable removal of timeline references, with explicit header focus."""
from __future__ import annotations
import copy

from PySide6.QtGui import QUndoCommand
from PySide6.QtWidgets import QApplication

from ..projects.settings_by_id import (STREAM_LANES_FOLDED, put_back_speaker_settings, speaker_setting_paths, state_without_tracks,
                                       take_speaker_settings)
from ..projects.studio_runtime_state import DirtyDomain as D, state_for
from .studio_commands import SpliceCuesCommand
from .studio_edit_sequence import sequence_of, replace_runtime_sequence


class AddSubtitleTrackCommand(QUndoCommand):
    def __init__(self, page):
        super().__init__('新建字幕轨道')
        import uuid
        from ..projects.studio_project import StudioSpeaker
        self.page, self.project = page, page.project
        self.speaker = StudioSpeaker('S'+uuid.uuid4().hex[:10], name=f'字幕轨 {len(page.project.speakers)+1}')
        self.before_order = list(page.project.studio_state.get('speaker_track_order', []))
        from ..projects.document_read import read_value
        self.before_names = copy.deepcopy(read_value(page.project, 'generation_metadata', 'speaker_names'))
        self.before_header = page.timeline.selected_track_header

    def _apply(self, forward):
        project = self.project
        from ..projects.speaker_names import ensure_speaker_names
        dirty = D.CUE_MODEL | D.CUE_TIMING | D.TIMELINE_INDEX | D.NATIVE_SUBTITLE | D.ADVANCED_PREVIEW | D.AUTOSAVE | D.TIMELINE_PIXELS
        with state_for(project).transaction(project, action_id=self.text(), dirty=dirty):
            if forward:
                # A new list: after undo and redo the current one is held by the previous command.
                project.speakers = [*project.speakers, copy.deepcopy(self.speaker)]
                project.studio_state['speaker_track_order'] = self.before_order+[self.speaker.id]
                ensure_speaker_names(project)
            else:
                if self.before_names is None:
                    project.generation_metadata.pop('speaker_names', None)
                else:
                    project.generation_metadata['speaker_names'] = copy.deepcopy(self.before_names)
                project.speakers = [s for s in project.speakers if s.id != self.speaker.id]
                project.studio_state['speaker_track_order'] = list(self.before_order)
        if (show := self.on_screen()) is not None:
            show(not forward)

    def on_screen(self):
        page, project, key, header = self.page, self.project, self.speaker.id, self.before_header

        def show(undone):
            if page.project is project:
                page._populate_speakers()
                page.timeline.reindex_project()
                page.timeline.selected_track_header = header if undone else ('subtitle', key)
                page.timeline.setFocus()
                page.timeline.update()
                page.ensure_active_subtitle_renderer(reason='add_subtitle_track')
        return show

    def redo(self):self._apply(True)
    def undo(self):self._apply(False)


def add_subtitle_track(page):
    if page.project is not None:page.undo_stack.push(AddSubtitleTrackCommand(page))


class DeleteTrackCommand(QUndoCommand):
    def __init__(self, project, kind, track_id, page=None, *, clip_ids=None):
        super().__init__('删除视频片段及关联音频' if clip_ids is not None else delete_label(project, kind, track_id))
        self.project, self.page = project, page
        self.kind, self.track_id = kind, track_id
        if kind == 'subtitle':
            raise ValueError('subtitle tracks are removed by DeleteSubtitleTracksCommand')
        self.fields = ('video_tracks', 'audio_tracks', 'av_track_groups', 'cues', 'render_settings')
        from .studio_caption_timeline import independent_captions
        from ..projects.document_read import read_fields
        self.media_only = independent_captions(project)
        if self.media_only:
            self.fields = ('video_tracks', 'audio_tracks', 'av_track_groups')
        self.before = {key: copy.deepcopy(getattr(project, key)) for key in self.fields}
        self.after = copy.deepcopy(self.before)
        if self.media_only:
            from .studio_transitions import KEY as transition_key
            fields = read_fields(project, 'studio_state')
            touched = ('audio_solo_track_ids', 'audio_track_gain_db', 'audio_keyframes', 'audio_stem_replacements',
                       'speaker_audio_sources', 'primary_video_track_id', 'audio_master_track_id', 'audio_master_mode',
                       transition_key)
            self.before_state = {key: copy.deepcopy(fields[key]) for key in touched if key in fields}
            self.after_state = copy.deepcopy(self.before_state)
        else:
            self.before_state = copy.deepcopy(project.studio_state)
            self.after_state = copy.deepcopy(project.studio_state)
            working_captions = copy.copy(project)
            working_captions.cues = copy.deepcopy(project.cues)
            working_captions.render_settings = copy.deepcopy(project.render_settings)
            working_captions.studio_state = self.after_state
            from .studio_caption_timeline import ensure_independent_captions
            ensure_independent_captions(working_captions)
            self.after['cues'] = copy.deepcopy(working_captions.cues)
            self.after['render_settings'] = copy.deepcopy(working_captions.render_settings)
        self.before_sequence = copy.deepcopy(sequence_of(project))
        self.after_sequence = copy.deepcopy(self.before_sequence)
        self.sequence_changed = False
        self.playhead_before = int(page.timeline.playhead_ms) if page else None
        self.selected_before = state_for(project).selected_cue_id
        self.selected_after = self.selected_before
        self.ui_before = {}
        if page is not None:
            for key in ('selection_scope','selected_track_header','selected_id','selected_ids','selected_video_track_id',
                        'selected_video_clip_id','selected_audio_track_id','selected_segment_id','selected_segment_ids',
                        'hidden_speakers','locked_speakers'):
                if hasattr(page.timeline,key):self.ui_before[key] = copy.deepcopy(getattr(page.timeline,key))
        videos = {track_id} if kind == 'video' else set()
        audios = {track_id} if kind == 'audio' else set()
        # 2026-12-09 (user: deleting A2 took V2 with it): a video lane takes its linked audio lane
        # along; an audio lane goes alone and its pictures stay, now without sound.
        silenced = set()
        for group in project.av_track_groups:
            if group.linked and group.video_track_id in videos:
                audios.add(group.audio_track_id)
            elif group.linked and group.audio_track_id in audios:
                silenced.add(group.video_track_id)
        for track in self.after['video_tracks']:
            if track.id in silenced:
                for clip in track.clips:
                    clip.audio_enabled = False      # or validation would give the clip its sound back
        tracks = [t for t in (*project.video_tracks,*project.audio_tracks) if t.id in videos | audios]
        if not tracks:raise KeyError(track_id)
        if any(t.locked for t in tracks):raise ValueError('关联轨道已锁定，请先解锁')
        for lane in project.audio_tracks:
            if lane.locked and lane.stream_ordinal >= 0 and lane.linked_video_track_id in videos:
                if clip_ids is None or any(c.linked_video_clip_id in clip_ids for c in lane.clips):
                    raise ValueError('关联音流已锁定，请先解锁')
        from .studio_media_pool import primary_video_track_id
        if primary_video_track_id(project) in videos and self.before_sequence.video_track_locked:
            raise ValueError('视频轨道已锁定，请先解锁')
        if kind == 'video' and clip_ids is None:
            # Removing a video lane owns only its actual linked clips.
            # An audio lane containing independent material must survive.
            removed_ids = {c.id for t in project.video_tracks if t.id in videos for c in t.clips}
            for sound in self.after['audio_tracks']:
                if sound.id in audios:
                    independent = [c for c in sound.clips if c.linked_video_clip_id not in removed_ids]
                    if independent:
                        sound.clips = independent
                        audios.remove(sound.id)
        if clip_ids is not None:
            ids = set(clip_ids)
            target = next(t for t in self.after['video_tracks'] if t.id == track_id)
            if not ids or not ids <= {c.id for c in target.clips}:raise KeyError('所选片段已不存在')
            target.clips = [c for c in target.clips if c.id not in ids]
            for sound in self.after['audio_tracks']:
                if sound.id in audios:
                    sound.clips = [c for c in sound.clips if c.linked_video_clip_id not in ids]
            if track_id == primary_video_track_id(project):
                self.after_sequence.segments = [s for s in self.after_sequence.segments if s.id not in ids]
                self.after_sequence.empty_timeline = not self.after_sequence.segments
                self.sequence_changed = True
            # Only this edit's now-empty group is eligible for removal.
            if target.clips or any(t.clips for t in self.after['audio_tracks'] if t.id in audios):
                videos.clear();audios.clear()
        self.after['video_tracks'] = [t for t in self.after['video_tracks'] if t.id not in videos]
        self.after['audio_tracks'] = [t for t in self.after['audio_tracks'] if t.id not in audios]
        for sound in self.after['audio_tracks']:
            if sound.linked_video_track_id in videos:
                sound.linked_video_track_id = ''
                for clip in sound.clips:
                    clip.linked_video_clip_id = '';clip.link_group_id = ''
        self.after['av_track_groups'] = [g for g in self.after['av_track_groups'] if g.video_track_id not in videos and g.audio_track_id not in audios]
        # The lanes with a video track's further sound streams go with it (validation drops them).
        gone = videos | audios | {t.id for t in project.audio_tracks if t.stream_ordinal >= 0 and t.linked_video_track_id in videos}
        self.after_state.update(state_without_tracks(self.after_state, gone))
        # Folding is a view choice outside the undo history: only the deleted track's own fold is taken out and put back.
        self._folded = videos.intersection(read_fields(project, 'studio_state').get(STREAM_LANES_FOLDED) or ())
        # A source remembers the video tracks it has given its stream lanes to and gives them only once.
        self._stream_lanes_for = {a.asset_id: list(a.audio_metadata['stream_lanes_for']) for a in project.media_pool
                                  if videos.intersection(a.audio_metadata.get('stream_lanes_for') or ())}
        self._videos = videos
        if primary_video_track_id(project) in videos:
            from .studio_edit_sequence import VideoSegment
            new_primary = next(iter(self.after['video_tracks']), None)
            self.after_state['primary_video_track_id'] = new_primary.id if new_primary else ''
            assets = {a.asset_id:a for a in project.media_pool}
            self.after_sequence.segments = [VideoSegment(c.id, assets[c.asset_id].canonical_source,
                c.source_in_ms,c.source_out_ms,c.timeline_in_ms,c.timeline_out_ms) for c in new_primary.clips] if new_primary else []
            self.after_sequence.empty_timeline = not self.after_sequence.segments
            self.after_sequence.video_track_locked = bool(new_primary and new_primary.locked)
            self.sequence_changed = True
        # Removal of an explicitly chosen old owner ends that exclusive
        # choice; undo restores it. A remaining offline Solo stays Solo.
        if self.after_state.get('audio_master_track_id') in gone:
            self.after_state['audio_master_track_id'] = ''
            self.after_state['audio_master_mode'] = 'mix_all'
        if not self.after['video_tracks'] and not self.after['audio_tracks']:
            self.after_sequence.segments=[];self.after_sequence.empty_timeline=True;self.sequence_changed=True
        self.dirty = D.VIDEO_TRACKS | D.AUDIO_TRACKS | D.MEDIA_TIMING | D.VIDEO_COMPOSITION | D.TIMELINE_INDEX
        # Preflight projected captions and range markers on a detached
        # graph. Ordinary Delete leaves all remaining timeline gaps intact.
        from .studio_clip_edit import _locked_caption_ranges
        from .studio_edit_sequence import EditSequenceRuntime, timeline_duration_ms
        working = copy.copy(project)
        for key, value in self.after.items():setattr(working, key, copy.deepcopy(value))
        if self.media_only:
            from collections import ChainMap
            working.studio_state = ChainMap(self.after_state, read_fields(project, 'studio_state'))
        else:
            working.studio_state = self.after_state
        working._edit_sequence_runtime = EditSequenceRuntime(self.after_sequence)
        locked = set(page.timeline.locked_speakers) if page else set()
        if locked and not self.media_only and _locked_caption_ranges(project, locked) != _locked_caption_ranges(working, locked):
            raise ValueError('关联字幕轨道已锁定，请先解锁；此次删除未提交')
        try:
            from .studio_transitions import reconcile_transitions
        except ImportError:
            pass
        else:
            reconcile_transitions(working)
        duration = timeline_duration_ms(working)
        for name in ('in_point_ms', 'out_point_ms'):
            value = getattr(self.after_sequence, name)
            if value is not None:setattr(self.after_sequence, name, min(max(0, value), duration))
        if (self.after_sequence.in_point_ms is not None and self.after_sequence.out_point_ms is not None
                and self.after_sequence.out_point_ms <= self.after_sequence.in_point_ms):
            self.after_sequence.in_point_ms = self.after_sequence.out_point_ms = None
        self.sequence_changed |= self.before_sequence != self.after_sequence
        self.dirty |= D.SEQUENCE_STRUCTURE | D.CUE_TIMING | D.NATIVE_SUBTITLE | D.ADVANCED_PREVIEW
        self.dirty |= D.AUTOSAVE | D.TIMELINE_PIXELS | D.PROJECT_METADATA | D.CUE_MODEL | D.CUE_TIMING
        if self.media_only:
            self.dirty &= ~(D.CUE_MODEL | D.CUE_TIMING)
        self.state_keys = {key for key in self.before_state.keys() | self.after_state.keys()
                           if self.before_state.get(key) != self.after_state.get(key)}

    def video_tracks_after(self):
        return self.after['video_tracks']

    def _stream_lane_records(self, undo):
        project = self.project
        if self._folded:
            folded = set(project.studio_state.get(STREAM_LANES_FOLDED) or ())
            project.studio_state[STREAM_LANES_FOLDED] = sorted(folded | self._folded if undo else folded - self._folded)
        for asset in project.media_pool:
            given = self._stream_lanes_for.get(asset.asset_id)
            if given is not None:
                now = asset.audio_metadata.get('stream_lanes_for') or []
                now = [*given, *(key for key in now if key not in given)] if undo else [key for key in now if key not in self._videos]
                asset.audio_metadata = {**asset.audio_metadata, 'stream_lanes_for': now}

    def _apply(self, undo):
        project = self.project
        fields = self.before if undo else self.after
        state = self.before_state if undo else self.after_state
        selected = self.selected_before if undo else self.selected_after
        if self.page:self.page._defer_clip_edit_seek = True
        try:
            with state_for(project).transaction(project, action_id=self.text(), dirty=self.dirty,
                                                selection_after=selected,
                                                studio_state_keys=({*self.state_keys, *([STREAM_LANES_FOLDED] if self._folded else ())}
                                                                   if self.media_only else None),
                                                replace_media=self.media_only and state_for(project)._active is None) as transaction:
                if self.media_only:
                    transaction.preserved_captions = vars(project).get('_caption_revision')
                for key,value in fields.items():setattr(project,key,copy.deepcopy(value))
                for key in self.state_keys:
                    if key in state:project.studio_state[key]=copy.deepcopy(state[key])
                    else:project.studio_state.pop(key,None)
                self._stream_lane_records(undo)
                if self.sequence_changed:
                    replace_runtime_sequence(project,copy.deepcopy(self.before_sequence if undo else self.after_sequence))
        finally:
            if self.page:self.page._defer_clip_edit_seek = False
        page = self.page
        if page is not None and page.project is project:
            if not undo:
                page.timeline.selected_track_header = None
                page.timeline.selected_video_clip_id = ''
                page.timeline.selected_segment_id = '';page.timeline.selected_segment_ids.clear()
            page.timeline.reindex_project()
            if selected:page.select_cue(selected)
            if undo:
                for key,value in self.ui_before.items():setattr(page.timeline,key,copy.deepcopy(value))
                page.timeline.update()
            page.ensure_active_subtitle_renderer(reason='delete_track_undo' if undo else 'delete_track')
            from .studio_edit_sequence import timeline_duration_ms
            target = min(self.playhead_before, timeline_duration_ms(project))
            page.timeline.set_playhead(target)
            page._seek(target / 1000.0)

    def redo(self):self._apply(False)
    def undo(self):self._apply(True)


_TIMELINE_FOCUS = ('selection_scope', 'selected_track_header', 'selected_id', 'selected_ids', 'selected_video_track_id',
                   'selected_video_clip_id', 'selected_audio_track_id', 'selected_segment_id', 'selected_segment_ids',
                   'hidden_speakers', 'locked_speakers')


def uncovered_display_edges(project, removed, speakers):
    """Blanks of 500 ms or less that the removed captions used to fill: ``{caption id: edge}``.

    An edge is ``(end, transform, new end, new transform)`` of the caption before the blank, planned
    like the gaps between two merged speakers (``prepare_merge_edges``): the same limit, the same
    protected boundaries. A blank the removed captions never touched is left as it is."""
    if not removed:
        return {}
    from bisect import bisect_left
    from itertools import accumulate
    from ..projects.document_read import caption_list
    from ..projects.speaker_organization import prepare_merge_edges
    spans = sorted((cue.start_ms, cue.end_ms) for cue in removed)
    starts = [start for start, _ in spans]
    reach = list(accumulate((end for _, end in spans), max))

    def uncovered(left, right):
        rank = bisect_left(starts, right.start_ms)
        return rank > 0 and reach[rank-1] > left.end_ms

    gone = {cue.id for cue in removed}
    remaining = copy.copy(project)
    remaining.cues = [cue for cue in caption_list(project) if cue.id not in gone]
    remaining.speakers = speakers
    return {key: edge for key, (_, _, edge) in prepare_merge_edges(remaining, uncovered=uncovered).items()}


class DeleteSubtitleTracksCommand(SpliceCuesCommand):
    """Remove subtitle tracks with their speakers and captions: one step, one undo (2026-12-07).

    Keep the removed captions and display edges. Publish a fresh list of speaker
    references and a fresh track order on each replay so a later append cannot
    change the stored history. The speakers' own settings go with them: a number is handed
    out again, and the next speaker would take them over. Before, a click copied the whole project eight times
    (0.45 s on 340 captions) and replaced every project setting on undo.
    """
    also_dirty = D.PROJECT_METADATA | D.ADVANCED_PREVIEW | D.CUE_SELECTION

    def __init__(self, project, track_ids, page=None, *, text='删除字幕轨道', refreshed=None):
        ids = set(track_ids)
        missing = ids - {speaker.id for speaker in project.speakers}
        if missing or not ids:
            raise KeyError(next(iter(missing), ''))
        if page is not None and ids & set(page.timeline.locked_speakers):
            raise ValueError('轨道已锁定，请先解锁')
        from ..projects.document_read import caption_list
        cues = caption_list(project)
        positions = [rank for rank, cue in enumerate(cues) if cue.speaker_id in ids]
        selected = state_for(project).selected_cue_id
        if any(cues[rank].id == selected for rank in positions) or not selected:
            selected = next((cue.id for cue in cues if cue.speaker_id not in ids), '')
        super().__init__(project, 0, 0, (), text, removed_positions=positions, selection_after=selected)
        self.track_ids, self.page, self.refreshed = ids, page, refreshed
        self._speakers = project.speakers, [speaker for speaker in project.speakers if speaker.id not in ids]
        order = project.studio_state.get('speaker_track_order')
        self._orders = order, None if order is None else [key for key in order if key not in ids]
        self._edges = uncovered_display_edges(project, self._before_cues, self._speakers[1])
        self.also_cue_ids = frozenset(self._edges)
        self._setting_paths, self._settings = speaker_setting_paths(project, ids), []
        self.also_state_keys = ('speaker_track_order', *{path[1] for path in self._setting_paths if path[0] == 'studio_state'})
        self.also_generation_keys = tuple({path[1] for path in self._setting_paths if path[0] == 'generation_metadata'})
        timeline = getattr(page, 'timeline', None)
        self._focus = {key: copy.deepcopy(getattr(timeline, key)) for key in _TIMELINE_FOCUS if hasattr(timeline, key)}

    def journal_scope(self):
        """What the history compares before and after: these rows and these fields.

        Not the removed captions' word evidence: a deletion leaves it as it is, and copying it
        twice was most of what a click still cost."""
        removed = [cue.id for cue in self._before_cues]
        paths = {('speakers',), ('studio_state', 'speaker_track_order'), *self._setting_paths}
        if self._translations is not None:
            for key in removed:
                paths.update([('generation_metadata', 'translations', key),
                              ('generation_metadata', 'translation_records', 'records', key)])
        return {*removed, *self._edges}, paths

    def also(self, forward):
        project = self.project
        if self._edges:
            cues = project.cues                         # the list the splice has just built
            for rank, cue in enumerate(cues):
                edge = self._edges.get(cue.id)
                if edge is not None:
                    row = cue.with_interval(cue.start_ms, edge[2] if forward else edge[0])
                    row.transform = edge[3] if forward else edge[1]
                    cues[rank] = row
        project.speakers = list(self._speakers[forward])
        order = self._orders[forward]
        if order is None:
            project.studio_state.pop('speaker_track_order', None)
        else:
            project.studio_state['speaker_track_order'] = list(order)
        if forward:
            self._settings = take_speaker_settings(project, self._setting_paths, self.track_ids)
        else:
            put_back_speaker_settings(project, self._settings)

    def _apply(self, *args, **kwargs):
        project, speakers, cues = self.project, self.project.speakers, self.project.cues
        try:
            super()._apply(*args, **kwargs)
        except Exception:
            # The splice built new lists; the previous ones are untouched.
            project.speakers, project.cues = speakers, cues
            state_for(project).reindex_cues(project)
            raise

    def on_screen(self):
        page, project, refreshed, tracks = self.page, self.project, self.refreshed, frozenset(self.track_ids)
        chosen, focus = (self._selection_after, self._selection_before), self._focus

        def show(undone):
            if page is not None and page.project is project:
                timeline = page.timeline
                # The page keeps its own copy of the eyes; the captions it lists and draws go by that one.
                eyes = getattr(page, '_subtitle_track_visibility', {})
                saved = project.studio_state.get('subtitle_track_visibility') or {}
                for key in tracks | {'speaker:' + key for key in tracks}:
                    if key in saved:
                        eyes[key] = bool(saved[key])
                    else:
                        eyes.pop(key, None)
                if not undone:
                    timeline.selected_track_header = None
                    timeline.selected_video_clip_id = ''
                    timeline.selected_segment_id = ''
                    timeline.selected_segment_ids.clear()
                    timeline.hidden_speakers.difference_update(tracks)
                    timeline.locked_speakers.difference_update(tracks)
                timeline.reindex_project()
                if chosen[undone]:
                    page.select_cue(chosen[undone])
                if undone:
                    for key, value in focus.items():
                        setattr(timeline, key, copy.deepcopy(value))
                    timeline.update()
                page.ensure_active_subtitle_renderer(reason='delete_track_undo' if undone else 'delete_track')
            if refreshed is not None:
                refreshed()
        return show

    def redo(self):
        super().redo()
        if (show := self.on_screen()) is not None:
            show(False)

    def undo(self):
        super().undo()
        if (show := self.on_screen()) is not None:
            show(True)


def delete_track(page, kind, track_id):
    if page.project is None:return
    try:
        command = (DeleteSubtitleTracksCommand(page.project, [track_id], page) if kind == 'subtitle'
                   else DeleteTrackCommand(page.project, kind, track_id, page))
    except (ValueError,KeyError) as exc:
        page.save_state.setText(str(exc));return
    page.undo_stack.push(command)


def delete_label(project, kind, track_id):
    if kind == 'subtitle':return '删除字幕轨道'
    paired = any(g.linked and track_id == (g.video_track_id if kind == 'video' else g.audio_track_id)
                 for g in project.av_track_groups)
    if kind == 'audio':
        return '删除音频轨道（画面保留）' if paired else '删除音频轨道'
    return '删除视频及关联音频轨' if paired else '删除视频轨道'


def delete_clips(page, track_id, clip_ids):
    if page.project is None:return
    from .studio_selection import ClipSelection, delete_selection_command
    try:
        selection=ClipSelection(video_ids=set(clip_ids))
        native=getattr(page.undo_stack,'native_delete',None)
        if native and native(selection):
            return
        command = delete_selection_command(page.project, selection, page=page)
    except (ValueError, KeyError) as exc:
        page.save_state.setText(str(exc));return
    page.undo_stack.push(command)


def delete_current(page):
    if page._editing_has_focus():return
    timeline = page.timeline
    if timeline.hasFocus() and getattr(timeline, 'selected_gap', None):
        page._delete_timeline_gap()
        return
    header = getattr(timeline,'selected_track_header',None)
    if timeline.hasFocus() and header:
        delete_track(page,*header)
        return
    if (getattr(page, '_manual_selection_hold', False) and not getattr(timeline, 'selected_video_clip_id', '')
            and not getattr(timeline, '_unified_selection', False)):
        return page.cue_controller.delete_current()
    if timeline.selected_segment_ids:
        track = next((t for t in page.project.video_tracks if timeline.selected_segment_ids <= {c.id for c in t.clips}), None)
        if track:
            delete_clips(page, track.id, timeline.selected_segment_ids)
        return
    clip_id = str(getattr(timeline,'selected_video_clip_id','') or '')
    if clip_id and not timeline.selected_segment_ids:
        track = next((t for t in page.project.video_tracks if any(c.id==clip_id for c in t.clips)),None)
        if track:
            delete_clips(page,track.id,[clip_id])
            return
    return page.cue_controller.delete_current()


def track_menu(page, kind, track_id, pos):
    from ..design.studio_theme import create_studio_menu
    menu = create_studio_menu(page)
    if kind == 'subtitle':
        from ..studio.studio_speaker_roles import GROUP_KEY, group_actions, role_menu
        if track_id == GROUP_KEY:
            # The shared secondary row: group-wide actions only.
            group_actions(page, menu)
            menu.exec(pos)
            return
        from .studio_caption_timeline import DISABLED_KEY,set_caption_ripple_command
        from ..i18n import tr
        enabled=track_id not in page.project.studio_state.get(DISABLED_KEY,[])
        action=menu.addAction(tr('跟随波纹编辑'))
        action.setCheckable(True);action.setChecked(enabled)
        action.triggered.connect(lambda checked:page.undo_stack.push(set_caption_ripple_command(page.project,track_id,checked)))
        role_menu(page, menu, track_id)
        replace = menu.addAction(tr('导入字幕并替换此轨道…'),
            lambda: page._open_subtitle_import_dialog(replace_track_id=track_id))
        replace.setEnabled(track_id not in page.timeline.locked_speakers)
        from ..studio.subtitle_track_metadata import edit_track_metadata
        metadata = menu.addAction(tr('字幕轨道的说话人和语言…'), lambda: edit_track_metadata(page, track_id))
        metadata.setEnabled(track_id not in page.timeline.locked_speakers)
        # 2026-12-09: retime this track / review an external subtitle against it.
        from ..studio.subtitle_sync_ui import open_subtitle_sync
        from ..studio.subtitle_diff_ui import open_subtitle_diff
        retime = menu.addAction(tr('字幕时间同步…'), lambda: open_subtitle_sync(page, track_id))
        retime.setEnabled(track_id not in page.timeline.locked_speakers)
        menu.addAction(tr('与外部字幕比较…'), lambda: open_subtitle_diff(page, track_id))
        menu.addSeparator()
    if kind == 'audio':
        from ..i18n import tr
        track = next((t for t in page.project.audio_tracks if t.id == track_id), None)
        if track is None:return
        from ..studio.clip_gain_popup import chosen
        if chosen(page):
            menu.addAction(tr('片段音量…    {key}', key=page._shortcut_key_text('track_gain')), page._show_gain)
        sounds = {c.id for c in track.clips} & set(page.timeline.selected_audio_clip_ids)
        off = {c.id for c in track.clips if c.id in sounds and not c.enabled}
        if off:
            from .studio_media_commands import media_graph_command
            from .studio_media_pool import switch_sounds_on
            from .studio_track_gain import audio_track_locked
            menu.addAction('启用片段', lambda: page.undo_stack.push(media_graph_command(
                page.project, '启用片段', lambda working: switch_sounds_on(working, off)))).setEnabled(
                    not audio_track_locked(page.project, track_id))
        if sounds:
            menu.addAction(tr('查看源素材    {key}', key=page._shortcut_key_text('match_frame')), lambda: page._match_frame())
        menu.addAction(tr('轨道音量…    {key}', key=page._shortcut_key_text('track_mixer')),
                       lambda:page._show_track_gain(track_id))
        menu.addAction('恢复声音' if track.muted else '静音轨道',lambda:page._audio_track_action(track_id,'muted'))
        from ..playback.audio_playback_graph import tracks_with_solo
        menu.addAction('取消 Solo' if track_id in tracks_with_solo(page.project) else 'Solo / 独听此轨',lambda:page._audio_track_action(track_id,'solo'))
        # The same entry as in a video track's menu.
        from ..studio.studio_widgets import _icon
        from .studio_track_gain import audio_track_locked
        locked = audio_track_locked(page.project, track_id)
        action = menu.addAction('解锁轨道' if locked else '锁定轨道',
                                lambda: page._audio_track_action(track_id, 'locked'))
        if hasattr(action, 'setIcon'):
            action.setIcon(_icon('fa5s.unlock' if locked else 'fa5s.lock'))
        if track.clips:
            # 2026-12-17 (user: the panel was hard to find): both tools open on the track that was clicked.
            from ..studio.vocal_separation_ui import open_panel
            menu.addSeparator()
            menu.addAction(tr('人声分离…'), lambda: open_panel(page, 0, track_id=track_id, clip_ids=sounds))
            menu.addAction(tr('BGM 自动闪避与关键帧…'), lambda: open_panel(page, 1, track_id=track_id))
            menu.addSeparator()
        missing = {a.asset_id for a in page.project.media_pool if a.offline}
        clip = next((c for c in track.clips if c.asset_id in missing and c.timeline_in_ms <= page.timeline.playhead_ms < c.timeline_out_ms),None)
        if clip:menu.addAction('重新链接素材…',lambda:page.media_availability.choose_relink(clip.asset_id))
    menu.addAction(tr(delete_label(page.project,kind,track_id))+'    '+page._shortcut_key_text('delete'),
                   lambda:delete_track(page,kind,track_id)).setEnabled(kind != 'audio' or not locked)
    menu.exec(pos)
