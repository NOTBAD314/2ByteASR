"""Timeline hit testing: what is under the pointer, snapping, razor and merge targets.

Part of ``WaveformTimeline`` (see ``studio_timeline.py``).
"""

from __future__ import annotations

from .studio_track_header import action_at
from PySide6.QtCore import QPoint, QRectF, Qt
from PySide6.QtGui import QRegion
from PySide6.QtWidgets import QWidget
from .studio_cue_table import _speaker_name
from ..timeline.studio_edit_sequence import sequence_of
from ..projects.studio_project import StudioCue
from ..i18n import tr
from ..timeline.timeline_cue_gesture import preview_intervals


class TimelineHitTestingMixin:
    def _audio_track_at(self, point: QPoint) -> str:
        for track_id, rect in self._audio_track_rects().items():
            if rect.contains(point):
                return track_id
        return ""

    @staticmethod
    def _audio_header_action_at(x: float, y=None, row=None) -> str:
        return action_at('audio', x, y, row)

    def _video_track_at(self, point: QPoint) -> str:
        """The video lane under ``point``; a puppet's open rows are part of the lane above them."""
        for track_id, rect in self._lanes_with_rows().items():
            if rect.contains(point):
                return track_id
        return ""

    def _video_clip_at(self, track_id: str, timeline_ms: int):
        if not self.project:
            return None
        track = next(
            (item for item in self.project.video_tracks if item.id == track_id),
            None,
        )
        if track is None:
            return None
        from ..timeline.native_intervals import media
        matches = media(self, track, timeline_ms, timeline_ms + 1)
        if matches is not None:
            return matches[-1] if matches else None
        clips = track.clips
        if len(clips) >= 64 and not self._clip_drag:
            from ..timeline.media_lane_index import index_for
            clips = index_for(self.project, track).window(timeline_ms, timeline_ms + 1)
        return next(
            (
                clip
                for clip in reversed(clips)
                if clip.timeline_in_ms <= timeline_ms < clip.timeline_out_ms
            ),
            None,
        )

    def _video_clip_near(self, track_id: str, x: float, zones=('move',)):
        """The clip at ``x`` on a video lane, or the few-pixel clip whose zone reaches there (``_clip_zone``)."""
        clip = self._video_clip_at(track_id, self._x_to_time(x))
        if clip is None and self.project is not None:
            track = next((item for item in self.project.video_tracks if item.id == track_id), None)
            clip = self._narrow_clip_near(track.clips, x, zones) if track is not None else None
        return clip

    def _group_row_at(self, point) -> tuple[str, QRectF] | None:
        """('group' | 'group_header', rect) when ``point`` is on the group's own row."""
        for kind, _key, rect in self._row_layout()[3]:
            if kind != "speaker" and rect.contains(point):
                return kind, rect
        return None

    def _translation_candidates_at(self, point):
        if not self.project or point.x() < self.TRACK_HEADER_WIDTH or not self._track_viewport().contains(point):
            return []
        track = self._track_layout()[1]
        if track is None or not track.contains(point):
            return []
        # Half-open time intervals avoid binding a shared edge to two cues.
        time_ms = self._x_to_time(point.x())
        return [cue for cue in self._cues_intersecting(time_ms, time_ms + 1)
                if cue.start_ms < self.visible_start_ms + self.visible_duration_ms
                and self._subtitle_cue_visible(cue, 'translation')]

    def _resolve_translation_at(self, point, *, choose=False):
        candidates = self._translation_candidates_at(point)
        selected = next((cue for cue in candidates if cue.id == self.explicit_subtitle_id == self.selected_id
                         and self.selection_scope.contains(cue.id)), None)
        if selected is not None:
            return selected
        if len(candidates) == 1:
            return candidates[0]
        if choose and candidates:
            from .studio_translation_edit import choose_cue
            return choose_cue(self, candidates)
        return None

    def _cue_at(self, point: QPoint) -> tuple[StudioCue | None, str]:
        if not self.project or point.x() < self.TRACK_HEADER_WIDTH:
            return None, ""
        if not self._track_viewport().contains(point):
            return None, ""
        speaker_rects, translation, _waveform = self._track_layout()
        if translation and translation.contains(point):
            return self._resolve_translation_at(point), "translation"
        # Search the existing interval index, including long overlaps and
        # live drag previews. Round out by 1 ms at both ends: resize handles
        # include their exact 10 px boundary, interval queries are half-open.
        reach = 10
        start = max(self.visible_start_ms, self._x_to_time(point.x() - reach) - 1)
        end = min(self.visible_start_ms + self.visible_duration_ms, self._x_to_time(point.x() + reach) + 1)
        visible = self._cues_intersecting(start, end)
        # The active cue wins ties when neighboring blocks touch. This keeps
        # the selected cue recoverable while dragging it back from an overlap.
        ordered = sorted(visible, key=lambda cue: cue.id != self.selected_id)
        edge_hits = []
        bodies = []
        eyes = {}
        for cue in ordered:
            track = speaker_rects.get(cue.speaker_id)
            if not track or not track.contains(point):
                continue
            track = self._cue_band(cue, track)
            if not track.contains(point):
                continue
            if cue.speaker_id not in eyes:
                eyes[cue.speaker_id] = self._subtitle_cue_visible(cue)
            if not eyes[cue.speaker_id]:
                continue
            left = self._time_to_x(cue.start_ms)
            right = self._time_to_x(cue.end_ms)
            # Qt event coordinates are logical pixels. The whole edge is a
            # target, including 10px outside the painted block; dots are only
            # decoration. All edges take priority over any neighboring body.
            if track.top()+7 <= point.y() <= track.bottom()-7:
                for edge, x in (("left", left), ("right", right)):
                    distance = abs(point.x()-x)
                    if distance <= reach:
                        edge_hits.append((distance, cue.id != self.selected_id, cue, edge))
            if left <= point.x() <= right:
                bodies.append(cue)
        if edge_hits:
            _distance, _inactive, cue, edge = min(edge_hits, key=lambda hit: (hit[0], hit[1]))
            return cue, edge
        if bodies:
            return bodies[0], "move"
        return None, ""

    def _merge_neighbor(self, anchor_id: str, direction: int) -> StudioCue | None:
        """Previous/next cue in time order.

        Another speaker's caption that overlaps the anchor (simultaneous
        speech) is skipped; a sequential one stays mergeable (diarization fix).
        """
        from ..timeline.studio_timing import merge_neighbor_allowed
        row = self._timeline_row_by_id.get(anchor_id)
        anchor = self._timeline_cue_by_id.get(anchor_id)
        if row is None or anchor is None:
            return None
        step = 1 if direction > 0 else -1
        index = row + step
        while 0 <= index < len(self._cues_by_start):
            cue = self._cues_by_start[index]
            if merge_neighbor_allowed(anchor, cue):
                return cue
            index += step
        return None

    def _nearest_cue_for_razor(self, milliseconds: int, speaker_id: str = "") -> StudioCue | None:
        """Cue under the play position, else the chronologically nearest one.

        With ``speaker_id`` only that subtitle track is considered, so a cut
        never lands on another speaker's overlapping caption.
        """
        value = int(milliseconds)
        if not getattr(self, "_timing_preview", None) and (
                getattr(self, "_native_caption", None) or getattr(self, "_caption_tree", None) is not None):
            for cue in self._cues_intersecting(value, value + 1):
                if (not speaker_id or cue.speaker_id == speaker_id) and self._subtitle_cue_visible(
                        cue, self.active_subtitle_layer):
                    return cue
        cues = [cue for cue in self._cues_by_start if not speaker_id or cue.speaker_id == speaker_id]
        # Visibility depends on the speaker only; one ask per speaker instead
        # of one per cue (2026-12-07: 0.5 s per cut on 10,000 cues).
        eyes = {}
        def visible(cue):
            eye = eyes.get(cue.speaker_id)
            if eye is None:
                eye = eyes[cue.speaker_id] = bool(self._subtitle_cue_visible(cue, self.active_subtitle_layer))
            return eye
        cues = [cue for cue in cues if visible(cue)]
        for cue in cues:
            if cue.start_ms <= value < cue.end_ms:
                return cue
        return min(
            cues,
            key=lambda cue: min(abs(value - cue.start_ms), abs(value - cue.end_ms)),
            default=None,
        )

    def _razor_target_at(self, x: float, speaker_id: str) -> StudioCue | None:
        """The cue body under ``x`` on one subtitle track (selected wins)."""
        if not speaker_id or speaker_id in self.hidden_speakers:
            return None
        value = self._x_to_time(x)
        found = None
        for cue in self._cues_intersecting(value, value + 1):
            if cue.speaker_id == speaker_id and cue.start_ms <= value < cue.end_ms and self._subtitle_cue_visible(cue):
                if found is None or cue.id == self.selected_id:
                    found = cue
        return self._timeline_cue_by_id.get(found.id, found) if found is not None else None

    def _razor_alignment(self, cue: StudioCue) -> tuple[tuple, str]:
        """Measured words for one cue revision, resolved once per hover.

        Keyed by the project revision and the cue's own text/interval, so an
        edit, undo or background change never reuses stale indices.
        """
        runtime = getattr(self.project, "_studio_state_runtime", None)
        key = (id(self.project), getattr(runtime, "revision", 0), cue.id, cue.text, cue.start_ms, cue.end_ms)
        cached = self._razor_alignment_cache.get(key)
        if cached is None:
            from ..timeline.studio_timing import split_alignment
            # A mutable caption-bank loan retires save ownership, which can
            # expand the entire edit journal during a single pointer move.
            from ..projects.document_read import evidence_view, published_root
            from ..projects.save_ownership import access
            with access(self.project):
                root = published_root(self.project)
                source = evidence_view(self.project)
                # caption_timeline's header includes the entire source archive.
                # Independent alignment only consumes this cue's two banks.
                if (root is not None and self.project.render_settings.get('_cue_domain') == 'timeline'
                        and 'caption_timeline' in source.studio_state):
                    from types import SimpleNamespace
                    receipt, override = root.row_state(cue.id)
                    source = SimpleNamespace(render_settings=self.project.render_settings,
                        asr_evidence=self.project.asr_evidence,
                        studio_state={'caption_timeline': {'instances': {cue.id: receipt or {}}},
                                      'term_word_overrides': {cue.id: override or {}}})
                cached = split_alignment(cue, source)
            if len(self._razor_alignment_cache) > 64:
                self._razor_alignment_cache.clear()
            self._razor_alignment_cache[key] = cached
        return cached

    def _razor_resolution(self):
        """Resolution of the active razor drag, else of the hover."""
        state = self._razor_drag if self._razor_drag is not None else self._razor_hover
        if state is None or self.project is None:
            return None
        cue = self._timeline_cue_by_id.get(str(state["cue_id"]))
        if cue is None:
            return None
        runtime = getattr(self.project, "_studio_state_runtime", None)
        key = (str(state["cue_id"]), int(state["split_ms"]), bool(state.get("bypass_snap")),
               self.snap_enabled, int(self.playhead_ms), self.visible_start_ms, self.visible_duration_ms,
               getattr(runtime, "revision", 0), cue.text, cue.start_ms, cue.end_ms,
               cue.speaker_id in self.locked_speakers)
        if self._razor_resolved is not None and self._razor_resolved[0] == key:
            return self._razor_resolved[1]
        from . import timeline_razor
        resolution = timeline_razor.resolve(self, cue, int(state["split_ms"]),
                                            bypass_snap=bool(state.get("bypass_snap")))
        self._razor_resolved = (key, resolution)
        return resolution

    def _refresh_razor_preview(self) -> None:
        """Repaint only the previous and the current razor preview regions."""
        from . import timeline_razor
        current = timeline_razor.region(self, self._razor_resolution())
        QWidget.update(self, self._razor_painted | current)
        self._razor_painted = current

    def _clear_razor_preview(self) -> None:
        self._clear_media_razor()
        if self._razor_drag is None and self._razor_hover is None:
            return
        self._razor_drag = None
        self._razor_hover = None
        self._razor_resolved = None
        QWidget.update(self, self._razor_painted)
        self._razor_painted = QRegion()

    def _update_razor_hover(self, point: QPoint, modifiers) -> None:
        if self._update_media_razor(point, modifiers):
            if self._razor_hover is not None:
                self._razor_hover = None
                self._razor_resolved = None
                self._refresh_razor_preview()
            return
        cue = self._razor_target_at(point.x(), self._speaker_at(point)) if point.x() >= self.TRACK_HEADER_WIDTH else None
        if cue is None:
            if self._razor_hover is not None:
                self._razor_hover = None
                self._razor_resolved = None
                self._refresh_razor_preview()
            return
        self._razor_hover = {
            "cue_id": cue.id,
            "split_ms": self._x_to_time(point.x()),
            "pointer_x": point.x(),
            "bypass_snap": bool(modifiers & Qt.KeyboardModifier.AltModifier),
        }
        self._refresh_razor_preview()

    def _start_razor_drag(self, cue_id: str, x: float, modifiers=None) -> None:
        hover = self._razor_hover or {}
        pointer_ms = self._x_to_time(x)
        if hover.get('cue_id') == cue_id and abs(float(hover.get('pointer_x', x + 2)) - x) <= 1:
            pointer_ms = int(hover['split_ms'])
        self._razor_drag = {
            "cue_id": cue_id,
            "speaker_id": getattr(self._timeline_cue_by_id.get(cue_id), "speaker_id", ""),
            "origin_x": x,
            "pressed_ms": pointer_ms,
            "split_ms": pointer_ms,
            "bypass_snap": bool(hover.get("bypass_snap")) if modifiers is None else bool(modifiers & Qt.AltModifier),
            "moved": False,
        }
        self.interaction_changed.emit(True)
        self._refresh_razor_preview()

    def _snap_cues(self, value, threshold, moving_id, held):
        """Candidate provider only. Ranking and overlap policy stay here."""
        return self._cues_intersecting(value - threshold * 2, value + threshold * 2)

    def _snap_time(self, value: int, moving_id: str) -> int:
        if not self.snap_enabled or self._snap_bypass:
            self._snap_target = None
            return int(value)
        from ..timeline.studio_snap_policy import SAME_LANE_PX, SnapPoint, rank
        content_width = max(1, self._content_right() - self.TRACK_HEADER_WIDTH)
        threshold = SAME_LANE_PX * self.visible_duration_ms / content_width
        held, self._snap_target = self._snap_target, None
        original = self._drag_originals.get(moving_id) if self._drag else None
        speaker = (self._drag_speaker_preview or original.speaker_id) if original else ''
        lane = ('subtitle', speaker) if speaker else None
        candidates = [SnapPoint(self.playhead_ms, '播放头')]
        from .shot_overlay import near
        candidates.extend(SnapPoint(t, label) for t, label in near(self, value, threshold * 1.75))
        if self.project:
            for cue in self._snap_cues(value, threshold, moving_id, held):
                if cue.id != moving_id and cue.id not in self._drag_originals:
                    name = _speaker_name(self.project, cue.speaker_id)
                    source = ('subtitle', cue.speaker_id)
                    candidates.extend((SnapPoint(cue.start_ms, f'{name} 轨 · 字幕开头', source, cue.id, 'left'),
                                       SnapPoint(cue.end_ms, f'{name} 轨 · 字幕结尾', source, cue.id, 'right')))
            from ..timeline.media_lane_index import index_for
            for kind, tracks in (('video', self.project.video_tracks), ('audio', self.project.audio_tracks)):
                for track in tracks:
                    for time, clip, ending in index_for(self.project, track).near(value, threshold * 1.75):
                        candidates.append(SnapPoint(time, f"{track.name or track.id} 素材{'结尾' if ending else '开头'}",
                                                    (kind, track.id)))
            sequence = sequence_of(self.project)
            if sequence:
                if not self.project.video_tracks:
                    for segment in sequence.segments:
                        candidates.extend((SnapPoint(segment.timeline_in_ms, 'V1 视频切点'),
                                           SnapPoint(segment.timeline_out_ms, 'V1 视频切点')))
                for marker in sequence.markers:
                    candidates.append(SnapPoint(marker.time_ms, f'标记 {marker.label}'))
        options = []
        moving = (lane, moving_id)
        for target in candidates:
            if not self.visible_start_ms <= target.time <= self.visible_start_ms + self.visible_duration_ms:
                continue
            priority = rank(target, value, lane, threshold, held=held if self._drag else None,
                            moving_edge=moving, release=1.75)
            if priority is not None and self._valid_snap(target.time, moving_id):
                options.append((priority, target))
        if options:
            nearest = min(options, key=lambda item: item[0])[1]
            if self._drag:
                self._snap_target = nearest.guide(moving)
            return nearest.time
        return value

    def _valid_snap(self, target, moving_id):
        if not self._drag or not self._drag_originals:
            return True
        original = self._drag_originals.get(moving_id)
        if original is None:
            return False
        mode = self._drag[1]
        edge = original.end_ms if mode == "right" else original.start_ms
        proposed = preview_intervals(self._drag_originals, moving_id, mode, target-edge,
                                     target_speaker=self._drag_speaker_preview,
                                     speaker_rows=self._speaker_rows(), locked_speakers=self.locked_speakers)
        anchor = proposed[moving_id]
        if (anchor.end_ms if mode == "right" else anchor.start_ms) != target:
            return False  # minimum duration / zero boundary clipped the target
        for key, value in proposed.items():
            before = self._drag_originals[key]
            for other in self._cues_intersecting(value.start_ms, value.end_ms):
                if other.id in proposed or other.speaker_id != value.speaker_id:
                    continue
                overlaps = min(value.end_ms, other.end_ms) > max(value.start_ms, other.start_ms)
                already = min(before.end_ms, other.end_ms) > max(before.start_ms, other.start_ms)
                if overlaps and not already:
                    return False
        return True

    def _speaker_at(self, point: QPoint) -> str:
        _speaker_rects, translation, _waveform, rows = self._row_layout()
        if translation is not None and translation.contains(point):
            return ""
        for kind, key, rect in rows:
            if not rect.contains(point):
                continue
            if kind == "speaker":
                return key
            if kind == "group":
                return self._group_speaker_at(point, rect)
            return ""
        return ""

    def _group_speaker_shift(self, drag, point) -> dict[str, str]:
        """{cue id: new speaker} while selected lines are dragged up or down (2026-11-20): every
        line moves by the rows the pointer moved, keeping their layout. Only for a selection of
        original-layer lines; a copy has its own rule (``_group_copy_speakers``)."""
        if drag.get('copy'):
            return self._group_copy_speakers(drag, point)
        selection = drag.get('selection')
        origin = drag.get('origin_speaker') or ''
        if (not origin or selection is None or selection.video_ids or selection.audio_ids
                or not selection.cue_ids or getattr(selection, 'subtitle_layer', 'original') == 'translation'):
            return {}
        target = self._speaker_at(point)
        if not target:
            return dict(drag.get('speakers') or {})       # between rows: keep the last place
        from ..timeline.subtitle_track_drag import shifted_speakers
        speakers = {key: cue.speaker_id for key in selection.cue_ids
                    if (cue := self._timeline_cue_by_id.get(key)) is not None and cue.speaker_id not in self.locked_speakers}
        return shifted_speakers(speakers, self._speaker_rows(), origin, target, self.locked_speakers)

    def _group_copy_speakers(self, drag, point) -> dict[str, str]:
        """{caption id: track} for an Alt copy of captions held over a subtitle track.

        Lines of one track all go to the track under the pointer; lines of several keep their distance, counted
        from the line that was pressed. Empty: every copy goes where it went before (its own track, or a new
        translation track). ``drag['refused']`` says why nothing may be put down here; a copy never lands on
        another track than the one it is shown on."""
        selection = drag['selection']
        drag['refused'] = ''
        if selection.video_ids or selection.audio_ids or not selection.cue_ids:
            return {}
        translated = getattr(selection, 'subtitle_layer', 'original') == 'translation'
        lane = self._track_layout()[1] if translated else None
        if lane is not None and lane.contains(point):
            return {}
        rows, target = self._speaker_rows(), self._speaker_at(point)
        if target not in rows:                              # between rows: keep the last place
            drag['refused'] = drag.get('last_refused', '')
            return dict(drag.get('speakers') or {})
        own = {key: cue.speaker_id for key in selection.cue_ids
               if (cue := self._timeline_cue_by_id.get(key)) is not None}
        tracks = set(own.values())
        if len(tracks) == 1:
            landing = dict.fromkeys(own, target)
        else:
            anchor = own.get(drag.get('pressed'), drag.get('origin_speaker') or '')
            shift = rows.index(target) - rows.index(anchor) if anchor in rows else None
            places = {key: rows.index(speaker) + shift if shift is not None and speaker in rows else -1
                      for key, speaker in own.items()}
            if shift == 0 and not translated:
                landing = dict(own)
            elif all(0 <= place < len(rows) for place in places.values()):
                landing = {key: rows[place] for key, place in places.items()}
            else:
                landing = {}
                drag['refused'] = '有字幕会超出字幕轨道，未复制'
        if set(landing.values()) & set(self.locked_speakers):
            landing, drag['refused'] = {}, tr('轨道已锁定，请先解锁')
        drag['last_refused'] = drag['refused']
        return {} if landing == own and not translated else landing

    def _group_speaker_at(self, point, rect: QRectF) -> str:
        """Speaker under the pointer on the shared secondary row: the owner of
        the line there. While a line is dragged, the dragged line's own
        speaker if it is a member (a drag never hands a line to another
        member), else no target (the line keeps its last real row)."""
        if self._drag:
            cue = self._timeline_cue_by_id.get(self._drag[0])
            return cue.speaker_id if cue is not None and cue.speaker_id in self._group_members else ""
        at = self._x_to_time(point.x())
        for cue in self._cues_intersecting(at, at + 1):
            if cue.speaker_id in self._group_members and self._cue_band(cue, rect).contains(point):
                return cue.speaker_id
        return ""

    def _update_header_hover(
        self,
        before: tuple[str, str] | None,
        after: tuple[str, str] | None,
    ) -> None:
        dirty = self._header_hover_rect(before).united(self._header_hover_rect(after))
        if not dirty.isEmpty():
            self.update(dirty)

    # ------------------------------------------------------------------
    # Razor / merge tool previews
    # ------------------------------------------------------------------

    def _razor_preview(self) -> tuple[object, StudioCue] | None:
        """The committable razor cut (drag, else hover) and its cue."""
        resolution = self._razor_resolution()
        if resolution is None or resolution.preview is None:
            return None
        return resolution.preview, resolution.cue

    def _merge_state(self) -> tuple[StudioCue | None, StudioCue | None, int]:
        """Return (anchor, neighbour, direction) for the merge tool painting."""
        if self._merge_drag is not None and self._merge_drag["direction"]:
            anchor = self._timeline_cue_by_id.get(str(self._merge_drag["anchor_id"]))
            neighbor = self._timeline_cue_by_id.get(str(self._merge_drag["neighbor_id"]))
            return anchor, neighbor, int(self._merge_drag["direction"])
        if self._merge_anchor_id:
            return self._timeline_cue_by_id.get(self._merge_anchor_id), None, 0
        return None, None, 0

    def _merge_preview_state(self):
        """What the merge tool would do now (drag, click-pair hover, anchor)."""
        from .timeline_merge import MergeState
        cue = self._timeline_cue_by_id.get
        drag = self._merge_drag
        if drag is not None:
            anchor = cue(str(drag["anchor_id"]))
            if anchor is None:
                return None
            if drag["direction"]:
                return MergeState('drag', anchor, cue(str(drag["neighbor_id"] or "")), int(drag["direction"]))
            prior = cue(str(drag.get("prior_anchor_id") or ""))
            if prior is not None and prior.id != anchor.id:
                return MergeState('pair', prior, anchor)
            return MergeState('anchor', anchor, None)
        anchor = cue(self._merge_anchor_id) if self._merge_anchor_id else None
        if anchor is None:
            return None
        other = cue(self._merge_hover_id) if self._merge_hover_id else None
        if other is not None and other.id != anchor.id:
            return MergeState('pair', anchor, other)
        return MergeState('anchor', anchor, None)

    def _refresh_merge_preview(self) -> None:
        """Repaint only the previous and the current merge preview regions."""
        from . import timeline_merge
        current = timeline_merge.region(self, self._merge_preview_state())
        QWidget.update(self, self._merge_painted | current)
        self._merge_painted = current

    def _update_merge_hover(self, point: QPoint) -> None:
        if not self._merge_anchor_id:
            return
        cue = (self._razor_target_at(point.x(), self._speaker_at(point))
               if point.x() >= self.TRACK_HEADER_WIDTH else None)
        hover = cue.id if cue is not None and cue.id != self._merge_anchor_id else ""
        if hover != self._merge_hover_id:
            self._merge_hover_id = hover
            self._refresh_merge_preview()

    def _transition_at(self,point):
        if point.x() < self.TRACK_HEADER_WIDTH or point.y() < self.RULER_HEIGHT:
            return None
        hits = [(not rect.contains(point), (rect.center() - point).manhattanLength(), item)
                for item, rect in self._transition_rects() if rect.adjusted(-4, -3, 4, 3).contains(point)]
        return min(hits, key=lambda row: row[:2])[2] if hits else None

    def _selection_at_rect(self, rect):
        from ..timeline.studio_selection import ClipSelection, expand_linked_selection
        result=ClipSelection()
        for kind,key,bounds in self._marquee_candidates:
            if bounds.intersects(rect):
                getattr(result,{'video':'video_ids','audio':'audio_ids','subtitle':'cue_ids'}[kind]).add(key)
        if self._marquee_base is not None:
            for name in ('video_ids','audio_ids','cue_ids'):
                hits=getattr(result,name)
                base=getattr(self._marquee_base,name)
                if self._marquee_modifiers & Qt.ControlModifier:
                    setattr(result,name,hits ^ base)
                elif self._marquee_modifiers & Qt.ShiftModifier:
                    hits.update(base)
        return expand_linked_selection(self.project,result)

    def _lane_and_item_at(self, point):
        time=self._x_to_time(point.x())
        video=self._video_track_at(point)
        if video:
            clip=self._video_clip_near(video,point.x())
            return ('video',video),clip.id if clip else '',clip.timeline_in_ms if clip else time
        audio=self._audio_track_at(point)
        if audio:
            track=next(t for t in self.project.audio_tracks if t.id==audio)
            clips = track.clips
            if len(clips) >= 64 and not self._clip_drag:
                from ..timeline.media_lane_index import index_for
                clips = index_for(self.project, track).window(time, time + 1)
            clip=next((c for c in clips if c.timeline_in_ms<=time<c.timeline_out_ms),None)
            return ('audio',audio),clip.id if clip else '',clip.timeline_in_ms if clip else time
        cue,_=self._cue_at(point)
        speaker=self._speaker_at(point)
        return ('subtitle',speaker),cue.id if cue else '',cue.start_ms if cue else time

    def _caption_seam_at(self, point):
        # A scrolled caption row may geometrically extend under the ruler
        # or pinned media. Only the clipped caption viewport can own a seam.
        if point.x() < self.TRACK_HEADER_WIDTH or not self._track_viewport().contains(point):
            return None
        speaker = self._speaker_at(point)
        if not speaker or speaker in self.locked_speakers:
            return None
        # A valid join has both edges within 7 px plus the allowed 250 ms
        # silence. Include every cue starting after the earliest possible
        # left-hand cue so that short cues nested inside it still block a join.
        low = self._x_to_time(point.x() - 7) - 251
        high = self._x_to_time(point.x() + 7) + 251
        if self._timing_preview:
            rows = self._cues_by_start
        else:
            rows = self._cues_intersecting(low, high)
            first = min((c.start_ms for c in rows if c.speaker_id == speaker), default=low)
            if first < low:
                rows = self._cues_intersecting(first, high)
        cues = sorted((c for c in rows if c.speaker_id == speaker), key=lambda c:(c.start_ms,c.end_ms))
        candidates = []
        for left, right in zip(cues, cues[1:]):
            if not 0 <= right.start_ms-left.end_ms <= 250:
                continue
            if min(left.end_ms-left.start_ms, right.end_ms-right.start_ms) < 50:
                continue
            a, b = self._time_to_x(left.end_ms), self._time_to_x(right.start_ms)
            if a-7 <= point.x() <= b+7:
                candidates.append((abs(point.x()-(a+b)/2),left,right))
        return min(candidates,key=lambda x:x[0])[1:] if candidates else None
