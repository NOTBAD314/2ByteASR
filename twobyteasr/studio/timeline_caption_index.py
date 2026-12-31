"""Timeline caption index: which cues exist, which are visible, and what to invalidate.

Part of ``WaveformTimeline`` (see ``studio_timeline.py``).
"""

from __future__ import annotations

from ..timeline.interval_end_index import IntervalEndIndex
from bisect import bisect_left, bisect_right
from collections.abc import Iterable
from dataclasses import replace
from PySide6.QtCore import QRectF, QTimer
from PySide6.QtGui import QRegion
from ..timeline.studio_edit_sequence import timeline_duration_ms
from ..projects.studio_project import StudioCue
from ..timeline import native_intervals


def _displayed_order(view):
    explicit = view.project.studio_state.get('speaker_track_order')
    if explicit:
        return explicit
    owner, order = getattr(view, '_inferred_speaker_order', (None, ()))
    return list(order) if owner and owner() is view.project else []


def _remember_display_order(view):
    # Initial sorting is a derived UI decision. Writing it after binding
    # would change the save payload without a Rust revision.
    import weakref
    from ..projects.unified_document import attached
    if attached(view.project) is not None:
        view._inferred_speaker_order = weakref.ref(view.project), tuple(view._speaker_ids)
    else:
        view.project.studio_state['speaker_track_order'] = list(view._speaker_ids)


def _adjacent_delta(runtime, previous):
    delta = getattr(runtime, "last_delta", None)
    if (previous is not None and getattr(delta, "previous_tree_id", 0) == id(previous)
            and getattr(delta, "caption_revision", None) is not None
            and delta.caption_revision.tree is getattr(runtime, "_caption_tree", None)
            and delta.revision == runtime.revision):
        return delta
    return None


def _geometry_keys(delta):
    if delta is None:
        return None
    if delta.local_geometry_ids:
        return delta.local_geometry_ids
    # Repeated edits to one field can share an ancestor rather than be
    # parent/child. The managed transaction explicitly includes handoffs.
    # Never ask a lazy ChangedIds for its size: it compares both trees.
    keys = getattr(delta, "affected_cue_ids", None)
    if delta.local_caption_state and isinstance(keys, frozenset) and 0 < len(keys) <= 400:
        return keys
    return None


