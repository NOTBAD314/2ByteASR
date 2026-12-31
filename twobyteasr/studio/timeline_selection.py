"""Timeline selection: selected cues and clips, the secondary group and their feedback.

Part of ``WaveformTimeline`` (see ``studio_timeline.py``).
"""

from __future__ import annotations

from .media_clip_folder import SELECTION_WIDTH, card_band, selection_color
from .studio_track_header import action_at
from ..diagnostics.playback_probe import measured
from collections.abc import Iterable
from dataclasses import replace
from time import perf_counter
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QRegion, QPen
from PySide6.QtWidgets import QWidget
from ..timeline.selection_scope import SelectionMode, SelectionScope
from ..projects.studio_project import StudioCue
from ..design.timeline_theme import mix
from ..i18n import tr


class TimelineSelectionMixin:
    def _current_linked_plan(self):
        project = self.project
        state = getattr(project, '_studio_state_runtime', None)
        plan = getattr(state, '_playback_plan', None)
        if (getattr(plan, 'linked_preview', None) is not None and plan.revision == state.playback_revision
                and plan.project_identity == id(project) and state._active is None
                and len(project.audio_tracks) == len(project.video_tracks) == 1
                and plan.tracks[0][0] is project.video_tracks[0]):
            return plan
        return None

    def _select_video_with_sound(self, clip, selected):
        """For an unlocked video click, a verified pair has just one possible audio partner."""
        from ..timeline.studio_selection import ClipSelection, expand_linked_selection
        project = self.project
        plan = self._current_linked_plan()
        if plan is not None and selected == {clip.id}:
            linked = plan.linked_preview
            from bisect import bisect_left
            i = bisect_left(linked.starts, clip.timeline_in_ms)
            audio = project.audio_tracks[0]
            if (i < len(linked.records) == len(audio.clips) == len(project.video_tracks[0].clips)
                    and project.video_tracks[0].clips[i] is clip):
                sound = audio.clips[i]
                if (linked.records[i][:2] == (clip.id, sound.id)
                        and sound.linked_video_clip_id == clip.id):
                    partners = set()
                    if not audio.locked and (audio.stream_ordinal >= 0 or any(
                            g.linked and g.id == sound.link_group_id for g in project.av_track_groups)):
                        partners.add(sound.id)
                    return ClipSelection(video_ids=selected, audio_ids=partners)
        return expand_linked_selection(project, ClipSelection(video_ids=set(selected)))

    def select_speakers(self, speaker_ids) -> None:
        """Select every line of these speakers (one speaker or the whole group);
        lines on locked tracks stay out, as with other bulk selections."""
        from ..timeline.studio_selection import ClipSelection
        wanted = {str(key) for key in speaker_ids} - set(self.locked_speakers)
        selection = ClipSelection()
        selection.cue_ids.update(cue.id for cue in self._cues_by_start if cue.speaker_id in wanted)
        self._publish_clip_selection(selection)

    def set_selected(self, cue_id: str) -> None:
        self.explicit_subtitle_id = str(cue_id)
        if not cue_id and not self.selected_id and not self.selected_ids and self.selection_scope.mode == SelectionMode.EMPTY:
            # Clearing an already empty editor during a video click used to
            # invalidate the whole caption viewport (an empty range list).
            self.selection_scope = SelectionScope.empty()
            return
        if cue_id:
            self.selected_gap = None
        previous_ids = set(self.selected_ids)
        if self.selected_id:
            previous_ids.add(self.selected_id)
        if str(cue_id) != self.selected_id:
            self.selected_lane = ""
        self.selected_id = str(cue_id)
        self.selected_ids = {self.selected_id} if self.selected_id else set()
        self.selection_scope = SelectionScope.explicit(
            self.selected_ids, self.selected_id
        )
        changed_ids = previous_ids | self.selected_ids
        ranges = [
            (cue.start_ms, cue.end_ms)
            for item in changed_ids
            if (cue := self._timeline_cue_by_id.get(item)) is not None
        ]
        if len(ranges) > 1:
            self._damage_cue_ranges(ranges, changed_ids)
        else:
            self.invalidate_ranges(ranges, changed_ids)

    @measured('timeline_activity')
    def set_active_cues(self, cue_ids: Iterable[str]) -> None:
        """Invalidate old/new playback markers without evicting the base raster."""
        ids = frozenset(cue_ids)
        changed = ids ^ getattr(self, 'active_cue_ids', frozenset())
        self.active_cue_ids = ids
        for cue_id in changed:
            rect = self._active_cue_rect(cue_id)
            if not rect.isEmpty():
                super().update(rect.adjusted(-3, -3, 3, 3).toAlignedRect())

    def drop_gone_clips(self, project) -> None:
        """A clip that an edit took away is not selected any more."""
        held = {*self.selected_segment_ids, *self.selected_audio_clip_ids, self.selected_video_clip_id, self.selected_segment_id} - {''}
        if not held:
            return
        owners = {clip.id: track.id for track in project.video_tracks for clip in track.clips if clip.id in held}
        self.selected_segment_ids.intersection_update(owners)
        self.selected_audio_clip_ids.intersection_update(
            clip.id for track in project.audio_tracks for clip in track.clips if clip.id in held)
        for name in ('selected_video_clip_id', 'selected_segment_id'):
            if getattr(self, name) not in owners:
                setattr(self, name, '')
        if self.selected_video_clip_id:
            self.selected_video_track_id = owners[self.selected_video_clip_id]

    def set_selected_ids(self, cue_ids: Iterable[str], active_id: str = "") -> None:
        before = self._selected_state()
        self.selected_gap = None
        self.selected_ids = {str(item) for item in cue_ids if str(item)}
        active = str(active_id or (next(iter(self.selected_ids), "")))
        if active != self.selected_id or len(self.selected_ids) > 1:
            self.selected_lane = ""
        self.selected_id = active
        self.selection_scope = SelectionScope.explicit(
            self.selected_ids, self.selected_id
        )
        self._damage_selection_change(before)

    def set_selection_scope(self, scope: SelectionScope) -> None:
        before = self._selected_state()
        self.selected_gap = None
        self.selection_scope = scope
        if str(scope.active_id) != self.selected_id:
            self.selected_lane = ""
        self.selected_id = str(scope.active_id)
        self.selected_ids = (
            set(scope.explicit_ids)
            if scope.mode == SelectionMode.EXPLICIT_IDS
            else set()
        )
        self._damage_selection_change(before)

    def set_clock_selection_scope(self, scope: SelectionScope) -> None:
        """The selection that follows the playing caption (cue controller).

        2026-10-22: after _follow_scroll, 45 of the 48 timeline redraws left
        in 140 s of playback came from this selection moving at each caption
        start, exactly on the caption's first frame. While playback follows,
        the static picture is drawn without it and the dynamic layer outlines
        it; any other selection change, or pausing, redraws normally.
        """
        if (getattr(self, '_partition_repaint', None) and self.selected_gap is None
                and self.selection_scope == scope and self.selected_id == str(scope.active_id)):
            self._clock_selection = scope
            return
        cached = getattr(self, '_static_timeline_cache', None)
        view = cached[3] if cached is not None and len(cached) > 3 else None
        drawn_without = (view is not None and view[4] and self._clock_selection_is_dynamic()
                         and not getattr(self, '_static_timeline_dirty', True))
        old = self.selected_id
        before = self._selected_state()
        self.selected_gap = None
        self.selection_scope = scope
        if str(scope.active_id) != self.selected_id:
            self.selected_lane = ""
        self.selected_id = str(scope.active_id)
        self.selected_ids = set(scope.explicit_ids) if scope.mode == SelectionMode.EXPLICIT_IDS else set()
        self._clock_selection = scope
        if drawn_without:
            # Only the old/new outlines changed; keep the expensive base.
            region = QRegion()
            for cue_id in (old, self.selected_id):
                rect = self._active_cue_rect(cue_id)
                if not rect.isEmpty():
                    region |= QRegion(rect.adjusted(-4, -4, 4, 4).toAlignedRect())
            if not region.isEmpty():
                QWidget.update(self, region)
        elif self._clock_selection_is_dynamic():
            # Playback starts driving the selection: draw the base once
            # without it; later lines then only move the outline (above).
            self.update()
        else:
            self._damage_selection_change(before)

    def _clock_selection_is_dynamic(self) -> bool:
        # Thumbnail generation is suspended while the media plays, including
        # when the user has disabled timeline follow.
        return (bool(getattr(self._thumbnails, 'paused', False))
                and self._clock_selection is self.selection_scope)

    def playback_selection_state_changed(self) -> None:
        if self._clock_selection is self.selection_scope:
            self.update()  # repaint the normal selected appearance on pause

    def _cue_is_selected(self, cue: StudioCue) -> bool:
        return cue.id == self.selected_id or self.selection_scope.contains(
            cue.id,
            row=self._timeline_row_by_id.get(cue.id) if self.selection_scope.mode == SelectionMode.ROW_RANGE else None,
        )

    def select_translation(self, cue_id, *, extend=False, toggle=False, notify=True):
        ids = set(self.translation_selected_ids) if extend else set()
        if cue_id:
            if toggle and cue_id in ids:
                ids.remove(cue_id)
            else:
                ids.add(cue_id)
        self.set_subtitle_layer("translation")
        self.translation_selected_ids = ids
        self._unified_selection = False
        self.selected_audio_clip_ids.clear()
        self.selected_segment_ids.clear()
        self.selected_segment_id = self.selected_video_clip_id = self.selected_video_track_id = ""
        self.selected_audio_track_id = ""
        self.selected_track_header = None
        self.selected_transition_id = ""
        active = cue_id if cue_id in ids else next(iter(sorted(ids)), "")
        self.explicit_subtitle_id = active
        self.set_selected_ids(ids, active)
        self.selected_lane = "translation" if active else ""
        if notify:
            self.cue_selected.emit(active)
            self.selection_changed.emit(ids)
        self.update()

    def set_group_expanded(self, expanded: bool) -> None:
        """Expand/collapse the secondary group: a view choice of this session, no undo step. It was also written into
        the project's roles, where nobody read it back and the writer found a change it was never asked about."""
        from ..recognition.speaker_roles import KEY
        state = self.project.studio_state.get(KEY) if self.project is not None else None
        if not isinstance(state, dict) or self._group_expanded == bool(expanded):
            return
        # Expansion changes row geometry, not subtitle identity, time or
        # content. Keep the interval index, dense spans and text layouts.
        self._group_expanded = bool(expanded)
        self._group_view_project = self.project
        self._sync_track_minimum_height()
        self._sync_scrollbars()
        self.update()

    def _group_header_clicked(self, point, rect: QRectF) -> None:
        """Group buttons act on every member: eye, lock, expand/collapse.
        A click on the title also expands or collapses."""
        self.selected_track_header = None
        action = action_at('subtitle', point.x(), point.y(), rect)
        members = list(self._group_members)
        hidden, locked = self._group_header_state()
        if action == 'visibility':
            from ..recognition.speaker_roles import GROUP_KEY
            self.subtitle_visibility_changed.emit(GROUP_KEY, hidden)
        elif action == 'lock':
            from .unified_caption_lock import toggle
            toggle(self, members, locked=locked)
        elif action == 'more':
            self.set_group_expanded(not self._group_expanded)
            if self._group_expanded:
                from ..app.newbie_tasks import mark
                mark('expand_group')
        self.update()

    def _group_header_state(self) -> tuple[bool, bool]:
        """(every member hidden, every member locked) for the group's buttons."""
        members = self._group_members
        from ..recognition.speaker_roles import GROUP_KEY
        return (not self.project.studio_state.get('subtitle_track_visibility', {}).get(GROUP_KEY, True),
                bool(members) and all(key in self.locked_speakers for key in members))

    def _media_selection_key(self):
        return (self.selected_video_track_id, self.selected_video_clip_id,
                self.selected_segment_id, frozenset(self.selected_segment_ids), frozenset(self.selected_audio_clip_ids))

    @measured('mouse_press')
    def clip_selection(self):
        from ..timeline.studio_selection import ClipSelection
        selection = ClipSelection(set(self.selected_segment_ids),set(self.selected_audio_clip_ids),set(self.selected_ids),
                                  self.active_subtitle_layer)
        # An Alt+click choice stays "this half only" until the chosen clips change.
        selection.alone = getattr(self, '_alone_selection', None) == (frozenset(selection.video_ids), frozenset(selection.audio_ids))
        return selection

    def _choose_sound_at(self, track_id, at_ms):
        """A right click on a waveform is about the clip under it (2026-12-16), unless that one is already among the chosen."""
        from ..timeline.studio_selection import ClipSelection
        lane = next((track for track in self.project.audio_tracks if track.id == track_id), None)
        from ..timeline.native_intervals import media
        matches = media(self, lane, at_ms, at_ms + 1) if lane else []
        clip = next(iter(matches), None) if matches is not None else next(
            (clip for clip in lane.clips if clip.timeline_in_ms <= at_ms < clip.timeline_out_ms), None)
        if clip is None or clip.id in self.selected_audio_clip_ids or clip.linked_video_clip_id and (
                clip.linked_video_clip_id in self.selected_segment_ids or clip.linked_video_clip_id == self.selected_video_clip_id):
            return
        from ..timeline.studio_selection import expand_linked_selection
        self._publish_clip_selection(expand_linked_selection(self.project, ClipSelection(audio_ids={clip.id})))

    def _set_clip_selection_fields(self, selection):
        self._unified_selection = True
        self.selected_segment_ids = set(selection.video_ids)
        self.selected_audio_clip_ids = set(selection.audio_ids)
        self.selected_ids = set(selection.cue_ids)
        self.selected_segment_id = min(selection.video_ids, default='')
        self.selected_id = min(selection.cue_ids, default='')
        self.selection_scope = SelectionScope.explicit(selection.cue_ids, self.selected_id)

    def _preview_marquee(self, selection):
        """Only the outline and count follow the mouse. Publish to the page on release."""
        self.selected_gap = self.selected_track_header = None
        self._set_clip_selection_fields(selection)
        self.selection_count_changed.emit(selection.count)
        QWidget.update(self)

    def _publish_clip_selection(self, selection):
        feedback_started=perf_counter()
        before = self._selected_state()
        translations = self._translation_selection()
        gap = self.selected_gap
        self._alone_selection = ((frozenset(selection.video_ids), frozenset(selection.audio_ids))
                                 if getattr(selection, 'alone', False) else None)
        self.selected_gap = None
        self.selected_track_header = None
        self._set_clip_selection_fields(selection)
        # Notify list selection without the single-cue/video callbacks, which
        # intentionally replace selection when users edit a single object.
        self.selection_changed.emit(set(selection.cue_ids))
        # Empty-list cancellation can mirror an empty cue scope; restore the
        # exact cross-track set after the controller has handled the signal.
        self._set_clip_selection_fields(selection)
        # The cue controller and video inspector share these fields. Keep the
        # entire explicit selection, not a stale clip from the previous click.
        if self.selected_video_clip_id not in selection.video_ids:
            self.selected_video_clip_id = self.selected_segment_id
        if self.selected_video_clip_id and self.project:
            self.selected_video_track_id = next((t.id for t in self.project.video_tracks
                if any(c.id == self.selected_video_clip_id for c in t.clips)), '')
        self.selection_count_changed.emit(selection.count)
        self._selection_feedback_pending={"received":feedback_started,"dispatch_ms":(perf_counter()-feedback_started)*1000}
        if gap or translations != self._translation_selection():
            self.update()
            return
        self._damage_selection_change(before)
        self._present_media_selection()

    def _paint_transitions(self,painter,palette,only=''):
        from ..timeline.studio_transitions import normalize_look
        from .transition_length import paint_grips
        drag = self._transition_drag
        apart = drag['id'] if drag is not None and drag['moved'] else ''       # drawn over the kept picture
        painter.save()
        for item,rect in self._transition_rects():
            if item['id'] != only if only else item['id'] == apart:
                continue
            selected=item['id']==self.selected_transition_id
            hover = item['id'] == getattr(self, '_transition_hover', '')
            accent = QColor('#FFD078' if item['media']=='video' else '#79DCCC')
            ink = QColor('#21192A')
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            painter.setPen(QPen(QColor('#FFFFFF') if selected or hover else ink, 2 if selected else 1.3))
            painter.setBrush(accent.lighter(120) if hover else accent)
            painter.drawRoundedRect(rect, 6, 6)
            look=normalize_look(item.get('look')) if item['media']=='video' else None
            if look:
                self._paint_transition_glyph(painter,rect,look,ink)
            else:
                c = rect.center()
                h = min(5., rect.height() * .28)
                painter.setPen(QPen(ink, 1.7))
                painter.drawLine(c + QPointF(-6, -h), c + QPointF(6, h))
                painter.drawLine(c + QPointF(-6, h), c + QPointF(6, -h))
                for dx in (-6, 6):
                    painter.drawLine(c + QPointF(dx, -h), c + QPointF(dx, h))
            if selected or hover:
                paint_grips(painter, item, rect, ink)
        painter.restore()

    @staticmethod
    def _paint_transition_glyph(painter,rect,look,color):
        """A drawn mark per look (no font glyphs). The incoming clip's name
        label starts at the cut and covers the right half, so the mark sits
        in the left half when there is room."""
        size=min(rect.height()-4,rect.width()-4,10.)
        c=rect.center();h=size/2
        if rect.width()>=4*size:
            c=QPointF(rect.left()+rect.width()/4,c.y())
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing,True)
        painter.setPen(QPen(color.lighter(130),1.4));painter.setBrush(Qt.BrushStyle.NoBrush)
        kind=look['id'];direction=look.get('direction','')
        if kind in ('push','whip','stretch'):
            vertical=direction in ('up','down','vertical')
            sign=-1 if direction in ('left','up') else 1
            def at(along,across):
                return QPointF(c.x()+(across if vertical else along),c.y()+(along if vertical else across))
            painter.drawLine(at(-h,0),at(h,0))
            heads=[sign] if kind=='push' else ([-1,1] if kind=='stretch' else [sign])
            for head in heads:
                painter.drawLine(at(head*h,0),at(head*(h-h*.6),-h*.55))
                painter.drawLine(at(head*h,0),at(head*(h-h*.6),h*.55))
            if kind=='whip':
                painter.drawLine(at(sign*h*.2,0),at(-sign*h*.4,-h*.55))
                painter.drawLine(at(sign*h*.2,0),at(-sign*h*.4,h*.55))
        elif kind=='zoom_blur':
            painter.drawEllipse(c,h,h);painter.drawEllipse(c,h*.4,h*.4)
        elif kind=='flash':
            painter.setBrush(QColor('#000000' if direction=='black' else '#FFFFFF'))
            painter.drawEllipse(c,h*.8,h*.8)
        elif kind=='glitch':
            for row,shift in ((-.6,-.3),(0,.35),(.6,-.1)):
                painter.drawLine(QPointF(c.x()-h+shift*h,c.y()+row*h),QPointF(c.x()+h*.6+shift*h,c.y()+row*h))
        painter.restore()

    def _selection_tracks(self, kind):
        from .timeline_lane_target import painting_snapshot
        snapshot = painting_snapshot(self._clip_drag)
        if snapshot:
            return snapshot[0 if kind == 'video' else 1]
        return self.project.video_tracks if kind == 'video' else self.project.audio_tracks

    def _selection_items(self, selection=None, *, joins=None):
        if not self.project:
            return []
        from ..timeline.studio_clip_edit import video_track_locked
        result = []
        for kind, tracks, rectangles in (
            ('video', self._selection_tracks('video'), self._video_track_rects),
            ('audio', self._selection_tracks('audio'), self._audio_track_rects),
        ):
            selected = getattr(selection, kind + '_ids') if selection is not None else None
            if selected is not None and not selected:
                continue
            rects = rectangles()
            for track in tracks:
                if track.locked or (kind == 'video' and video_track_locked(self.project, track)):
                    continue
                row = rects.get(track.id)
                if row is None:
                    continue
                top, height = card_band(row)
                from ..timeline.native_intervals import media
                visible = media(self, track, self.visible_start_ms - 1,
                                self.visible_start_ms + self.visible_duration_ms + 1)
                index = None
                if len(track.clips) >= 64 and not self._clip_drag:
                    from ..timeline.media_lane_index import index_for
                    index = index_for(self.project, track)
                    if visible is None:
                        visible = index.window(self.visible_start_ms - 1,
                                               self.visible_start_ms + self.visible_duration_ms + 1)
                for clip in track.clips if visible is None else visible:
                    if selected is not None and clip.id not in selected:
                        continue
                    if clip.timeline_out_ms < self.visible_start_ms or clip.timeline_in_ms > self.visible_start_ms + self.visible_duration_ms:
                        continue
                    if joins is not None and index is not None:
                        joins[kind, clip.id] = (
                            any(end and other is not clip for _, other, end in index.near(clip.timeline_in_ms, 0)),
                            any(not end and other is not clip for _, other, end in index.near(clip.timeline_out_ms, 0)),
                        )
                    result.append((kind, clip.id, QRectF(self._time_to_x(clip.timeline_in_ms), top,
                        max(1., self._time_to_x(clip.timeline_out_ms)-self._time_to_x(clip.timeline_in_ms)), height)))
        rows, _, _ = self._track_layout()
        if selection is None:
            cues = self.visible_cues()
        elif len(selection.cue_ids) > 32 and len(selection.cue_ids) > len(self.visible_cues()):
            # A large explicit selection is usually almost entirely offscreen.
            # The existing interval query includes moved timing previews and
            # long overlapping cues, so its cost follows the visible window.
            cues = [cue for cue in self.visible_cues() if cue.id in selection.cue_ids]
        else:
            # Painting one selection must not build 7000 unselected rectangles.
            # Marquee hit testing still requests the complete visible geometry.
            cues = []
            end = self.visible_start_ms + self.visible_duration_ms
            for cue_id in selection.cue_ids:
                cue = self._timeline_cue_by_id.get(cue_id)
                if cue is None:
                    continue
                preview = self._timing_preview.get(cue_id)
                if preview is not None:
                    cue = replace(cue, start_ms=preview.start_ms, end_ms=preview.end_ms,
                                  speaker_id=preview.speaker_id)
                if cue.end_ms > self.visible_start_ms and cue.start_ms < end:
                    cues.append(cue)
        for cue in cues:
            if not self._subtitle_cue_visible(cue):
                continue
            row = rows.get(cue.speaker_id)
            if row is not None and cue.speaker_id not in self.locked_speakers:
                row = self._cue_band(cue, row)
                result.append(('subtitle', cue.id, QRectF(self._time_to_x(cue.start_ms), row.top()+5,
                    max(1., self._time_to_x(cue.end_ms)-self._time_to_x(cue.start_ms)), row.height()-10)))
        return result

    def select_all_clips(self):
        if self.project:
            from ..timeline.studio_selection import forward_selection
            self._publish_clip_selection(forward_selection(self.project, 0, locked_speakers=self.locked_speakers))

    @staticmethod
    def _selection_highlight_rect(rect):
        rect=QRectF(rect)
        if rect.width()<3:rect.setWidth(3)
        return rect.adjusted(.5,.5,-.5,-.5)

    def _media_selection_path(self, kind, key, rect, joins):
        """Selected video/audio clips are outlined along their rounded card.

        2026-11-23 (user screenshot): the box drawn for every selected item
        hid the clip shape entirely; subtitle cues keep their rectangles.
        """
        from .media_clip_folder import clip_outline
        flush_left, flush_right = joins.get((kind, key), (False, False))
        tracks = () if (kind, key) in joins else self._selection_tracks(kind)
        for track in tracks:
            clip = next((item for item in track.clips if item.id == key), None)
            if clip is None:
                continue
            flush_left = any(item.timeline_out_ms == clip.timeline_in_ms for item in track.clips if item is not clip)
            flush_right = any(item.timeline_in_ms == clip.timeline_out_ms for item in track.clips if item is not clip)
            break
        return clip_outline(rect.left(), rect.right(), rect.top(), rect.height(),
                            self.TRACK_HEADER_WIDTH, self._content_right(),
                            flush_left=flush_left, flush_right=flush_right)

    def _paint_media_selection(self, painter, palette):
        """Outline the chosen video and audio clips over the kept picture.

        Choosing a clip changes nothing under its outline. Kept out of the picture, a click, a cleared choice and an
        undo that restores one no longer draw thumbnails, waveforms and headers again. An overview is the exception
        (``_drawn_media_selection``): there a chosen clip is a card of its own among merged blocks.
        """
        cards = self._selected_media_cards()
        region = QRegion()
        if cards:
            painter.save()
            painter.setClipRect(QRectF(self.TRACK_HEADER_WIDTH, 0,
                                       max(0, self._content_right() - self.TRACK_HEADER_WIDTH), self.height()),
                                Qt.ClipOperation.IntersectClip)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            pen = QPen(selection_color(palette), SELECTION_WIDTH)
            for shape, drawn_layer in cards:
                region |= QRegion(shape.body.adjusted(-2, -2, 2, 2).toAlignedRect())
                if drawn_layer and shape.body.width() >= 7:
                    painter.setPen(QPen(QColor('#ffffff'), 1))
                    painter.drawPath(shape.path(-2.75))
                painter.setPen(pen)
                painter.drawPath(shape.path(-SELECTION_WIDTH / 2.0))
            painter.restore()
            self._paint_transitions(painter, palette)       # a transition's badge stands over the outline
        return region

    def _selected_media_cards(self):
        """``(ClipShape, is a shape layer)`` of every chosen clip in the window."""
        project = self.project
        if project is None or not (self.selected_segment_ids or self.selected_segment_id
                                   or self.selected_video_clip_id or self.selected_audio_clip_ids):
            return []
        from ..playback.playback_plan import playback_plan
        videos, audios = self._selection_tracks('video'), self._selection_tracks('audio')
        rows = {('video', key): rect for key, rect in self._video_track_rects().items()}
        moved = bool(self._group_drag and self._group_drag.get('moved'))
        if self.audio_layers_visible and not moved:         # sounds being moved are outlined where they will land
            rows.update((('audio', key), rect) for key, rect in self._audio_track_rects().items())
        key = None
        if not self._clip_drag and len(rows) and max(map(len, (t.clips for t in (*videos, *audios))), default=0) >= 64:
            # Playback paints the outline over every step. Look the choice up once per view.
            key = (id(project), playback_plan(project).revision, self._media_selection_key(), self.visible_start_ms,
                   self.visible_duration_ms, self._content_right(), self.TRACK_HEADER_WIDTH,
                   tuple((name, rect.top(), rect.height()) for name, rect in rows.items()),
                   tuple(track.locked for track in (*videos, *audios)))
            kept = getattr(self, '_media_cards_kept', None)
            if kept is not None and kept[0] == key:
                return kept[1]
        from .media_clip_folder import clip_shape
        from ..timeline.media_lane_index import index_for
        from ..timeline.native_intervals import media
        from ..timeline.studio_clip_edit import video_track_locked
        from ..timeline.studio_media_pool import primary_video_track_id
        primary = primary_video_track_id(project)
        if videos and not any(track.id == primary for track in videos):
            primary = videos[0].id
        start, end = self.visible_start_ms, self.visible_start_ms + self.visible_duration_ms
        cards = []
        for kind, tracks in (('video', videos), ('audio', audios)):
            for track in tracks:
                row = rows.get((kind, track.id))
                if row is None or kind == 'audio' and track.locked:
                    continue
                if kind == 'audio':
                    chosen = self.selected_audio_clip_ids
                else:
                    chosen = {self.selected_segment_id if track.id == primary else self.selected_video_clip_id}
                    if track.id == primary or not (track.locked or video_track_locked(project, track)):
                        chosen |= self.selected_segment_ids
                if not chosen - {''}:
                    continue
                clips = media(self, track, start - 1, end + 1)
                if clips is None:
                    clips = (index_for(project, track).window(start - 1, end + 1)
                             if len(track.clips) >= 64 and not self._clip_drag else track.clips)
                starts = {clip.timeline_in_ms for clip in clips}
                ends = {clip.timeline_out_ms for clip in clips}
                top, height = card_band(row)
                for clip in clips:
                    if clip.id not in chosen or clip.timeline_out_ms < start or clip.timeline_in_ms > end:
                        continue
                    shape = clip_shape(self._time_to_x(clip.timeline_in_ms), self._time_to_x(clip.timeline_out_ms),
                                       top, height, self.TRACK_HEADER_WIDTH, self._content_right(),
                                       flush_left=clip.timeline_in_ms in ends, flush_right=clip.timeline_out_ms in starts)
                    if shape.body.width() > 0:
                        effects = getattr(clip, 'effects', None) or {}
                        cards.append((shape, kind == 'video'
                                      and (effects.get('contentLayer') or {}).get('kind') == 'shape'))
        if key is not None:
            self._media_cards_kept = key, cards
        return cards

    def _drawn_media_selection(self):
        """The media choice the kept picture itself shows, or None when it shows none."""
        cached = getattr(self, '_static_timeline_cache', None)
        dense = cached is not None and cached[2].get('video_dense_lod')
        return self._media_selection_key() if dense or self._puppets_open else None

    def _present_media_selection(self):
        """Show another media choice. Only the outlines are painted, unless the picture depends on more."""
        view = self._picture_view()
        if view is None:
            self.update()
            return
        if not self._partition_repaint and self._static_damage is None and not self._ripple_shift:
            with self._in_picture(view):
                same = self._static_layout_signature() == self._static_layout_sig
            if not same:
                self.update()
                return
        now = QRegion()
        for shape, _ in self._selected_media_cards():
            now |= QRegion(shape.body.adjusted(-2, -2, 2, 2).toAlignedRect())
        now |= getattr(self, '_media_outline_region', QRegion())
        if not now.isEmpty():
            QWidget.update(self, now)

    def _paint_selection_feedback(self, painter, palette, *, moving=False, media=True):
        drag = self._group_drag
        if bool(drag and drag.get('moved')) != moving:
            return
        selection=self.clip_selection()
        if not media:
            selection.video_ids, selection.audio_ids = set(), set()
        if not (selection.video_ids or selection.audio_ids or selection.cue_ids):
            return  # building every visible item's rect only to draw none
        color=mix(QColor(palette.clip_selected_border),QColor('white'),.42)
        fill=QColor(color);fill.setAlpha(58)
        delta=drag['delta'] if drag else 0
        offset=self._time_to_x(delta)-self._time_to_x(0)
        painter.save()
        # 2026-12-07: a selected line crossing the left edge framed over the
        # track header buttons; keep the frames in the time-mapped area.
        painter.setClipRect(QRectF(self.TRACK_HEADER_WIDTH, 0,
                                   max(0, self._content_right() - self.TRACK_HEADER_WIDTH), self.height()),
                            Qt.ClipOperation.IntersectClip)
        painter.setPen(QPen(color,2.2,Qt.SolidLine))
        painter.setBrush(fill)
        joins = {}
        items = self._selection_items(selection, joins=joins)
        if drag and getattr(drag.get('selection'), 'subtitle_layer', '') == 'translation':
            track = self._track_layout()[1]
            items = [('subtitle', c.id, QRectF(self._time_to_x(c.start_ms), track.top()+6,
                     max(4, self._time_to_x(c.end_ms)-self._time_to_x(c.start_ms)), track.height()-12))
                     for key in selection.cue_ids
                     if (c := self._timeline_cue_by_id.get(key)) is not None] if track is not None else []
        media_pen = QPen(selection_color(palette), SELECTION_WIDTH)
        if drag and drag.get('copy'):
            landing = drag.get('speakers') or {}
            lanes = self._track_layout()[0] if landing else {}
            for _kind, _key, rect in items if not drag.get('refused') else ():
                rect = rect.translated(offset, 0)
                if _kind == 'subtitle' and (lane := lanes.get(landing.get(_key))) is not None:
                    rect = QRectF(rect.left(), lane.top() + 5, rect.width(), lane.height() - 10)
                if _kind in ('video', 'audio'):
                    painter.save()
                    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
                    painter.setPen(media_pen)
                    painter.setBrush(Qt.BrushStyle.NoBrush)
                    painter.drawPath(self._media_selection_path(_kind, _key, rect, joins))
                    painter.restore()
                else:
                    painter.drawRect(self._selection_highlight_rect(rect))
                painter.drawText(rect.adjusted(5, 1, -2, -1), Qt.AlignLeft | Qt.AlignTop, tr('副本'))
        else:
            # Lines dragged to other tracks are drawn on the rows they will land on (2026-11-20).
            speakers = (drag.get('speakers') or {}) if drag else {}
            rows = self._track_layout()[0] if speakers else {}

            def lift(kind, key):
                if kind != 'subtitle' or key not in speakers:
                    return 0.0
                cue = self._timeline_cue_by_id.get(key)
                source, target = rows.get(cue.speaker_id) if cue else None, rows.get(speakers[key])
                return target.top() - source.top() if source is not None and target is not None else 0.0

            rectangles = [self._selection_highlight_rect(rect.translated(offset, lift(kind, key)) if drag else rect)
                          for kind, key, rect in items if kind not in ('video', 'audio')]
            if rectangles:
                painter.drawRects(rectangles)
            media = [(kind, key, rect.translated(offset, 0) if drag else rect)
                     for kind, key, rect in items if kind in ('video', 'audio')]
            if media:
                painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
                painter.setPen(media_pen)
                painter.setBrush(Qt.BrushStyle.NoBrush)
                for kind, key, rect in media:
                    painter.drawPath(self._media_selection_path(kind, key, rect, joins))
        painter.restore()
