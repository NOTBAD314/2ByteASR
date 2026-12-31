"""Timeline video lanes: painting, media drop preview and dragging clips.

Part of ``WaveformTimeline`` (see ``studio_timeline.py``).
"""

from __future__ import annotations

from bisect import bisect_left
from operator import attrgetter
from time import perf_counter
from PySide6.QtCore import QPointF, QRect, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QApplication, QWidget
from ..timeline.studio_edit_sequence import sequence_of
from .studio_video_track import paint_project_video_track, paint_video_track, paint_video_track_header
from ..design.timeline_theme import TimelinePalette
from ..i18n import tr


_CLIP_ORDER = attrgetter('timeline_in_ms', 'timeline_out_ms', 'id')


def _aligned_picture(clips, item, identity):
    """Validated lanes are sorted by interval then ID, even on overlapping tracks."""
    index = bisect_left(clips, (item.timeline_in_ms, item.timeline_out_ms, identity), key=_CLIP_ORDER)
    if index < len(clips) and clips[index].id == identity:
        return clips[index]
    return None


def _visible_effects(clips, segments, rates=None):
    """Read only the effects paint_video_track can ask for on a long primary lane."""
    if segments is not None and len(segments) * 8 < len(clips):
        result = {}
        for segment in segments:
            clip = _aligned_picture(clips, segment, segment.id)
            if clip is None:
                break  # Legacy geometry or an in-flight drag may not be aligned.
            result[clip.id] = clip.effects
            if rates is not None and clip.playback_rate != 1.:
                rates[clip.id] = clip.playback_rate
        else:
            return result
    result = {}
    for clip in clips:
        result[clip.id] = clip.effects
        if rates is not None and clip.playback_rate != 1.:
            rates[clip.id] = clip.playback_rate
    return result