class TimelineCaptionIndexMixin:
    def _adopt_committed_intervals(self, runtime):
        if runtime is None or self.project is None:
            return False
        data=runtime.committed_caption_index(self.project.cues)
        if data is None:
            return False
        order, by_id, self._cue_starts, self._cue_prefix_max_ends, self._cue_interval_index = data
        self._cues_by_start = [by_id[key] for key in order]
        self._timeline_cue_by_id = dict(by_id)
        self._timeline_row_by_id = {key:i for i,key in enumerate(order)}
        return True

    def publish_caption_view(self,runtime,ids=None):
        """``ids``: the only captions whose words, translation or look changed."""
        before_tree = getattr(self, '_caption_tree', None)
        before_token = getattr(self, '_indexed_caption_token', None)
        delta = _adjacent_delta(runtime, before_tree)
        if (delta is not None and before_tree is runtime._caption_tree
                and delta.action_id in ('native_split', 'native_delete') and delta.affected_ranges
                and before_token == (id(before_tree), runtime.language_source_revision - 1)
                and 'cues' not in vars(self.project) and not getattr(self, '_caption_layout_pending', False)
                and self.project.render_settings.get('_cue_domain') == 'timeline'):
            # A partition or a gap changes cards and joins, never caption
            # ranks. An edit shortening the entire project still needs new
            # scrollbar limits and ruler marks, so retain only equal extents.
            if self._project_duration_ms == timeline_duration_ms(self.project):
                span = min(a for a, _ in delta.affected_ranges), max(b for _, b in delta.affected_ranges)
                if delta.action_id == 'native_delete':
                    # Opening/closing a gap changes the continuous baseline
                    # across the whole lane, including fractional-DPI edges.
                    span = min(span[0], self.visible_start_ms), max(span[1], self.visible_start_ms + self.visible_duration_ms)
                self.refresh_media_graph(unchanged_caption_token=before_token, runtime=runtime,
                                         retained_partition=span)
                return True
        cached = getattr(self, '_static_timeline_cache', None)
        with self._in_picture(self._picture_view()):
            before_sig = (self._static_layout_signature()
                          if cached is not None and not getattr(self, '_static_timeline_dirty', True) else None)
        if delta is None:
            ids = None
        # A word-only publication has identical coordinates, lane membership
        # and source duration. Keep the geometry, but never an old text row.
        words_only = (ids is not None and delta is not None and delta.local_caption_state
                      and self._same_geometry(before_tree, runtime._caption_tree, ids))
        if ids is None and delta is not None and delta.local_geometry_ids and not self._group_members:
            # Structural edits change the language revision too. Only an
            # adjacent, bounded splice can name the complete damage set.
            ids = delta.local_geometry_ids
        if not self._adopt_caption_tree(runtime, words_only=words_only):return False
        if not words_only and not getattr(self,'_caption_layout_pending',False):
            self._caption_layout_pending=True
            QTimer.singleShot(0,self._finish_caption_layout)
        # 2026-12-06: redraw only the rows that changed in the visible window.
        self._publish_static_caption_damage(before_tree, before_sig, before_token, ids)
        return True

    def _finish_caption_layout(self):
        if not getattr(self,'_caption_layout_pending',False):return
        self._caption_layout_pending=False
        self._sync_track_minimum_height()
        self._sync_scrollbars()

    @staticmethod
    def _same_geometry(before, after, ids):
        if len(before)!=len(after) or len(ids)>32:
            return False
        for key in ids:
            old, new = before.get_by_id(key), after.get_by_id(key)
            if old is None or new is None or (old.start_ms,old.end_ms,old.speaker_id)!=(
                    new.start_ms,new.end_ms,new.speaker_id):
                return False
        return True

    def _adopt_caption_tree(self, runtime, *, words_only=False):
        from ..timeline.caption_revision import TreeLookup, TimelineRows, TimelineRowNumbers
        tree = getattr(runtime, '_caption_tree', None)
        if tree is None or self.project is None or 'cues' in vars(self.project):
            self._caption_tree = None
            return False
        old = getattr(self, '_caption_tree', None)
        changed = () if words_only else _geometry_keys(_adjacent_delta(runtime, old))
        native_intervals.publish(self, tree, old, changed)
        self._caption_tree = tree
        self._cues_by_start = TimelineRows(tree, chronological=True)
        self._timeline_cue_by_id = TreeLookup(tree)
        self._timeline_row_by_id = TimelineRowNumbers(tree)
        if words_only:
            self._visible_cue_window_key = None
            self._visible_cue_window = []
            self._indexed_caption_token = id(tree), runtime.language_source_revision
            return True
        roster = list(dict.fromkeys([*(s.id for s in self.project.speakers), *tree.lanes]))
        saved = _displayed_order(self)
        if saved:
            self._speaker_ids = list(dict.fromkeys([*(k for k in saved if k in roster), *roster]))
        else:
            metrics = {key:[0,0] for key in roster}
            for cue in tree:
                m = metrics[cue.speaker_id]
                m[0] += cue.end_ms-cue.start_ms
                m[1] += 1
            self._speaker_ids = sorted(roster,key=metrics.__getitem__)
            _remember_display_order(self)
        if getattr(self, '_tree_group_project', None) is not self.project or self._group_members:
            # Lane assignment reads only immutable IDs and intervals. It must
            # follow chronological order even when document order differs.
            self._rebuild_speaker_group(tree.query_range(float('-inf'), float('inf')))
            self._tree_group_project = self.project
        self._refresh_project_extent()
        # _text_layout_cache stays: each label is keyed by its text, font and box.
        self._visible_cue_window_key = None
        self._visible_cue_window = []
        self._dense_cue_span_cache.clear()
        self._indexed_caption_token = id(tree), runtime.language_source_revision
        self.translation_selected_ids.difference_update([k for k in self.translation_selected_ids if k not in self._timeline_cue_by_id])
        self.active_cue_ids = frozenset(k for k in getattr(self, 'active_cue_ids', ()) if k in self._timeline_cue_by_id)
        return True

    def _rebuild_cue_index(self, *, published=None) -> None:
        runtime = published or getattr(self.project, '_studio_state_runtime', None)
        if self._adopt_caption_tree(runtime):
            return
        # A cleared or legacy view no longer owns the last tree's grouping.
        self._tree_group_project = None
        if self.project is None:
            self._group_view_project = None
        # 2026-09-19 P0：时间轴字幕索引消费当前活动序列的投影视图
        # （identity=源列表直通；剪辑=派生 cue+序列时间）。源全集在
        # project.cues 中永不被剪辑操作改写。
        if not self._adopt_committed_intervals(published):
            from ..timeline.studio_edit_sequence import projected_cues
            view_cues = projected_cues(self.project, domain="timeline") if self.project else ()
            cues = sorted(view_cues, key=lambda cue: (cue.start_ms, cue.end_ms, cue.id))
            self._cues_by_start = cues
            self._timeline_cue_by_id = {cue.id: cue for cue in cues}
            self._timeline_row_by_id = {cue.id:row for row,cue in enumerate(cues)}
            self._cue_starts = [cue.start_ms for cue in cues]
            self._cue_prefix_max_ends = []
            maximum_end = 0
            for cue in cues:
                maximum_end = max(maximum_end, cue.end_ms)
                self._cue_prefix_max_ends.append(maximum_end)
            self._cue_interval_index = IntervalEndIndex(cue.end_ms for cue in cues)
        native_intervals.publish(self, None)
        cues=self._cues_by_start
        speaker_ids = list(dict.fromkeys([*(s.id for s in self.project.speakers)] + [cue.speaker_id for cue in cues])) if self.project else []
        if self.project:
            saved_order = _displayed_order(self)
            saved_ids = [str(item) for item in saved_order] if isinstance(saved_order, list) else []
            if saved_ids:
                self._speaker_ids = list(dict.fromkeys([key for key in saved_ids if key in speaker_ids]+speaker_ids))
            else:
                # Keep the primary speaker closest to the waveform. The
                # busiest track is therefore last; ties remain cue-count
                # stable through the same duration/count ranking.
                metrics={key:[0,0] for key in speaker_ids}
                for cue in cues:
                    totals=metrics[cue.speaker_id]
                    totals[0]+=max(0,cue.end_ms-cue.start_ms)
                    totals[1]+=1
                self._speaker_ids = sorted(speaker_ids, key=metrics.__getitem__)
                _remember_display_order(self)
        else:
            self._speaker_ids = speaker_ids
        self._rebuild_speaker_group(cues)
        self._refresh_project_extent()
        self._text_layout_cache.clear()
        self._visible_cue_window_key = None
        self._visible_cue_window = []
        self._dense_cue_span_cache.clear()
        from ..projects.studio_runtime_state import state_for
        self._indexed_caption_token = ((id(self.project.cues), (published or state_for(self.project)).language_source_revision)
                                       if self.project else None)
        present = set(self._timeline_cue_by_id)
        self.translation_selected_ids.intersection_update(present)
        self.active_cue_ids = frozenset(getattr(self, 'active_cue_ids', ())) & present

    def _rebuild_speaker_group(self, cues) -> None:
        """Secondary speakers sharing one row, and a sub-lane per line there.

        Lines of the group that overlap in time go to separate sub-lanes
        (greedy, earliest free lane) so simultaneous lines stay visible; more
        than GROUP_LANE_MAX at once share the last lane.
        """
        members: tuple[str, ...] = ()
        expanded = False
        if self.project is not None:
            from ..recognition.speaker_roles import group_members, state_of
            present = set(group_members(self.project))
            members = tuple(key for key in self._speaker_ids if key in present)
            # Old releases expanded on selection. Only this view session's
            # explicit group action is a preference, never that saved flag.
            expanded = self._group_expanded if getattr(self, '_group_view_project', None) is self.project else False
            self._group_view_project = self.project
        self._group_members = members if len(members) >= 2 else ()
        self._group_expanded = expanded
        lanes: dict[str, int] = {}
        ends: list[int] = []
        member_set = set(self._group_members)
        for cue in cues if member_set else ():
            if cue.speaker_id not in member_set:
                continue
            lane = next((index for index, end in enumerate(ends) if end <= cue.start_ms), len(ends))
            if lane == len(ends):
                ends.append(cue.end_ms)
            else:
                ends[lane] = cue.end_ms
            lanes[cue.id] = lane
        self._group_lane_by_cue = lanes
        self._group_lane_count = max(1, len(ends))

    def _cues_intersecting(self, start_ms: int, end_ms: int) -> list[StudioCue]:
        if not self._cues_by_start or end_ms <= start_ms:
            return []
        tree = getattr(self, '_caption_tree', None)
        hits = native_intervals.captions(self, start_ms, end_ms, tree)
        if hits is not None:
            result = [cue for cue in hits if cue.id not in self._timing_preview]
        elif tree is not None:
            from ..timeline.caption_revision import editable
            result = [editable(cue) for cue in tree.query_range(start_ms, end_ms) if cue.id not in self._timing_preview]
        else:
            left = bisect_right(self._cue_prefix_max_ends, int(start_ms))
            right = bisect_left(self._cue_starts, int(end_ms))
            candidates = (self._cue_interval_index.before_with_end_after(right, int(start_ms))
                          if right-left > 32 else range(left, right))
            result = [cue for i in candidates if (cue := self._cues_by_start[i]).end_ms > start_ms
                      and cue.id not in self._timing_preview]
        for cue_id, value in self._timing_preview.items():
            cue = self._timeline_cue_by_id.get(cue_id)
            if cue is not None and value.end_ms > start_ms and value.start_ms < end_ms:
                result.append(replace(cue, start_ms=value.start_ms, end_ms=value.end_ms,
                                      speaker_id=value.speaker_id))
        return result

    def visible_cues(self) -> list[StudioCue]:
        key = (
            int(self.visible_start_ms),
            int(self.visible_start_ms + self.visible_duration_ms),
        )
        if key != self._visible_cue_window_key:
            self._visible_cue_window_key = key
            self._visible_cue_window = self._cues_intersecting(*key)
        return self._visible_cue_window

    def invalidate_cue(self, cue_id: str, *, timing: bool = False) -> None:
        cue_id = str(cue_id)
        self._text_layout_cache.pop(cue_id, None)
        if timing:
            self._rebuild_cue_index()
            self._sync_scrollbars()
        cue = self._timeline_cue_by_id.get(cue_id)
        ranges = ((cue.start_ms, cue.end_ms),) if cue is not None else ()
        self.invalidate_ranges(ranges, {cue_id})

    def invalidate_cues(self, cue_ids, *, timing: bool = False) -> None:
        """Evict layouts and resolve track geometry once for a batch commit."""
        ids = cue_ids if isinstance(cue_ids, (set, frozenset)) else {str(i) for i in cue_ids}
        for key in ids:
            self._text_layout_cache.pop(key, None)
        if timing:
            self._rebuild_cue_index()
            self._sync_scrollbars()
        if not timing and len(ids) >= 128:
            visible = [cue for cue in self.visible_cues() if cue.id in ids]
            if visible:
                self.invalidate_ranges(((cue.start_ms, cue.end_ms) for cue in visible),
                                       {cue.id for cue in visible})
        else:
            ranges = [(c.start_ms, c.end_ms) for i in ids if (c := self._timeline_cue_by_id.get(i)) is not None]
            self.invalidate_ranges(ranges, ids)

    def invalidate_ranges(
        self,
        ranges: Iterable[tuple[int, int]],
        cue_ids: Iterable[str] = (),
        *,
        every_row: bool = False,
    ) -> None:
        """``every_row``: the edit may have moved captions to another speaker's row. The index
        already has their new rows only, so all subtitle rows in the span are redrawn (else the
        row a caption left keeps it in the cached picture until a whole repaint, 2026-12-13)."""
        with self._in_picture(self._picture_view()):
            self._invalidate_picture_ranges(ranges, cue_ids, every_row)

    def _invalidate_picture_ranges(self, ranges, cue_ids, every_row=False, *, separate=False) -> None:
        speaker_rects, translation_rect, _waveform = self._track_layout()
        ids = () if every_row else {str(item) for item in cue_ids if str(item)}
        speakers = {
            self._timeline_cue_by_id[cue_id].speaker_id
            for cue_id in ids
            if cue_id in self._timeline_cue_by_id
        }
        if every_row:
            translation_rect = None     # the whole subtitle viewport below
        tracks = [speaker_rects[item] for item in speakers if item in speaker_rects]
        if translation_rect is not None:
            tracks.append(translation_rect)
        vertical = QRectF()
        for track in tracks:
            vertical = track if vertical.isEmpty() else vertical.united(track)
        if vertical.isEmpty():
            vertical = self._track_viewport()
        if separate:
            bounds = vertical.intersected(self._track_viewport()).intersected(QRectF(self._picture_rect()))
            # Preserve the glow at the left edge of a partially visible cue.
            bounds.setLeft(max(bounds.left(), self.TRACK_HEADER_WIDTH - 8))
            region = QRegion()
            for start_ms, end_ms in ranges:
                left, right = self._time_to_x(start_ms) - 8, self._time_to_x(end_ms) + 8
                span = QRectF(left, bounds.top(), right - left, bounds.height())
                clipped = span.intersected(bounds)
                if not clipped.isEmpty():
                    region |= QRegion(clipped.toAlignedRect())
            if not region.isEmpty():
                self.update(region)
            return
        first = last = None
        for start_ms, end_ms in ranges:
            start, end = int(start_ms), int(end_ms)
            first = start if first is None else min(first, start)
            last = max(start, end) if last is None else max(last, start, end)
        dirty = vertical
        if first is not None:
            left = self._time_to_x(first) - 8
            right = self._time_to_x(last) + 8
            dirty = QRectF(left, vertical.top(), right - left, vertical.height())
        # The translation lane can extend below the scrolled caption viewport.
        # Its hidden rows must never damage the video and audio underneath.
        clipped = dirty.intersected(self._track_viewport()).intersected(QRectF(self._picture_rect())).toAlignedRect()
        if not clipped.isEmpty():
            self.update(clipped)

    def reindex_project(self, *, repaint: bool = True, published=None) -> None:
        self._rebuild_cue_index(published=published)
        self._sync_track_minimum_height()
        self._sync_scrollbars()
        if repaint:
            self.update()

    def patch_caption_index(self, affected):
        """Replace caption index entries without rebuilding tracks or other text layouts."""
        from ..projects.studio_runtime_state import state_for
        runtime = state_for(self.project)
        if self._adopt_caption_tree(runtime):
            return
        affected = set(affected)
        by_id = self._timeline_cue_by_id
        if not isinstance(by_id, dict):
            # 2026-12-19: the index was the caption tree's read-only view and this edit gave the
            # project its own list; take that list once. .pop() used to fail here, the error was
            # swallowed, and a split made in the caption editor never showed its second half.
            by_id = self._timeline_cue_by_id = {c.id: c for c in runtime.view_cues}
        for key in affected:
            by_id.pop(key, None)
        by_id.update((c.id, c) for c in runtime.view_cues if c.id in affected)
        cues = sorted(by_id.values(), key=lambda c: (c.start_ms, c.end_ms, c.id))
        self._cues_by_start = cues
        self._timeline_row_by_id = {c.id: i for i, c in enumerate(cues)}
        native_intervals.publish(self, None)
        self._cue_starts = [c.start_ms for c in cues]
        maximum = 0
        self._cue_prefix_max_ends = []
        for cue in cues:
            maximum = max(maximum, cue.end_ms)
            self._cue_prefix_max_ends.append(maximum)
        self._cue_interval_index = IntervalEndIndex(c.end_ms for c in cues)
        if self._group_members:
            self._rebuild_speaker_group(cues)
        for key in affected:
            self._text_layout_cache.pop(key, None)
        self._visible_cue_window_key = None
        self._dense_cue_span_cache.clear()
        self._indexed_caption_token = (id(self.project.cues), runtime.language_source_revision)
        present = set(by_id)
        self.translation_selected_ids.intersection_update(present)
        self.active_cue_ids = self.active_cue_ids & present

    def _refresh_project_extent(self):
        project=self.project
        if project is not None and (project.video_tracks or project.audio_tracks):
            # Includes the complete media graph, including disabled tracks.
            self._project_duration_ms = timeline_duration_ms(project)
        else:
            ends=self._cue_prefix_max_ends
            self._project_duration_ms=ends[-1] if ends else 0

    def _subtitle_cue_visible(self, cue, layer='original'):
        from ..caption_style.subtitle_visibility import layer_visible
        return (layer != 'original' or cue.speaker_id not in self.hidden_speakers) and layer_visible(self.project, cue, layer)
