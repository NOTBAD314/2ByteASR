"""Cue selection and mutation orchestration for Subtitle Studio."""

from __future__ import annotations

from twobyteasr.projects.document_read import read_fields

from twobyteasr.projects.document_read import lookup_for_runtime

from twobyteasr.projects.document_read import read_cues, read_cue_by_id, evidence_view

from ..diagnostics.studio_events import observed

import os
import re
import uuid
from collections.abc import Mapping
from time import perf_counter

from PySide6.QtCore import QItemSelection, QItemSelectionModel, QSignalBlocker, QTimer, Qt
from PySide6.QtWidgets import QAbstractItemView

from ..timeline.managed_caption_splice import prepare_intervals
from ..timeline.studio_commands import (
    AssignSpeakerCommand,
    BatchTimingCommand,
    EditCueIntervalsCommand,
    MutationOrigin,
    SetCueFieldsCommand,
    SetCueTranslationCommand,
    add_cue_command,
    cue_by_id,
    delete_cues_command,
    merge_cues_command,
    set_cues_timing_offset_command,
    split_cue_command,
)
from ..timeline.studio_edit_commands import delete_video_segments_command, ripple_trim_command
from ..timeline.studio_edit_sequence import sequence_of
from ..projects.studio_project import StudioCue
from ..projects.studio_runtime_state import DirtyDomain, StateDelta, state_for
from ..design.studio_theme import MIN_CUE_DURATION_MS
from ..timeline.studio_timing import recommend_many, resolve_split
from ..timeline.selection_scope import SelectionMode, SelectionScope
from ..caption_style.style_recipe import route_recipe

from ..i18n import bind_text, tr