class TimelineMediaLanesMixin:
    def set_media_drop_preview(self, plan) -> None:
        """Where a dragged media-pool source will land (2026-10-25); None clears it."""
        changed = plan != getattr(self, '_media_drop_preview', None)
        self._media_drop_preview = plan
        if changed:
            QWidget.update(self)

    def _paint_media_drop_preview(self, painter, palette) -> None:
        self._paint_lane_feedback(painter, palette)
        plan = getattr(self, '_media_drop_preview', None)
        if not plan or not self.project:
            return
        left = max(self.TRACK_HEADER_WIDTH, self._time_to_x(plan['timeline_in_ms']))
        right = min(self._content_right(), self._time_to_x(plan['timeline_out_ms']))
        if right <= left:
            return
        video_rects, audio_rects = self._video_track_rects(), self._audio_track_rects()
        ghosts = []  # (row, label, new track)
        if plan['part'] in ('both', 'video'):
            if plan['new_video_track']:
                row = video_rects.get(plan.get('pointer_video_track_id')) or audio_rects.get(
                    plan.get('pointer_audio_track_id'))
                ghosts.append((row, tr('新建视频轨'), True))
            else:
                ghosts.append((video_rects.get(plan['video_track_id']), plan['video_track_id'], False))
                lane = next((g.audio_track_id for g in self.project.av_track_groups
                             if g.linked and g.video_track_id == plan['video_track_id']), '')
                if plan['part'] == 'both' and lane:
                    ghosts.append((audio_rects.get(lane), lane, False))
        else:
            if plan['new_audio_track']:
                row = audio_rects.get(plan.get('pointer_audio_track_id')) or video_rects.get(
                    plan.get('pointer_video_track_id'))
                ghosts.append((row, tr('新建音频轨'), True))
            else:
                ghosts.append((audio_rects.get(plan['audio_track_id']), plan['audio_track_id'], False))
        accent = QColor(palette.clip_selected_border)
        fill = QColor(accent)
        fill.setAlpha(60)
        painter.save()
        for row, label, new in ghosts:
            if row is None:
                continue
            rect = QRectF(left, row.top() + 2, right - left, max(4.0, row.height() - 4))
            painter.fillRect(rect, fill)
            pen = QPen(accent, 2)
            if new:
                pen.setStyle(Qt.PenStyle.DashLine)
            painter.setPen(pen)
            painter.drawRoundedRect(rect, 4, 4)
            painter.drawText(rect.adjusted(6, 0, -4, 0), Qt.AlignmentFlag.AlignVCenter, str(label))
        painter.restore()

    def set_stream_lanes_collapsed(self, video_track_id: str, collapsed: bool) -> None:
        """Fold or unfold one source's further audio streams (a view choice)."""
        if not self.project:
            return
        state = self.project.studio_state
        folded = set(state.get('audio_stream_lanes_collapsed') or ())
        folded = folded | {str(video_track_id)} if collapsed else folded - {str(video_track_id)}
        state['audio_stream_lanes_collapsed'] = sorted(folded)
        if collapsed and self.selected_audio_track_id in {t.id for t in self._stream_lanes(video_track_id)}:
            self.selected_audio_track_id = ''
        self._sync_track_minimum_height()
        self._sync_scrollbars()
        self.update()

    def dragEnterEvent(self, event):
        from .effects_library_ui import handle_drop
        if not handle_drop(self, event, entering=True):
            super().dragEnterEvent(event)

    def dragMoveEvent(self, event):
        from .effects_library_ui import handle_drop
        if not handle_drop(self, event):
            super().dragMoveEvent(event)

    def dragLeaveEvent(self, event):
        from .palette_drop import highlight
        highlight(self)
        super().dragLeaveEvent(event)

    def dropEvent(self, event):
        from .effects_library_ui import handle_drop
        if not handle_drop(self, event, commit=True):
            super().dropEvent(event)

    def _clip_drag_preview(self) -> dict[str, tuple[int, int]]:
        drag = self._clip_drag
        if not drag:
            return {}
        clip_id = str(drag.get("clip_id") or "")
        if not clip_id:
            return {}
        preview = {clip_id: (int(drag["preview_in"]), int(drag["preview_out"]))}
        if drag['mode'] == 'move':
            delta = int(drag['preview_in']) - int(drag['origin_in'])
            preview.update({key:(a+delta,b+delta) for key,(a,b) in drag.get('group_intervals',{}).items()})
        return preview

    def _begin_video_drag(self, track_id, clip, event):
        self.hold_manual_view()
        from ..timeline.studio_clip_edit import trim_bounds, media_edit_limit
        from ..timeline.studio_media_pool import asset_by_id
        x = event.position().x()
        mode = self._clip_zone(clip, x) or 'move'
        asset = asset_by_id(self.project, clip.asset_id)
        low, high = trim_bounds(clip, media_edit_limit(asset), asset)
        self._snap_target = None
        self._clip_drag = dict(track_id=track_id, clip_id=clip.id, mode=mode,
            origin_x=x, origin_y=event.position().y(), origin_in=clip.timeline_in_ms,
            origin_out=clip.timeline_out_ms, origin_source_in=clip.source_in_ms,
            origin_source_out=clip.source_out_ms, preview_in=clip.timeline_in_ms,
            preview_out=clip.timeline_out_ms, min_in=low, max_out=high,
            target_track_id=track_id, swap_target_id='', moved=False, new_track_index=None,
            origin_pointer_ms=self._x_to_time(x), pointer=QPointF(event.position()), modifiers=Qt.NoModifier)
        intervals = {}
        if mode == 'move':
            if self.selected_segment_ids == {clip.id}:
                intervals[clip.id] = clip.timeline_in_ms, clip.timeline_out_ms
            else:
                intervals = {c.id: (c.timeline_in_ms, c.timeline_out_ms)
                             for t in self.project.video_tracks if t.id == track_id for c in t.clips
                             if c.id in self.selected_segment_ids}
        self._clip_drag['group_intervals'] = intervals
        self.interaction_changed.emit(True)

    def _begin_edge_trim(self, edge, event):
        """Drag an end of a sound clip, or of the picture it follows (``_sound_edge_at``)."""
        from ..timeline.studio_selection import ClipSelection, expand_linked_selection
        track_id, clip_id, _side = edge
        sound = any(track.id == track_id for track in self.project.audio_tracks)
        chosen = ClipSelection(audio_ids={clip_id}) if sound else ClipSelection(video_ids={clip_id})
        self._publish_clip_selection(expand_linked_selection(self.project, chosen))
        self._begin_video_drag(track_id, self._edge_clip(track_id, clip_id), event)
        self._clip_drag['sound'] = sound

    def _update_clip_drag(self, point, modifiers):
        drag = self._clip_drag
        if not drag:
            return
        drag.pop('local_selection', None)
        started = perf_counter()
        drag['pointer'], drag['modifiers'] = QPointF(point), modifiers
        delta = self._x_to_time(point.x()) - drag['origin_pointer_ms']
        origin_in, origin_out = drag['origin_in'], drag['origin_out']
        if (abs(point.x() - drag['origin_x']) >= QApplication.startDragDistance()
                or abs(point.y() - drag['origin_y']) >= QApplication.startDragDistance()):
            drag['moved'] = True
        mode = drag['mode']
        target = drag['track_id']
        if mode == 'move':
            earliest = min((a for a, b in drag['group_intervals'].values()), default=origin_in)
            start = origin_in + max(-earliest, delta)
            end = start + origin_out - origin_in
            # 2026-12-10: a lane, its A rows, a seam between lanes, above the top or below the bottom one.
            from .timeline_lane_target import LaneTarget, resolve
            drag['lane'] = drag['hover_lane'] = lane = resolve(self, point, drag.get('hover_lane'))
            target = lane.track_id if lane.kind == 'track' else ''
            if lane.kind == 'new' and self._drag_new_track_index(drag, point, '') is None:
                # Its whole lane taken right beside that lane changes nothing: it moves along its own lane.
                target = drag['track_id']
                drag['lane'] = lane = LaneTarget('track', track_id=target)
        elif mode == 'trim_left':
            start, end = min(origin_out - 1, max(drag['min_in'], origin_in + delta)), origin_out
        else:
            start, end = origin_in, min(drag['max_out'], max(origin_in + 1, origin_out + delta))
        drag['limit'] = ''
        if mode != 'move':
            from ..timeline.media_edit_time import asset_frame_rate, frame_time
            from ..timeline.studio_media_pool import asset_by_id
            clip = self._edge_clip(drag['track_id'], drag['clip_id'])
            # A sound on its own needs no frame grid: it stops on the millisecond (and on what it snaps to).
            rate = None if drag.get('sound') else asset_frame_rate(asset_by_id(self.project, clip.asset_id))
            if mode == 'trim_left':
                start = min(origin_out - 1, max(drag['min_in'], frame_time(clip, start, rate, extending=True)[0]))
                if origin_in + delta < drag['min_in'] and drag['min_in'] > 0:
                    from ..timeline.held_pictures import fixed_start
                    why = '' if drag.get('sound') else fixed_start(clip)
                    drag['limit'] = tr('已到可用素材开头') + (f'（{tr(why)}）' if why else '')
            else:
                end = min(drag['max_out'], max(origin_in + 1, frame_time(clip, end, rate, extending=True)[0]))
                if origin_out + delta > drag['max_out']:
                    drag['limit'] = tr('已到可用素材结尾')
        drag['target_track_id'] = target
        self._snap_bypass = bool(modifiers & Qt.KeyboardModifier.AltModifier)
        start, end = self._snap_video_interval(start, end, drag)
        if mode != 'move' and rate is not None:
            before_edge = start if mode == 'trim_left' else end
            if mode == 'trim_left':
                start = min(origin_out - 1, max(drag['min_in'], frame_time(clip, start, rate, extending=True)[0]))
            else:
                end = min(drag['max_out'], max(origin_in + 1, frame_time(clip, end, rate, extending=True)[0]))
            after_edge = start if mode == 'trim_left' else end
            if self._snap_target and after_edge != before_edge:
                self._snap_target = dict(self._snap_target, time=after_edge, label=self._snap_target['label'] + ' · ' + tr('帧对齐'))
        drag['preview_in'], drag['preview_out'] = start, end
        beside = self._drag_new_track_index(drag, point, target) if mode == 'move' else None
        key = (target, start, end, tuple(sorted(self.locked_speakers)), beside)
        if key != drag.get('preview_key'):
            drag['preview_key'] = key
            from ..timeline.studio_clip_edit import ClipCollision, preview_clip_edit
            try:
                # Above the top lane there is no track yet: one is made on the drop.
                drag['new_track_index'] = beside if not target else None
                if not target and beside is None:
                    from .timeline_lane_target import OUTSIDE
                    lane = drag.get('lane')
                    raise ValueError(tr(lane.reason if lane is not None and lane.reason else OUTSIDE))
                try:
                    if drag.get('sound'):
                        from ..timeline.audio_clip_trim import preview as preview_clip_edit
                        drag['snapshot'] = preview_clip_edit(self.project, drag)
                    else:
                        drag['snapshot'] = preview_clip_edit(self.project, drag, self.locked_speakers)
                except ClipCollision:
                    # 2026-12-09 (user): a taken spot on another track makes a track beside it, as in Premiere.
                    if beside is None or target == drag['track_id']:
                        raise
                    drag['new_track_index'] = beside
                    drag['snapshot'] = preview_clip_edit(self.project, drag, self.locked_speakers)
                drag['invalid'] = ''
            except (ValueError, KeyError) as exc:
                drag['snapshot'] = None
                drag['new_track_index'] = None
                drag['invalid'] = str(exc)
        cursor = (Qt.CursorShape.ForbiddenCursor if drag.get('invalid') else
                  Qt.SizeHorCursor if mode != 'move' else Qt.ClosedHandCursor)
        if self.cursor().shape() != cursor:
            self.setCursor(cursor)
        tip = str(drag.get('invalid') or drag.get('limit') or '')
        if self.toolTip() != tip:
            self.setToolTip(tip)
        at_edge = point.x() < self.TRACK_HEADER_WIDTH + 24 or point.x() > self._content_right() - 24
        if drag['moved'] and at_edge and not drag.get('limit'):
            self._clip_scroll_timer.start()
        else:
            self._clip_scroll_timer.stop()
        drag.setdefault('update_ms', []).append((perf_counter() - started) * 1000)
        # Moves draw their ghosts and snap marker over the cached lanes.
        # Trims and track swaps still change the cards in the static picture.
        if mode == 'move' and not drag.get('swap_target_id'):
            QWidget.update(self)
        else:
            self.update()

    def _drag_new_track_index(self, drag, point, target):
        """Where in ``video_tracks`` this drag would make a track, or None (``timeline_lane_target``).

        Near the seam between two lanes, above the top lane or under the bottom one: a track
        there. Over another lane: above it for the upper half of the lane, below it for the lower
        half, used when the spot there is taken; the main picture stays the bottom lane. Taking a
        lane's every clip to the place right beside that lane would change nothing: None."""
        project = self.project
        if project is None or not project.video_tracks:
            return None
        from .timeline_lane_target import resolve
        lane = drag.get('lane') or resolve(self, point)
        tracks = [track.id for track in project.video_tracks]
        source = drag['track_id']
        if source not in tracks:
            return None
        if lane.kind == 'new' or (lane.kind == 'track' and lane.track_id != source and lane.index is not None):
            index = lane.index
        else:
            return None
        moving = set(drag.get('group_intervals', {})) | {drag['clip_id']}
        held = {clip.id for track in project.video_tracks if track.id == source for clip in track.clips}
        if held <= moving and index in (tracks.index(source), tracks.index(source) + 1):
            return None
        return index

    def _paint_lane_feedback(self, painter, palette) -> None:
        """Where a dragged clip or file goes, over everything else (2026-12-10, ``timeline_lane_target``)."""
        from . import timeline_lane_target as lanes
        drag = self._clip_drag
        if drag and drag.get('moved') and drag.get('mode') == 'move' and self.project is not None:
            lane, invalid = drag.get('lane'), str(drag.get('invalid') or '')
            index = drag.get('new_track_index')
            # The moved clips where they will land, on the lane they go to.
            delta = int(drag['preview_in']) - int(drag['origin_in'])
            spans = {**drag.get('group_intervals', {}), drag['clip_id']: (drag['origin_in'], drag['origin_out'])}
            names = {clip.id: clip for track in self.project.video_tracks if track.id == drag['track_id']
                     for clip in track.clips}
            assets = {asset.asset_id: asset.display_name for asset in self.project.media_pool}
            ghosts = [(a + delta, b + delta, assets.get(getattr(names.get(key), 'asset_id', ''), ''))
                      for key, (a, b) in spans.items()]
            if invalid:
                lanes.paint(self, painter, palette, lane, invalid=invalid, fallback_track=drag['track_id'])
            elif index is not None:
                shown = lane if lane is not None and lane.kind == 'new' and lane.index == index else lanes.new_at(self, index)
                lanes.paint(self, painter, palette, shown, ghosts=ghosts)
            else:
                target = str(drag.get('target_track_id') or drag['track_id'])
                shown = lanes.LaneTarget('track', track_id=target)
                other = target != drag['track_id']
                lanes.paint(self, painter, palette, shown, ghosts=ghosts,
                            label=lanes.label_for(self.project, shown) if other else '')
                # A linked sound follows as a ghost too. Its actual waveform stays in place.
                snapshot = drag.get('snapshot')
                if snapshot:
                    for track in snapshot[1]:
                        sounds = [(c.timeline_in_ms, c.timeline_out_ms, '') for c in track.clips
                                  if c.linked_video_clip_id in spans]
                        if sounds:
                            lanes.paint(self, painter, palette, lanes.LaneTarget('track', track_id=track.id),
                                        ghosts=sounds)
        preview = getattr(self, '_file_drop_preview', None)
        if preview and self.project is not None:
            lanes.paint(self, painter, palette, preview.get('lane'), ghosts=preview.get('ghosts', ()),
                        label=preview.get('label', ''), invalid=preview.get('message', ''),
                        fallback_track=preview.get('fallback_track', ''))

    def set_file_drop_preview(self, preview) -> None:
        """What a file drag will do here (``file_drop``): lane, ghosts, label or message; None clears it."""
        if preview != getattr(self, '_file_drop_preview', None):
            self._file_drop_preview = preview
            QWidget.update(self)

    def _scroll_clip_drag(self):
        range_drag = self._range_drag
        drag = self._clip_drag or range_drag
        if not drag:
            self._clip_scroll_timer.stop()
            return
        if drag.get('limit'):
            self._clip_scroll_timer.stop()
            return
        x = drag['pointer'].x()
        direction = -1 if x < self.TRACK_HEADER_WIDTH + 24 else 1 if x > self._content_right() - 24 else 0
        if not direction:
            self._clip_scroll_timer.stop()
            return
        width = max(1, self._content_right() - self.TRACK_HEADER_WIDTH)
        penetration = self.TRACK_HEADER_WIDTH + 24 - x if direction < 0 else x - (self._content_right() - 24)
        step = max(1, round(min(16, max(1, penetration * .5)) * self.visible_duration_ms / width))
        start = max(0, self.visible_start_ms + direction * step)
        # Moving beyond the current project tail must be possible. This extent
        # belongs only to the drag viewport, never the persisted timeline.
        if not range_drag:
            limit = start + self.visible_duration_ms
            if drag['mode'] != 'move':
                limit = min(drag['max_out'], limit)
            drag['extent_ms'] = max(self._project_duration_ms, limit)
        before = self.visible_start_ms
        self.set_visible_window(start, self.visible_duration_ms)
        if range_drag:
            self._range_move(drag['pointer'], drag.get('modifiers', Qt.NoModifier))
        if self.visible_start_ms == before:
            self._clip_scroll_timer.stop()

    def _snap_video_interval(self, start, end, drag):
        """Snap one shared displacement. The destination lane owns strong edges."""
        from ..timeline.studio_snap_policy import SAME_LANE_PX, SnapPoint, rank
        held = self._snap_target
        self._snap_target = None
        if not self.snap_enabled or self._snap_bypass:
            return start, end
        threshold = SAME_LANE_PX * self.visible_duration_ms / max(1, self._content_right() - self.TRACK_HEADER_WIDTH)
        moving_ids = set(drag.get('group_intervals', {})) | {drag['clip_id']}
        mode = drag['mode']
        edges = [('left', start), ('right', end)] if mode == 'move' else [('left', start)] if mode == 'trim_left' else [('right', end)]
        target_id = drag.get('target_track_id', drag['track_id']) if mode == 'move' else drag['track_id']
        kind, track = next(((kind, t) for kind, lanes in (('video', self.project.video_tracks), ('audio', self.project.audio_tracks))
                            for t in lanes if t.id == target_id), ('video', None))
        lane = (kind, target_id)                # a sound's own end snaps too (2026-12-17)
        candidates = {SnapPoint(0, '时间轴零点'), SnapPoint(self.playhead_ms, '播放头')}
        from .shot_overlay import near
        for _, value in edges:
            candidates.update(SnapPoint(t, label) for t, label in near(self, value, threshold * 1.5))
        from ..timeline.media_lane_index import index_for
        for kind, tracks in (('video', self.project.video_tracks), ('audio', self.project.audio_tracks)):
            for source in tracks:
                index = index_for(self.project, source)
                for _, value in edges:
                    for target, clip, ending in index.near(value, threshold * 1.5):
                        if clip.id not in moving_ids and getattr(clip, 'linked_video_clip_id', '') not in moving_ids:
                            candidates.add(SnapPoint(target, f"{source.id} 片段{'结尾' if ending else '开头'}",
                                                     (kind, source.id)))
        sequence = sequence_of(self.project)
        candidates.update(SnapPoint(m.time_ms, f'标记 {m.label}') for m in sequence.markers)
        from ..timeline.studio_media_pool import primary_video_track_id
        if not (drag['track_id'] == primary_video_track_id(self.project) and sequence.is_identity()):
            for cue in self.visible_cues():
                if not any(cue.id.endswith('#' + key) for key in moving_ids):
                    subtitle = ('subtitle', cue.speaker_id)
                    candidates.update((SnapPoint(cue.start_ms, '字幕开头', subtitle),
                                       SnapPoint(cue.end_ms, '字幕结尾', subtitle)))

        def legal(a, b):
            if a < 0 or b <= a or (mode != 'move' and (a < drag['min_in'] or b > drag['max_out'])):
                return False
            delta = a - drag['origin_in']
            intervals = [(a,b)]
            if mode == 'move':
                intervals = [(x+delta,y+delta) for x,y in drag.get('group_intervals',{}).values()] or intervals
            return all(x >= 0 and not any(c.id not in moving_ids and x < c.timeline_out_ms and y > c.timeline_in_ms
                                          for c in (track.clips if track is not None else ())) for x,y in intervals)

        options = []
        for edge, value in edges:
            for target in candidates:
                if not self.visible_start_ms <= target.time <= self.visible_start_ms + self.visible_duration_ms:
                    continue
                priority = rank(target, value, lane, threshold, held=held, moving_edge=(lane, edge))
                if priority is None:
                    continue
                delta = target.time - value
                a = start + delta if mode == 'move' or edge == 'left' else start
                b = end + delta if mode == 'move' or edge == 'right' else end
                if legal(a, b):
                    key = (*priority, target.time, edge, target.label, target.lane or ('', ''))
                    options.append((key, target, edge, a, b))
        if options:
            _, target, edge, start, end = min(options, key=lambda option: option[0])
            self._snap_target = target.guide((lane, edge))
        return start, end

    def _puppet_fold(self, track_id, clip_id, effects):
        """The arrow before a clip's name: None for no puppet, else whether its parts' rows are open."""
        if not effects or 'puppet' not in effects or getattr(self, '_fx_page', None) is None:
            return None
        if self.puppet_rows is None:
            from .timeline_puppet_rows import of
            of(self)
        return self.puppet_rows.fold(track_id, clip_id)

    def _paint_video_lanes(
        self,
        painter: QPainter,
        palette: TimelinePalette,
        *,
        sequence,
        visible_segments,
    ) -> None:
        """Paint every video lane (headers + clips) in stable z order.

        主渲染路径与视频区快速重绘路径共用——快速路径此前只画播放头，
        局部 invalidation 命中时泳道内容（含轨道头图标）会被背景清除。
        """

        video_rects = self._video_track_rects()
        from .timeline_lane_target import painting_snapshot
        snapshot = painting_snapshot(self._clip_drag)
        tracks = list(self.project.video_tracks) if self.project else []
        from ..timeline.media_lane_index import LaneIndex, index_for
        # The cutout cache identifies masks by reference. Keep unchanged lanes
        # (and their mask records) alive instead of repainting detached copies.
        preview_track = preview_index = None
        if snapshot:
            if not self._clip_drag.get('sound'):
                target = self._clip_drag['track_id']
                preview_track = next(track for track in snapshot[0] if track.id == target)
                tracks = [preview_track if track.id == target else track for track in tracks]
                # Never put ephemeral track IDs in the project's revision cache.
                # Python can reuse them for a different lane on the next move.
                preview_index = LaneIndex(preview_track.clips)
            sequence = snapshot[3]
            visible_segments = sequence.segments
        def lane_index(track):
            return preview_index if track is preview_track else index_for(self.project, track)

        from ..timeline.studio_media_pool import primary_video_track_id

        primary_track_id = primary_video_track_id(self.project) if self.project else ""
        primary = next(
            (track for track in tracks if track.id == primary_track_id),
            tracks[0] if tracks else None,
        )
        primary_id = primary.id if primary is not None else "V1"
        offline_sources = {asset.canonical_source for asset in self.project.media_pool if asset.offline} if self.project else set()
        thumbnails = self._thumbnails if self.filmstrip_visible else None
        if thumbnails is not None:
            from .video_filmstrip import FilmstripView,filmstrip_lod_ms
            from .media_clip_folder import card_band,clip_shape,thumbnail_cells,thumbnail_height
            view_left=self.TRACK_HEADER_WIDTH+1;view_right=self._content_right()-1
            view_width=max(1,view_right-view_left)
            # A small card can request one full-width thumbnail. Include
            # that cell and the existing prefetch area before culling clips.
            cell_margin=max((rect.height() for rect in video_rects.values()),default=0)*16/9+4
            fetch_start=self._x_to_time(view_left-view_width*.15-cell_margin)-1
            fetch_end=self._x_to_time(view_right+view_width*.15+cell_margin)+1
            views=[]
            damage = {}
            def collect(path,tin,tout,sin,sout,track_id,owner):
                if not path or tout<=tin:return
                # FLV 的优化副本路由在 FilmstripCache 解码端内部完成：
                # key/身份统一基于 canonical 路径（paint 查询的就是它），
                # 此前 collect 侧路由到 optimized/proxy 身份导致两边身份
                # 永不相等、解码出的格子永远画不上。
                rect=video_rects.get(track_id,QRectF())
                if rect.bottom()<0 or rect.top()>=self.height():return
                left,right=self._time_to_x(tin),self._time_to_x(tout)
                # 2026-11-23: request exactly the clip card's pinned
                # first/last/even cells (the painter asks for the same times).
                shape=clip_shape(left,right,*card_band(rect),self.TRACK_HEADER_WIDTH,self._content_right())
                lod=filmstrip_lod_ms((right-left)*1000/max(1,sout-sin),thumbnail_height(shape))
                visible=tuple(t for _cell,t in thumbnail_cells(shape,sin,sout,view_left,view_right,lod))
                nearby=tuple(t for _cell,t in thumbnail_cells(shape,sin,sout,view_left-view_width*.15,view_right+view_width*.15,lod) if t not in visible)
                if right >= view_left - 1 and left <= view_right + 1:
                    # A newly available sample can also fill neighbouring cells
                    # using nearest-sample fallback, including repeated clips.
                    box = QRectF(left - 2, rect.top(), right - left + 4, rect.height()).toAlignedRect()
                    damage.setdefault(thumbnails.identity(path), []).append(box.intersected(
                        QRect(view_left - 1, 0, view_width + 2, self.height())))
                if visible or nearby:
                    focus=sin+max(0,min(tout-tin,self.playhead_ms-tin))*(sout-sin)/(tout-tin)
                    token=f'{id(self.project):x}:{self.project.project_id}:{track_id}:{owner}'
                    views.append(FilmstripView(path,visible,nearby,int(focus),token,int(sin),int(sout),lod))
            # The paint window includes the filmstrip prefetch margin.
            # A temporary drag sequence has no committed index of its own.
            from ..timeline.studio_edit_sequence import runtime_of
            runtime = runtime_of(self.project) if not snapshot and self.project else None
            visible_sources = (runtime.visible_segments(fetch_start,fetch_end)
                               if runtime is not None and runtime.sequence is sequence
                               else sequence.segments)
            for segment in visible_sources:
                if segment.timeline_out_ms<fetch_start or segment.timeline_in_ms>fetch_end:
                    continue
                if (segment.source_path or sequence.source_path) in offline_sources:
                    continue
                collect(segment.source_path or sequence.source_path,segment.timeline_in_ms,segment.timeline_out_ms,
                        segment.source_in_ms,segment.source_out_ms,primary_id,segment.id)
            media={asset.asset_id:asset for asset in self.project.media_pool} if self.project else {}
            for item in tracks:
                if item is primary:continue
                visible = lane_index(item).window(fetch_start,fetch_end)
                for clip in visible:
                    if clip.timeline_out_ms<fetch_start or clip.timeline_in_ms>fetch_end:
                        continue
                    asset=media.get(clip.asset_id)
                    if asset and not asset.offline:
                        collect(asset.canonical_source,clip.timeline_in_ms,clip.timeline_out_ms,clip.source_in_ms,clip.source_out_ms,item.id,clip.id)
            self._filmstrip_damage = damage
            thumbnails.set_view(views)
        # 2026-11-09 (user screenshot): a project without video tracks has no
        # lane rect; painting the primary header into QRectF() put a clipped
        # "V1" over the ruler corner.
        from functools import cache
        from ..timeline.clip_matte import Links
        from ..timeline.held_pictures import made_layer
        mattes = cache(lambda: Links(tracks))       # 2026-12-11: worked out only when a clip shown has a matte mark
        # Zoom and pan patches copy the fixed column from the exact picture.
        # Avoid laying out labels and drawing controls outside the area copied back.
        paint_header = self._patch_needs_headers()
        if primary is not None and primary_id in video_rects and self._patch_intersects(video_rects[primary_id]):
            rates = {}
            paint_video_track(
                painter,
                sequence,
                palette,
                video_rects.get(primary_id, self._video_track_rect()),
                self.TRACK_HEADER_WIDTH,
                self._content_right(),
                self._time_to_x,
                self.selected_segment_id,
                thumbnails,
                sequence.video_track_locked,
                self._hover_header_action == (f"video:{primary_id}", "locked"),
                self.thumbnail_requests_enabled,
                set(self.selected_segment_ids),
                visible_segments,
                track_id=primary_id,
                track_name=primary.name if primary is not None else "视频",
                enabled=primary.enabled if primary is not None else True,
                muted=primary.muted if primary is not None else False,
                hovered_action=(
                    self._hover_header_action[1]
                    if self._hover_header_action and self._hover_header_action[0] == f"video:{primary_id}"
                    else ""
                ),
                paint_header=paint_header,
                outline=False,
                role_label=self._video_header_role(primary_id) if paint_header else "",
                paint_stats=getattr(self, '_paint_item_counts', None),
                offline_sources=offline_sources,
                damage=getattr(self, '_partition_time_window', None),
                effects=_visible_effects(primary.clips, visible_segments, rates),
                rates=rates,
                mattes=mattes,
                folds=self._puppet_fold,
                names={asset.canonical_source: asset.display_name for asset in self.project.media_pool if made_layer(asset)},
            )
        assets = {asset.asset_id: asset for asset in self.project.media_pool} if self.project else {}
        for track in (item for item in tracks if item is not primary):
            if not self._patch_intersects(video_rects[track.id]):
                continue
            paint_project_video_track(
                painter,
                track,
                assets,
                palette,
                video_rects[track.id],
                self.TRACK_HEADER_WIDTH,
                self._content_right(),
                self._time_to_x,
                visible_clips=lane_index(track).window(self.visible_start_ms-1,
                    self.visible_start_ms+self.visible_duration_ms+1),
                thumbnails=thumbnails,
                request_missing_thumbnails=self.thumbnail_requests_enabled,
                clip_preview={},
                hovered_action=(
                    self._hover_header_action[1]
                    if self._hover_header_action and self._hover_header_action[0] == f"video:{track.id}"
                    else ""
                ),
                paint_header=paint_header,
                role_label=self._video_header_role(track.id) if paint_header else "",
                paint_stats=getattr(self, '_paint_item_counts', None),
                mattes=mattes,
                folds=self._puppet_fold,
            )
        # Where a moved clip goes is drawn over everything by _paint_lane_feedback (2026-12-10).
        if self._track_reorder_drag and self._track_reorder_drag.get("target_track_id"):
            highlight = self._video_track_rect(str(self._track_reorder_drag["target_track_id"]))
            painter.fillRect(
                QRectF(0, highlight.top(), self._content_right(), highlight.height()),
                QColor(palette.header_hover),
            )
        if self._segment_drag and self._segment_drag.get("target_track_id"):
            # 主轨 segment 上移的落点泳道高亮（与轨道换序同款提示）。
            highlight = self._video_track_rect(str(self._segment_drag["target_track_id"]))
            painter.fillRect(
                QRectF(0, highlight.top(), self._content_right(), highlight.height()),
                QColor(palette.header_hover),
            )
        swap_source = ""
        swap_target = ""
        if self._clip_drag and self._clip_drag.get("swap_target_id"):
            # 四十八轮（agy 评审）：拖片段到主轨泳道=层级对调待定。反馈必须是
            # 整轨级联动（双泳道高亮+交界指示条），只画幽灵片段会被读成
            # "插入到这个时间点"——用户上一轮正是这么误解的。
            swap_source = str(self._clip_drag.get("track_id") or "")
            swap_target = str(self._clip_drag.get("swap_target_id") or "")
        if swap_source and swap_target:
            source_rect = video_rects.get(swap_source, QRectF())
            target_rect = video_rects.get(swap_target, QRectF())
            for rect in (source_rect, target_rect):
                if rect.isEmpty():
                    continue
                painter.fillRect(
                    QRectF(0, rect.top(), self._content_right(), rect.height()),
                    QColor(58, 134, 255, 25),
                )
            if not source_rect.isEmpty() and not target_rect.isEmpty():
                top = min(source_rect.bottom(), target_rect.bottom())
                bottom = max(source_rect.top(), target_rect.top())
                divider_y = round((top + bottom) / 2.0)
                badge = QRectF(self._content_right() / 2.0 - 118, divider_y - 13, 236, 26)
                painter.setPen(QPen(QColor("#3A86FF"), 1.5))
                painter.setBrush(QColor(30, 30, 35, 220))
                painter.drawRoundedRect(badge, 13, 13)
                painter.setPen(QColor(Qt.GlobalColor.white))
                painter.drawText(
                    badge,
                    Qt.AlignmentFlag.AlignCenter,
                    f"⇄ 松手交换 {swap_source}/{swap_target} 层级",
                )

    def _video_header_role(self, track_id: str) -> str:
        """四十八轮（agy）：轨道头角色徽标——用户不知道谁盖谁。"""

        if not self.project:
            return ""
        from ..timeline.studio_media_pool import primary_video_track_id

        if track_id == primary_video_track_id(self.project):
            return tr("主画面·底层")
        tracks = list(self.project.video_tracks)
        if len(tracks) > 1 and tracks and track_id == tracks[-1].id:
            return "顶层·覆盖"
        return ""

    def _paint_video_lane_headers(
        self,
        painter: QPainter,
        palette: TimelinePalette,
        dirty: QRect,
    ) -> None:
        """Repaint video-lane headers intersecting ``dirty`` (header-column fast path)."""
        from ..timeline.studio_clip_edit import video_track_locked

        if self.project is None:
            return
        from ..timeline.studio_media_pool import primary_video_track_id

        sequence = sequence_of(self.project)
        primary_id = primary_video_track_id(self.project)
        tracks = {track.id: track for track in self.project.video_tracks}
        for track_id, rect in self._video_track_rects().items():
            lane_header = QRectF(rect.left(), rect.top(), self.TRACK_HEADER_WIDTH, rect.height())
            if not lane_header.intersects(QRectF(dirty)):
                continue
            track = tracks.get(track_id)
            is_primary = track_id == primary_id
            paint_video_track_header(
                painter,
                palette,
                rect,
                track_id=track_id,
                track_name=track.name if track is not None else track_id,
                enabled=track.enabled if track is not None else True,
                muted=track.muted if track is not None else False,
                locked=(
                    video_track_locked(self.project, track)
                    if track is not None else False
                ),
                hovered_action=(
                    self._hover_header_action[1]
                    if self._hover_header_action and self._hover_header_action[0] == f"video:{track_id}"
                    else ""
                ),
                role_label=self._video_header_role(track_id),
            )
        if self._puppets_open:
            self.puppet_rows.paint(painter, palette)
