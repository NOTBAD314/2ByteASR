"""Undoable removal of timeline references, with explicit header focus."""
from __future__ import annotations
import copy

from PySide6.QtGui import QUndoCommand
from PySide6.QtWidgets import QApplication

from .studio_runtime_state import DirtyDomain as D, state_for
from .studio_edit_sequence import sequence_of, replace_runtime_sequence


class AddSubtitleTrackCommand(QUndoCommand):
    def __init__(self, page):
        super().__init__('新建字幕轨道')
        import uuid
        from .studio_project import StudioSpeaker
        self.page, self.project = page, page.project
        self.speaker = StudioSpeaker('S'+uuid.uuid4().hex[:10], name=f'字幕轨 {len(page.project.speakers)+1}')
        self.before_order = list(page.project.studio_state.get('speaker_track_order', []))
        self.before_header = page.timeline.selected_track_header

    def _apply(self, forward):
        page, project = self.page, self.project
        dirty = D.CUE_MODEL | D.CUE_TIMING | D.TIMELINE_INDEX | D.NATIVE_SUBTITLE | D.ADVANCED_PREVIEW | D.AUTOSAVE | D.TIMELINE_PIXELS
        with state_for(project).transaction(project, action_id=self.text(), dirty=dirty):
            if forward:
                project.speakers.append(copy.deepcopy(self.speaker))
                project.studio_state['speaker_track_order'] = self.before_order+[self.speaker.id]
            else:
                project.speakers = [s for s in project.speakers if s.id != self.speaker.id]
                project.studio_state['speaker_track_order'] = list(self.before_order)
        if page.project is project:
            page._populate_speakers()
            page.timeline.reindex_project()
            page.timeline.selected_track_header = ('subtitle',self.speaker.id) if forward else self.before_header
            page.timeline.setFocus()
            page.timeline.update()
            page.ensure_active_subtitle_renderer(reason='add_subtitle_track')

    def redo(self):self._apply(True)
    def undo(self):self._apply(False)


def add_subtitle_track(page):
    if page.project is not None:page.undo_stack.push(AddSubtitleTrackCommand(page))