class StudioCueController:
    """Coordinate cue-domain actions against canonical ``StudioSession`` state."""

    __slots__ = ("page", "session", "_table_refresh_serial", "_pending_table_activation", "_smart_align_measuring",
                 "_timeline_commit")

    def __init__(self, page, session):
        self.page = page
        self.session = session
        self._table_refresh_serial = 0
        self._pending_table_activation = None
        self._smart_align_measuring = None
        self._timeline_commit = None
        from .term_harvest_window import install
        install(page)

    def _read_runtime(self, project):
        """Session transactions maintain this index; legacy callers still validate.

        state_for checks every source ID for unannounced legacy mutations.
        Playback must not repeat that compatibility scan on every clock tick.
        """
        runtime = getattr(self.session, 'runtime', None)
        if runtime is None or runtime is not getattr(project, '_studio_state_runtime', None):
            runtime = state_for(project)
        return runtime

    def resolve_playhead_target(self, milliseconds: int):
        """Resolve timeline position, including gaps; never reuse a stale selection."""
        project, page = self.session.project, self.page
        if project is None:
            return None
        runtime = self._read_runtime(project)
        timeline = page.timeline
        hidden = getattr(timeline, 'hidden_speakers', set())
        locked = getattr(timeline, 'locked_speakers', set())
        visibility = getattr(page, '_subtitle_track_visibility', {})
        def eligible(cue):
            return (cue.id in lookup_for_runtime(runtime) and cue.end_ms > cue.start_ms
                    and cue.speaker_id not in locked and cue.speaker_id not in hidden
                    and visibility.get(cue.speaker_id, True))
        header = getattr(timeline, 'selected_track_header', None)
        speaker = (header[1] if header and header[0] == 'subtitle'
                   else self.session.preferred_subtitle_speaker)
        order = getattr(timeline, '_speaker_ids', ()) or [s.id for s in project.speakers]
        ranks = {key: i for i, key in enumerate(order)}
        def rank(cue):
            return (cue.speaker_id != speaker, ranks.get(cue.speaker_id, len(ranks)),
                    cue.speaker_id, -cue.start_ms, cue.id)
        candidates = [cue for cue in runtime.cues_at(milliseconds) if eligible(cue)]
        if not candidates:
            for cue in runtime.cues_before(milliseconds):
                if candidates and cue.end_ms < candidates[0].end_ms:
                    break
                if eligible(cue):
                    candidates.append(cue)
        return min(candidates, key=rank) if candidates else None

    # Q/W auto targets stop at this distance: a caption further away is an
    # old selection, not what a gap click at this point is about.
    EDIT_TARGET_REACH_MS = 10_000

    def resolve_edit_target(self, milliseconds: int, *, speaker_only=''):
        """Q/W target from the playhead alone (2026-10-11).

        Inside a caption: that caption (overlaps: current track first, then
        track order). In a gap: the caption whose start or end boundary is
        nearest to the playhead, measured on the interval boundaries (not
        centres), within ``EDIT_TARGET_REACH_MS``. Only visible, shown and
        unlocked caption tracks; the current track wins a tie. E and R keep
        their own rule (``resolve_playhead_target``).
        """
        project, page = self.session.project, self.page
        if project is None:
            return None
        runtime = self._read_runtime(project)
        timeline = page.timeline
        hidden = set(getattr(timeline, 'hidden_speakers', ()) or ())
        locked = set(getattr(timeline, 'locked_speakers', ()) or ())
        visibility = getattr(page, '_subtitle_track_visibility', {}) or {}

        def eligible(cue):
            return (cue.id in lookup_for_runtime(runtime) and cue.end_ms > cue.start_ms
                    and cue.speaker_id not in locked and cue.speaker_id not in hidden
                    and visibility.get(cue.speaker_id, True)
                    and (not speaker_only or cue.speaker_id == speaker_only))
        header = getattr(timeline, 'selected_track_header', None)
        speaker = (header[1] if header and header[0] == 'subtitle'
                   else getattr(self.session, 'preferred_subtitle_speaker', ''))
        order = getattr(timeline, '_speaker_ids', ()) or [s.id for s in project.speakers]
        ranks = {key: i for i, key in enumerate(order)}
        value = int(milliseconds)
        inside = [cue for cue in runtime.cues_at(value) if eligible(cue)]
        if inside:
            return min(inside, key=lambda cue: (cue.speaker_id != speaker, ranks.get(cue.speaker_id, len(ranks)),
                                                cue.speaker_id, -cue.start_ms, cue.id))
        reach = self.EDIT_TARGET_REACH_MS
        nearby = [cue for cue in runtime.visible_cues(value - reach, value + reach) if eligible(cue)]

        def distance(cue):
            return cue.start_ms - value if cue.start_ms >= value else value - cue.end_ms
        nearby = [cue for cue in nearby if distance(cue) <= reach]
        if not nearby:
            return None
        return min(nearby, key=lambda cue: (distance(cue), cue.speaker_id != speaker,
                                            ranks.get(cue.speaker_id, len(ranks)), cue.start_ms, cue.id))

    def sync_playhead_target(self, milliseconds: int, *, force: bool = False, rule: str = 'clock'):
        """Mirror the clock target as the light selection.

        ``rule='edit'`` (a paused, user-placed playhead) shows exactly what
        Q/W will act on; playback and E keep the clock rule.
        """
        if self._video_edit_mode():
            self.session.observed_playhead_target_id = None
            self.session.playhead_target_id = ''
            return None
        cue = (self.resolve_edit_target(milliseconds) if rule == 'edit'
               else self.resolve_playhead_target(milliseconds))
        cue_id = cue.id if cue else ''
        session = self.session
        if not force and cue_id == session.observed_playhead_target_id:
            return cue
        session.observed_playhead_target_id = cue_id
        held_navigation = getattr(self.page, '_held_subtitle_navigation', None)
        if callable(held_navigation) and held_navigation():
            return cue
        if (getattr(self.page, '_canvas_editor', None) is not None
                or getattr(self.page, '_text_input_in_progress', False)):
            # Playback continues highlighting active cues, but an input
            # transaction owns its target until commit/cancel (including IME).
            return cue
        inserted = getattr(self.page, '_inserted_selection_target', None)
        if inserted is not None:
            if force or inserted != (id(session.project), session.selected_cue_id):
                self.page._inserted_selection_target = None
            else:
                # An inserted cue retains its edit target after commit and
                # undo/redo. Delayed playback notifications are observations,
                # not a user seek; E or a deliberate seek releases this hold.
                return cue
        held = getattr(self.page, '_review_held_cue_id', None)
        if callable(held) and held():
            # A review replay owns the selection: its lead-in and tail cross
            # neighbouring captions. Observed above, so releasing the hold
            # does not retarget to where the replay happened to stop.
            return cue
        session.playhead_target_id = cue_id
        self._mirror_clock_selection(cue_id)
        return cue

    def clear_clock_selection_for_video(self):
        self.session.observed_playhead_target_id = None
        self.session.playhead_target_id = ''
        self._mirror_clock_selection('', clear=True)

    def _mirror_clock_selection(self, cue_id: str, *, clear: bool = False) -> None:
        """Lightweight selection only: no editor hydration, focus, seek or dirty state."""
        page = self.page
        if not clear and self._video_edit_mode():
            return
        if clear:
            self._table_refresh_serial += 1
            self._pending_table_activation = None
        elif self._pending_table_activation is not None:
            # A queued observation of the old decoded frame cannot take the
            # just-clicked row away during its one-frame activation boundary.
            return
        if not clear and page.timeline.active_subtitle_layer == "translation":
            return
        if not clear and getattr(page.timeline,"_unified_selection",False) and page.timeline.clip_selection().count:
            return
        # Clicking a row also seeks. The observed clock target must not turn
        # the user's just-established Ctrl/Shift/ALL selection into one cue.
        if getattr(page, '_manual_selection_hold', False) and page.selection_model.scope.count() > 1:
            return
        if not cue_id:
            # No next clock tick is guaranteed while paused. hideEvent also
            # retires the native mpv transform overlay, not just Qt pixels.
            overlay = getattr(page, 'position_overlay', None)
            if overlay is not None:
                overlay.hide()
        self.session.selected_cue_id = cue_id
        page._manual_selection_hold = False
        scope = SelectionScope.explicit((cue_id,), cue_id) if cue_id else SelectionScope.empty()
        page.selection_model.set_scope(scope)
        clock = getattr(page.timeline, 'set_clock_selection_scope', None)
        (clock or page.timeline.set_selection_scope)(scope)
        model = page.cue_table.selectionModel()
        blocker = QSignalBlocker(model)
        model.clearSelection()
        row = page.cue_model.row_for_cue_id(cue_id) if cue_id else -1
        if row >= 0:
            model.select(page.cue_model.index(row, 0),
                         QItemSelectionModel.Select | QItemSelectionModel.Rows)
        del blocker
        page._selection_needs_hydration = bool(cue_id)
        refresh = getattr(page, '_refresh_ai_design_target', None)
        if callable(refresh):
            refresh()
        sync_jump = getattr(page, '_sync_jump_position', None)
        if callable(sync_jump):
            sync_jump()  # playback and seeks move the 跳转 number too (2026-10-18)

    @observed('cue.deselect')
    def cancel_selection(self) -> None:
        # Remember what the clock sees, but clear the retained target. Repeated
        # frames cannot undo cancellation; a new target or explicit E can.
        cue = self.resolve_playhead_target(self.page.timeline.playhead_ms)
        self.session.observed_playhead_target_id = cue.id if cue else ''
        self.session.playhead_target_id = ''
        self.page._manual_selection_hold = False
        remember = getattr(self.page, '_remember_subtitle_navigation', None)
        if callable(remember): remember('')
        self._mirror_clock_selection('', clear=True)

    def selected_cue_ids(self) -> list[str]:
        if not self.session.project:
            return []
        page = self.page
        scope = page.selection_model.scope
        if scope.mode == SelectionMode.EXPLICIT_IDS and len(scope.explicit_ids) == 1:
            cue_id = next(iter(scope.explicit_ids))
            runtime = self._read_runtime(self.session.project)
            if cue_id in lookup_for_runtime(runtime):
                return [cue_id]
        if scope.mode != SelectionMode.EMPTY:
            selected = scope.materialize(
                [cue.id for cue in read_cues(self.session.project)]
            )
            if selected:
                return selected
        rows = page.cue_table.selectionModel().selectedRows()
        selected = [
            str(
                page.cue_model.data(
                    page.cue_model.index(index.row(), 0), Qt.ItemDataRole.UserRole
                )
                or ""
            )
            for index in rows
        ]
        selected_id = self.session.selected_cue_id
        return [item for item in selected if item] or ([selected_id] if selected_id else [])

    def timeline_selection_changed(self, cue_ids) -> None:
        selected_set = {str(item) for item in cue_ids if str(item)}
        if not selected_set:
            self.cancel_selection()
            return
        timeline = self.page.timeline
        selected = sorted((key for key in selected_set if key in timeline._timeline_cue_by_id),
                          key=lambda key: timeline._timeline_row_by_id.get(key, -1)) if self.session.project else []
        active = self.page.timeline.selected_id
        scope = SelectionScope.explicit(
            selected,
            active if active in selected else next(iter(selected), ''),
        )
        self.apply_selection_scope(scope, sync_timeline=False)

    @observed('cue.multiselect')
    def apply_selection_scope(
        self,
        scope: SelectionScope,
        *,
        sync_timeline: bool = True,
    ) -> None:
        self.flush_table_activation()
        self._table_refresh_serial += 1
        page = self.page
        page._caption_canvas_edit_target=None
        page.selection_model.set_scope(scope)
        page._manual_selection_hold = bool(scope.active_id)
        self.session.selected_cue_id = scope.active_id or ''
        remember = getattr(page, '_remember_subtitle_navigation', None)
        if callable(remember): remember(scope.active_id)
        refresh_target = getattr(page, '_refresh_ai_design_target', None)
        if callable(refresh_target):
            refresh_target()
        sync_capsule = getattr(page, '_sync_cue_capsule', None)
        if callable(sync_capsule):
            sync_capsule()
        if sync_timeline:
            page.timeline.set_selection_scope(scope)
            page._selection_latency.increment("timeline_selection_mirror")
        selection_model = page.cue_table.selectionModel()
        selection_model.blockSignals(True)
        try:
            selection_model.clearSelection()
            selection = QItemSelection()
            if scope.mode == SelectionMode.ALL and page.cue_model.rowCount() > 0:
                selection.select(
                    page.cue_model.index(0, 0),
                    page.cue_model.index(
                        page.cue_model.rowCount() - 1,
                        page.cue_model.columnCount() - 1,
                    ),
                )
                page._selection_latency.increment("QItemSelection_ranges")
            else:
                rows = sorted(
                    row
                    for cue_id in scope.explicit_ids
                    if (row := page.cue_model.row_for_cue_id(cue_id)) >= 0
                )
                if scope.mode == SelectionMode.ROW_RANGE:
                    rows = list(range(
                        max(0, scope.row_start),
                        min(page.cue_model.rowCount() - 1, scope.row_end) + 1,
                    ))
            if scope.mode != SelectionMode.ALL and rows:
                start = previous = rows[0]
                for row in (*rows[1:], -1):
                    if row == previous + 1:
                        previous = row
                        continue
                    selection.select(
                        page.cue_model.index(start, 0),
                        page.cue_model.index(
                            previous, page.cue_model.columnCount() - 1
                        ),
                    )
                    page._selection_latency.increment("QItemSelection_ranges")
                    start = previous = row
            if not selection.isEmpty():
                selection_model.select(
                    selection,
                    QItemSelectionModel.SelectionFlag.Select
                    | QItemSelectionModel.SelectionFlag.Rows,
                )
        finally:
            selection_model.blockSignals(False)
        page._selection_latency.mark("T2_qitemselection_applied")
        page._selection_latency.mark("T3_selection_model_correct")
        if hasattr(page, "style_scope"):
            selected_index = page.style_scope.findData("selected")
            if selected_index >= 0:
                page.style_scope.setItemText(
                    selected_index, tr("选中字幕（{count}）", count=scope.count())
                )
        page._selection_latency.mark("T5_timeline_mirror_correct")
        page._selection_latency.increment("inspector_reload")
        self._request_style_selection(scope)

    def table_selection_changed(self) -> None:
        page = self.page
        page._caption_canvas_edit_target=None
        rows = page.cue_table.selectionModel().selectedRows()
        selected = [
            str(page.cue_model.data(
                page.cue_model.index(index.row(), 0),
                Qt.ItemDataRole.UserRole,
            ) or "")
            for index in rows
        ]
        index = page.cue_table.currentIndex()
        active = str(page.cue_model.data(page.cue_model.index(index.row(), 0), Qt.ItemDataRole.UserRole) or '') if index.isValid() else ''
        if active not in selected:
            active = next((item for item in selected if item), '')
        cue = self.session._cue_lookup.get(active)
        layer = 'translation' if cue is not None and page.cue_model.editing_translation(cue) else 'original'
        page._syncing_layer_from_table = True
        try:
            page.timeline.set_subtitle_layer(layer)
        finally:
            page._syncing_layer_from_table = False
        if layer == 'translation':
            page.timeline.translation_selected_ids = set(selected)
        page.timeline.explicit_subtitle_id = active
        scope = SelectionScope.explicit(selected, active)
        page._manual_selection_hold = bool(scope.active_id)
        cue = self.session._cue_lookup.get(scope.active_id)
        if cue:
            self.session.preferred_subtitle_speaker = cue.speaker_id
        elif not scope.active_id:
            self.cancel_selection()
            return
        if scope.active_id:
            page.timeline.selected_video_clip_id = ''
            page.timeline.selected_segment_id = ''
            page.timeline.selected_segment_ids.clear()
            page.timeline.selected_audio_clip_ids.clear()
            page.timeline._unified_selection = False
            page.timeline.selected_transition_id = ''
            page.timeline.selected_clip_edge = None
            page.timeline.selected_track_header = None
        self.session.selected_cue_id = scope.active_id or ''
        remember = getattr(page, '_remember_subtitle_navigation', None)
        if callable(remember): remember(scope.active_id)
        refresh_target = getattr(page, '_refresh_ai_design_target', None)
        if callable(refresh_target):
            refresh_target()
        page.selection_model.set_scope(scope)
        page.timeline.set_selection_scope(scope)
        self._table_refresh_serial += 1
        serial = self._table_refresh_serial
        self._pending_table_activation = None
        generation = self.session.generation
        project = self.session.project
        def hydrate():
            if (serial != self._table_refresh_serial or self.session.project is not project
                    or self.session.generation != generation or getattr(page,'_close_requested',False)
                    or page.selection_model.scope != scope):
                return
            self._request_style_selection(scope)
        QTimer.singleShot(0, page, hydrate)
        # Selection and a viewport-follow preference never publish a seek.

    def smart_align_current(self) -> None:
        project = self.session.project
        cue_id = self.session.selected_cue_id
        if not project or not cue_id:
            return
        self._smart_align(project, [cue_id], single=True)

    def _smart_align(self, project, cue_ids, *, single=False, measure=True):
        from .studio_batch_timing import protected_cue_ids

        protected = protected_cue_ids(project, project.cues, self.page.timeline.locked_speakers)
        cue_ids = [cue_id for cue_id in cue_ids if cue_id not in protected]
        if not cue_ids:
            self.page._show_studio_hint(tr('选中的字幕已确认、锁定或没有可用字幕'))
            return
        if measure and self._measure_first(project, cue_ids, single=single):
            return
        report = recommend_many(project, cue_ids)
        values = {
            item.cue_id: (
                item.recommended_start
                if item.recommended_start is not None
                else item.current_start,
                item.recommended_end
                if item.recommended_end is not None
                else item.current_end,
            )
            for item in report.recommendations
            if item.changed
        }
        if not values:
            if single:
                message = tr('当前字幕无需调整，或缺少可靠的字词时间')
            else:
                message = tr('没有调整字幕，检查了 {value0} 条', value0=len(cue_ids))
            self.page._show_studio_hint(message)
            return
        self.session.undo_stack.push(
            BatchTimingCommand(project, values, "Smart Align", self.changed)
        )
        if single:
            item = report.recommendations[0]
            start, end = values[item.cue_id]
            message = tr('已修正时间轴 {value0:+d}ms / {value1:+d}ms',
                         value0=start - item.current_start, value1=end - item.current_end)
        else:
            message = tr('已修正 {value0} 条字幕，跳过 {value1} 条', value0=len(values), value1=len(cue_ids) - len(values))
        self.page._show_studio_hint(message)

    def _measure_first(self, project, cue_ids, *, single) -> bool:
        """Queue measurement for missing words and keep the original targets."""
        from ..timeline.studio_timing import measured_words
        from ..timeline.studio_caption_timeline import independent_captions
        from .studio_realign import aligner_language, start_realign
        if self._smart_align_measuring is project:
            return True
        lookup = {cue.id: cue for cue in project.cues}
        missing = [cue_id for cue_id in cue_ids if cue_id in lookup and not measured_words(project, lookup[cue_id])[0]]
        if not missing or aligner_language(project) is None or not independent_captions(project):
            return False
        self._smart_align_measuring = project
        self.page._show_studio_hint(tr('正在按声音量 {value0} 条字幕的字词时间，量完自动修轴…', value0=len(missing)))
        missing_ids = set(missing)

        def clear_pending():
            if self._smart_align_measuring is project:
                self._smart_align_measuring = None

        def done(results):
            clear_pending()
            if self.session.project is project:
                targets = [cue_id for cue_id in cue_ids if cue_id not in missing_ids or cue_id in results]
                self._smart_align(project, targets, single=single, measure=False)

        def failed(reason):
            clear_pending()
            if reason != 'cancelled' and self.session.project is project:
                available = [cue_id for cue_id in cue_ids if cue_id not in missing_ids]
                if available:
                    self._smart_align(project, available, single=single, measure=False)
                    return
                self.page._show_studio_hint(tr('没能按声音量出这几条字幕的时间，时间没有改；可试听后手动拖两端'))

        started = start_realign(self.page, missing, on_done=done, on_fail=failed,
                                undo_label='Smart Align')
        if not started:
            clear_pending()
        return started

    def smart_align_selected(self) -> None:
        project = self.session.project
        if not project:
            return
        self._smart_align(project, self.selected_cue_ids())

    def speaker_structure_changed(self) -> None:
        self.page._populate_speakers()
        self.changed()

    @observed('cue.select')
    def select_cue(
        self, cue_id: str, *, refresh_advanced: bool = False, hydrate: bool = True,
    ) -> None:
        if hydrate:
            # Selection through the table, shortcuts or an editing command
            # may continue after the original mouse/key event.
            self.page._last_editor_input = perf_counter()
            self.page.timeline._caption_input_until = self.page._last_editor_input + .145
            from ..playback.playback_gc_budget import note_gui_interaction
            note_gui_interaction()
        harvest = getattr(self.page, '_term_harvest', None)
        if harvest is not None:
            harvest.sync()
        self._table_refresh_serial += 1
        self._pending_table_activation = None
        audition = getattr(self.page, '_review_playback', None)
        if audition is not None and getattr(audition, 'audition', False) and audition.cue_id != str(cue_id or ''):
            if not audition.finished:
                self.page._pause_review_context(audition.generation)
            self.page._release_review_playback()
        # Explicit selection has its own stable edit target. Clock-follow uses
        # _mirror_clock_selection and cannot replace this last user choice.
        remembered=getattr(self.page,'_caption_canvas_edit_target',None)
        if remembered is not None and remembered[2].cue_id!=str(cue_id or ''):
            self.page._caption_canvas_edit_target=None
        self.page.timeline.explicit_subtitle_id = str(cue_id or '')
        # 2026-11-18: where the clock was when the user chose this caption.
        # Once playback/seeking moves on to another caption, E follows the
        # playhead instead (StudioCanvasEditMixin._playhead_overrides_selection).
        self.page._explicit_selection_clock = (
            self.session.generation, str(cue_id or ''), int(self.page.timeline.playhead_ms),
        )
        self._select_cue_transaction(cue_id,refresh_advanced=refresh_advanced,hydrate=hydrate)
        remember = getattr(self.page, '_remember_subtitle_navigation', None)
        if callable(remember) and not getattr(self.page, '_navigation_observation_selection', False):
            remember(cue_id)
        # 2026-10-24 (user): a caption picked while 视频 is open stays there;
        # the tab swaps to the caption's 位置与变换 card (panel.refresh).
        panel=getattr(self.page,'caption_transform_panel',None)
        if panel is not None:
            panel._needs_refresh=True
            if panel.isVisible() and not hasattr(self.page,"_style_selection_refresh"): panel.refresh()
        updater=getattr(self.page,'_update_web_adjust_visibility',None)
        if callable(updater):updater()

    def _select_cue_transaction(
        self, cue_id: str, *, refresh_advanced: bool = False, hydrate: bool = True,
    ) -> None:
        project = self.session.project
        cue_id = str(cue_id or "")
        previous_id = self.session.selected_cue_id
        if project is None or previous_id == cue_id:
            self._select_cue_ui(cue_id, refresh_advanced=refresh_advanced, hydrate=hydrate)
            return
        runtime = self._read_runtime(project)
        with runtime.transaction(
            project,
            action_id="select_cue",
            dirty=(
                DirtyDomain.CUE_SELECTION
                | DirtyDomain.TIMELINE_PIXELS
                | DirtyDomain.TRANSFORM
            ),
            affected_cue_ids=(previous_id, cue_id),
            selection_before=previous_id,
            selection_after=cue_id,
        ):
            self._select_cue_ui(cue_id, refresh_advanced=refresh_advanced, hydrate=hydrate)

    def _request_style_selection(self, scope=None):
        page = self.page
        from ..caption_style.studio_style_controller import _VisibleRefresh, motion_refresh
        panel = getattr(page,'_selection_style_panel',None)
        if panel is None:
            return page._load_style_inspector(selection_scope=scope)
        if not hasattr(page,'_style_selection_refresh'):
            page._style_selection_refresh = _VisibleRefresh(panel,self._load_selected_style)
        page._style_selection_refresh.request()
        if hasattr(page,'motion_panel') and hasattr(page.style_controller,'_motion_workflow'):
            page.style_controller._motion_workflow.load(binding_only=True)
            motion_refresh(page).request()
        transform = getattr(page,'caption_transform_panel',None)
        if transform is not None:
            transform._needs_refresh = True
            # Once the video tab is already on the caption side, selecting
            # another row need not rebuild hidden clip, camera and mask cards.
            # A switch from a clip must still change which side is shown.
            if (transform.isVisible() or transform.isHidden() or not self.session.selected_cue_id
                    or getattr(page.timeline, 'selected_video_clip_id', '')):
                page._sync_video_tab_selection()
            else:
                if not hasattr(page, '_video_selection_refresh'):
                    page._video_selection_refresh = _VisibleRefresh(transform, page._sync_video_tab_selection)
                page._video_selection_refresh.request()
            if transform.isVisible(): transform.refresh()
            else:
                timer=getattr(page,'_overlay_selection_timer',None)
                if timer is None:
                    timer=page._overlay_selection_timer=QTimer(page)
                    timer.setSingleShot(True)
                    timer.timeout.connect(self._sync_selection_overlay)
                timer.start(0)

    def _sync_selection_overlay(self):
        page = self.page
        if page._close_requested or not page.project:
            return
        panel = page.caption_transform_panel
        cue = self.session._cue_lookup.get(self.session.selected_cue_id)
        from .canvas_visibility import layer_is_shown
        # The paused frame can still belong to another caption. Resolve
        # bilingual layout when this layer actually reaches the canvas.
        if (getattr(getattr(page, '_caption_scene', None), 'active', False)
                and cue and not layer_is_shown(page, cue, panel.language.currentData())):
            page._pending_selection_overlay = (id(page.project), cue.id)
            return
        page._pending_selection_overlay = None
        panel.sync_overlay()

    def _load_selected_style(self):
        page = self.page
        project = self.session.project
        cue = self.session._cue_lookup.get(self.session.selected_cue_id)
        if not project or cue is None or getattr(page,'_close_requested',False): return
        # Preset identity is explicit domain state. A derived style id
        # created by an appearance/Transform transaction must never be
        # parsed back into a preset choice.
        language = 'translation' if page.style_layer.currentData() == 'translation' else 'original'
        layer_preset = (cue.appearance_override.get(language) or {}).get('preset_id')
        preset_index = page.style_preset.findData(layer_preset or cue.base_preset_id)
        if preset_index < 0:
            preset_index = page.style_preset.findData(cue.style_id)
        page.style_preset.blockSignals(True)
        try:
            if preset_index >= 0:
                page.style_preset.setCurrentIndex(preset_index)
        finally:
            page.style_preset.blockSignals(False)
        recipe_payload = (
            project.style_recipes.get(cue.style_id, {})
            if project is not None else {}
        )
        from ..caption_style.style_recipe import MOTION_SOURCE_VISUAL_GRAPH, motion_source

        graph_payload = (
            recipe_payload.get("visualGraph")
            if isinstance(recipe_payload, Mapping) else {}
        )
        graph_motion = (
            motion_source(
                recipe_payload.get("motion") if isinstance(recipe_payload, Mapping) else {},
                visual_graph=graph_payload if isinstance(graph_payload, Mapping) else {},
            ) == MOTION_SOURCE_VISUAL_GRAPH
        )
        if not graph_motion:
            effect_index = page.effect_preset.findData(cue.effect_id)
            if effect_index >= 0:
                page.effect_preset.blockSignals(True)
                page.effect_preset.setCurrentIndex(effect_index)
                page.effect_preset.blockSignals(False)
                page._load_motion_controls(cue.effect_id)
        page.style_controller._load_style_inspector(selection_refresh=True)

    def _select_cue_ui(
        self, cue_id: str, *, refresh_advanced: bool = False, hydrate: bool = True,
        hydrate_style: bool = True, timeline_published: bool = False,
    ) -> None:
        page = self.page
        project = self.session.project
        if getattr(page, '_canvas_editor', None) is not None:
            hydrate = False
        previous_id = self.session.selected_cue_id
        if hasattr(page,"timeline"):
            page.timeline._unified_selection=False
            page.timeline.selected_audio_clip_ids.clear()
            page.timeline.selection_count_changed.emit(0)
        cue_id = str(cue_id or "")
        if not cue_id:
            page._manual_selection_hold = False
        if cue_id and hasattr(page, "timeline"):
            # Subtitle and video transforms are separate selection domains.
            # A subtitle selection must retire the video canvas handles.
            page.timeline.selected_video_clip_id = ""
            page.timeline.selected_segment_id = ''
            page.timeline.selected_segment_ids.clear()
            page.timeline.selected_transition_id = ''
            page.timeline.selected_clip_edge = None
            compositor = getattr(page, "video_compositor", None)
            if compositor is not None:
                compositor.set_selected_clip("")
        hydration_started = perf_counter()
        hydration_mark = hydration_started
        hydration_phases: dict[str, float] = {}

        def mark(phase: str) -> None:
            nonlocal hydration_mark
            now = perf_counter()
            hydration_phases[phase] = round((now - hydration_mark) * 1000.0, 3)
            hydration_mark = now

        if previous_id and previous_id != cue_id and hydrate:
            # Lightweight (playback-follow) selections never touch the
            # editor, so its content belongs to an older cue; committing it
            # here would attribute one cue's text to another.
            self.commit_manual_term_learning(previous_id)
        self.session.selected_cue_id = cue_id
        refresh_target = getattr(page, '_refresh_ai_design_target', None)
        if callable(refresh_target):
            refresh_target()
        timing=getattr(page,"_cue_timing_preview",None)
        if timing is not None and not getattr(page,'_review_fast_select',False):timing.request_warm()
        if cue_id:
            page.selection_model.active_id = cue_id
            row = page.timeline._timeline_row_by_id.get(cue_id)
            if not page.selection_model.scope.contains(cue_id, row=row):
                page.selection_model.set_scope(
                    SelectionScope.explicit((cue_id,), cue_id)
                )
            else:
                page.selection_model.scope = (
                    page.selection_model.scope.with_active(cue_id)
                )
        else:
            page.selection_model.set_scope(SelectionScope.empty())
        if page.timeline.selection_scope.contains(
            cue_id, row=page.timeline._timeline_row_by_id.get(cue_id)
        ):
            moved = page.timeline.selected_id != cue_id
            page.timeline.selected_id = cue_id
            if moved or not timeline_published:
                page.timeline.invalidate_cue(cue_id)
        else:
            page.timeline.set_selected(cue_id)
        if hasattr(page, "style_scope"):
            selected_index = page.style_scope.findData("selected")
            if selected_index >= 0:
                page.style_scope.setItemText(
                    selected_index,
                    tr("选中字幕（{count}）", count=page.selection_model.selected_count()),
                )
        mark("selection_scope_timeline")
        if self._timeline_commit == cue_id:
            # The command needs its real selection, but controls should bind
            # to the new text once, never to the intermediate old value.
            return
        sync_jump = getattr(page, "_sync_jump_position", None)
        if callable(sync_jump):
            sync_jump()  # 跳转 box follows the selection (2026-10-18)
        playing_follow = not hydrate or getattr(page,'_review_fast_select',False)
        page._selection_needs_hydration = playing_follow
        cursor_position = page.cue_text.textCursor().position() if not playing_follow else 0
        editor_had_focus = page.cue_text.hasFocus() if not playing_follow else False
        page._updating_editor = True
        try:
            if not project or not cue_id:
                if not playing_follow:
                    page.cue_text.clear()
                    page.translation_text.clear_binding()
                if hasattr(page, "position_overlay"):
                    page.position_overlay.hide()
                return
            cue = self.session._cue_lookup.get(cue_id)
            if cue is None:
                return
            if not playing_follow:
                page.timeline.reveal_cue(cue.id)
                # 2026-09-02（倍速顺滑）：播放期跟随选中只更新选择域/时间轴/
                # 表格行——编辑器与样式检查器水合（实测单次 280ms）推迟到暂停
                # 时补做（见 _playback_state_changed 的全量重选）。
                page._manual_text_baselines.setdefault(cue.id, cue.text)
                from .caption_text_tools import hydrate_editor
                hydrate_editor(page.cue_text, cue, cue.text)
                if (hasattr(page, "subtitle_edit_input") and not getattr(page, '_caption_following', False)
                        and getattr(page, "_canvas_editor", None) is not page.subtitle_edit_input):
                    if page.subtitle_edit_input.toPlainText() != cue.text:
                        page.subtitle_edit_input.blockSignals(True)
                        page.subtitle_edit_input.setPlainText(cue.text)
                        page.subtitle_edit_input.blockSignals(False)
                translations = read_fields(project, 'generation_metadata').get("translations", {})
                translation = (
                    str(translations.get(cue.id, "") or "")
                    if isinstance(translations, dict)
                    else ""
                )
                page.translation_text.bind(project, cue.id, translation)
                if editor_had_focus and not getattr(page, '_text_input_in_progress', False):
                    cursor = page.cue_text.textCursor()
                    cursor.setPosition(min(cursor_position, len(cue.text)))
                    page.cue_text.setTextCursor(cursor)
                page.start_ms.setValue(cue.start_ms)
                page.end_ms.setValue(cue.end_ms)
                page.duration_ms.setValue(cue.end_ms - cue.start_ms)
                speaker_index = page.speaker.findData(cue.speaker_id)
                page.speaker.setCurrentIndex(max(0, speaker_index))
                if hydrate_style and hasattr(page, "style_preset"):
                    self._request_style_selection()
                elif not hydrate_style and hasattr(page, "style_preview"):
                    page.style_preview.set_sample_text(page.style_controller._preview_cue_text())
                page._refresh_selected_cue_properties(cue)
                mark("cue_properties")
                if hasattr(page, "position_overlay"):
                    page.position_overlay.set_text(cue.text)
                    visible_target = (not getattr(getattr(page, '_caption_scene', None), 'active', False)
                                      or page._selected_cue_is_at_playhead(cue))
                    if visible_target:
                        page.position_overlay.sync_to_video(page.video)
                    if (
                        visible_target and getattr(page, "position_edit_button", None) is not None
                        and page.position_edit_button.isChecked()
                        and page.isVisible()
                        and bool(getattr(page.video,'_paused',True))
                        and getattr(page, "export_workspace", None) is None
                    ):
                        page.position_overlay.show()
                        page.position_overlay.raise_()
                    page._overlay_cue_id = cue.id
                    page._sync_transform_visual_overlay()
                mark("transform_sync")
                if refresh_advanced and hydrate_style:
                    page._sync_selected_cue_advanced(project.style_recipes.get(cue.style_id))
                page._refresh_current_review_context(cue)
                mark("review_context")
        finally:
            page._updating_editor = False
        from .studio_translation_edit import sync_editor_layer
        sync_editor_layer(page)
        recipe_payload = project.style_recipes.get(cue.style_id) if project and cue_id else None
        if getattr(page,'_review_fast_select',False):
            row=page.cue_model.row_for_cue_id(cue_id)
            if row>=0:
                blocker=QSignalBlocker(page.cue_table.selectionModel())
                page.cue_table.selectRow(row)
                del blocker
                page.cue_table.scrollTo(page.cue_model.index(row,3),QAbstractItemView.ScrollHint.EnsureVisible)
            return
        if (
            (isinstance(recipe_payload, Mapping)
             and recipe_payload
             and route_recipe(recipe_payload).engine == "remotion")
            or getattr(page, "_multitrack_composition_active", False)
            or getattr(page, "_audio_only_subtitle_active", False)
        ):
            # Native cues also have a LIVE raster above composed video. Their
            # text/style edits and undo must invalidate that same foreground.
            page._queue_caption_presentation(advanced=True,force=refresh_advanced)
        if hasattr(page, "ensure_active_subtitle_renderer"):
            page._queue_caption_presentation(owner_reason="cue_selected")
        mark("renderer_commit")
        row = page.cue_model.row_for_cue_id(self.session.selected_cue_id)
        if row >= 0:
            # Column 0 is hidden in the default reading view; Qt ignores
            # scrollTo() for that cell. The text column is visible in both
            # layouts, so a stable selection also becomes actually visible.
            index = page.cue_model.index(row, 3)
            if not page.cue_table.selectionModel().isRowSelected(row,index.parent()):
                # The canonical scope was already committed above. A mirrored
                # row must not re-enter table_selection_changed and hydrate
                # the inspector during lightweight playback-follow.
                blocker = QSignalBlocker(page.cue_table.selectionModel())
                page.cue_table.selectRow(row)
                del blocker
                page.cue_table.scrollTo(
                    index, QAbstractItemView.ScrollHint.EnsureVisible
                )
        mark("table_selection")
        page._studio_trace(
            "CUE_HYDRATION",
            cue_id=cue_id,
            total_ms=round((perf_counter() - hydration_started) * 1000.0, 3),
            phases_ms=hydration_phases,
        )

    def _queue_edit_hydration(self, advanced, style, published) -> None:
        """Rebind secondary controls after the gesture; row and timeline have already committed."""
        page, project, selected_id = self.page, self.session.project, self.session.selected_cue_id
        request=(project,selected_id,advanced,style,published)
        old=getattr(page,'_pending_edit_hydration',None)
        if old and old[:2]==request[:2]:
            request=(project,selected_id,old[2] or request[2],old[3] or request[3],old[4] and published)
        page._pending_edit_hydration=request
        timer=getattr(page,'_edit_hydration_timer',None)
        if timer is None:
            timer=page._edit_hydration_timer=QTimer(page)
            timer.setSingleShot(True)
            def deliver():
                p,key,advance,style,published=page._pending_edit_hydration
                page._pending_edit_hydration=None
                if p is self.session.project and key==self.session.selected_cue_id and not page._close_requested:
                    self._select_cue_ui(key,refresh_advanced=advance,hydrate_style=style,
                                        timeline_published=published)
            timer.timeout.connect(deliver)
        timer.start(0)

    def _fields_outdated(self, delta, was) -> bool:
        """The panels (words, times, look) no longer show the selected caption as it is.

        It was changed; or this edit took the selected one, ``was``, away and another is selected
        now; or a jump in the history changed captions without naming them."""
        selected, ids = self.session.selected_cue_id, delta.affected_cue_ids
        if selected != was:
            return True
        return bool(selected and (selected in ids or not ids and delta.dirty & DirtyDomain.CUE_MODEL))

    def _show_edited_captions(self, project, runtime) -> None:
        """Point table and timeline at the captions that are edited now.

        In a long project both show one published revision. A reader that needs the ordinary list
        (the translation window, say) makes the project leave it, and nobody told them: they showed
        the old words until the revision was taken back, once the user paused (caption_ownership)."""
        from ..projects.document_read import root_of
        from .published_caption_edit import TableRows
        if root_of(project) is not None:
            return
        page, model = self.page, self.page.cue_model
        if isinstance(model._view_cues, TableRows):
            shown = [row.id for row in model._view_cues.tree.query_range(float('-inf'), float('inf'))]
            if len(shown) == len(read_cues(project)) and shown == [
                    cue.id for cue in sorted(read_cues(project), key=lambda cue: cue.start_ms)]:
                model._rebuild_rows()       # no row moves, so the view keeps its place and selection
            else:
                model.refresh()
        if not isinstance(page.timeline._timeline_cue_by_id, dict):
            page.timeline.reindex_project(published=runtime)

    def consume_state_delta(self, delta: StateDelta, *, timeline_published: bool = False) -> None:
        """Update only consumers interested in the committed dirty domains."""

        project = self.session.project
        if project is None:
            return
        page = self.page
        was_selected = self.session.selected_cue_id
        dirty = delta.dirty
        affected = set(delta.affected_cue_ids)
        from ..timeline.studio_caption_timeline import independent_captions
        editor_edit = delta.action_id in {'caption_editor_preview', 'caption_editor_commit'}
        editor_splice = editor_edit and independent_captions(project)
        review_splice = bool(editor_edit and page._review_mode and dirty & DirtyDomain.CUE_MODEL)
        local_review_qc = review_splice and hasattr(project, '_qc_result') and not page._qc_full_scan_pending
        local_clip_splice = (delta.cue_replacement_complete and 0 < len(affected) <= 32
                             and independent_captions(project))
        if dirty & (DirtyDomain.CUE_CONTENT | DirtyDomain.CUE_TIMING | DirtyDomain.CUE_MODEL
                    | DirtyDomain.QC | DirtyDomain.CLIP_STATUS | DirtyDomain.PROJECT_METADATA
                    | DirtyDomain.SEQUENCE_STRUCTURE):
            if local_review_qc:
                page._review_splice_summary_pending = True
            else:
                page._cue_summary_pending = True
        if dirty & DirtyDomain.AUTOSAVE:
            bind_text(page.save_state, '未保存')
        if dirty & DirtyDomain.CUE_MODEL:
            runtime = self._read_runtime(project)
            scope = page.selection_model.scope
            if delta.selection_after and page.cue_model.row_for_cue_id(delta.selection_after) < 0:
                page._inserted_selection_target = (id(project), delta.selection_after)
                page._manual_selection_hold = True
            if delta.selection_after and (delta.selection_before != delta.selection_after
                    or page.cue_model.row_for_cue_id(delta.selection_after) < 0):
                scope = SelectionScope.explicit((delta.selection_after,), delta.selection_after)
            elif scope.mode == SelectionMode.ALL:
                scope = SelectionScope.all(len(lookup_for_runtime(runtime)), delta.selection_after)
            elif scope.mode == SelectionMode.EXPLICIT_IDS:
                scope = SelectionScope.explicit((key for key in scope.explicit_ids
                    if key in lookup_for_runtime(runtime)), delta.selection_after)
            elif scope.mode == SelectionMode.ROW_RANGE:
                old_order = [page.cue_model.cue_at(row).id for row in range(page.cue_model.rowCount())]
                scope = SelectionScope.explicit((key for key in scope.materialize(old_order)
                    if key in lookup_for_runtime(runtime)), delta.selection_after)
            page.selection_model.set_scope(scope)
            lookup = lookup_for_runtime(runtime)
            mutable_view=(delta.local_caption_state and independent_captions(project)
                          and isinstance(self.session._cue_lookup,dict))
            if delta.cue_replacement_complete and affected and (delta.caption_revision is not None or mutable_view):
                if mutable_view:
                    # A legacy paste may replace the canonical list while
                    # preserving all surviving instances. Rebind those rows
                    # from the committed index; keep unrelated text baselines.
                    self.session._cue_lookup=dict(lookup)
                for key in affected:
                    cue = lookup.get(key)
                    if cue is None:
                        self.session._cue_lookup.pop(key, None)
                        page._manual_text_baselines.pop(key, None)
                    else:
                        self.session._cue_lookup[key] = cue
                        page._manual_text_baselines.setdefault(key, cue.text)
            else:
                self.session._cue_lookup = dict(lookup)
                page._manual_text_baselines = {
                    cue.id: page._manual_text_baselines.get(cue.id, cue.text) for cue in read_cues(project)
                }
            if review_splice:
                page._sync_review_split_scope()
            review_rows = affected
            if local_review_qc:
                from ..subtitle_rules.current_issues import invalidate
                invalidate(project, affected)
                page._queue_review_publication()
            ordered_splice = (delta.cue_replacement_complete and independent_captions(project)
                              and page.cue_model.refresh_ordered_splice(affected))
            if not ordered_splice and (editor_splice or local_clip_splice or review_splice):
                ordered_splice = page.cue_model.refresh_caption_splice(review_rows)
            if not ordered_splice:
                page.cue_model.refresh()
            if delta.selection_after != self.session.selected_cue_id:
                self.session.selected_cue_id = delta.selection_after
        elif delta.caption_revision is None and dirty & (
            DirtyDomain.CUE_CONTENT
            | DirtyDomain.CUE_TIMING
            | DirtyDomain.CUE_STYLE
        ):
            # A prepared geometry command changes only transform and appearance
            # generation. Canonical table rows already hold those cue objects,
            # and none of their columns or filters displays those fields.
            runtime = getattr(project, '_studio_state_runtime', None)
            shared_geometry = (delta.action_id == 'bulk_caption_transform'
                               and getattr(runtime, '_view_cues', None) is read_cues(project))
            if shared_geometry:
                # The first write after a project opens replaces the cue objects (its save owner
                # hands the rows over). The lookup built at open then still holds the old ones:
                # take the full path once so the editor reads the cues that were just changed.
                rows = runtime._view_cues
                shared_geometry = bool(len(rows)) and self.session._cue_lookup.get(rows[0].id) is rows[0]
            if not shared_geometry:
                runtime = self._read_runtime(project)
                self.session._cue_lookup = dict(lookup_for_runtime(runtime))
                self._show_edited_captions(project, runtime)
                columns = None
                if dirty & DirtyDomain.CUE_CONTENT and not dirty & DirtyDomain.CUE_TIMING:
                    columns = (3, 4)
                if len(affected) > 1 or dirty & DirtyDomain.CUE_STYLE:
                    page.cue_model.refresh_cues(affected, columns,
                        recheck_filter=bool(dirty & (DirtyDomain.CUE_CONTENT | DirtyDomain.CUE_TIMING)))
                else:
                    for cue_id in affected:
                        page.cue_model.refresh_cue(cue_id, columns)

        sequence_handled = False
        if (
            dirty & DirtyDomain.SEQUENCE_STRUCTURE
            and delta.sequence_before is not None
            and delta.sequence_after is not None
        ):
            page._sequence_changed(
                delta.sequence_before,
                delta.sequence_after,
                _from_delta=True,
            )
            sequence_handled = True

        timing=getattr(page,"_cue_timing_preview",None)
        if timing is not None and dirty & (DirtyDomain.CUE_CONTENT | DirtyDomain.CUE_TIMING
                | DirtyDomain.CUE_MODEL | DirtyDomain.PROJECT_METADATA | DirtyDomain.SEQUENCE_STRUCTURE):
            timing.request_warm()

        if dirty & DirtyDomain.TIMELINE_INDEX and not sequence_handled:
            if editor_splice:
                page.timeline.patch_caption_index(affected)
            else:
                page.timeline.reindex_project(repaint=False,published=self._read_runtime(project))
            # A timing edit, or its undo, can also change a caption's speaker row.
            page.timeline.invalidate_ranges(delta.affected_ranges, affected, every_row=True)
        elif dirty & DirtyDomain.TIMELINE_PIXELS and not sequence_handled and not timeline_published:
            if affected:
                timing = bool(dirty & DirtyDomain.CUE_TIMING)
                if len(affected) > 1:
                    page.timeline.invalidate_cues(affected, timing=timing)
                else:
                    for cue_id in affected:
                        page.timeline.invalidate_cue(cue_id, timing=timing)
            else:
                page.timeline.update()

        if dirty & DirtyDomain.QC and not local_review_qc:
            from ..subtitle_rules.current_issues import invalidate
            local = (affected and not dirty & (DirtyDomain.CUE_MODEL | DirtyDomain.SEQUENCE_STRUCTURE)
                     and (not dirty & DirtyDomain.PROJECT_METADATA or dirty & DirtyDomain.CUE_TIMING))
            invalidate(project, affected if local else None)
            # Interactive razor/merge/delete/add edits touch a handful of cues.
            # The full QC rescan measured ~0.8-1.3s of GUI-thread time on a
            # real 976-cue project, which is exactly the post-edit freeze.
            # analyze_incremental recomputes the +/-2 neighbour window per
            # affected cue, so route small structural edits there and keep
            # full scans for bulk operations and first-time analysis.
            small_structural_edit = (
                dirty & DirtyDomain.CUE_MODEL
                and not dirty & DirtyDomain.SEQUENCE_STRUCTURE
                and len(affected) <= 64
                and hasattr(project, "_qc_result")
            )
            if small_structural_edit:
                page._pending_qc_cue_ids.update(affected)
            elif dirty & (DirtyDomain.CUE_MODEL | DirtyDomain.SEQUENCE_STRUCTURE):
                page._qc_full_scan_pending = True
                page._pending_qc_cue_ids.clear()
            else:
                page._pending_qc_cue_ids.update(affected)

        visual_dirty = dirty & (
            DirtyDomain.NATIVE_SUBTITLE
            | DirtyDomain.ADVANCED_PREVIEW
        )
        scene_requested = False
        if visual_dirty:
            page._initial_preview_timer.stop()
            if not page._visual_update_timer.isActive():page._visual_update_timer.start()
            # Only the selected cue gets overlay work; any other id just
            # restarts the same timer (once, not once per affected cue).
            selected = self.session.selected_cue_id
            targets = affected or {selected}
            if selected and selected in targets:
                scene_requested = page._schedule_render_refresh(selected)
            elif any(targets):
                scene_requested = page._schedule_render_refresh(next(cue_id for cue_id in targets if cue_id))

        selected_id = self.session.selected_cue_id
        if (self._fields_outdated(delta, was_selected) and self._timeline_commit != selected_id
                and not getattr(page, '_text_input_in_progress', False)
                and not getattr(page, '_review_fast_select', False)
                and not (getattr(page,'_style_publication_owned',False) and not dirty &
                         (DirtyDomain.CUE_CONTENT|DirtyDomain.CUE_TIMING|DirtyDomain.CUE_MODEL))) and dirty & (
            DirtyDomain.CUE_CONTENT
            | DirtyDomain.CUE_TIMING
            | DirtyDomain.CUE_STYLE
            | DirtyDomain.CUE_MODEL
        ):
            hydrate_style = (getattr(page, '_selection_needs_hydration', False)
                             or bool(dirty & (DirtyDomain.CUE_STYLE | DirtyDomain.CUE_TIMING
                                              | DirtyDomain.CUE_MODEL | DirtyDomain.PROJECT_METADATA
                                              | DirtyDomain.TRANSFORM)))
            self._queue_edit_hydration(bool(dirty & DirtyDomain.ADVANCED_PREVIEW),hydrate_style,timeline_published)

        from .studio_analysis_request import highlight_surface
        if dirty & (DirtyDomain.CLIP_STATUS | DirtyDomain.VIDEO_TRACKS | DirtyDomain.MEDIA_POOL) and highlight_surface(page) is not None:
            page._refresh_danmaku_status()
            from .highlight_workflow import candidate_of, timeline_range
            candidate=candidate_of(page,getattr(page,'_highlight_active_candidate',''))
            if candidate is not None and candidate.clip_range:
                page._highlight_preview=None
                page.timeline._highlight_preview_range=timeline_range(project,candidate.source_path,*candidate.clip_range)
                key=candidate.key_moment_ms
                mapped=timeline_range(project,candidate.source_path,key,key+1) if key is not None else None
                page.timeline._highlight_key_moment=mapped[0] if mapped else None
        if dirty & DirtyDomain.AUTOSAVE:
            page._schedule_autosave()
        if review_splice and not getattr(page, '_caption_draft', None) and delta.action_id == 'caption_editor_commit':
            page._restore_visible_review_selection()
        if visual_dirty and not scene_requested:
            # Paused edits have no following playback tick. Re-evaluate the
            # active set now, retire the old scene token, and prepare only the
            # current captions. The ready callback publishes the replacement.
            present = getattr(page, '_queue_caption_presentation', None)
            if callable(present):
                present()
        if os.environ.get("TWOBYTEASR_DEBUG_SUBTITLES") == "1":
            page._dump_selection_render_truth_probe()

    def changed(self, *, refresh_advanced: bool = True) -> None:
        """Compatibility commit for low-frequency callers not yet typed."""

        project = self.session.project
        if project is None:
            return
        dirty = (
            DirtyDomain.CUE_MODEL
            | DirtyDomain.CUE_CONTENT
            | DirtyDomain.CUE_TIMING
            | DirtyDomain.CUE_STYLE
            | DirtyDomain.TIMELINE_INDEX
            | DirtyDomain.TIMELINE_PIXELS
            | DirtyDomain.NATIVE_SUBTITLE
            | DirtyDomain.QC
            | DirtyDomain.CLIP_STATUS
            | DirtyDomain.AUTOSAVE
        )
        if refresh_advanced:
            dirty |= DirtyDomain.ADVANCED_PREVIEW | DirtyDomain.TRANSFORM
        # The body mutates nothing, so a rollback copy of every cue (2090
        # deep copies per speaker edit, 2026-10-22) could never be used.
        with state_for(project).transaction(
            project,
            action_id="legacy_project_changed",
            dirty=dirty,
            affected_cue_ids=(cue.id for cue in project.cues),
            snapshot_cues=False,
        ):
            pass

    def model_changed(self) -> None:
        """Refresh a structural edit without invoking Remotion/FFmpeg.

        Adding, deleting, splitting, locking, or reordering timeline model
        data does not change the selected cue's visual recipe.  Those actions
        must stay process-free; an explicit style edit or later cue selection
        remains responsible for requesting an advanced preview.
        """
        project = self.session.project
        if project is None:
            return
        with state_for(project).transaction(
            project,
            snapshot_cues=False,  # empty body: nothing to roll back
            action_id="legacy_model_changed",
            dirty=(
                DirtyDomain.CUE_MODEL
                | DirtyDomain.CUE_TIMING
                | DirtyDomain.TIMELINE_INDEX
                | DirtyDomain.TIMELINE_PIXELS
                | DirtyDomain.NATIVE_SUBTITLE
                | DirtyDomain.QC
                | DirtyDomain.AUTOSAVE
            ),
            affected_cue_ids=(cue.id for cue in project.cues),
        ):
            pass

    def cue_changed(
        self,
        cue_id: str,
        *,
        timing: bool = False,
        columns: tuple[int, ...] | None = None,
    ) -> None:
        """Compatibility commit for direct single-cue mutations."""

        project = self.session.project
        if project is None:
            return
        dirty = (
            DirtyDomain.CUE_TIMING if timing else DirtyDomain.CUE_CONTENT
        ) | (
            DirtyDomain.TIMELINE_INDEX if timing else DirtyDomain.TIMELINE_PIXELS
        ) | DirtyDomain.NATIVE_SUBTITLE | DirtyDomain.QC | DirtyDomain.AUTOSAVE
        with state_for(project).transaction(
            project,
            action_id="legacy_cue_changed",
            dirty=dirty,
            affected_cue_ids=(cue_id,),
        ):
            pass
        self.page._sync_loop_region_after_cue_change(cue_id)

    @observed('cue.edit')
    def set_text(
        self,
        cue_id: str,
        value: str,
        *,
        command_text: str = "Edit subtitle",
        origin: MutationOrigin = MutationOrigin.USER_EDIT,
        end_mark: bool | None = None,
    ) -> bool:
        project = self.session.project
        if not project:return False
        from ..projects.document_read import read_cue_by_id, read_records, read_value
        try:cue=read_cue_by_id(project,str(cue_id))
        except KeyError:return False
        from ..subtitle_rules.punctuation_style import cue_end_mark
        if end_mark is not None and bool(end_mark) == cue_end_mark(cue):
            end_mark = None
        if str(value) == cue.text and end_mark is None:
            if origin != MutationOrigin.USER_EDIT or self.page.cue_model.original_text(cue) == cue.text:
                return False
        if self.keeps_locked(cue):
            return False
        if (str((read_value(project, "generation_metadata", "translations") or {}).get(cue.id, "") or "").strip()
                and cue.id not in read_records(project)):
            # Preserve pre-edit original text in translation_records so status
            # cleanly derives `needs_update` and surfaces 「重翻此句」.
            from ..timeline.managed_caption_fields import ensure_records, managed_root
            root = managed_root(project)
            if root is None or cue.id not in ensure_records(project, root).translation_keys(record=True):
                from ..subtitle_rules.subtitle_translation import migrate
                migrate(project)
        from ..timeline.studio_commands import LEARNABLE_TEXT_ORIGINS

        if origin in LEARNABLE_TEXT_ORIGINS:
            self.page._manual_text_baselines.setdefault(cue.id, cue.text)
        def changed(cue_id=cue.id):
            self.cue_changed(cue_id, columns=(3, 4))
        command = SetCueFieldsCommand
        if origin == MutationOrigin.MODEL_ADOPTION and command_text == '采用画面证据修正字幕':
            from .studio_glossary_autosave import visual_command_for
            command = visual_command_for(self.page, project, cue, str(value), cue_id)
        self.session.undo_stack.push(
            command(
                project,
                cue.id,
                {"text": str(value)},
                command_text,
                changed,
                origin,
                learning_observer=self.observe_learnable_text,
                **({} if end_mark is None else {'end_mark': end_mark}),
            )
        )
        if origin not in LEARNABLE_TEXT_ORIGINS:
            # AI / SafeFix / import text must never be attributed to the user:
            # advance the learning baseline so the debounced commit sees no diff.
            self.page._manual_text_baselines[cue.id] = str(value)
            return True
        self.page._manual_learning_timer.start()
        # Text/line edits never change manually authored timing. Overflow is
        # handled by layout and the explicit split action only.
        return True

    def set_displayed_text(self, cue_id: str, value: str, **options) -> bool:
        """``set_text`` for text typed into an editor that showed the caption as the picture does.

        Under 添加标点 the editors open with the automatic 、。 (2026-12-13, user): an
        untouched automatic mark is not written into the manuscript, a deleted final mark
        turns this caption's final mark off. Other styles store the text as typed."""
        project = self.session.project
        if not project:return False
        from ..subtitle_rules.punctuation_style import add_mode_editing, editor_text, editor_value
        if not add_mode_editing(project):
            return self.set_text(cue_id, value, **options)
        from ..projects.document_read import read_cue_by_id
        try:cue=read_cue_by_id(project,str(cue_id))
        except KeyError:return False
        if str(value) == editor_text(project, cue):
            return False
        text, end_mark = editor_value(project, cue, str(value))
        return self.set_text(cue_id, text, end_mark=end_mark, **options)

    # ------------------------- glossary learning hooks -------------------------

    def observe_learnable_text(self, command, undone: bool) -> None:
        """Follow undo/redo of human text edits with learning evidence.

        Typing chains debounce through the existing timer; discrete actions
        (search & replace) carry ``learning_meta`` with their own token and
        explicit (needle, replacement) pair, so undo reverts exactly that
        action's evidence and redo re-records it idempotently.
        """
        from ..timeline.studio_commands import BatchReplaceTextCommand

        meta = getattr(command, "learning_meta", None)
        project = self.session.project
        if meta is not None:
            token = str(meta.get("token") or "")
            pair = meta.get("pair") or ()
            origin = str(meta.get("origin") or "search_replace")
            if not token or len(pair) != 2:
                return
            if undone:
                from .studio_glossary_autosave import revert_learning
                revert_learning(self.page, [token])
                return
            if isinstance(command, BatchReplaceTextCommand):
                batch = command.before, command.after
            else:
                batch = {command.cue_id: command.before['text']}, {command.cue_id: command.after['text']}
            from .studio_glossary_autosave import collect_manual_edit
            collect_manual_edit(self.page, project,
                str(pair[0]),
                str(pair[1]),
                project=str(self.session.project_path or (project.project_id if project else "")),
                batch=batch, context=next(iter(batch[1].values()), '')[:240],
                origin=origin,
                source="studio_search_replace",
                token=token,
            )
            return
        if undone:
            # Typing chain undone: revert evidence whose resulting text no
            # longer holds, and move the baseline back to the restored text.
            before = command.before if isinstance(command.before, dict) else {}
            restored = str(before.get("text") or "")
            cue_id = str(getattr(command, "cue_id", "") or "")
            if not cue_id:
                return
            tokens = list(self.page._learning_evidence_tokens.get(cue_id, ()))
            if tokens:
                from .studio_glossary_autosave import revert_learning
                revert_learning(self.page,
                    tokens, cue_after_text=restored
                )
            self.page._manual_text_baselines[cue_id] = restored
            return
        before = command.before if isinstance(command.before, dict) else {}
        old_text = before.get("text")
        cue_id = str(getattr(command, "cue_id", "") or "")
        if cue_id and isinstance(old_text, str):
            self.page._manual_text_baselines.setdefault(cue_id, old_text)
        self.page._manual_learning_timer.start()

    @observed('cue.translation')
    def set_translation(self, cue_id: str, value: str, *, target=None) -> bool:
        project = self.session.project
        if not project:
            return False
        from ..projects.document_read import read_lookup
        cue = read_lookup(project).get(cue_id)
        if cue is None or self.keeps_locked(cue, translation=True):
            return False
        # A typed translation is a manual record: protected from AI batches and
        # kept with its history (the render view follows the records).
        from .studio_bilingual import set_manual_translation
        try:
            return set_manual_translation(self, cue_id, str(value),
                                          lambda cue_id=cue_id: self.cue_changed(cue_id, columns=()),
                                          target=target)
        except ValueError as exc:
            self.page.save_state.setText(str(exc))
            return False

    @observed('cue.speaker')
    def set_speaker(self, cue_id: str, speaker_id: str) -> bool:
        project = self.session.project
        cue = self.session._cue_lookup.get(str(cue_id))
        if not project or cue is None or not speaker_id or speaker_id == cue.speaker_id:
            return False
        if self.refuses_moves({cue.id: str(speaker_id)}):
            self._restore_fields()
            return False
        self.session.undo_stack.push(
            SetCueFieldsCommand(
                project,
                cue.id,
                {"speaker_id": str(speaker_id)},
                "Change speaker",
                lambda cue_id=cue.id: self.cue_changed(
                    cue_id, timing=True, columns=(2, 4)
                ),
            )
        )
        return True

    @observed('cue.trim')
    def set_timing(self, cue_id: str, start: int, end: int) -> bool:
        project = self.session.project
        start, end = int(start), int(end)
        if not project:
            return False
        if end <= start:
            self.select_cue(cue_id)
            return False
        cue = self.session._cue_lookup.get(str(cue_id))
        if cue is None or (start, end) == (cue.start_ms, cue.end_ms):
            return False
        if self.keeps_locked(cue):
            self._restore_fields()
            return False
        local=prepare_intervals(project,{cue.id:(start,end,cue.speaker_id)},"Adjust timing",self.model_changed)
        if local is not None:
            self.session.undo_stack.push(local)
            return True
        self.session.undo_stack.push(
            SetCueFieldsCommand(
                project,
                cue.id,
                {"start_ms": start, "end_ms": end},
                "Adjust timing",
                lambda cue_id=cue.id: self.cue_changed(
                    cue_id, timing=True, columns=(1, 4)
                ),
            )
        )
        return True

    def text_changed(self) -> None:
        cue_id = self.session.selected_cue_id
        if self.page._updating_editor or not self.session.project or not cue_id:
            return
        # QTextDocument already owns the cursor, selection and IME state.
        # Do not hydrate all inspectors back into the emitting editor.
        self.page._text_input_in_progress = True
        try:
            tools = getattr(self.page.cue_text, '_caption_tools', None)
            if tools is not None: tools.commit()
            else: self.set_text(cue_id, self.page.cue_text.toPlainText())
        finally:
            self.page._text_input_in_progress = False

    def commit_manual_term_learning(self, cue_id: str | None = None) -> None:
        from ..glossary.glossary_learning import new_evidence_token

        project = self.session.project
        cue_id = str(cue_id or self.session.selected_cue_id or "")
        if not project or not cue_id:
            return
        cue = self.session._cue_lookup.get(cue_id)
        if cue is None:
            return
        page = self.page
        before = page._manual_text_baselines.get(cue_id, cue.text)
        after = cue.text
        if before == after:
            return
        token = new_evidence_token()
        from .studio_glossary_autosave import after_evidence, collect_manual_edit
        collect_manual_edit(page, project,
            before,
            after,
            project=str(self.session.project_path or project.project_id),
            speaker=page._studio_speaker_name(cue.speaker_id),
            context=after[:240], cue_id=cue_id,
            origin=MutationOrigin.USER_EDIT,
            source="studio_manual_edit",
            token=token,
        )
        recorded = page._learning_evidence_tokens.setdefault(cue_id, [])
        if token not in recorded:
            recorded.append(token)
            del recorded[:-24]
        page._manual_text_baselines[cue_id] = after
        def offer(_):
            try:
                from .studio_finish_flow import on_manual_text_edited
                on_manual_text_edited(page, before, after)
            except Exception:  # noqa: BLE001
                pass
        after_evidence(page, project, offer)        # its counts come from the evidence being written

    def translation_changed(self) -> None:
        cue_id = self.session.selected_cue_id
        if self.page._updating_editor or not self.session.project or not cue_id:
            return
        self.page._text_input_in_progress = True
        try:
            tools = getattr(self.page.translation_text, '_caption_tools', None)
            if tools is not None: tools.commit()
            else: self.set_translation(cue_id, self.page.translation_text.toPlainText())
        finally:
            self.page._text_input_in_progress = False

    def speaker_changed(self, _index: int) -> None:
        cue_id = self.session.selected_cue_id
        value = str(self.page.speaker.currentData() or "")
        if self.page._updating_editor or not self.session.project or not cue_id:
            return
        self.set_speaker(cue_id, value)

    def timing_fields_changed(self) -> None:
        cue_id = self.session.selected_cue_id
        if self.page._updating_editor or not self.session.project or not cue_id:
            return
        start = self.page.start_ms.value()
        self.set_timing(cue_id, start, start + self.page.duration_ms.value())

    def timeline_timing_changed(self, cue_id: str, start: int, end: int) -> None:
        self.set_timing(cue_id, start, end)

    @observed('cue.drag_commit')
    def commit_timeline_edit(self, values) -> None:
        if self.session.project and values:
            free, locked = self.split_locked(values)
            if locked and not free:
                self._restore_fields()
                self.say_locked(locked)
                return
            values = {key: values[key] for key in free}
            lookup = self.session._cue_lookup
            if self.refuses_moves({key: value.speaker_id for key, value in values.items()
                                   if key in lookup and value.speaker_id != lookup[key].speaker_id}):
                self._restore_fields()
                return
            cmd=prepare_intervals(self.session.project,{k:(v.start_ms,v.end_ms,v.speaker_id) for k,v in values.items()},
                                  "调整字幕时间与轨道",self.model_changed)
            self.session.undo_stack.push(cmd if cmd is not None else EditCueIntervalsCommand(
                self.session.project, values, self.model_changed))
            self._say_skipped(locked)

    @observed('cue.add')
    def add_subtitle_at_playhead(self) -> None:
        with self.page._interaction_runtime_audit.measure("T new subtitle"):
            return self._add_subtitle_at_playhead()

    def _add_subtitle_at_playhead(self) -> None:
        from .nested_sequence_ui import captions_belong_to_parent
        if captions_belong_to_parent(self.page):
            return
        project = self.session.project
        if not project:
            return
        page = self.page
        if page.timeline.active_subtitle_layer == "translation":
            from .studio_translation_edit import edit_translation
            edit_translation(page)
            return
        start = max(0, int(page.timeline.playhead_ms))
        duration = 2_000
        from ..timeline.studio_edit_sequence import timeline_duration_ms
        project_duration = int(timeline_duration_ms(project) or project.media.duration_ms or 0)
        if project_duration:
            start = min(start, max(0, project_duration - 1))
            duration = min(duration, project_duration - start)
        header = getattr(page.timeline, 'selected_track_header', None)
        speaker_id = header[1] if header and header[0] == 'subtitle' else ""
        if speaker_id in page.timeline.locked_speakers:
            bind_text(page.save_state, '轨道已锁定，请先解锁')
            return
        selected_id = self.session.selected_cue_id
        if selected_id and not speaker_id:
            current = self.session._cue_lookup.get(selected_id)
            speaker_id = current.speaker_id if current else ""
        if not speaker_id:
            ordered = page.timeline.speaker_ids()
            speaker_id = (
                ordered[-1]
                if ordered
                else (project.speakers[0].id if project.speakers else "S00")
            )
        if speaker_id in page.timeline.locked_speakers:
            bind_text(page.save_state, '轨道已锁定，请先解锁')
            return
        style_id = "default"
        if selected_id:
            current = self.session._cue_lookup.get(selected_id)
            style_id = current.style_id if current else style_id
        self._insert_empty_cue(start, start + duration, speaker_id, style_id)

    def _insert_empty_cue(self, start, end, speaker_id, style_id):
        from .nested_sequence_ui import captions_belong_to_parent
        if captions_belong_to_parent(self.page):
            return
        project = self.session.project
        page = self.page
        cue = StudioCue(
            id=f"cue-{uuid.uuid4().hex[:10]}",
            start_ms=start,
            end_ms=end,
            text="",
            original_text="",
            speaker_id=speaker_id,
            style_id=style_id,
        )
        previous_id = self.session.selected_cue_id
        page._manual_selection_hold = True
        self.session.undo_stack.push(add_cue_command(project, cue, self.model_changed))
        self.select_cue(cue.id, refresh_advanced=False)
        created = self.session._cue_lookup.get(cue.id)
        if created is not None:
            page._pending_new_cue_id = cue.id
            page._pending_new_cue_previous_id = previous_id
            page._pending_new_cue_undo_index = self.session.undo_stack.index()
            page._begin_canvas_inline_edit()

    def insert_relative(self, mode):
        from ..projects.project_range import range_points
        from ..timeline.studio_edit_sequence import caption_projection_sequence, timeline_duration_ms
        from ..timeline.studio_sequence_mapper import timeline_to_source

        page = self.page
        project = self.session.project
        if project is None:
            return
        timeline = page.timeline
        cue = timeline._timeline_cue_by_id.get(self.session.selected_cue_id)
        if cue is None or len(self.selected_cue_ids()) > 1:
            bind_text(page.save_state, '请先选中一条字幕')
            return
        if cue.speaker_id in timeline.locked_speakers:
            bind_text(page.save_state, '轨道已锁定，请先解锁')
            return
        occupied = [other for other in timeline._timeline_cue_by_id.values() if other.speaker_id == cue.speaker_id]
        if mode == 'range':
            start, end = range_points(project)
            if start is None or end is None:
                bind_text(page.save_state, '先用 I 和 O 设置空白字幕的入点和出点')
                return
        elif mode == 'before':
            end = cue.start_ms
            start = max(0, end - 2000, *(other.end_ms for other in occupied if other.start_ms < end))
        else:
            start = cue.end_ms
            end = min(timeline_duration_ms(project), start + 2000,
                      *(other.start_ms for other in occupied if other.end_ms > start))
        if end - start < MIN_CUE_DURATION_MS or any(other.start_ms < end and start < other.end_ms for other in occupied):
            bind_text(page.save_state, '同轨空白时间不足，请先调整相邻字幕边界')
            return
        sequence = caption_projection_sequence(project)
        recognition = project.generation_metadata.get('timeline_recognition')
        if recognition and sequence.to_dict() != recognition.get('sequence'):
            bind_text(page.save_state, '剪辑已变更，无法将新字幕无损映射到识别工程')
            return
        if not recognition and project.render_settings.get('_cue_domain') != 'timeline' and not sequence.is_identity():
            first = timeline_to_source(sequence, start)
            last = timeline_to_source(sequence, end - 1)
            if first is None or last is None or first.segment_id != last.segment_id:
                bind_text(page.save_state, '新字幕跨剪辑边界，请缩短空白范围')
                return
            source_segment = next(segment for segment in sequence.segments if segment.id == first.segment_id)
            rate = source_segment.source_duration_ms / source_segment.duration_ms
            start, end = first.source_ms, round(source_segment.source_in_ms + (end - source_segment.timeline_in_ms) * rate)
            if end - start < MIN_CUE_DURATION_MS:
                bind_text(page.save_state, '换算到原素材后的空白时间不足')
                return
        timeline.set_subtitle_layer('original')
        self._insert_empty_cue(start, end, cue.speaker_id, cue.style_id)

    @observed('cue.track')
    def timeline_speaker_changed(
        self, cue_id: str, _old_speaker: str, new_speaker: str
    ) -> None:
        project = self.session.project
        if not project or not new_speaker:
            return
        cue = self.session._cue_lookup.get(cue_id)
        if cue is None or cue.speaker_id == new_speaker:
            return
        if self.refuses_moves({cue.id: new_speaker}):
            self._restore_fields()
            return
        try:
            self.session.undo_stack.push(
                AssignSpeakerCommand(
                    project,
                    [cue_id],
                    new_speaker,
                    self.speaker_structure_changed,
                )
            )
        except (KeyError, ValueError):
            self.page.timeline.update()

    def timeline_text_edited(
        self, cue_id: str, translation: bool, value: str
    ) -> None:
        if not self.session.project:
            return
        self.page.timeline.set_subtitle_layer("translation" if translation else "original")
        heap = getattr(self.page, '_project_heap', None)
        if heap is not None:
            heap.note_caption_commit()
        project = self.session.project
        previous = self._timeline_commit
        self._timeline_commit = cue_id
        changed = False
        presentation = getattr(self.page, '_caption_presentation_timer', None)
        pending_frame = presentation is not None and presentation.isActive() and not presentation.interval()
        try:
            self.select_cue(cue_id)
            if translation:
                changed = self.set_translation(cue_id, value)
            else:
                changed = self.set_displayed_text(cue_id, value)
        finally:
            self._timeline_commit = previous
            if project is self.session.project and self.session.selected_cue_id == cue_id:
                self._select_cue_ui(cue_id, refresh_advanced=bool(changed), timeline_published=True)
        if changed and not pending_frame and project is self.session.project:
            self._coalesce_offscreen_frame(cue_id)

    def _coalesce_offscreen_frame(self, cue_id):
        """Keep selection feedback immediate when a text edit is outside the paused frame."""
        page = self.page
        timer = getattr(page, '_caption_presentation_timer', None)
        scene = getattr(page, '_caption_scene', None)
        if (not timer or not timer.isActive() or not getattr(scene, 'active', False)
                or not getattr(page.video, '_paused', False) or getattr(page, '_canvas_editor', None)
                or not getattr(scene, 'token', None) or cue_id in scene.token[4]):
            return
        delta = getattr(self.session.runtime, 'last_delta', None)
        cue = self.session._cue_lookup.get(cue_id)
        if (cue is None or delta is None or page._selected_cue_is_at_playhead(cue) or not delta.local_caption_state
                or delta.affected_cue_ids != {cue_id} or delta.dirty & (DirtyDomain.CUE_TIMING | DirtyDomain.CUE_STYLE)
                or not delta.dirty & DirtyDomain.CUE_CONTENT):
            return
        page._sync_canvas_selection()
        timer.start(80)  # a new playhead or selection request preempts this in _queue_caption_presentation
        if page._preview_timer.isActive():
            page._preview_timer.start(80)

    def nudge(self, delta: int) -> None:
        project = self.session.project
        cue_id = self.session.selected_cue_id
        if not project or not cue_id:
            return
        cue = cue_by_id(project, cue_id)
        start = max(0, cue.start_ms + int(delta))
        self.set_timing(cue.id, start, start + (cue.end_ms - cue.start_ms))

    def _video_edit_mode(self) -> bool:
        """A video clip or a video/audio track header is the current target."""
        timeline = self.page.timeline
        header = getattr(timeline, 'selected_track_header', None)
        return bool(getattr(timeline, 'selected_video_clip_id', '')
                    or getattr(timeline, 'selected_audio_clip_ids', ())
                    or (header and header[0] in {'video', 'audio'}))

    @observed('cue.ripple_qw')
    def trim_to_playhead(self, edge: str) -> None:
        """A manual caption target is deliberate; playback highlight is not.

        A chosen sound clip standing on its own gets its own end moved; nothing else does.
        With no picture on the timeline a caption is only ever shortened: one that is not under
        the playhead stays as it is (user decision, 2026-12-27).
        """
        project = self.session.project
        if not project:
            return
        timeline = self.page.timeline
        if any(getattr(timeline, gesture, None) for gesture in ('_clip_drag', '_group_drag', '_drag', '_razor_drag')):
            return  # Finish the live gesture before editing its input geometry.
        cue = self.explicit_edit_target()
        if cue is None and self.page._trim_audio_to_playhead(edge):
            return
        header = getattr(timeline, 'selected_track_header', None)
        subtitle_lane = header[1] if header and header[0] == 'subtitle' else ''
        subtitle_context = bool(subtitle_lane or getattr(self.page, '_review_mode', False))
        media_present = any(track.clips for tracks in (project.video_tracks, project.audio_tracks)
                            for track in tracks)
        if cue is None and not self._video_edit_mode() and (subtitle_context or not media_present):
            cue = self.resolve_edit_target(int(timeline.playhead_ms), speaker_only=subtitle_lane)
            if self._would_lengthen(project, cue):
                return
            if cue is not None:
                self.session.observed_playhead_target_id = cue.id
                self.session.playhead_target_id = cue.id
                self._mirror_clock_selection(cue.id)
                cue = self.session._cue_lookup.get(cue.id) or cue
            elif subtitle_context:
                bind_text(self.page.save_state, '当前字幕轨没有可调整的字幕')
                return
        if cue is None:
            self.page._ripple_video_to_playhead(edge)
            return
        if self.page._manual_selection_hold and len(self.selected_cue_ids()) != 1:
            bind_text(self.page.save_state, 'Q/W 边界编辑请只选中一条字幕')
            return
        if cue.speaker_id in self.page.timeline.locked_speakers:
            bind_text(self.page.save_state, '轨道已锁定，请先解锁')
            return
        if self._would_lengthen(project, cue):
            return
        point = int(self.page.timeline.playhead_ms)
        start, end = (point, cue.end_ms) if edge == 'start' else (cue.start_ms, point)
        if start < 0 or end - start < MIN_CUE_DURATION_MS:
            bind_text(self.page.save_state, '字幕时长不能小于 {MIN_CUE_DURATION_MS} 毫秒', MIN_CUE_DURATION_MS=MIN_CUE_DURATION_MS)
            return
        from ..timeline.studio_edit_sequence import map_timing_to_source
        if project.render_settings.get('_cue_domain') != 'timeline' and map_timing_to_source(project, cue_by_id(project, cue.id), start, end) is None:
            bind_text(self.page.save_state, '字幕跨剪辑边界，无法无损调整时间')
            return
        self.set_timing(cue.id, start, end)

    def _would_lengthen(self, project, cue):
        """Whether Q/W has nothing to shorten: no picture on the timeline and ``cue`` beside the playhead."""
        if (cue is None or cue.start_ms <= int(self.page.timeline.playhead_ms) <= cue.end_ms
                or any(track.clips for track in project.video_tracks)):
            return False
        bind_text(self.page.save_state, '时间轴上没有画面时，Q/W 只能剪短播放头处的字幕')
        return True

    def explicit_edit_target(self):
        """Manual cue selection, independent of the playback highlight."""
        page = self.page
        header = getattr(page.timeline, 'selected_track_header', None)
        if (not getattr(page, '_manual_selection_hold', False)
                or getattr(page.timeline, 'selected_video_clip_id', '')
                or getattr(page.timeline, 'selected_audio_clip_ids', ())
                or (header and header[0] != 'subtitle')):
            return None
        return self.session._cue_lookup.get(self.session.selected_cue_id)

    @observed('cue.split')
    def split_at(self, cue_id: str, split_ms: int, *, require_measured=False) -> None:
        project = self.session.project
        if not project:
            return
        from ..app.newbie_tasks import mark
        mark('cut')
        cue = read_cue_by_id(project, cue_id)
        if self.keeps_whole(cue):
            return
        # The timeline razor preview snaps and resolves before emitting, so
        # this value is already exactly what the preview card showed. Do NOT
        # snap again here: a second snap pass can shift a few ms and flip the
        # character rounding, producing a cut that differs from the preview.
        from ..timeline.studio_edit_sequence import map_timing_to_source
        from ..timeline.studio_timing import describe_split, SplitBlocked
        view = lookup_for_runtime(self.session.runtime).get(cue_id, cue)
        preview = describe_split(view, int(split_ms), project=evidence_view(project),
                                 snap_to_word=not require_measured or self.page.timeline.snap_enabled)
        shown = getattr(self.page.timeline, 'razor_committed_preview', None)
        if shown is not None:
            self.page.timeline.razor_committed_preview = None
        if isinstance(preview, SplitBlocked):
            bind_text(self.page.save_state, {
                'before_first_word': '切点在首字发音之前，前段没有文字，未切分',
                'after_last_word_onset': '切点在末字开始发音之后，后段没有文字，未切分',
            }.get(preview.reason, '这条字幕太短，无法在此切分'))
            return
        if require_measured and not preview.measured:
            self.open_text_split(cue_id)
            return
        if shown is not None and shown[0] == cue_id and int(shown[1].split_ms) == int(preview.split_ms) and (
                shown[1].left_text, shown[1].right_text) != (preview.left_text, preview.right_text):
            # The preview IS the commit: never re-allocate text differently.
            bind_text(self.page.save_state, '字幕在预览后已改变，未切分；请重新选择切点')
            return
        mapped = map_timing_to_source(project, cue, preview.split_ms, preview.split_ms + 1)
        if mapped is None:
            bind_text(self.page.save_state, '切点跨剪辑边界，无法无损映射到原字幕')
            return
        try:
            command = split_cue_command(
                project,
                cue.id,
                mapped[0],
                preview.left_text,
                preview.right_text,
                self.model_changed,
            )
        except ValueError as error:  # e.g. inside an emoji (2026-10-24 grapheme guard)
            bind_text(self.page.save_state, error.args[0] if error.args else str(error))
            return
        self.session.undo_stack.push(command)
        if preview.measured:
            bind_text(self.page.save_state, '已按字级时间切分：「{left}」｜「{right}」',
                      left=preview.left_text[-4:], right=preview.right_text[:4])
        else:
            bind_text(self.page.save_state, '此段缺少有效字级对齐：文字分界为估算，请试听核对')
        self.page._studio_trace('RazorTiming', cue_id=cue_id, timeline_cut=preview.split_ms,
                                stored_cut=mapped[0], source=preview.timing_source,
                                reason=preview.timing_reason, right_word_start=preview.right_word_start_ms)

    def split_current(self) -> None:
        project = self.session.project
        cue_id = self.session.selected_cue_id
        if not project or not cue_id:
            return
        cue = read_cue_by_id(project, cue_id)
        if len(cue.text) < 2:
            return
        view = lookup_for_runtime(self.session.runtime).get(cue_id, cue)
        point = int(self.page.timeline.playhead_ms)
        from ..timeline.studio_timing import SPLIT_MIN_CUE_DURATION_MS
        if not view.start_ms + SPLIT_MIN_CUE_DURATION_MS <= point <= view.end_ms - SPLIT_MIN_CUE_DURATION_MS:
            bind_text(self.page.save_state, '把播放头移到选中字幕内部再切分')
            return
        if view.speaker_id in self.page.timeline.locked_speakers:
            bind_text(self.page.save_state, '轨道已锁定，请先解锁')
            return
        self.split_at(cue_id, point, require_measured=True)

    # Why a position cannot be cut on its own (``text_split`` reasons, by prefix).
    TEXT_SPLIT_REASONS = (
        ("unconfirmed", "这里的切点没有第二份证据确认"),
        ("aligners_disagree", "两个对齐器在这里的切点不一致"),
        ("unmeasured", "对齐器没有实测到这里的切点"),
        ("not_graded", "这条字幕还没有切点分级（旧工程、改过文字，或时间轴不是对齐器）"),
        ("words_mismatch", "这里的字词时间对不上，或切出来太短"),
    )

    def open_text_split(self, cue_id: str) -> None:
        """Timeline menu: open the caption text; Ctrl+Enter splits at the cursor (2026-10-22)."""
        if self.page.timeline.open_text_split_editor(cue_id):
            bind_text(self.page.save_state, '把文字光标放在要切开的位置，按 Ctrl+Enter 拆分')

    @observed('cue.split_at_text')
    def split_at_text(self, cue_id: str, position: int, global_pos=None) -> None:
        """Split at a position in the caption text (2026-10-22, MFA plan step 4).

        An independently measured position is cut at its acoustic boundary
        (the middle of the pause between the two words when there is one);
        a position inside a word offers the nearest word boundaries; an
        unreliable one offers a new alignment (``timeline.text_split``).
        """
        project = self.session.project
        if not project or not cue_id:
            return
        from ..timeline.text_split import plan_text_split
        cue = cue_by_id(project, cue_id)
        if self.keeps_whole(cue):
            return
        view = lookup_for_runtime(self.session.runtime).get(cue_id, cue)
        plan = plan_text_split(evidence_view(project), view, int(position))
        self.page._last_text_split_plan = plan
        if plan.grade == "blocked":
            bind_text(self.page.save_state, '光标在字幕开头或结尾，没有可以拆分的位置')
            return
        if plan.grade == "independent":
            self.commit_text_split(cue_id, plan.choices[0])
            return
        self._offer_text_split(cue_id, plan, global_pos)

    def commit_text_split(self, cue_id: str, choice) -> None:
        """Apply one ``text_split.SplitChoice`` of kind cut or estimate as one undo step."""
        project = self.session.project
        if not project:
            return
        from ..timeline.studio_edit_sequence import map_timing_to_source
        cue = read_cue_by_id(project, cue_id)
        if self.keeps_whole(cue):
            return
        mapped = map_timing_to_source(project, cue, int(choice.split_ms), int(choice.split_ms) + 1)
        if mapped is None:
            bind_text(self.page.save_state, '切点跨剪辑边界，无法无损映射到原字幕')
            return
        try:
            command = split_cue_command(
                project, cue.id, mapped[0], choice.left_text, choice.right_text, self.model_changed)
        except ValueError as error:  # e.g. inside an emoji (2026-10-24 grapheme guard)
            bind_text(self.page.save_state, error.args[0] if error.args else str(error))
            return
        self.session.undo_stack.push(command)
        if choice.kind == "estimate":
            bind_text(self.page.save_state, '已在估算时间拆分：「{left}」｜「{right}」，请试听核对',
                      left=choice.left_text[-6:], right=choice.right_text[:6])
        else:
            bind_text(self.page.save_state, '已按声学切点拆分：「{left}」｜「{right}」',
                      left=choice.left_text[-6:], right=choice.right_text[:6])
        self.page._studio_trace('TextSplit', cue_id=cue_id, position=choice.position, kind=choice.kind,
                                cut=choice.split_ms, stored_cut=mapped[0])

    def _offer_text_split(self, cue_id: str, plan, global_pos=None) -> None:
        from PySide6.QtGui import QCursor
        from .studio_realign import aligner_language
        from ..design.studio_theme import create_studio_menu
        if plan.grade == "whole":
            header = tr('这里在一个词里面，或和旁边的字连读太快，不能单独切开')
        else:
            header = tr(next((text for prefix, text in self.TEXT_SPLIT_REASONS if plan.reason.startswith(prefix)),
                             '这里的切点对不上声音'))
        menu = create_studio_menu(self.page)
        menu.setObjectName("textSplitMenu")
        title = menu.addAction(header)
        title.setEnabled(False)
        menu.addSeparator()
        for choice in plan.choices:
            if choice.kind == "realign":
                action = menu.addAction(tr('重新对齐这条字幕，再在这里拆分'),
                                        lambda: self._realign_then_split(cue_id, plan.position, global_pos))
                if aligner_language(self.session.project) is None:
                    action.setEnabled(False)
            elif choice.kind == "cut":
                menu.addAction(tr('改在「{left}｜{right}」切开', left=choice.left_text[-6:], right=choice.right_text[:6]),
                               lambda c=choice: self.commit_text_split(cue_id, c))
            elif choice.kind == "estimate":
                menu.addAction(tr('仍在这里切（时间是估算的，请试听）'),
                               lambda c=choice: self.commit_text_split(cue_id, c))
        bind_text(self.page.save_state, header)
        self.page._text_split_menu = menu
        menu.popup(global_pos if global_pos is not None else QCursor.pos())

    def _realign_then_split(self, cue_id: str, position: int, global_pos=None) -> None:
        from .studio_realign import start_realign
        text = cue_by_id(self.session.project, cue_id).text

        def again(results):
            project = self.session.project
            if project is None or cue_id not in results or not any(c.id == cue_id and c.text == text for c in project.cues):
                return
            self.split_at_text(cue_id, position, global_pos)

        start_realign(self.page, [cue_id], on_done=again)

    def merge_next(self) -> None:
        project = self.session.project
        cue_id = self.session.selected_cue_id
        if not project or not cue_id:
            return
        self.merge_with_neighbor(1)

    @observed('cue.merge')
    def merge_with_neighbor(self, direction: int) -> None:
        """Ripple merge: selected cue absorbs its previous/next neighbour.

        The merged cue keeps the earlier cue's id, so the selection lands on
        the merge result and repeated presses keep absorbing in direction.
        """
        project = self.session.project
        cue_id = self.session.selected_cue_id
        if not project or not cue_id:
            return
        from ..timeline.studio_timing import merge_neighbor_allowed
        anchor = next((cue for cue in project.cues if cue.id == cue_id), None)
        # Another speaker's caption overlapping the anchor (simultaneous
        # speech) is never a merge neighbour (2026-10-10, as the merge tool).
        ordered = sorted(
            (cue for cue in project.cues
             if anchor is None or cue.id == anchor.id or merge_neighbor_allowed(anchor, cue)),
            key=lambda item: (item.start_ms, item.end_ms, item.id),
        )
        index = next(
            (position for position, cue in enumerate(ordered) if cue.id == cue_id),
            -1,
        )
        if index < 0:
            return
        target = index + (1 if direction > 0 else -1)
        if not 0 <= target < len(ordered):
            return
        self.merge_pair(cue_id, ordered[target].id)

    @observed('cue.merge_pair')
    def merge_pair(self, first_id: str, second_id: str) -> None:
        """Merge two explicitly chosen cues (merge tool two-click flow)."""
        project = self.session.project
        if not project:
            return
        if not any(cue.id == first_id for cue in project.cues) or not any(
            cue.id == second_id for cue in project.cues
        ):
            return
        self.merge_captions([first_id, second_id])

    def keeps_locked(self, cue, *, translation: bool = False) -> bool:
        """Whether an edit of this caption is refused because it is locked; the page then says so."""
        from .studio_text_tools import caption_locked, locked_reason, locked_tracks
        project, timeline = self.session.project, getattr(self.page, 'timeline', None)
        if not (translation and 'translation' in locked_tracks(project, timeline) or caption_locked(project, cue, timeline)):
            return False
        self.page._show_studio_hint(locked_reason(project, [cue], timeline, translation=translation))
        return True

    def refuses_moves(self, moves) -> bool:
        """Whether giving captions to other speakers (caption ID -> speaker) is refused: one of them is locked,
        or the track it would join is; the page then says so."""
        from .studio_text_tools import moves_refused
        reason = moves_refused(self.session.project, moves, getattr(self.page, 'timeline', None))
        if reason:
            self.page._show_studio_hint(reason)
        return bool(reason)

    def split_locked(self, cue_ids) -> tuple[list[str], list]:
        from .studio_text_tools import split_locked
        return split_locked(self.session.project, cue_ids, getattr(self.page, 'timeline', None), lookup=self.session._cue_lookup)

    def keeps_whole(self, cue) -> bool:
        """Whether cutting this caption is refused: it is locked, or its translation is and would be cut with it."""
        if self.keeps_locked(cue):
            return True
        from .studio_text_tools import locked_reason, locked_translations
        timeline = getattr(self.page, 'timeline', None)
        if not locked_translations(self.session.project, [cue], timeline):
            return False
        self.page._show_studio_hint(locked_reason(self.session.project, [cue], timeline, recut=True))
        return True

    def _restore_fields(self) -> None:
        """After a refusal: the fields and the timeline show the caption as it is."""
        if self.session.selected_cue_id:
            self._select_cue_ui(self.session.selected_cue_id)
        self.page.timeline.update()

    def _say_skipped(self, locked) -> None:
        if locked:
            self.page._show_studio_hint(tr('跳过锁定的字幕 {count} 条', count=len(locked)))

    def say_locked(self, cues) -> None:
        from .studio_text_tools import locked_reason
        self.page._show_studio_hint(locked_reason(self.session.project, cues, getattr(self.page, 'timeline', None)))

    def merge_captions(self, cue_ids: list[str]) -> bool:
        """The one door of every merge on the page; a locked caption or translation stays as it is."""
        from .studio_text_tools import cue_locked, locked_caption_ids, locked_translations
        project, timeline = self.session.project, getattr(self.page, 'timeline', None)
        wanted = set(cue_ids)
        cues = [cue for cue in project.cues if cue.id in wanted]
        locks = locked_caption_ids(project, timeline)
        if locked := [cue for cue in cues if cue_locked(cue, locks)]:
            self.say_locked(locked)
            return False
        if locked_translations(project, cues, timeline):
            self.page._show_studio_hint(tr('译文轨已锁定，合并会改到译文，请先解锁'))
            return False
        self.session.undo_stack.push(merge_cues_command(project, cue_ids, self.model_changed))
        return True

    def merge_with_next(self, cue_id: str) -> None:
        """Merge the given cue with its next neighbour (merge tool entry)."""
        project = self.session.project
        if not project or not cue_id:
            return
        index = next((i for i, cue in enumerate(project.cues) if cue.id == cue_id), -1)
        if index < 0 or index + 1 >= len(project.cues):
            return
        self.merge_captions([project.cues[index].id, project.cues[index + 1].id])

    @observed('cue.delete')
    def delete_current(self) -> None:
        project = self.session.project
        if not project:
            return
        selected_segments = set(self.page.timeline.selected_segment_ids)
        if selected_segments and not (getattr(self.page, '_manual_selection_hold', False) and not self.page.timeline.selected_video_clip_id):
            sequence = sequence_of(project)
            targets = [
                segment.id
                for segment in sequence.segments
                if segment.id in selected_segments
            ]
            if not sequence.video_track_locked and targets:
                from ..timeline.studio_track_delete import delete_clips
                from ..timeline.studio_media_pool import primary_video_track_id
                delete_clips(self.page, primary_video_track_id(project), targets)
            return
        selected = set(self.selected_cue_ids())
        targets, locked = self.split_locked([cue.id for cue in project.cues if cue.id in selected])
        if not targets:
            if locked:
                self.say_locked(locked)
            return
        from .ai_rough_cut import (
            REASON_MANUAL,
            is_cue_marked_for_cut,
            is_linked_video_cut_enabled,
            set_cues_cut_marks,
        )
        if is_linked_video_cut_enabled(project):
            all_marked = all(is_cue_marked_for_cut(project, cid) for cid in targets)
            from .studio_rough_cut_marks import edit_marks
            edit_marks(self.page, project, set_cues_cut_marks, targets, marked=not all_marked,
                       reason=REASON_MANUAL, refresh_ids=targets)
            return
        target_set = set(targets)
        index = min(
            (i for i, cue in enumerate(project.cues) if cue.id in target_set),
            default=-1,
        )
        remaining = [cue.id for cue in project.cues if cue.id not in target_set]
        fallback = remaining[min(max(0, index), len(remaining) - 1)] if remaining else ""
        self.session.selected_cue_id = fallback
        self.session.undo_stack.push(
            delete_cues_command(project, targets, self.model_changed)
        )
        self._say_skipped(locked)
        self.select_cue(fallback, refresh_advanced=False)
        self.page._queue_caption_presentation(owner_reason="bulk_delete")

    @observed('cue.offset')
    def apply_timing_offset(self, cue_ids: list[str], offset_ms: int) -> None:
        project = self.session.project
        if not project or not cue_ids:
            return
        cue_ids, locked = self.split_locked(cue_ids)
        if not cue_ids:
            self.say_locked(locked)
            return
        try:
            self.session.undo_stack.push(
                set_cues_timing_offset_command(
                    project, cue_ids, offset_ms, changed=self.changed
                )
            )
            text = tr('已整体偏移 {value0:+d}ms（{value1} 条）', value0=offset_ms, value1=len(cue_ids))
            if locked:
                text = f"{text}{tr('；跳过锁定的字幕 {count} 条', count=len(locked))}"
            self.page._show_studio_hint(text)
        except ValueError as exc:
            self.page._show_studio_hint(str(exc))

    def table_activated(self, index) -> None:
        cue_id = self.page.cue_model.data(
            self.page.cue_model.index(index.row(), 0), Qt.ItemDataRole.UserRole
        )
        if cue_id and self.session.project:
            # selectionChanged already owns the visible row/selection. Avoid
            # hydrating the inspector twice in this one mouse event, and let
            # the highlight paint before editor/seek preparation runs.
            self._table_refresh_serial += 1
            serial = self._table_refresh_serial
            self._pending_table_activation = (
                self.session.project, self.session.generation, str(cue_id), self.session.selected_cue_id)
            self.page._selection_needs_hydration = True
            def activate():
                if serial == self._table_refresh_serial:
                    self.flush_table_activation()
            QTimer.singleShot(16, self.page, activate)

    def flush_table_activation(self):
        request, self._pending_table_activation = self._pending_table_activation, None
        if request is None:
            return
        project, generation, cue_id, previous = request
        if (self.session.project is not project or self.session.generation != generation
                or self.session.selected_cue_id not in {cue_id, previous} or getattr(self.page,'_close_requested',False)):
            return
        if self.session.selected_cue_id != cue_id and not self.page.selection_model.scope.contains(
                cue_id, row=self.page.timeline._timeline_row_by_id.get(cue_id)):
            return
        self.select_cue(cue_id)
        cue = lookup_for_runtime(self._read_runtime(project)).get(cue_id)
        if cue is not None:
            self.page._seek(cue.start_ms / 1000.0)
