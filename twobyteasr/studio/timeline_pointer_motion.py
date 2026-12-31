"""Timeline pointer move and release: hover feedback, live gestures and their commit or cancel.

Part of ``WaveformTimeline`` (see ``studio_timeline.py``).
"""

from __future__ import annotations

from .studio_track_header import CONTROL_LEFT, action_at
from ..diagnostics.playback_probe import measured
from time import perf_counter
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication, QToolTip, QWidget
from .studio_cue_table import _speaker_name
from .studio_video_track import video_track_header_action_at
from ..timeline.timeline_cue_gesture import CueInterval, preview_intervals
from ..i18n import bind_text, tr


class TimelinePointerMotionMixin:
    @measured('mouse_move')
    def mouseMoveEvent(self, event: QMouseEvent):
        # Hover asks about gain, transitions, edges and captions in the same
        # layout. Never reuse the result on another sample or a track edit.
        if self._track_resize_drag is not None or (
                event.buttons() and not self._scrub_drag and self._clip_drag is None):
            return self._move_pointer(event)
        self._pointer_geometry_cache = {}
        try:
            return self._move_pointer(event)
        finally:
            self._pointer_geometry_cache = None

    def _move_pointer(self, event: QMouseEvent):
        if (not event.buttons() and (self._drag or self._marquee_origin is not None or self._group_drag)):
            # A release outside the window need not deliver UngrabMouse.
            # Never consume a later hover as the final drag sample.
            self.cancel_selection_gesture(interrupted=True)
            event.accept()
            return
        if self.waveform_timing.move(event):
            event.accept()
            return
        from .timeline_track_gain import move, hit
        from .transition_length import move as move_length, side_at
        if move(self, event) or move_length(self, event):
            event.accept(); return
        gain_key = hit(self, event.position()) if event.buttons() == Qt.NoButton else ''
        transition = (self._transition_at(event.position().toPoint())
                      if self.tool_mode == 'selection' and event.buttons() == Qt.NoButton else None)
        if transition:
            gain_key = ''
        from .timeline_track_gain import aim
        aim(self, event.position())
        if gain_key:
            self.setCursor(Qt.SizeVerCursor)
            event.accept(); return
        if self.puppet_rows is not None and self.puppet_rows.move(event):
            event.accept(); return
        click = getattr(self, '_click_navigation', None)
        if click is not None and (event.position() - click[3]).manhattanLength() >= QApplication.startDragDistance():
            self._click_navigation = (*click[:4], True)
        if self._range_move(event.position(), event.modifiers()):
            event.accept()
            return
        if self._group_drag is not None and self._switch_to_track_drag(event.position()):
            self._update_clip_drag(event.position(), event.modifiers())
            event.accept()
            return
        if self._group_drag is not None:
            moving = self._group_drag['moved']
            self._move_clip_group(event.position(), event.modifiers())
            cursor = Qt.ForbiddenCursor if self._group_drag.get('refused') else Qt.ClosedHandCursor
            if self.cursor().shape() != cursor:
                self.setCursor(cursor)
            if moving:
                # The first move published the linked selection and rebuilt
                # the backing picture without it. Only the outline and snap
                # guide move until release, cancellation or a track change.
                QWidget.update(self)
            else:
                self.update()
            event.accept()
            return
        if self._track_resize_drag is not None:
            drag = self._track_resize_drag
            # Lanes stack downward from the ruler (M16): dragging a lane's
            # lower edge down makes it taller and the edge follows the
            # pointer (shared subtitle height moves every lane's edge).
            delta = (event.globalPosition().y() - drag["start_y"]) / max(1, int(drag.get("divisor", 1)))
            self.set_track_height(str(drag["kind"]), int(round(drag["start_height"] + delta)))
            event.accept()
            return
        # 分界线悬停光标（仅无其它拖拽/手势活动时接管光标）。
        target = (self._track_resize_target_at(event.position().toPoint())
                  if event.buttons() == Qt.MouseButton.NoButton else None)
        pointer_busy = (
            self._drag is not None
            or self._pan_drag
            or self._razor_drag is not None
            or self._merge_drag is not None
            or self._track_reorder_drag
            or self._clip_drag
            or self._segment_drag
            or self._marquee_origin is not None
        )
        if target or pointer_busy:
            transition = None
        key = transition['id'] if transition else ''
        if key != getattr(self, '_transition_hover', ''):
            self._transition_hover = key
            self._static_timeline_dirty = True
            self.update()
        if target is not None and not pointer_busy:
            # 2026-12-10: the edge owns the pointer here. Returning keeps the
            # cursor: the hover code below used to reset it to an arrow, so
            # the lanes never showed that the edge can be dragged.
            kind, key = target[0], target[1]
            if self._track_resize_hover_target != key:
                self._track_resize_hover_x = event.position().x()
                self._track_resize_hint = False
                self._rest_on_track_edge(key)
                QWidget.update(self)
            self._track_resize_hover = True
            self._track_resize_hover_kind = kind
            self._track_resize_hover_target = key
            if self._hover_header_action is not None:
                previous_hover, self._hover_header_action = self._hover_header_action, None
                self._update_header_hover(previous_hover, None)
            if self._resize_hover is not None or getattr(self, '_media_edge_hover', None) is not None:
                self._resize_hover = self._media_edge_hover = None
                QWidget.update(self)
            if self._razor_hover is not None:
                self._clear_razor_preview()
            if self._merge_hover_id:
                self._merge_hover_id = ""
                self._refresh_merge_preview()
            from .timeline_track_gain import aim
            aim(self, None)
            self._approach_resize_grips(event.position())
            self.setCursor(Qt.CursorShape.SizeVerCursor)
            self.setToolTip("")          # the label beside the edge says it; one hint is enough
            event.accept()
            return
        if getattr(self, "_track_resize_hover", False) or self._track_resize_hover_target:
            self._track_resize_hover = self._track_resize_hint = False
            self._track_resize_hover_kind = ""
            self._track_resize_hover_target = ""
            self.setToolTip("")
            self.unsetCursor()
            QWidget.update(self)
        self._approach_resize_grips(event.position() if not pointer_busy else None)
        if self._razor_drag is not None:
            drag = self._razor_drag
            if abs(event.position().x() - float(drag["origin_x"])) >= QApplication.startDragDistance():
                drag["moved"] = True
            drag["split_ms"] = self._x_to_time(event.position().x())
            drag["bypass_snap"] = bool(event.modifiers() & Qt.KeyboardModifier.AltModifier)
            # The cut line follows the pointer: sliding it over a different
            # cue of the same subtitle track retargets the cut (clamped when
            # over a gap). Another speaker's overlapping caption is never cut.
            over = self._razor_target_at(event.position().x(), str(drag.get("speaker_id", "")))
            if over is not None and over.id != str(drag["cue_id"]):
                drag["cue_id"] = over.id
            self._refresh_razor_preview()
            event.accept()
            return
        if self._merge_drag is not None:
            drag = self._merge_drag
            delta = event.position().x() - float(drag["origin_x"])
            if abs(delta) >= QApplication.startDragDistance():
                direction = -1 if delta < 0 else 1
                drag["direction"] = direction
                neighbor = self._merge_neighbor(str(drag["anchor_id"]), direction)
                drag["neighbor_id"] = neighbor.id if neighbor is not None else ""
            self._refresh_merge_preview()
            event.accept()
            return
        if self._speaker_reorder_drag:
            drag = self._speaker_reorder_drag
            if abs(event.position().y() - float(drag["origin_y"])) >= QApplication.startDragDistance():
                drag["moved"] = True
            if drag["moved"]:
                self.setCursor(Qt.CursorShape.ClosedHandCursor)
                target = self._speaker_at(event.position().toPoint())
                drag["target_speaker_id"] = target if target in self._speaker_rows() and target != drag["speaker_id"] else ''
            self.update()
            event.accept()
            return
        if self._track_reorder_drag:
            drag = self._track_reorder_drag
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            if abs(event.position().y() - float(drag["origin_y"])) >= QApplication.startDragDistance():
                drag["moved"] = True
            from .timeline_lane_target import reorder_target
            drag["target_track_id"] = reorder_target(self, drag, event.position().y())
            self.update()
            event.accept()
            return
        if self._segment_drag:
            drag = self._segment_drag
            if (
                abs(event.position().x() - float(drag["origin_x"])) >= QApplication.startDragDistance()
                or abs(event.position().y() - float(drag["origin_y"])) >= QApplication.startDragDistance()
            ):
                drag["moved"] = True
            target = self._video_track_at(event.position().toPoint())
            if not target:
                # 音频行映射回所属视频轨（与轨道换序手势同款语义）。
                audio_id = self._audio_track_at(event.position().toPoint())
                if audio_id and self.project:
                    groups = {
                        group.audio_track_id: group.video_track_id
                        for group in (getattr(self.project, "av_track_groups", None) or [])
                    }
                    target = groups.get(audio_id, "")
            from ..timeline.studio_media_pool import primary_video_track_id

            primary_id = primary_video_track_id(self.project) if self.project else ""
            if target and target != primary_id:
                drag["target_track_id"] = target
            else:
                # 拖回主轨/拖出泳道 = 取消（主轨内水平移动不在本轮语义内）。
                drag["target_track_id"] = ""
            self.update()
            event.accept()
            return
        if self._clip_drag:
            self._update_clip_drag(event.position(), event.modifiers())
            event.accept()
            return
        if self._scrub_drag:
            if not event.buttons() & Qt.MouseButton.LeftButton:
                # Mouse-up may have happened outside the application. Keep
                # the last dragged time, not this unrelated hover position.
                self.finish_scrub()
                event.accept()
                return
            point = event.position().toPoint()
            if point.x() >= self.TRACK_HEADER_WIDTH:
                from .shot_overlay import scrub_time
                milliseconds = scrub_time(self, point.x(), event.modifiers())
                self._paint_playhead_at(milliseconds)
                self._pointer_geometry_cache = None
                self.seek_requested.emit(milliseconds / 1000.0)
            event.accept()
            return
        if self._pan_drag:
            origin_x, origin_start = self._pan_drag
            if abs(event.position().x() - origin_x) < QApplication.startDragDistance():
                return
            self._pan_drag_moved = True
            self.hold_manual_view()
            content_width = max(1, self._content_right() - self.TRACK_HEADER_WIDTH)
            delta_ms = round((event.position().x() - origin_x) * self.visible_duration_ms / content_width)
            self.set_visible_window(origin_start - delta_ms, self.visible_duration_ms)
            return
        if self._marquee_origin is not None and not self._drag:
            current = event.position().toPoint()
            previous = self._marquee_rect
            self._marquee_rect = QRectF(self._marquee_origin, current).normalized()
            selection = self._selection_at_rect(self._marquee_rect)
            if (previous is None or not self._unified_selection or self.selected_gap is not None
                    or self.selected_track_header is not None or self.clip_selection() != selection):
                self._preview_marquee(selection)
            else:
                # Only the translucent box changed. Painting the union clears
                # its old edge, including the antialiased outline at high DPI.
                damage = previous.united(self._marquee_rect).toAlignedRect().adjusted(-3, -3, 3, 3)
                QWidget.update(self, damage)
            return
        if not self._drag:
            point = event.position().toPoint()
            if transition:
                self._media_edge_hover = None
                end = side_at(self, transition, event.position())
                self.setCursor(Qt.SizeHorCursor if end else Qt.PointingHandCursor)
                self.setToolTip(tr('拖动，改过渡的长短') if end else tr('选择转场'))
                return
            range_handle = self._update_range_hover(point)
            if range_handle is not None:
                self._clear_razor_preview()
                from ..projects.project_range import clock_text
                self.setCursor(Qt.SizeHorCursor)
                self.setToolTip(('I · ' + tr('入点') if range_handle == 0 else 'O · ' + tr('出点'))
                                + ' ' + clock_text(self._range_display_points()[range_handle]))
                return
            if self.tool_mode == "razor":
                self._update_razor_hover(event.position(), event.modifiers())
            elif self.tool_mode == "merge":
                self._update_merge_hover(point)
            media_edge = self._update_media_edge(point)
            if media_edge:
                self.setCursor(Qt.SizeHorCursor)
                self.setToolTip(tr('修剪片段起点') if media_edge[2] == 'trim_left' else tr('修剪片段终点'))
                return
            cue, mode = self._cue_at(point)
            resize_hover = ((cue.id, mode) if cue and mode in {"left", "right"}
                            and cue.speaker_id not in self.locked_speakers and self.tool_mode == "selection" else None)
            if self._resize_hover != resize_hover:
                self._resize_hover = resize_hover
                QWidget.update(self)
            if resize_hover:
                self.setCursor(Qt.CursorShape.SizeHorCursor)
                (bind_text(self, '调整字幕起点', property='toolTip') if mode == 'left' else bind_text(self, '调整字幕终点', property='toolTip'))
                return
            if point.y() < self.RULER_HEIGHT and point.x() >= self.TRACK_HEADER_WIDTH:
                self.setCursor(Qt.CursorShape.OpenHandCursor)
            else:
                self.setCursor(
                    Qt.CursorShape.CrossCursor
                    if self.tool_mode == "razor"
                    else Qt.CursorShape.ArrowCursor
                )
            hovered = None
            if point.x() < self.TRACK_HEADER_WIDTH:
                audio_track_id = self._audio_track_at(point)
                audio_action = self._audio_header_action_at(point.x(), point.y(), self._audio_track_rects()[audio_track_id]) if audio_track_id else ""
                if audio_track_id and not audio_action and self._stream_toggle_rect(
                        audio_track_id, self._audio_track_rects()[audio_track_id]).contains(point):
                    video_id = next((g.video_track_id for g in self.project.av_track_groups
                                     if g.audio_track_id == audio_track_id and g.video_track_id), '')
                    hovered = (f"audio:{audio_track_id}", 'streams')
                    self.setCursor(Qt.CursorShape.PointingHandCursor)
                    count = len(self._stream_lanes(video_id))
                    (bind_text(self, '展开这个素材的另外 {count} 条音轨', count=count, property='toolTip')
                     if self.stream_lanes_collapsed(video_id) else
                     bind_text(self, '收起这个素材的另外 {count} 条音轨', count=count, property='toolTip'))
                if audio_track_id and audio_action:
                    from ..timeline.studio_track_delete import delete_label
                    hovered = (f"audio:{audio_track_id}", audio_action)
                    self.setCursor(Qt.CursorShape.PointingHandCursor)
                    if audio_action == 'locked':
                        from ..timeline.studio_track_gain import lock_words
                        words, values = lock_words(self.project, audio_track_id)
                        bind_text(self, words, property='toolTip', **values)
                    else:
                        bind_text(self, {'muted': '静音或恢复此音轨', 'solo': 'Solo / 独听（可多选；Mute优先；全关恢复混音）', 'delete': delete_label(self.project, 'audio', audio_track_id) + '（可撤销，不删除文件）'}[audio_action], property='toolTip')
                track_id = self._video_track_at(point)
                action = video_track_header_action_at(point.x(), point.y(), self._video_track_rect(track_id)) if track_id else ""
                if hovered is None and track_id and action:
                    from ..timeline.studio_track_delete import delete_label
                    hovered = (f"video:{track_id}", action)
                    self.setCursor(Qt.CursorShape.PointingHandCursor)
                    tooltips = {
                        "enabled": "启用或停用视频轨",
                        "locked": "锁定或解锁视频轨",
                        "more": delete_label(self.project, 'video', track_id)+'（可撤销，不删除文件）',
                    }
                    self.setToolTip(tooltips[action])
                if (
                    hovered is None
                    and track_id
                    and point.x() < 100
                    and len(self.project.video_tracks if self.project else []) > 1
                ):
                    # 四十八轮（agy）：轨道头名称区（⠿ 抓手区）可按住上下拖=
                    # 整轨换序。OpenHand 光标 + tooltip 是可拖拽的显式暗示。
                    self.setCursor(Qt.CursorShape.OpenHandCursor)
                    bind_text(self, '按住上下拖动调整轨道层级（上层画面覆盖下层）；拖片段到另一条轨也能交换', property='toolTip')
                speaker_rects, _translation, _waveform = self._track_layout()
                group_row = self._group_row_at(point) if hovered is None else None
                if group_row is not None:
                    from ..recognition.speaker_roles import GROUP_KEY
                    action = action_at('subtitle', point.x(), point.y(), group_row[1])
                    if action:
                        hovered = (GROUP_KEY, action)
                        bind_text(self, {'visibility': '显示或隐藏全部次要角色',
                                         'lock': '锁定或解锁全部次要角色',
                                         'more': '展开或收起次要角色'}[action], property='toolTip')
                    speaker_rects = {}
                for speaker_id, rect in speaker_rects.items() if hovered is None else ():
                    if not rect.contains(point):
                        continue
                    if action_at('subtitle', point.x(), point.y(), rect) == 'visibility':
                        hovered = (speaker_id, "visibility")
                        bind_text(self, '显示或隐藏该说话人轨道', property='toolTip')
                    elif action_at('subtitle', point.x(), point.y(), rect) == 'lock':
                        hovered = (speaker_id, "lock")
                        bind_text(self, '锁定或解锁该说话人轨道', property='toolTip')
                    elif action_at('subtitle', point.x(), point.y(), rect) == 'more':
                        hovered = (speaker_id, "more")
                        bind_text(self, '删除字幕轨道（可撤销，不删除文件）', property='toolTip')
                    break
            if hovered != self._hover_header_action:
                previous_hover = self._hover_header_action
                self._hover_header_action = hovered
                if hovered is None:
                    self.setToolTip("")
                    QToolTip.hideText()
                self._update_header_hover(previous_hover, hovered)
            if hovered is None and point.x() < CONTROL_LEFT:
                if track_id:
                    track = next(t for t in self.project.video_tracks if t.id == track_id)
                    bind_text(self, '{value0} · 按住上下拖动调整轨道层级', property='toolTip', value0=track.name)
                elif audio_track_id:
                    track = next(t for t in self.project.audio_tracks if t.id == audio_track_id)
                    tip = self.audio_lane_tooltip(audio_track_id)
                    if tip:
                        # A stream of a multi-track source: say which one.
                        self.setToolTip(tip)
                    else:
                        bind_text(self, '{value0} · {audio_track_id} 波形', property='toolTip', value0=track.name, audio_track_id=audio_track_id)
                elif self._group_row_at(point) is not None:
                    names = '、'.join(_speaker_name(self.project, key) for key in self._group_members)
                    bind_text(self, '次要角色：{names}（点击展开或收起；右键可整理或调整角色）',
                              property='toolTip', names=names)
                else:
                    speaker_id = self._speaker_at(point)
                    if speaker_id and len(self._speaker_rows()) > 1:
                        bind_text(self, '{value0} · 按住上下拖动调整轨道顺序', property='toolTip',
                                  value0=_speaker_name(self.project, speaker_id))
                    elif speaker_id:
                        self.setToolTip(_speaker_name(self.project, speaker_id))
            return
        # A non-restarted next-frame callback consumes only the newest input.
        self._pending_timing_pointer = (QPointF(event.position()), perf_counter())
        self._snap_bypass = self._snap_alt_held or bool(event.modifiers() & Qt.KeyboardModifier.AltModifier)
        if not self._timing_frame_timer.isActive():
            self._timing_frame_timer.start()

    def _flush_timing_preview(self) -> None:
        if not self._drag or self._pending_timing_pointer is None:
            return
        point, received = self._pending_timing_pointer
        self._last_timing_pointer_x = point.x()
        self._pending_timing_pointer = None
        started = perf_counter()
        cue_id, mode, _origin_x, start_ms, end_ms = self._drag
        if mode == 'roll':
            left_id, right_id = self._roll_pair
            left, right = self._drag_originals[left_id], self._drag_originals[right_id]
            boundary = self._roll_boundary + self._x_to_time(point.x())-self._drag_origin_time
            boundary = max(left.start_ms+50, min(right.end_ms-50, boundary))
            self._timing_preview = {left_id:CueInterval(left.start_ms,boundary,left.speaker_id),
                                   right_id:CueInterval(boundary,right.end_ms,right.speaker_id)}
            self._drag_preview = (left.start_ms,boundary)
            self._snap_target = dict(time=boundary,label=f'接缝 {boundary} ms · 左 {boundary-left.start_ms} ms · 右 {right.end_ms-boundary} ms',cue_id='',edge='')
            self.setToolTip(self._snap_target['label'])
            self._visible_cue_window_key = None
            self.timing_preview_changed.emit(dict(self._timing_preview))
            QWidget.update(self)
            return
        target_speaker = self._speaker_at(point.toPoint())
        if target_speaker and target_speaker not in self.locked_speakers:
            self._drag_speaker_preview = target_speaker
        self.setCursor(Qt.CursorShape.SizeHorCursor if mode in {"left", "right"} else Qt.CursorShape.ClosedHandCursor)
        delta = self._x_to_time(point.x()) - self._drag_origin_time
        edge = end_ms if mode == "right" else start_ms
        delta = self._snap_time(edge + delta, cue_id) - edge
        self._timing_preview = preview_intervals(self._drag_originals, cue_id, mode, delta,
                                                target_speaker=self._drag_speaker_preview,
                                                speaker_rows=self._speaker_rows(), locked_speakers=self.locked_speakers)
        anchor = self._timing_preview[cue_id]
        if self._snap_target and (anchor.end_ms if mode == "right" else anchor.start_ms) != self._snap_target["time"]:
            self._snap_target = None
        start, end = anchor.start_ms, anchor.end_ms
        self._drag_preview = (start, end)
        self._visible_cue_window_key = None
        self.timing_preview_changed.emit(dict(self._timing_preview))
        self.timing_preview_metrics.append({'input_to_flush_ms': (started-received)*1000,
                                            'flush_ms': (perf_counter()-started)*1000})
        self._timing_paint_input = (received, self.timing_preview_metrics[-1])
        QWidget.update(self)

    def rehearse_timing(self, values) -> None:
        """Show captions at other times without changing them, while a timing window is open; None: as they are."""
        if self._drag or self.waveform_timing.gesture or not (values or self._rehearsing):
            return
        self._rehearsing = bool(values)
        self._timing_preview = dict(values or {})
        self._visible_cue_window_key = None
        if values:
            QWidget.update(self)
        else:
            self.update()

    def _where(self, cue_ids, clip_ids=()) -> dict:
        """The places of these captions and clips now. A key pressed during a drag can cut, move or delete what is held:
        the release then has nothing to move any more, and what it was told at the press is no longer true."""
        rows = self._timeline_cue_by_id
        found = {key: (row.start_ms, row.end_ms) for key in cue_ids if (row := rows.get(key)) is not None}
        if clip_ids and self.project:
            found.update((clip.id, (clip.timeline_in_ms, clip.timeline_out_ms))
                         for tracks in (self.project.video_tracks, self.project.audio_tracks)
                         for track in tracks for clip in track.clips if clip.id in clip_ids)
        return found

    def cancel_timing_edit(self) -> bool:
        if not self._drag:
            return False
        self._click_navigation = None
        self._clear_timing_edit()
        self.timing_edit_finished.emit(False)
        self.interaction_changed.emit(False)
        return True

    def _clear_timing_edit(self) -> None:
        self._timing_frame_timer.stop()
        self._pending_timing_pointer = None
        self._timing_paint_input = None
        self._drag = None
        self._seam_candidate = None
        self._roll_pair = None
        if hasattr(self, '_last_timing_pointer_x'):
            del self._last_timing_pointer_x
        self._drag_preview = None
        self._drag_speaker_preview = ""
        self._drag_originals = {}
        self._ctrl_duration_drag = False
        self._timing_preview = {}
        self._snap_target = None
        self._resize_hover = None
        self._snap_bypass = False
        self._snap_alt_held = False
        self.setToolTip("")
        self._visible_cue_window_key = None
        self.setCursor(Qt.CursorShape.ArrowCursor)
        self.update()

    def cancel_selection_gesture(self, *, interrupted=False, replacing=False) -> bool:
        """End a pointer draft once, without turning a delayed release into an edit.

        Focus changes must leave idle keyframe selections and merge anchors
        alone. The ruler owns a separate deferred seek on deactivation.
        """
        self._click_navigation = None
        if self.cancel_timing_edit() or self.waveform_timing.cancel() or self._range_release(cancel=True):
            return True
        from .timeline_track_gain import finish
        from .transition_length import finish as finish_length
        if finish(self, cancel=True) or finish_length(self, cancel=True): return True
        if (self.puppet_rows is not None and (not interrupted or self.puppet_rows.drag is not None)
                and self.puppet_rows.cancel()):
            return True
        if not interrupted and self.finish_scrub():
            return True
        if (self._clip_drag or self._segment_drag or self._track_reorder_drag
                or self._speaker_reorder_drag or self._pan_drag or self._track_resize_drag):
            self._clip_scroll_timer.stop()
            self._clip_drag = self._segment_drag = self._track_reorder_drag = None
            resize = self._track_resize_drag
            self._speaker_reorder_drag = self._pan_drag = self._track_resize_drag = None
            self._pan_drag_moved = self._snap_bypass = False
            self._snap_target = None
            self.setToolTip("")
            self.unsetCursor()
            self.interaction_changed.emit(False)
            if resize:
                kind = resize['kind']
                if resize.get('prior_override') is None:
                    self._reset_track_height_kind(kind)
                else:
                    self.set_track_height(kind, resize['prior_override'])
            else:
                self._sync_scrollbars()
            self.update()
            return True
        if self._razor_drag is not None:
            # Esc during a pressed cut: nothing is written; the release that
            # follows is swallowed. (The page routes Esc here first.)
            self._razor_swallow_release = True
            self.interaction_changed.emit(False)
            self._clear_razor_preview()
            return True
        if not interrupted and self._razor_hover is not None:
            self._clear_razor_preview()  # hover only: Esc keeps its usual meaning
        if self._merge_drag is not None or (self._merge_anchor_id and (not interrupted or replacing)):
            # Esc drops the pending merge (and its anchor); nothing is written.
            if self._merge_drag is not None:
                self._merge_swallow_release = True
                self.interaction_changed.emit(False)
            self._merge_drag = None
            self._merge_anchor_id = ""
            self._merge_hover_id = ""
            self._refresh_merge_preview()
            return True
        if self._group_drag is None and self._marquee_origin is None:
            return False
        self._group_drag = self._snap_target = None
        base = self._marquee_base if self._marquee_origin is not None else None
        self._marquee_base = self._marquee_origin = self._marquee_rect = None
        self._marquee_candidates = []
        if base is not None and not replacing:
            self._publish_clip_selection(base)
        self.interaction_changed.emit(False)
        self.setCursor(self._forward_cursor if self.tool_mode=='track_forward' else Qt.ArrowCursor)
        self.update()
        return True

    def leaveEvent(self, event) -> None:
        if getattr(self, '_transition_hover', ''):
            self._transition_hover = ''
            self._static_timeline_dirty = True
            self.update()
        self._clear_media_razor()
        self._media_edge_hover = None
        from .timeline_track_gain import aim
        aim(self, None)
        if self._razor_drag is None and self._razor_hover is not None:
            self._clear_razor_preview()
        if self._merge_drag is None and self._merge_hover_id:
            self._merge_hover_id = ""
            self._refresh_merge_preview()
        self._resize_hover = None
        self._track_resize_hover = self._track_resize_hint = False
        self._track_resize_hover_kind = ""
        self._track_resize_hover_target = ""
        self._approach_resize_grips(None)
        QWidget.update(self)
        previous_hover = self._hover_header_action
        self._hover_header_action = None
        self.setToolTip("")
        QToolTip.hideText()
        self._update_header_hover(previous_hover, None)
        super().leaveEvent(event)

    @measured('mouse_release')
    def mouseReleaseEvent(self, event: QMouseEvent):
        if self.waveform_timing.release(event):
            event.accept()
            return
        from .timeline_track_gain import finish
        from .transition_length import finish as finish_length
        if event.button() == Qt.LeftButton and (finish(self) or finish_length(self)):
            event.accept(); return
        if self.puppet_rows is not None and self.puppet_rows.release(event):
            event.accept(); return
        click, self._click_navigation = getattr(self, '_click_navigation', None), None
        changed = bool(self._drag and any(value != self._drag_originals[key]
                       for key, value in self._timing_preview.items()))
        self._release_pointer(event)
        if (click is not None and event.button() == Qt.LeftButton
                and not click[4] and not changed and click[0] is self.project
                and (event.position() - click[3]).manhattanLength() < QApplication.startDragDistance()
                and click[1] == self.selected_id and click[2] == self.active_subtitle_layer
                and not self._pointer_owns_view()):
            self._last_navigation_click = (*click[:4], perf_counter())
            self.cue_navigation_requested.emit(click[1])

    def _move_clip_group(self, point, modifiers):
        from ..timeline.studio_snap_policy import SAME_LANE_PX
        drag = self._group_drag
        moved = (point - drag['origin']).manhattanLength() >= QApplication.startDragDistance()
        if moved and not drag['moved']:
            from ..timeline.studio_selection import expand_linked_selection
            selection = expand_linked_selection(self.project, drag['selection'])
            drag['selection'] = selection
            self._publish_clip_selection(selection)
        drag['moved'] = moved or drag['moved']
        drag['delta'] = max(-drag['minimum'], self._x_to_time(point.x()) - drag['origin_ms'])
        held, self._snap_target = self._snap_target, None
        if drag['moved']:
            drag['speakers'] = self._group_speaker_shift(drag, point.toPoint())
            if self.snap_enabled and not self._snap_bypass and not modifiers & Qt.AltModifier:
                from .shot_overlay import near
                from ..timeline.studio_group_snap import snap_group_delta
                threshold = SAME_LANE_PX * self.visible_duration_ms / max(1, self._content_right() - self.TRACK_HEADER_WIDTH)
                drag['delta'], self._snap_target = snap_group_delta(self.project, drag['selection'], drag['delta'],
                    playhead=self.playhead_ms, threshold=threshold, held=held, cue_destinations=drag['speakers'],
                    extra_targets=lambda value, radius: near(self, value, radius))

    def _release_pointer(self, event: QMouseEvent):
        if event.button() == Qt.LeftButton and self._range_release():
            event.accept()
            return
        if event.button()==Qt.LeftButton and self._group_drag is not None:
            if self._group_drag['moved']:
                self._move_clip_group(event.position(), event.modifiers())
            drag,self._group_drag=self._group_drag,None
            selection = drag['selection']
            if drag['moved'] and drag['where'] != self._where(selection.cue_ids, selection.video_ids | selection.audio_ids):
                drag['delta'], drag['speakers'] = 0, {}
            self._snap_target=None
            self.interaction_changed.emit(False)
            self.set_tool_mode(self.tool_mode)
            self.setCursor(self._forward_cursor if self.tool_mode=='track_forward' else Qt.ArrowCursor)
            speakers = drag.get('speakers') or {}
            if drag['moved'] and drag.get('refused'):
                self.edit_blocked.emit(drag['refused'])
            elif drag['moved'] and speakers and drag.get('copy'):
                drag['selection'].copy_speakers = dict(speakers)
                self.group_copy_committed.emit(drag['selection'], drag['delta'])
            elif drag['moved'] and speakers and self.project:
                # Lines moved to other tracks (and maybe in time): one undoable interval edit.
                delta = int(drag['delta'])
                values = {}
                for key in drag['selection'].cue_ids:
                    cue = self._timeline_cue_by_id.get(key)
                    if cue is None or cue.speaker_id in self.locked_speakers:
                        continue
                    values[key] = CueInterval(cue.start_ms + delta, cue.end_ms + delta, speakers.get(key, cue.speaker_id))
                if values:
                    self.timing_edit_committed.emit(values)
            elif drag['moved'] and drag['delta']:
                signal = self.group_copy_committed if drag.get('copy') else self.group_move_committed
                signal.emit(drag['selection'],drag['delta'])
            elif not drag['moved'] and drag.get('alone') is not None and self.project:
                from ..timeline.studio_selection import expand_linked_selection
                self._publish_clip_selection(expand_linked_selection(self.project, drag['alone']))
            self.update()
            event.accept()
            return
        if event.button() == Qt.MouseButton.LeftButton and self._track_resize_drag is not None:
            self._track_resize_drag = None
            self.interaction_changed.emit(False)
            # The pointer is still on the edge: keep its cursor and highlight
            # until it moves away (the next move decides).
            self.update()
            event.accept()
            return
        if event.button() == Qt.MouseButton.LeftButton and self._scrub_drag:
            from .shot_overlay import scrub_time
            self._paint_playhead_at(scrub_time(self, max(self.TRACK_HEADER_WIDTH, event.position().x()), event.modifiers()))
            self.finish_scrub()
            self.setCursor(Qt.CursorShape.OpenHandCursor)
            event.accept()
            return
        if event.button() == Qt.MouseButton.LeftButton and self._razor_drag is not None:
            # Commit exactly what the screen shows. Re-deriving the split from
            # raw coordinates here (snap -> resolve again) allowed a few ms of
            # drift on the second pass, which lands one character off whenever
            # it crosses a rounding boundary — the user sees the preview card
            # text but gets a different cut. The preview IS the commit source.
            preview_state = self._razor_preview()
            self._clear_razor_preview()
            self.interaction_changed.emit(False)
            if preview_state is not None:
                preview, cue = preview_state
                # The controller re-resolves and refuses if it differs.
                self.razor_committed_preview = (cue.id, preview)
                self.razor_split_requested.emit(cue.id, int(preview.split_ms))
                self.razor_committed_preview = None
            event.accept()
            return
        if event.button() == Qt.MouseButton.LeftButton and self._razor_swallow_release:
            self._razor_swallow_release = False
            event.accept()
            return
        if event.button() == Qt.MouseButton.LeftButton and self._merge_drag is not None:
            drag = self._merge_drag
            self._merge_drag = None
            self.interaction_changed.emit(False)
            if drag["direction"] and drag["neighbor_id"]:
                self.merge_pair_requested.emit(str(drag["anchor_id"]), str(drag["neighbor_id"]))
                self._merge_anchor_id = ""
            else:
                prior = str(drag.get("prior_anchor_id") or "")
                current = str(drag["anchor_id"])
                if prior and prior != current:
                    # Two-click pairing: the previous anchor merges with the
                    # cue that was just clicked.
                    self.merge_pair_requested.emit(prior, current)
                    self._merge_anchor_id = ""
                elif prior:
                    # Clicking the anchored cue again releases the anchor.
                    self._merge_anchor_id = ""
                # else: this click becomes the new anchor; keep it highlighted
                # so the next click pairs with it.
            self._merge_hover_id = ""
            self._refresh_merge_preview()
            self.update()
            event.accept()
            return
        if event.button() == Qt.MouseButton.LeftButton and self._merge_swallow_release:
            self._merge_swallow_release = False
            event.accept()
            return
        if self._speaker_reorder_drag:
            drag = self._speaker_reorder_drag
            self._speaker_reorder_drag = None
            self.interaction_changed.emit(False)
            self.unsetCursor()
            if drag.get("moved") and drag.get("target_speaker_id"):
                self.speaker_track_reorder_requested.emit(str(drag["speaker_id"]), str(drag["target_speaker_id"]))
            self.update()
            event.accept()
            return
        if self._track_reorder_drag:
            drag = self._track_reorder_drag
            self._track_reorder_drag = None
            self.interaction_changed.emit(False)
            if drag.get("moved") and drag.get("target_track_id"):
                self.video_track_reorder_requested.emit(
                    str(drag["track_id"]), str(drag["target_track_id"])
                )
            self.update()
            event.accept()
            return
        if self._segment_drag:
            drag = self._segment_drag
            self._segment_drag = None
            self.interaction_changed.emit(False)
            self._clip_scroll_timer.stop()
            self.setToolTip("")
            self.unsetCursor()
            if drag.get('moved') and drag.get('invalid'):
                self.edit_blocked.emit(str(drag['invalid']))
            elif not drag.get("moved"):
                self.seek_requested.emit(
                    self._bounded_time_ms(self._x_to_time(event.position().x())) / 1000.0
                )
            elif drag.get("target_track_id"):
                self.video_segment_lift_requested.emit(
                    str(drag["segment_id"]), str(drag["target_track_id"])
                )
            self.update()
            event.accept()
            return
        if self._clip_drag:
            from ..timeline.studio_media_pool import primary_video_track_id
            drag = self._clip_drag
            if drag.get('moved') and (drag['pointer'] != event.position()
                    or bool(drag['modifiers'] & Qt.AltModifier) != bool(event.modifiers() & Qt.AltModifier)):
                self._update_clip_drag(event.position(), event.modifiers())
            self.hold_manual_view()
            self._clip_drag = None
            self._snap_target = None
            self._snap_bypass = False
            self.interaction_changed.emit(False)
            self._clip_scroll_timer.stop()
            self.setToolTip("")
            self.unsetCursor()
            if drag.get('moved') and drag.get('invalid'):
                self.edit_blocked.emit(str(drag['invalid']))
            elif not drag.get("moved"):
                self.seek_requested.emit(
                    self._bounded_time_ms(self._x_to_time(event.position().x())) / 1000.0
                )
            elif self._where((), {drag['clip_id']}) != {drag['clip_id']: (drag['origin_in'], drag['origin_out'])}:
                pass                                        # cut, moved or deleted while it was held
            elif (str(drag.get('mode')) != 'move' and 'preview_in' in drag
                  and (drag['preview_in'],drag['preview_out']) == (drag['origin_in'],drag['origin_out'])):
                if drag.get('limit'):
                    self.edit_blocked.emit(drag['limit'])
            elif str(drag["mode"]) == "move":
                source_track = str(drag["track_id"])
                if drag.get('new_track_index') is not None:
                    self.video_clip_reassign_committed.emit(
                        source_track, f"new:{int(drag['new_track_index'])}", str(drag["clip_id"]), int(drag["preview_in"])
                    )
                elif str(drag.get("target_track_id") or "") and str(drag["target_track_id"]) != source_track:
                    self.video_clip_reassign_committed.emit(
                        source_track, str(drag["target_track_id"]), str(drag["clip_id"]), int(drag["preview_in"])
                    )
                else:
                    self.video_clip_move_committed.emit(
                        source_track, str(drag["clip_id"]), int(drag["preview_in"])
                    )
            else:
                (self.audio_clip_trim_committed if drag.get('sound') else self.video_clip_trim_committed).emit(
                    str(drag["track_id"]),
                    str(drag["clip_id"]),
                    int(drag["preview_in"]),
                    int(drag["preview_out"]),
                )
            self.set_visible_window(self.visible_start_ms, self.visible_duration_ms)
            if not drag.get('local_selection'):
                self.update()
            event.accept()
            return
        if self._pan_drag and event.button() in {
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.MiddleButton,
        }:
            origin_x, _origin_start = self._pan_drag
            was_dragged = self._pan_drag_moved or abs(event.position().x() - origin_x) >= QApplication.startDragDistance()
            self._pan_drag = None
            self._pan_drag_moved = False
            self.interaction_changed.emit(False)
            point = event.position().toPoint()
            if (
                event.button() == Qt.MouseButton.LeftButton
                and not was_dragged
                and point.y() < self.RULER_HEIGHT
                and point.x() >= self.TRACK_HEADER_WIDTH
            ):
                milliseconds = self._bounded_time_ms(self._x_to_time(event.position().x()))
                self.playhead_ms = milliseconds
                self.seek_requested.emit(milliseconds / 1000.0)
                self.update()
            self.setCursor(
                Qt.CursorShape.OpenHandCursor
                if point.y() < self.RULER_HEIGHT and point.x() >= self.TRACK_HEADER_WIDTH
                else Qt.CursorShape.ArrowCursor
            )
            event.accept()
            return
        if event.button() == Qt.MouseButton.LeftButton and self._marquee_origin is not None:
            origin = self._marquee_origin
            rect = self._marquee_rect.normalized() if self._marquee_rect is not None else QRectF(origin, origin)
            self._marquee_origin = None
            self._marquee_rect = None
            self.interaction_changed.emit(False)
            moved = rect.width() >= QApplication.startDragDistance() or rect.height() >= QApplication.startDragDistance()
            if not moved and self.selected_gap is not None:
                # Selecting a media hole must not become a cue-selection/seek
                # callback that immediately clears the just-selected hole.
                self.set_selected('')
            elif not moved:
                milliseconds = self._bounded_time_ms(self._x_to_time(event.position().x()))
                self.playhead_ms = milliseconds
                self.seek_requested.emit(milliseconds / 1000.0)
                self.set_selected('')
                self.selection_changed.emit(set())
            elif self.project:
                self._publish_clip_selection(self._selection_at_rect(rect))
            self._marquee_base=None
            self._marquee_candidates=[]
            self.update()
            event.accept()
            return
        if event.button() != Qt.MouseButton.LeftButton or not self._drag:
            return
        self._flush_timing_preview()
        changes = {key: value for key, value in self._timing_preview.items()
                   if value != self._drag_originals[key]}
        if self._where(self._drag_originals) != {key: (row.start_ms, row.end_ms) for key, row in self._drag_originals.items()}:
            changes = {}
        ctrl_click_id = self._drag[0] if self._ctrl_duration_drag and not changes else ''
        self._clear_timing_edit()
        if changes:
            self.timing_edit_committed.emit(changes)
        self.timing_edit_finished.emit(bool(changes))
        self.interaction_changed.emit(False)
        if ctrl_click_id:
            selection = self._selection_before_press
            if ctrl_click_id in selection.cue_ids:
                selection.cue_ids.remove(ctrl_click_id)
            else:
                selection.cue_ids.add(ctrl_click_id)
            self._publish_clip_selection(selection)