class DeleteTrackCommand(QUndoCommand):
    def __init__(self, project, kind, track_id, page=None):
        super().__init__('删除字幕轨道' if kind == 'subtitle' else '删除音视频轨组' if kind == 'video' else '删除音轨')
        self.project, self.page = project, page
        self.kind, self.track_id = kind, track_id
        self.fields = ('cues', 'speakers') if kind == 'subtitle' else ('video_tracks', 'audio_tracks', 'av_track_groups')
        self.before = {key: copy.deepcopy(getattr(project, key)) for key in self.fields}
        self.after = copy.deepcopy(self.before)
        self.before_state = copy.deepcopy(project.studio_state)
        self.after_state = copy.deepcopy(project.studio_state)
        self.before_sequence = copy.deepcopy(sequence_of(project))
        self.after_sequence = copy.deepcopy(self.before_sequence)
        self.sequence_changed = False
        self.selected_before = state_for(project).selected_cue_id
        self.selected_after = self.selected_before
        self.ui_before = {}
        if page is not None:
            for key in ('selection_scope','selected_track_header','selected_id','selected_ids','selected_video_track_id',
                        'selected_video_clip_id','selected_audio_track_id','selected_segment_id','selected_segment_ids',
                        'hidden_speakers','locked_speakers'):
                if hasattr(page.timeline,key):self.ui_before[key] = copy.deepcopy(getattr(page.timeline,key))
        if kind == 'subtitle':
            if page and track_id in page.timeline.locked_speakers:
                raise ValueError('轨道已锁定，请先解锁')
            if not any(s.id == track_id for s in project.speakers):raise KeyError(track_id)
            self.after['cues'] = [c for c in self.after['cues'] if c.speaker_id != track_id]
            self.after['speakers'] = [s for s in self.after['speakers'] if s.id != track_id]
            if self.selected_after not in {c.id for c in self.after['cues']}:
                self.selected_after = next((c.id for c in self.after['cues']), '')
            self.after_state['speaker_track_order'] = [key for key in self.after_state.get('speaker_track_order', []) if key != track_id]
            self.dirty = D.CUE_MODEL | D.CUE_TIMING | D.TIMELINE_INDEX | D.NATIVE_SUBTITLE | D.ADVANCED_PREVIEW | D.CUE_SELECTION
        else:
            videos = {track_id} if kind == 'video' else set()
            audios = {track_id} if kind == 'audio' else set()
            for group in project.av_track_groups:
                if group.video_track_id in videos or group.audio_track_id in audios:
                    videos.add(group.video_track_id);audios.add(group.audio_track_id)
            tracks = [t for t in (*project.video_tracks,*project.audio_tracks) if t.id in videos | audios]
            if not tracks:raise KeyError(track_id)
            if any(t.locked for t in tracks):raise ValueError('关联轨道已锁定，请先解锁')
            self.after['video_tracks'] = [t for t in self.after['video_tracks'] if t.id not in videos]
            self.after['audio_tracks'] = [t for t in self.after['audio_tracks'] if t.id not in audios]
            self.after['av_track_groups'] = [g for g in self.after['av_track_groups'] if g.video_track_id not in videos and g.audio_track_id not in audios]
            self.after_state['audio_solo_track_ids'] = [key for key in self.after_state.get('audio_solo_track_ids', []) if key not in videos | audios]
            gains = self.after_state.get('audio_track_gain_db')
            if isinstance(gains, dict):
                for key in videos | audios:gains.pop(key,None)
            from .studio_media_pool import primary_video_track_id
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
            if self.after_state.get('audio_master_track_id') in videos | audios:
                self.after_state['audio_master_track_id'] = ''
                self.after_state['audio_master_mode'] = 'mix_all'
            if not self.after['video_tracks'] and not self.after['audio_tracks']:
                self.after_sequence.segments=[];self.after_sequence.empty_timeline=True;self.sequence_changed=True
            self.dirty = D.VIDEO_TRACKS | D.AUDIO_TRACKS | D.MEDIA_TIMING | D.VIDEO_COMPOSITION | D.TIMELINE_INDEX
        self.dirty |= D.AUTOSAVE | D.TIMELINE_PIXELS
        self.state_keys = {key for key in self.before_state.keys() | self.after_state.keys()
                           if self.before_state.get(key) != self.after_state.get(key)}

    def _apply(self, undo):
        project = self.project
        fields = self.before if undo else self.after
        state = self.before_state if undo else self.after_state
        selected = self.selected_before if undo else self.selected_after
        with state_for(project).transaction(project, action_id=self.text(), dirty=self.dirty,
                                            selection_after=selected):
            for key,value in fields.items():setattr(project,key,copy.deepcopy(value))
            for key in self.state_keys:
                if key in state:project.studio_state[key]=copy.deepcopy(state[key])
                else:project.studio_state.pop(key,None)
            if self.sequence_changed:
                replace_runtime_sequence(project,copy.deepcopy(self.before_sequence if undo else self.after_sequence))
        page = self.page
        if page is not None and page.project is project:
            if not undo:
                page.timeline.selected_track_header = None
                page.timeline.selected_video_clip_id = ''
                page.timeline.selected_segment_id = '';page.timeline.selected_segment_ids.clear()
                if self.kind == 'subtitle':
                    page.timeline.hidden_speakers.discard(self.track_id)
                    page.timeline.locked_speakers.discard(self.track_id)
            page.timeline.reindex_project()
            if selected:page.select_cue(selected)
            if undo:
                for key,value in self.ui_before.items():setattr(page.timeline,key,copy.deepcopy(value))
                page.timeline.update()
            page.ensure_active_subtitle_renderer(reason='delete_track_undo' if undo else 'delete_track')

    def redo(self):self._apply(False)
    def undo(self):self._apply(True)


def delete_track(page, kind, track_id):
    if page.project is None:return
    try:command = DeleteTrackCommand(page.project,kind,track_id,page)
    except (ValueError,KeyError) as exc:
        page.save_state.setText(str(exc));return
    page.undo_stack.push(command)


def delete_current(page):
    if page._editing_has_focus():return
    timeline = page.timeline
    header = getattr(timeline,'selected_track_header',None)
    if timeline.hasFocus() and header:
        delete_track(page,*header)
        return
    # A selected overlay clip retains clip deletion, never its containing lane.
    clip_id = str(getattr(timeline,'selected_video_clip_id','') or '')
    if timeline.hasFocus() and clip_id and not timeline.selected_segment_ids:
        from .studio_media_commands import media_graph_command
        from .studio_media_pool import remove_video_clip
        track = next((t for t in page.project.video_tracks if any(c.id==clip_id for c in t.clips)),None)
        if track:
            if track.locked:page.save_state.setText('轨道已锁定，请先解锁');return
            page.undo_stack.push(media_graph_command(page.project,'删除视频片段',lambda p:remove_video_clip(p,track.id,clip_id)))
            timeline.selected_video_clip_id=''
            return
    return page.cue_controller.delete_current()


def track_menu(page, kind, track_id, pos):
    from .studio_theme import create_studio_menu
    menu = create_studio_menu(page)
    if kind == 'audio':menu.addAction('轨道音量…',lambda:page._show_track_gain(track_id))
    menu.addAction('删除轨道    Delete',lambda:delete_track(page,kind,track_id))
    menu.exec(pos)
