"""Timeline pointer press: what a click, double click or context menu starts.

Part of ``WaveformTimeline`` (see ``studio_timeline.py``).
"""

from __future__ import annotations

from .studio_track_header import action_at
from time import perf_counter
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication, QWidget
from ..timeline.selection_scope import SelectionScope
from ..timeline.studio_edit_sequence import runtime_of, sequence_of
from ..projects.studio_project import StudioCue
from ..timeline.studio_sequence_mapper import source_to_timeline
from .studio_video_track import video_track_header_action_at
from ..timeline.timeline_cue_gesture import CueInterval
from ..i18n import tr


class TimelinePointerPressMixin:
    def _begin_group_drag(self,event,pressed=''):
        selection=self.clip_selection()
        times=[c.timeline_in_ms for t in self.project.video_tracks for c in t.clips if c.id in selection.video_ids]
        times += [c.timeline_in_ms for t in self.project.audio_tracks for c in t.clips if c.id in selection.audio_ids]
        times += [c.start_ms for c in self._cues_by_start if c.id in selection.cue_ids]
        self._group_drag=dict(minimum=min(times,default=0),origin_ms=self._x_to_time(event.position().x()),
            origin=QPointF(event.position()),delta=0,moved=False,selection=selection,
            copy=bool(event.modifiers() & Qt.AltModifier),
            origin_speaker=self._speaker_at(event.position().toPoint()), speakers={}, pressed=pressed,
            where=self._where(selection.cue_ids, selection.video_ids | selection.audio_ids))
        if self._group_drag['copy'] and selection.cue_ids and not selection.video_ids and not selection.audio_ids:
            from ..timeline.caption_copy_command import capture_captions
            selection.caption_payload = capture_captions(self.project, selection.cue_ids,
                                                         layer=selection.subtitle_layer)
        self.interaction_changed.emit(True)

    def _begin_group_or_track_drag(self, lane, key, event):
        """A drag of chosen clips: sideways it is the group move (with its snapping); once the pointer goes into
        another track it becomes a clip drag, which changes tracks (``_switch_to_track_drag``)."""
        self._begin_group_drag(event)
        if self._track_change_clip(lane, key) is not None:
            self._group_drag['track_change'] = (lane, key)

    def _switch_to_track_drag(self, point):
        """Hand a group drag over to a clip drag when the pointer has left the lane it was pressed in."""
        drag = self._group_drag
        if not drag.get('track_change') or drag['copy'] or abs(point.y() - drag['origin'].y()) < QApplication.startDragDistance():
            return False
        lane, key = drag['track_change']
        if self._lane_and_item_at(point.toPoint())[0] == lane:
            return False
        origin = drag['origin']

        class Press:            # the press that began the drag, as the clip drag reads it
            def position(self):
                return QPointF(origin)

        self._group_drag = None
        self._snap_target = None
        if not self._begin_track_change_drag(lane, key, Press()):
            self._group_drag = drag
            drag['track_change'] = None
            return False
        if drag['moved']:
            self.update()  # restore the selection under the destination-lane ghost
        return True

    def _track_change_clip(self, lane, key):
        """The video clip whose drag would carry the chosen clips (of one video track, with their sound), or None.

        2026-12-18 (user: a chosen V2 clip would not go to V3 or V1): the group drag moves in time only;
        clips chosen by a marquee, by clicking their sound or by an earlier selection now change tracks too.
        """
        if self.tool_mode != 'selection' or not self.project:
            return None
        selection = self.clip_selection()
        if selection.cue_ids or selection.alone or not selection.video_ids:
            return None
        tracks = {c.id: t for t in self.project.video_tracks for c in t.clips}
        owners = {c.id: c.linked_video_clip_id for t in self.project.audio_tracks for c in t.clips
                  if c.linked_video_clip_id in tracks}
        if lane[0] == 'audio':
            key = owners.get(key, '')
        if key not in selection.video_ids or any(owners.get(a) not in selection.video_ids for a in selection.audio_ids):
            return None
        track = tracks[key]
        if any(tracks.get(v) is not track for v in selection.video_ids):
            return None
        from ..timeline.studio_clip_edit import video_track_locked
        if video_track_locked(self.project, track):
            return None
        return track, next(c for c in track.clips if c.id == key)

    def _begin_track_change_drag(self, lane, key, event):
        found = self._track_change_clip(lane, key)
        if found is None:
            return False
        track, clip = found
        self.selected_video_track_id, self.selected_video_clip_id = track.id, clip.id
        self._begin_video_drag(track.id, clip, event)
        if self._clip_drag.get('mode') != 'move':
            self._clip_drag = None
            self.interaction_changed.emit(False)
            return False
        return True

    def _begin_caption_roll(self, pair, x, boundary=None):
        left, right = pair
        previous_preview = dict(self._timing_preview) if boundary is not None else {}
        self._group_drag = None
        self._ctrl_duration_drag = False
        self._roll_pair = (left.id, right.id)
        self._roll_boundary = int(boundary if boundary is not None else self._x_to_time(x))
        self._drag = (left.id, 'roll', x, left.start_ms, left.end_ms)
        self._drag_origin_time = self._x_to_time(x)
        self._drag_originals = {c.id:CueInterval(c.start_ms,c.end_ms,c.speaker_id) for c in pair}
        self._timing_preview = dict(self._drag_originals)
        # Modifier changes retain the already visible single-edge preview;
        # the next pointer movement closes only this particular seam.
        self._timing_preview.update({key:value for key,value in previous_preview.items()
                                     if key in self._drag_originals})
        self._pending_timing_pointer = None
        self.selected_ids = {left.id, right.id}
        self.selection_scope = SelectionScope.explicit(self.selected_ids,left.id)
        self._drag_speaker_preview = left.speaker_id
        self.timing_preview_metrics = []
        self.selection_changed.emit(set(self.selected_ids))
        self.timing_edit_started.emit(dict(self._drag_originals))
        self.interaction_changed.emit(True)
        self.setCursor(Qt.SizeHorCursor)
        self.setFocus(Qt.MouseFocusReason)

    def _begin_lane_gap(self, track_id, gap, point, event):
        self.selected_gap = (track_id, *gap) if gap else None
        self._marquee_origin = point
        self._marquee_rect = QRectF(point, point)
        self._marquee_base = self._selection_before_press
        self._marquee_modifiers = event.modifiers()
        self._marquee_candidates = self._selection_items()
        if gap:
            self.edit_blocked.emit(tr('已选择 {track_id} 空白：{key} 同步闭合工程时间；其他轨道有素材或受锁定保护时停止',
                                      track_id=track_id, key=self._delete_key_text()))

    def mousePressEvent(self, event: QMouseEvent):
        # Hit tests for edges, transitions, gain handles and clips all read
        # the same lane geometry. Discard it on publication (update) and
        # before returning, including early returns and failed gestures.
        self._pointer_geometry_cache = {}
        try:
            self._press_pointer(event)
        finally:
            self._pointer_geometry_cache = None

    def _press_pointer(self, event: QMouseEvent):
        # Track selection owns the entire time area, including empty translation,
        # waveform and resize strips. A blank click uses time, not a clip anchor.
        point = event.position().toPoint()
        if event.button() == Qt.LeftButton and not event.modifiers() & Qt.AltModifier:
            self._alone_selection = None        # an Alt+click's "this half only" lasts until the next plain click
        if (self.project and self.tool_mode == 'track_forward' and event.button() == Qt.LeftButton
                and self.TRACK_HEADER_WIDTH <= point.x() <= self._content_right()
                and self.RULER_HEIGHT <= point.y() < self._canvas_bottom()):
            from ..timeline.studio_selection import forward_selection
            self._click_navigation = self.selected_clip_edge = None
            self.selected_transition_id = ''
            self.set_subtitle_layer('original')
            lane, key, start = self._lane_and_item_at(point)
            single = lane if event.modifiers() & Qt.ShiftModifier else None
            if lane[0] == 'video':
                self.selected_video_track_id = lane[1]
            self.setFocus(Qt.MouseFocusReason)
            self._publish_clip_selection(forward_selection(self.project, start, lane=single,
                                                           locked_speakers=self.locked_speakers))
            if key and self.clip_selection().count:
                self._begin_group_drag(event)
            event.accept()
            return
        if self.waveform_timing.press(event):
            event.accept()
            return
        # A ruler press can grab an in/out flag, scrub or pan. No lane
        # reaches above RULER_HEIGHT, including when vertically scrolled.
        ruler_area = (event.button() == Qt.LeftButton and point.y() < self.RULER_HEIGHT
                      and point.x() >= self.TRACK_HEADER_WIDTH)
        from .timeline_track_gain import press
        transition = (self._transition_at(event.position().toPoint())
                      if event.button() == Qt.LeftButton and self.tool_mode == 'selection' else None)
        if (not ruler_area and not transition and press(self, event)) or self.puppet_rows is not None and self.puppet_rows.press(event):
            event.accept()
            return
        self._click_navigation = None
        self._thumbnails.note_activity()
        self._selection_before_press = self.clip_selection()
        had_captions, translated = self._selected_state(), bool(self.translation_selected_ids)
        if self.selected_gap is not None:
            self.selected_gap = None
            QWidget.update(self)            # its mark goes with it, whatever this press chooses
        point = event.position().toPoint()
        if event.button() == Qt.LeftButton:
            if self._range_press(event.position()) or self._media_razor_press(event.position(), event.modifiers()):
                event.accept()
                return
        translation_track = self._track_layout()[1] if self.project and not ruler_area else None
        if (event.button() == Qt.LeftButton and translation_track is not None
                and translation_track.contains(point) and self._track_viewport().contains(point)):
            if point.x() < self.TRACK_HEADER_WIDTH and action_at('subtitle',point.x(),point.y(),translation_track)=='visibility':
                from ..caption_style.subtitle_visibility import translation_key
                key=translation_key(self.project)
                visible=not self.project.studio_state.get('subtitle_track_visibility',{}).get(key,True)
                self.subtitle_visibility_changed.emit(key,visible)
                event.accept()
                return
            self.setFocus(Qt.FocusReason.MouseFocusReason)
            cue = self._resolve_translation_at(point)
            modifiers = event.modifiers()
            if cue is None and modifiers & Qt.AltModifier and self.tool_mode == 'selection':
                # Drag the existing translation selection without choosing a
                # different line when several selected captions share a pixel.
                hits = [item for item in self._translation_candidates_at(point)
                        if item.id in self.translation_selected_ids]
                if hits:
                    cue = next((item for item in hits if item.id == self.selected_id), hits[0])
            self.select_translation(cue.id if cue else "",
                                    extend=bool(modifiers & (Qt.ControlModifier | Qt.ShiftModifier))
                                        or bool(cue and modifiers & Qt.AltModifier and cue.id in self.translation_selected_ids),
                                    toggle=bool(modifiers & Qt.ControlModifier))
            if cue and modifiers == Qt.NoModifier and self.tool_mode == 'selection':
                self._click_navigation = (self.project, cue.id, 'translation', QPointF(event.position()), False)
            if cue and modifiers & Qt.AltModifier:
                self._begin_group_drag(event, cue.id)
            event.accept()
            return
        if event.button() == Qt.LeftButton:
            if self.active_subtitle_layer == "translation":
                self.set_selected("")
            self.set_subtitle_layer("original")
            if event.modifiers() & Qt.AltModifier and self.project and not ruler_area:
                cue, _ = self._cue_at(point)
                if cue and cue.speaker_id not in self.locked_speakers:
                    from ..timeline.studio_selection import ClipSelection
                    ids = set(self.selected_ids) if cue.id in self.selected_ids else {cue.id}
                    self._publish_clip_selection(ClipSelection(cue_ids=ids))
                    self._begin_group_drag(event)
                    event.accept()
                    return
        self._seam_candidate = None
        if event.button() == Qt.LeftButton and self.tool_mode == 'selection' and not ruler_area:
            self._seam_candidate = self._caption_seam_at(point)
            if self._seam_candidate and event.modifiers() & Qt.ControlModifier:
                self._begin_caption_roll(self._seam_candidate, event.position().x())
                event.accept()
                return
        # 2026-09-18 VIII：泳道分界线拖动调轨高（优先于其它命中）。
        # 2026-12-10: also from the track header; the edge follows the pointer.
        target = (self._track_resize_target_at(point)
                  if event.button() == Qt.MouseButton.LeftButton
                  and not (event.modifiers() & Qt.KeyboardModifier.ShiftModifier) else None)
        if target is not None:
            kind, key, _y, divisor, _header_only = target
            self._track_resize_drag = {
                "kind": kind,
                "key": key,
                "divisor": divisor,
                "x": event.position().x(),
                "start_y": event.globalPosition().y(),
                "start_height": self._track_resize_height(kind),
                "prior_override": self._track_height_overrides.get(kind),
            }
            self._track_resize_hover, self._track_resize_hover_kind = True, kind
            self._track_resize_hover_target, self._track_resize_hover_x = key, event.position().x()
            self.interaction_changed.emit(True)
            self.setCursor(Qt.CursorShape.SizeVerCursor)
            self.update()
            event.accept()
            return
        if self.project and event.button()==Qt.LeftButton and point.x()>=self.TRACK_HEADER_WIDTH and point.y()>=self.RULER_HEIGHT:
            if transition:
                self.setFocus(Qt.MouseFocusReason)
                self.selected_clip_edge = None
                self.selected_transition_id=transition['id']
                self.transition_selected.emit(transition['id'])
                from .transition_length import press as press_length
                press_length(self, event, transition)
                self.update();event.accept();return
            self.selected_transition_id=''
            lane,key,start=self._lane_and_item_at(point)
            if key and self.tool_mode == 'selection' and event.modifiers() & Qt.AltModifier:
                from ..timeline.studio_selection import ClipSelection, expand_linked_selection
                selection = self.clip_selection()
                if key not in (selection.video_ids | selection.audio_ids | selection.cue_ids):
                    selection = ClipSelection()
                    getattr(selection, {'video': 'video_ids', 'audio': 'audio_ids', 'subtitle': 'cue_ids'}[lane[0]]).add(key)
                selection.cue_ids = {key for key in selection.cue_ids
                                    if self._timeline_cue_by_id[key].speaker_id not in self.locked_speakers}
                self._publish_clip_selection(expand_linked_selection(self.project, selection))
                if self.clip_selection().count:
                    self.setFocus(Qt.MouseFocusReason)
                    self._begin_group_drag(event)
                    if lane[0] in ('video', 'audio'):
                        # 2026-12-18: Alt+click without dragging picks only this picture or sound (Alt+drag still copies the pair).
                        alone = ClipSelection(alone=True)
                        getattr(alone, lane[0] + '_ids').add(key)
                        self._group_drag['alone'] = alone
                event.accept()
                return
            if key and lane[0]=='subtitle' and self.tool_mode=='selection' and event.modifiers() & Qt.ControlModifier and self._cue_at(point)[1]=='move':
                selection=self.clip_selection()
                if key in selection.cue_ids:selection.cue_ids.remove(key)
                elif self._timeline_cue_by_id[key].speaker_id not in self.locked_speakers:selection.cue_ids.add(key)
                self._publish_clip_selection(selection)
                self.setFocus(Qt.MouseFocusReason)
                if key in selection.cue_ids:self._begin_group_drag(event)
                event.accept()
                return
            ctrl_duration = bool(key and lane[0] == 'subtitle' and self.tool_mode == 'selection'
                                 and event.modifiers() & Qt.ControlModifier)
            self.selected_clip_edge=None
            if key and lane[0] in ('video','audio'):
                tracks=self.project.video_tracks if lane[0]=='video' else self.project.audio_tracks
                clip=next((c for t in tracks if t.id==lane[1] for c in t.clips if c.id==key),None)
                if clip:
                    distance,edge=min((abs(point.x()-self._time_to_x(clip.timeline_in_ms)),'in'),
                                      (abs(point.x()-self._time_to_x(clip.timeline_out_ms)),'out'))
                    if distance<=5:self.selected_clip_edge=(lane[0],lane[1],key,edge)
            if (key and lane[0] in ('video', 'audio') and self.tool_mode == 'selection'
                    and event.modifiers() & Qt.ControlModifier):
                from ..timeline.studio_selection import expand_linked_selection, remove_linked_selection
                selection = self.clip_selection()
                if not self._unified_selection:
                    selection.cue_ids.clear()  # automatic playhead captions are not an explicit marquee
                ids = getattr(selection, lane[0] + '_ids')
                if key in ids:
                    remove_linked_selection(self.project, selection, lane[0], key)
                else:
                    ids.add(key)
                self.setFocus(Qt.MouseFocusReason)
                self._publish_clip_selection(expand_linked_selection(self.project, selection))
                event.accept()
                return
            if self._unified_selection and not ctrl_duration and not self._media_edge_at(point) and key and key in (self.selected_segment_ids|self.selected_audio_clip_ids|self.selected_ids):
                if event.modifiers() & Qt.ControlModifier:
                    selection=self.clip_selection()
                    from ..timeline.studio_selection import remove_linked_selection
                    remove_linked_selection(self.project,selection,lane[0],key)
                    self._publish_clip_selection(selection)
                else:
                    self._begin_group_or_track_drag(lane, key, event)
                event.accept()
                return
        if self.project and event.button()==Qt.LeftButton and not ruler_area and point.x()>=self.TRACK_HEADER_WIDTH and self._audio_track_at(point):
            lane,key,_=self._lane_and_item_at(point)
            edge = self._sound_edge_at(point) if self.tool_mode == 'selection' else None
            if edge:
                self.selected_audio_track_id = lane[1]
                self.setFocus(Qt.MouseFocusReason)
                self._begin_edge_trim(edge, event)
                self.update()
                event.accept();return
            if key and self.tool_mode=='selection':
                from ..timeline.studio_selection import ClipSelection,expand_linked_selection
                self.selected_audio_track_id = lane[1]
                picked = expand_linked_selection(self.project, ClipSelection(audio_ids={key}))
                self._publish_clip_selection(picked)
                self.setFocus(Qt.MouseFocusReason)
                if not picked.count:
                    self.edit_blocked.emit(tr('轨道已锁定，请先解锁'))
                else:
                    self._begin_group_or_track_drag(lane, key, event)
                event.accept();return
        cue, _mode = (None, "") if ruler_area else self._cue_at(point)
        ruler_pan = ruler_area and bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
        middle_pan = event.button() == Qt.MouseButton.MiddleButton and cue is None
        if ruler_area and not ruler_pan:
            self.selected_clip_edge = None
            self.selected_transition_id = ''
            self.setFocus(Qt.FocusReason.MouseFocusReason)
            self._scrub_interrupt_timer.stop()
            self._scrub_drag = True
            self.interaction_changed.emit(True)
            self.setCursor(Qt.CursorShape.SizeHorCursor)
            from .shot_overlay import scrub_time
            milliseconds = scrub_time(self, event.position().x(), event.modifiers())
            self._paint_playhead_at(milliseconds)
            self.seek_requested.emit(milliseconds / 1000.0)
            event.accept()
            return
        if ruler_pan or middle_pan:
            self.setFocus(Qt.FocusReason.MouseFocusReason)
            self._pan_drag = (event.position().x(), self.visible_start_ms)
            self._pan_drag_moved = False
            self.interaction_changed.emit(True)
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            event.accept()
            return
        if event.button() != Qt.MouseButton.LeftButton:
            return
        self.setFocus(Qt.FocusReason.MouseFocusReason)
        self._unified_selection=False
        self.selected_audio_clip_ids.clear()
        self.selection_count_changed.emit(0)
        self.selected_track_header = None
        audio_track_id = self._audio_track_at(point)
        self.selected_audio_track_id = audio_track_id or ""
        if self.project and audio_track_id and point.x() >= self.TRACK_HEADER_WIDTH and self.tool_mode == 'selection':
            from ..timeline.studio_clip_edit import lane_gap
            track = next(t for t in self.project.audio_tracks if t.id == audio_track_id)
            self.selected_video_clip_id = self.selected_segment_id = ''
            self.selected_segment_ids.clear()
            self.set_selected('')
            self.selection_changed.emit(set())
            self.segment_selection_changed.emit(set())
            if track.locked:
                self.edit_blocked.emit(tr('轨道已锁定，请先解锁'))
            else:
                self._begin_lane_gap(audio_track_id, lane_gap(self.project, audio_track_id, self._x_to_time(point.x())), point, event)
            self.update()
            event.accept()
            return
        if audio_track_id and point.x() < self.TRACK_HEADER_WIDTH:
            self.selected_track_header = ('audio', audio_track_id)
            row = self._audio_track_rects()[audio_track_id]
            if self._stream_toggle_rect(audio_track_id, row).contains(point):
                video_id = next((g.video_track_id for g in self.project.av_track_groups
                                 if g.audio_track_id == audio_track_id and g.video_track_id), '')
                self.set_stream_lanes_collapsed(video_id, not self.stream_lanes_collapsed(video_id))
                self.stream_lanes_toggled.emit(video_id)
                return
            audio_action = self._audio_header_action_at(point.x(), point.y(), self._audio_track_rects()[audio_track_id])
            if audio_action == 'delete':
                self.track_delete_requested.emit('audio',audio_track_id)
                return
            if audio_action:
                self.audio_track_action_requested.emit(audio_track_id, audio_action)
                self.update(self._audio_track_rects()[audio_track_id].toAlignedRect())
                return
            self.update()
            return
        track_id = self._video_track_at(point)
        if track_id and point.x() < self.TRACK_HEADER_WIDTH:
            self.selected_track_header = ('video', track_id)
        video_rect = self._video_track_rect(track_id) if track_id else QRectF()
        candidate_rect = self._candidate_lane_rect()
        if (
            track_id
            and point.x() < 100
            and event.button() == Qt.MouseButton.LeftButton
            and len(self.project.video_tracks if self.project else []) > 1
        ):
            # 四十六轮：按住轨道头名称区上下拖=整轨换序（泳道与渲染层级
            # 一起对调）。图标区（108px 起）不占用，仍是原有点击行为。
            self._track_reorder_drag = {
                "track_id": track_id,
                "origin_y": event.position().y(),
                "target_track_id": "",
                "moved": False,
            }
            self.interaction_changed.emit(True)
            event.accept()
            return
        if track_id and video_rect.contains(point):
            sequence = sequence_of(self.project) if self.project else None
            self.selected_video_track_id = track_id
            self.video_track_action_requested.emit(track_id, "select")
            if point.x() < self.TRACK_HEADER_WIDTH:
                action = video_track_header_action_at(point.x(), point.y(), self._video_track_rect(track_id))
                if action == "more":
                    self.track_delete_requested.emit('video',track_id)
                elif action:
                    self.video_track_action_requested.emit(track_id, action)
                self.update()
                return
            click_ms = self._x_to_time(event.position().x())
            from ..timeline.studio_media_pool import primary_video_track_id

            primary_id = primary_video_track_id(self.project) if self.project else "V1"
            clip = self._video_clip_near(track_id, point.x())
            if self.tool_mode == 'selection':
                row = next(t for t in self.project.video_tracks if t.id == track_id)
                hit = self._media_edge_at(point)
                if hit:
                    clip = next(c for c in row.clips if c.id == hit[1])
            previous_selection = set(self.selected_segment_ids)
            previous_anchor = self.selected_segment_id
            self.selected_video_clip_id = clip.id if clip else ''
            self.selected_segment_id = ''
            self.selected_segment_ids.clear()
            self.selected_ids.clear()
            self.selected_id = ''
            self.selection_scope = SelectionScope.empty()
            self.selection_changed.emit(set())
            self.segment_selection_changed.emit(set())
            if clip is None:
                from ..timeline.studio_clip_edit import lane_gap, video_track_locked
                track = next(t for t in self.project.video_tracks if t.id == track_id)
                if video_track_locked(self.project, track):
                    self.selected_gap = None
                    self.edit_blocked.emit(f'{track_id} 轨道已锁定，请先解锁')
                    self.update()
                    return
                gap = lane_gap(self.project, track_id, click_ms)
                if self.tool_mode == 'selection':
                    self._begin_lane_gap(track_id, gap, point, event)
                self.update()
                return
            if self.tool_mode == 'selection':
                modifiers = event.modifiers()
                selected = {clip.id}
                if modifiers & Qt.KeyboardModifier.ControlModifier:
                    selected = previous_selection ^ {clip.id}
                elif modifiers & Qt.KeyboardModifier.ShiftModifier and previous_anchor:
                    ordered = [c.id for c in next(t for t in self.project.video_tracks if t.id == track_id).clips]
                    if previous_anchor in ordered:
                        a, b = sorted((ordered.index(previous_anchor), ordered.index(clip.id)))
                        selected = previous_selection | set(ordered[a:b+1])
                elif clip.id in previous_selection:
                    selected = previous_selection
                self.selected_segment_id = clip.id
                self.selected_segment_ids = selected
                self.segment_selected.emit(clip.id)
                self.segment_selection_changed.emit(selected)
                if clip.id not in selected:
                    self.selected_video_clip_id = ''
                    self.update()
                    return
            self.video_clip_selected.emit(track_id, clip.id)
            track = next(t for t in self.project.video_tracks if t.id == track_id)
            from ..timeline.studio_clip_edit import video_track_locked
            if video_track_locked(self.project, track):
                self.edit_blocked.emit(f'{track_id} 轨道已锁定，请先解锁')
                self.update()
                return
            if self.tool_mode == 'razor':
                self.video_clip_razor_requested.emit(track_id, clip.id, click_ms)
                self.update()
                return
            if self.tool_mode == 'selection':
                # Keep the native video drag (track changes, snapping and trim)
                # while exposing the same linked selection as a waveform click.
                picked = self._select_video_with_sound(clip, selected)
                self.selected_segment_ids = picked.video_ids
                self.selected_audio_clip_ids = picked.audio_ids
                self.selection_count_changed.emit(picked.count)
                if translated:
                    self.update()
                self._damage_selection_change(had_captions)
                self._present_media_selection()
                self._begin_video_drag(track_id, clip, event)
                self._clip_drag['local_selection'] = True
                return
            self.seek_requested.emit(self._bounded_time_ms(click_ms) / 1000.0)
            self.update(video_rect.toAlignedRect())
            return
        if candidate_rect is not None and candidate_rect.contains(point) and point.x() >= self.TRACK_HEADER_WIDTH:
            sequence = sequence_of(self.project) if self.project else None
            click_ms = self._x_to_time(event.position().x())
            if sequence is not None:
                for candidate in runtime_of(self.project).visible_candidates(click_ms, click_ms + 1):
                    mapped = source_to_timeline(sequence, candidate.source_in_ms)
                    mapped_end = source_to_timeline(sequence, max(candidate.source_in_ms + 1, candidate.source_out_ms - 1))
                    if mapped is None or mapped_end is None:
                        continue
                    if mapped.timeline_ms <= click_ms <= mapped_end.timeline_ms:
                        self.candidate_clicked.emit(candidate.id)
                        break
            self.update()
            return
        if point.x() < self.TRACK_HEADER_WIDTH:
            group_row = self._group_row_at(point)
            if group_row is not None:
                self._group_header_clicked(point, group_row[1])
                return
            speaker_rects, _translation, _waveform = self._track_layout()
            for speaker_id, rect in speaker_rects.items():
                if rect.contains(point):
                    self.selected_track_header = ('subtitle', speaker_id)
                    rows = self._speaker_rows()
                    if (event.button() == Qt.MouseButton.LeftButton and not action_at('subtitle', point.x(), point.y(), rect)
                            and speaker_id in rows and len(rows) > 1):
                        # 2026-11-20: hold the header and drag up or down = the track goes there.
                        # A click without moving only selects the header, as before.
                        self._speaker_reorder_drag = dict(speaker_id=speaker_id, origin_y=event.position().y(),
                                                          target_speaker_id='', moved=False)
                        self.interaction_changed.emit(True)
                        self.update()
                        event.accept()
                        return
                    if action_at('subtitle', point.x(), point.y(), rect) == 'visibility':
                        visibility = self.project.studio_state.get('subtitle_track_visibility', {})
                        self.subtitle_visibility_changed.emit(speaker_id, not visibility.get(speaker_id, True))
                    elif action_at('subtitle', point.x(), point.y(), rect) == 'lock':
                        from .unified_caption_lock import toggle
                        toggle(self, (speaker_id,), locked=speaker_id in self.locked_speakers)
                    elif action_at('subtitle', point.x(), point.y(), rect) == 'more':
                        self.track_delete_requested.emit('subtitle',speaker_id)
                    self.update()
                    return
        cue, mode = self._cue_at(point)
        if cue:
            self.selected_video_clip_id = ''
            self.selected_video_track_id = ''
            self.selected_segment_id = ""
            self.selected_segment_ids.clear()
            self.segment_selection_changed.emit(set())
            modifiers = event.modifiers()
            if modifiers & Qt.KeyboardModifier.ShiftModifier or modifiers & Qt.KeyboardModifier.ControlModifier:
                current = set(
                    self.selection_scope.materialize(
                        [item.id for item in self._cues_by_start]
                    )
                )
                if modifiers & Qt.KeyboardModifier.ControlModifier:
                    # Keep the selection for a duration drag; a stationary
                    # Ctrl click toggles it on release.
                    current.add(cue.id)
                else:
                    current.add(cue.id)
                self.selected_ids = current
            elif cue.id not in self.selected_ids:
                self.selected_ids = {cue.id}
            self.selected_id = cue.id
            self.selection_scope = SelectionScope.explicit(
                self.selected_ids, self.selected_id
            )
            lane = "translation" if mode == "translation" and len(self.selected_ids) == 1 else ""
            if lane != self.selected_lane:
                self.selected_lane = lane
                self.invalidate_ranges([(cue.start_ms, cue.end_ms)], {cue.id})
            drag_ids = set(self.selected_ids)
            self.explicit_subtitle_id = cue.id
            self.cue_selected.emit(cue.id)
            if modifiers == Qt.NoModifier and self.tool_mode == 'selection':
                self._click_navigation = (self.project, cue.id, 'original', QPointF(event.position()), False)
            if self.tool_mode == "razor" and mode != "translation":
                # Press commits what the hover shows; press-and-slide moves the
                # cut inside this subtitle track; release commits the split.
                target = self._razor_target_at(event.position().x(), cue.speaker_id) or cue
                if target.speaker_id in self.locked_speakers:
                    self.edit_blocked.emit(tr('轨道已锁定，请先解锁'))
                    self._razor_swallow_release = True
                    return
                self._start_razor_drag(target.id, event.position().x(), event.modifiers())
                return
            if self.tool_mode == "merge" and mode != "translation":
                # Click anchors this cue; slide left/right picks the merge
                # direction; a second click on another cue pairs with the
                # anchor. Never auto-merge with the pre-existing selection.
                self._merge_drag = {
                    "anchor_id": cue.id,
                    "prior_anchor_id": self._merge_anchor_id,
                    "origin_x": event.position().x(),
                    "direction": "",
                    "neighbor_id": "",
                }
                self._merge_anchor_id = cue.id
                self._merge_hover_id = ""
                self.interaction_changed.emit(True)
                self._refresh_merge_preview()
                return
            if mode != "translation" and cue.speaker_id not in self.locked_speakers:
                self._ctrl_duration_drag = bool(mode == 'move' and self.tool_mode == 'selection'
                                                and modifiers & Qt.ControlModifier)
                if self._ctrl_duration_drag:
                    mode = 'right'
                self._drag = (cue.id, mode, event.position().x(), cue.start_ms, cue.end_ms)
                self._drag_speaker_preview = cue.speaker_id
                self._drag_originals = {
                    key: CueInterval(item.start_ms, item.end_ms, item.speaker_id)
                    for key in drag_ids
                    if (item := self._timeline_cue_by_id.get(key)) is not None
                    and item.speaker_id not in self.locked_speakers
                }
                self._drag_origin_time = self._x_to_time(event.position().x())
                self._timing_preview = dict(self._drag_originals)
                self.selected_ids = drag_ids
                self.selection_scope = SelectionScope.explicit(drag_ids, cue.id)
                self.selection_changed.emit(drag_ids)
                self.timing_preview_metrics = []
                self.timing_edit_started.emit(dict(self._drag_originals))
                self.interaction_changed.emit(True)
        else:
            # Empty track starts a marquee candidate; a click without movement
            # still resolves to the familiar seek behavior on release.
            # Razor is the exception (2026-09-03 user feedback): pressing on
            # empty track space also starts a cut anchored to the nearest cue,
            # so releasing anywhere commits the cut under the cut line.
            self._merge_anchor_id = ""
            if (
                self.tool_mode == "razor"
                and point.x() >= self.TRACK_HEADER_WIDTH
                and self._track_viewport().contains(point)
            ):
                nearest = self._nearest_cue_for_razor(self._x_to_time(point.x()), self._speaker_at(point))
                if nearest is not None and nearest.speaker_id not in self.locked_speakers:
                    self._start_razor_drag(nearest.id, event.position().x(), event.modifiers())
                    self.update()
                    return
            self._marquee_origin = point
            self._marquee_base = self._selection_before_press
            self._marquee_modifiers = event.modifiers()
            self._marquee_candidates = self._selection_items()
            self._marquee_rect = QRectF(point, point)
            self.interaction_changed.emit(True)
        self.update()

    def contextMenuEvent(self, event) -> None:
        if (self.waveform_timing.enabled and self.waveform_timing.cue() is not None
                and event.modifiers() == Qt.KeyboardModifier.NoModifier
                and self.waveform_timing.waveform_at(event.pos()) is not None):
            event.accept()
            return
        if self._puppets_open and self.puppet_rows.menu(event):
            event.accept()
            return
        translation_track = self._track_layout()[1] if self.project else None
        if translation_track is not None and translation_track.contains(event.pos()) and self._track_viewport().contains(event.pos()):
            self.setFocus(Qt.FocusReason.MouseFocusReason)
            cue = self._resolve_translation_at(event.pos())
            candidates = self._translation_candidates_at(event.pos())
            if cue is None and len(candidates) > 1:
                from .studio_translation_edit import choose_cue
                cue = choose_cue(self, candidates)
            self.select_translation(cue.id if cue else "", extend=bool(cue and cue.id in self.translation_selected_ids))
            self.context_menu_requested.emit(cue.id if cue else "", event.globalPos(), "translation")
            return
        self.set_subtitle_layer("original")
        if event.pos().x() < self.TRACK_HEADER_WIDTH:
            self.setFocus(Qt.FocusReason.MouseFocusReason)
            kind, track_id = '', ''
            if self._audio_track_at(event.pos()):kind,track_id='audio',self._audio_track_at(event.pos())
            elif self._video_track_at(event.pos()):kind,track_id='video',self._video_track_at(event.pos())
            elif self._group_row_at(event.pos()) is not None:
                from ..recognition.speaker_roles import GROUP_KEY
                self.track_menu_requested.emit('subtitle',GROUP_KEY,event.globalPos())
                return
            else:
                for key,rect in self._track_layout()[0].items():
                    if rect.contains(event.pos()):kind,track_id='subtitle',key;break
            if track_id:
                self.selected_track_header=(kind,track_id)
                if kind=='video':self.video_track_menu_requested.emit(track_id,'',event.globalPos())
                else:self.track_menu_requested.emit(kind,track_id,event.globalPos())
                return
        audio_id = self._audio_track_at(event.pos())
        if audio_id:
            self.selected_audio_track_id = audio_id
            self._choose_sound_at(audio_id, self._x_to_time(event.pos().x()))
            self.track_menu_requested.emit('audio', audio_id, event.globalPos())
            return
        track_id = self._video_track_at(event.pos())
        if track_id:
            clip = (
                self._video_clip_near(track_id, event.pos().x(), ('trim_left', 'move', 'trim_right'))
                if event.pos().x() >= self.TRACK_HEADER_WIDTH
                else None
            )
            if clip is None and event.pos().x() >= self.TRACK_HEADER_WIDTH:
                from ..timeline.studio_clip_edit import lane_gap
                gap=lane_gap(self.project,track_id,self._x_to_time(event.pos().x()))
                self.selected_gap=(track_id,*gap) if gap else None
                self.update()
            self.video_track_menu_requested.emit(
                track_id,
                clip.id if clip is not None else "",
                event.globalPos(),
            )
            return
        cue, _mode = self._cue_at(event.pos())
        self.context_menu_requested.emit(cue.id if cue else "", event.globalPos(), "original")

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        if event.button() != Qt.MouseButton.LeftButton:
            return super().mouseDoubleClickEvent(event)
        if self.puppet_rows is not None and self.puppet_rows.press(event):
            event.accept()
            return
        point = event.position().toPoint()
        clicked = getattr(self, '_last_navigation_click', None)
        if (getattr(self, 'center_playhead_mode', False) and clicked is not None
                and clicked[0] is self.project
                and (event.position() - clicked[3]).manhattanLength() < QApplication.startDragDistance()
                and (perf_counter() - clicked[4]) * 1000 <= QApplication.doubleClickInterval()):
            cue = self._timeline_cue_by_id.get(clicked[1])
            if cue is not None:
                # The first click has scrolled the block out from under the
                # pointer. Qt's second click still belongs to that same object.
                self._select_and_locate_cue_start(cue, clicked[2])
                event.accept()
                return
        translation_track = self._track_layout()[1] if self.project else None
        if (translation_track is not None and translation_track.contains(point)
                and point.x() >= self.TRACK_HEADER_WIDTH and self._track_viewport().contains(point)):
            cue = self._resolve_translation_at(point, choose=True)
            if cue is not None:
                self._select_and_locate_cue_start(cue, "translation")
            event.accept()
            return
        # 分界线/控制区把手双击=恢复该类轨高默认（2026-09-19 P1）。
        boundary = self._track_resize_boundary_at(point)
        if boundary is not None:
            self._reset_track_height_kind(str(boundary[0]))
            event.accept()
            return
        track_id = self._video_track_at(point)
        if track_id and point.x() < 126:
            self.video_track_action_requested.emit(track_id, "rename")
            event.accept()
            return
        nest = self._video_clip_at(track_id, self._x_to_time(point.x())) if track_id else None
        from ..timeline.nested_sequences import host_id
        if nest is not None and host_id(self.project, nest):
            self.nested_sequence_requested.emit(track_id, nest.id)     # 2026-12-09: opens the nest
            event.accept()
            return
        if (nest is not None and self.tool_mode == 'selection' and event.button() == Qt.LeftButton
                and point.x() >= self.TRACK_HEADER_WIDTH):
            self.match_frame_requested.emit(nest.id, self._x_to_time(point.x()))
            event.accept()
            return
        cue, mode = self._cue_at(event.position().toPoint())
        if not cue:
            return super().mouseDoubleClickEvent(event)
        self._select_and_locate_cue_start(cue, mode)
        event.accept()

    def _select_and_locate_cue_start(self, cue: StudioCue, layer: str) -> None:
        self._last_navigation_click = None
        if layer == "translation":
            self.select_translation(cue.id)
        else:
            self.set_subtitle_layer("original")
            self.selected_id = cue.id
            self.cue_selected.emit(cue.id)
        self.cue_start_requested.emit(cue.id)
