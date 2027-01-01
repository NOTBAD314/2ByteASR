"""Cue selection and mutation orchestration for Subtitle Studio."""

from __future__ import annotations

from twobyteasr.projects.document_read import read_fields

from twobyteasr.projects.document_read import lookup_for_runtime

from twobyteasr.projects.document_read import read_cues, read_cue_by_id, evidence_view, read_records_only

from ..diagnostics.studio_events import note_result, observed

import os
import re
import uuid
from collections.abc import Mapping
from contextlib import contextmanager
from time import perf_counter

from PySide6.QtCore import (QCoreApplication, QEvent, QItemSelection, QItemSelectionModel,
                            QModelIndex, QPersistentModelIndex, QSignalBlocker, QTimer, Qt)
from PySide6.QtWidgets import QAbstractItemView

from ..timeline.managed_caption_splice import prepare_intervals
from ..timeline.studio_commands import (
    AssignSpeakerCommand,
    BatchTimingCommand,
    EditCueIntervalsCommand,
    MutationOrigin,
    made_by,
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
from ..projects.studio_runtime_state import DirtyDomain, StateDelta, is_media_relink, state_for
from ..design.studio_theme import MIN_CUE_DURATION_MS
from ..timeline.studio_timing import recommend_many, resolve_split
from ..timeline.selection_scope import SelectionMode, SelectionScope
from ..caption_style.style_recipe import route_recipe

from ..i18n import bind_text, tr


def _caption_delete_plan(rows, selected, locked_speakers):
    """Return deletable IDs in document order and the row taking the first vacancy."""
    if not selected:
        return [], ""
    # A document may retain import order even when time order differs. Use
    # the same rank convention as CaptionTree.__getitem__ in that case.
    if len(selected) <= 32 and hasattr(rows, "row_number"):
        rank = rows.original_ranks.__getitem__ if rows.original_ranks is not None else rows.row_number
        matches = sorted((rank(key), key) for key in selected
                         if (cue := rows.get_by_id(key)) is not None and cue.speaker_id not in locked_speakers)
    else:
        matches = [(i, cue.id) for i, cue in enumerate(rows)
                   if cue.id in selected and cue.speaker_id not in locked_speakers]
    if not matches:
        return [], ""
    # Only the contiguous run at the first gap matters. If it reaches
    # the end, the preceding caption survives, including a locked one.
    first = following = matches[0][0]
    for index, _ in matches:
        if index != following:
            break
        following += 1
    fallback = following if following < len(rows) else first - 1
    return [key for _, key in matches], rows[fallback].id if fallback >= 0 else ""


class _AfterSelectionPaint(QTimer):
    """Run after the viewport paints, retaining the old fallback for an occluded view."""

    _present = QEvent.Type(QEvent.registerEventType())

    def __init__(self, viewport, rect, activate, *, pending_frame=False, current=None):
        super().__init__(viewport)
        self._rect = rect
        self._activate = activate
        self._current = current
        self.setSingleShot(True)
        self.timeout.connect(self._finish)
        viewport.installEventFilter(self)
        self.start(16)
        viewport.update(rect)
        if pending_frame and not rect.isEmpty():
            # A paused frame or inspector refresh can be ahead of the
            # UpdateRequest. Post only to this click, never drain the queue.
            QCoreApplication.postEvent(self, QEvent(self._present), Qt.HighEventPriority.value)

    def event(self, event):
        if event.type() != self._present:
            return super().event(event)
        if self.isActive() and self.interval() > 0:
            # A reset, new click or keyboard flush can retire the row
            # between posting this priority event and delivering it.
            if self._current is not None and not self._current():
                self._finish()
                return True
            self.parent().repaint(self._rect)
        # Only run immediately if the clicked cell was actually painted.
        # Leave the bounded fallback in place for hidden/occluded widgets.
        if self.isActive() and self.interval() == 0:
            self._finish()
        return True

    def eventFilter(self, viewport, event):
        if event.type() == QEvent.Type.Paint and event.region().intersects(self._rect):
            viewport.removeEventFilter(self)
            if self.isActive():
                self.start(0)
        return False

    def _finish(self):
        activate, self._activate = self._activate, None
        self._current = None
        self.stop()
        self.deleteLater()
        if activate is not None:
            activate()


class StudioCueController:
    """Coordinate cue-domain actions against canonical ``StudioSession`` state."""

    __slots__ = ("page", "session", "_table_refresh_serial", "_pending_table_activation", "_smart_align_measuring",
                 "_timeline_commit", "_last_shift_view")

    def __init__(self, page, session):
        self.page = page
        self.session = session
        self._table_refresh_serial = 0
        self._pending_table_activation = None
        self._smart_align_measuring = None
        self._timeline_commit = None
        self._last_shift_view = None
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
        """Note which caption the playhead is at. That is never the user's selection.

        2026-12-23, user: just playing kept selecting captions, so the position panel was rebuilt at
        every line. Playing, pausing and seeking now only move this note; what the user chose, the
        inspector bound to it and the open tool page stay (:class:`StudioSession` lists the states).
        ``rule='edit'``: a paused, user-placed playhead in a gap is at the nearest caption.
        """
        if self._video_edit_mode():
            self.session.observed_playhead_target_id = None
            self.session.playhead_target_id = ''
            return None
        cue = (self.resolve_edit_target(milliseconds) if rule == 'edit'
               else self.resolve_playhead_target(milliseconds))
        cue_id = cue.id if cue else ''
        session = self.session
        if cue is not None and cue_id != session.selected_cue_id and cue.start_ms <= int(milliseconds) < cue.end_ms:
            session.left_selection_id = session.selected_cue_id     # the film has moved on to another caption
        if not force and cue_id == session.observed_playhead_target_id:
            return cue
        session.observed_playhead_target_id = session.playhead_target_id = cue_id
        inserted = getattr(self.page, '_inserted_selection_target', None)
        if inserted is not None and (force or inserted != (id(session.project), session.selected_cue_id)):
            # A new caption keeps its edit through commit and undo/redo. Late
            # playback notices do not end that; E, a deliberate seek or
            # another choice does.
            if inserted == (id(session.project), session.selected_cue_id):
                self._borrow(session.selected_cue_id)
            self.page._inserted_selection_target = inserted = None
        held = getattr(self.page, '_review_held_cue_id', None)
        editing = (getattr(self.page, '_canvas_editor', None) is not None
                   or getattr(self.page, '_text_input_in_progress', False)      # typing owns its caption, IME included
                   or inserted is not None or callable(held) and held() or self._style_edit_open())
        borrowed = session.borrowed_selection_id
        if borrowed and cue_id and cue_id != borrowed and not editing:
            # Chosen by an edit, not by the user: it ends where the playhead leaves it.
            self._let_go()
        sync_jump = getattr(self.page, '_sync_jump_position', None)
        if callable(sync_jump):
            sync_jump()  # playback and seeks move the 跳转 number too (2026-10-18)
        return cue

    def _style_edit_open(self) -> bool:
        style = getattr(self.page, 'style_controller', None)
        return style is not None and style.edit_open()

    def _let_go(self) -> None:
        session, borrowed = self.session, self.session.borrowed_selection_id
        session.borrowed_selection_id = ''
        if session.selected_cue_id == borrowed and self.page.selection_model.scope.count() <= 1:
            self._select_lightly('')

    def release_borrowed(self) -> None:
        """A style edit is written. It kept its caption while the film played on, or beside a chosen clip."""
        borrowed, at = self.session.borrowed_selection_id, self.session.observed_playhead_target_id
        if borrowed and not self._style_edit_open() and (self._video_edit_mode() or at and at != borrowed):
            self._let_go()

    def survivors(self, scope, lookup, first=''):
        """(active caption, scope) after an edit removed the active one: what is left of the choice."""
        if scope.mode == SelectionMode.ALL and first:
            return first, scope.with_active(first)
        left = SelectionScope.explicit(key for key in scope.explicit_ids if key in lookup)
        return left.active_id, left

    def _borrow(self, cue_id: str) -> None:
        """An editing command chose this caption, not the user: a choice for that edit only."""
        self.session.borrowed_selection_id = str(cue_id or '')
        self.page._manual_selection_hold = False

    def _chosen_by_the_user(self, cue_id) -> None:
        """A choice of its own, whatever an edit had borrowed before, made where the playhead is now."""
        session, page = self.session, self.page
        session.choose(cue_id)
        session.borrowed_selection_id = session.left_selection_id = ''
        page._explicit_selection_clock = (session.generation, session.selected_cue_id, int(page.timeline.playhead_ms))

    def borrow(self, cue_id: str) -> None:
        """Choose this caption for one edit that needs one and was given none."""
        self._select_lightly(cue_id)
        self._borrow(cue_id)
        self.page._explicit_selection_clock = (self.session.generation, cue_id, int(self.page.timeline.playhead_ms))

    def follow_edit(self, cue_id: str) -> None:
        """The caption an edit, an undo or a redo leaves chosen; the user's own only when they had one."""
        chosen = self.session.selected_cue_id
        if cue_id == chosen:
            return
        self.session.choose(cue_id)
        if (chosen in ('', self.session.borrowed_selection_id)
                and not getattr(self.page, '_inserted_selection_target', None)):
            self._borrow(cue_id)

    def current_cue_id(self) -> str:
        """The caption a command that names none is about.

        The user's choice while the playhead is still with it (or has not moved since); once the
        film has moved on to another caption, that one, exactly as E decides.
        """
        chosen, page = self.session.selected_cue_id, self.page
        if chosen and getattr(page, '_subtitle_endpoint_hold', False) and getattr(page.video, '_paused', True):
            return chosen       # sent to this caption's end, which is the next one's start
        moved_on = getattr(page, '_playhead_overrides_selection', None)
        if chosen and not (callable(moved_on) and moved_on(chosen)):
            return chosen
        cue = self.resolve_playhead_target(int(page.timeline.playhead_ms))
        return cue.id if cue is not None else chosen

    def take_current_cue(self) -> str:
        """:meth:`current_cue_id` for an edit: it becomes the selection of that edit."""
        chosen, timeline = self.session.selected_cue_id, self.page.timeline
        if (self._video_edit_mode() or timeline.active_subtitle_layer == 'translation'
                or getattr(timeline, '_unified_selection', False) and timeline.clip_selection().count
                or len(self.selected_cue_ids()) > 1):
            return chosen           # clips, translations and several captions are always a choice of the user
        cue_id = self.current_cue_id()
        if cue_id and cue_id != chosen:
            self.borrow(cue_id)
        return cue_id

    def clear_clock_selection_for_video(self, *, editor_cleared=False):
        self.session.observed_playhead_target_id = None
        self.session.playhead_target_id = ''
        if editor_cleared:
            # select_cue("") just retired the editor, overlay, navigation
            # and inspector. Only the clock and table mirrors remain.
            self.page.timeline.set_clock_selection_scope(SelectionScope.empty())
            model = self.page.cue_table.selectionModel()
            if model.hasSelection():
                with self._mirror_table():
                    model.clearSelection()
            self.page._selection_needs_hydration = False
            return
        self._select_lightly('')

    @contextmanager
    def _mirror_table(self):
        # Qt needs selectionChanged to repaint both the old and new rows,
        # including the exposed edge after a pixel scroll. Suppress just the
        # controller feedback, leaving the native view connection intact.
        page = self.page
        previous = getattr(page, '_mirroring_cue_selection', False)
        page._mirroring_cue_selection = True
        try:
            yield
        finally:
            page._mirroring_cue_selection = previous

    def _select_lightly(self, cue_id: str) -> None:
        """Selection for one edit, or none: no editor hydration, focus, seek or dirty state."""
        page = self.page
        self._table_refresh_serial += 1
        self._pending_table_activation = None
        if not cue_id:
            # No next clock tick is guaranteed while paused. hideEvent also
            # retires the native mpv transform overlay, not just Qt pixels.
            overlay = getattr(page, 'position_overlay', None)
            if overlay is not None:
                overlay.hide()
        self.session.choose(cue_id)
        page._manual_selection_hold = False
        scope = SelectionScope.explicit((cue_id,), cue_id) if cue_id else SelectionScope.empty()
        page.selection_model.set_scope(scope)
        clock = getattr(page.timeline, 'set_clock_selection_scope', None)
        (clock or page.timeline.set_selection_scope)(scope)
        model = page.cue_table.selectionModel()
        row = page.cue_model.row_for_cue_id(cue_id) if cue_id else -1
        with self._mirror_table():
            if row >= 0:
                model.select(page.cue_model.index(row, 0),
                             QItemSelectionModel.ClearAndSelect | QItemSelectionModel.Rows)
            else:
                model.clearSelection()
        page._selection_needs_hydration = bool(cue_id)
        refresh = getattr(page, '_refresh_ai_design_target', None)
        if callable(refresh):
            refresh()
        sync_jump = getattr(page, '_sync_jump_position', None)
        if callable(sync_jump):
            sync_jump()

    @observed('cue.deselect')
    def cancel_selection(self) -> None:
        # Remember what the clock sees, but clear the retained target. Repeated
        # frames cannot undo cancellation; a new target or explicit E can.
        cue = self.resolve_playhead_target(self.page.timeline.playhead_ms)
        self.session.observed_playhead_target_id = cue.id if cue else ''
        self.session.playhead_target_id = ''
        self.page._manual_selection_hold = False
        self.session.borrowed_selection_id = self.session.left_selection_id = ''
        remember = getattr(self.page, '_remember_subtitle_navigation', None)
        if callable(remember): remember('')
        self._select_lightly('')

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
            rows = read_records_only(self.session.project)
            if (scope.mode == SelectionMode.EXPLICIT_IDS and hasattr(rows, 'row_number')
                    and len(scope.explicit_ids) <= 32):
                order = rows.original_ranks
                selected = sorted((key for key in scope.explicit_ids if rows.get_by_id(key) is not None),
                                  key=order.__getitem__ if order is not None else rows.row_number)
            else:
                selected = scope.materialize([cue.id for cue in rows])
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
        self._chosen_by_the_user(scope.active_id)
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
        with self._mirror_table():
            selection = QItemSelection()
            if scope.mode in (SelectionMode.ALL, SelectionMode.ROW_RANGE):
                first, last = 0, page.cue_model.rowCount() - 1
                if scope.mode == SelectionMode.ROW_RANGE:
                    first, last = max(first, scope.row_start), min(last, scope.row_end)
                if first <= last:
                    selection.select(
                        page.cue_model.index(first, 0),
                        page.cue_model.index(last, page.cue_model.columnCount() - 1),
                    )
                    page._selection_latency.increment("QItemSelection_ranges")
            else:
                rows = sorted(
                    row
                    for cue_id in scope.explicit_ids
                    if (row := page.cue_model.row_for_cue_id(cue_id)) >= 0
                )
                if rows:
                    start = previous = rows[0]
                    for row in (*rows[1:], -1):
                        if row == previous + 1:
                            previous = row
                            continue
                        selection.select(
                            page.cue_model.index(start, 0),
                            page.cue_model.index(previous, page.cue_model.columnCount() - 1),
                        )
                        page._selection_latency.increment("QItemSelection_ranges")
                        start = previous = row
            if not selection.isEmpty():
                selection_model.select(
                    selection,
                    QItemSelectionModel.SelectionFlag.ClearAndSelect
                    | QItemSelectionModel.SelectionFlag.Rows,
                )
            else:
                selection_model.clearSelection()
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
        if getattr(page, '_mirroring_cue_selection', False):
            return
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
        self._chosen_by_the_user(scope.active_id)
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
        cue_id = project and self.take_current_cue()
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
        _table_mirror=None,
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
        # Explicit selection has its own stable edit target. The playhead's
        # caption (sync_playhead_target) never replaces it.
        self.session.borrowed_selection_id = self.session.left_selection_id = ''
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
        if _table_mirror is not None and self._matches_table_mirror(cue_id, _table_mirror):
            # The same-ID path already binds controls without a transaction.
            # The table also published the outline. Keep its text layout.
            self._select_cue_ui(cue_id, refresh_advanced=refresh_advanced, hydrate=hydrate,
                                timeline_published=True)
        else:
            self._select_cue_transaction(cue_id,refresh_advanced=refresh_advanced,hydrate=hydrate)
        remember = getattr(self.page, '_remember_subtitle_navigation', None)
        if callable(remember) and not getattr(self.page, '_navigation_observation_selection', False):
            remember(cue_id)
        # 2026-10-24 (user): a caption picked while 视频 is open stays there;
        # the tab swaps to the caption's 位置与变换 card (panel.refresh).
        panel=getattr(self.page,'caption_transform_panel',None)
        if panel is not None and (not hydrate or not cue_id or not hasattr(self.page, "_style_selection_refresh")):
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
        page._published_style_overlay = None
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
            # A visible form updates its chip and clip cards once at the end
            # of refresh(). A hidden form already refreshes on show.
            if (transform.isHidden() or not self.session.selected_cue_id
                    or getattr(page.timeline, 'selected_video_clip_id', '')):
                page._sync_video_tab_selection()
            if transform.isVisible(): transform.refresh(selection_only=True)
            else:
                timer=getattr(page,'_overlay_selection_timer',None)
                if timer is None:
                    timer=page._overlay_selection_timer=QTimer(page)
                    timer.setSingleShot(True)
                    timer.timeout.connect(self._sync_selection_overlay)
                timer.start(0)

    def _overlay_binding(self):
        # One receipt between the queued selection overlay and its inspector.
        # Never reuse geometry across a seek, a frame wait or a new edit.
        page = self.page
        if (page._close_requested or not page.project or self.session.runtime is None
                or getattr(getattr(page, 'position_overlay', None), '_dragging', True)
                or not getattr(page.video, '_paused', True)
                or getattr(page.video, 'playback_intended', False)
                or getattr(getattr(page, '_caption_seek_preparation', None), 'pending', None) is not None
                or getattr(page, '_live_transform_overrides', None)
                or getattr(page, '_live_edit_text_overrides', None)):
            return None
        return (id(page.project), self.session.generation, self.session.runtime.revision,
                self._table_refresh_serial, self.session.selected_cue_id,
                page.timeline.playhead_ms, page.caption_transform_panel.language.currentData(),
                id(page.selection_model.scope), page.timeline.active_subtitle_layer)

    def _sync_selection_overlay(self, *, scope=None):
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
            if page.position_overlay.isVisible():
                page._sync_canvas_selection()
            return
        page._pending_selection_overlay = None
        timer = getattr(page, '_overlay_selection_timer', None)
        if scope is None and timer is not None:
            # A synchronous inspector refresh can get here before its zero timer.
            timer.stop()
        refresh = getattr(page, '_style_selection_refresh', None)
        binding = (self._overlay_binding() if scope is None and refresh is not None
                   and refresh.pending and refresh.shown() else None)
        page._published_style_overlay = None
        published = panel.sync_overlay(scope=scope)
        if published and binding and binding == self._overlay_binding():
            page._published_style_overlay = binding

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
        binding = self._overlay_binding()
        page.style_controller._load_style_inspector(selection_refresh=True)
        # The inspector has restored its controls and lifted its signal
        # blockers. A visible summary can now read those final values.
        summary = getattr(page, '_appearance_selection_refresh', None)
        if (binding is not None and summary is not None and summary.pending and summary.shown()
                and not self._pending_table_activation and not page._updating_style_ui
                and not getattr(page, '_style_application_busy', False)
                and binding == self._overlay_binding()):
            summary.timer.stop()
            summary.settle()

    def _bind_original(self, cue):
        page = self.page
        from .caption_text_tools import hydrate_editor
        hydrate_editor(page.cue_text, cue, cue.text)
        editor = getattr(page, "subtitle_edit_input", None)
        if (editor is not None and not getattr(page, '_caption_following', False)
                and getattr(page, "_canvas_editor", None) is not editor and editor.toPlainText() != cue.text):
            with QSignalBlocker(editor):
                editor.setPlainText(cue.text)

    def _refresh_bound_text(self, cue_id, refresh_advanced):
        """Only the manuscript changed. Keep multi-selection and any translation draft intact."""
        page = self.page
        binding = getattr(page.translation_text, 'binding', None)
        if (not binding or binding[0] is not self.session.project or binding[1] != cue_id
                or getattr(page, '_selection_needs_hydration', False)
                or getattr(page, '_canvas_editor', None) is not None):
            return False
        cue = self.session._cue_lookup.get(cue_id)
        if cue is None:
            return False
        position = page.cue_text.textCursor().position() if page.cue_text.hasFocus() else None
        page._updating_editor = True
        try:
            self._bind_original(cue)
            if position is not None:
                cursor = page.cue_text.textCursor()
                cursor.setPosition(min(position, page.cue_text.document().characterCount() - 1))
                page.cue_text.setTextCursor(cursor)
            page._refresh_ai_design_target()
            if hasattr(page, "style_preview"):
                page.style_preview.set_sample_text(page.style_controller._preview_cue_text())
            page._refresh_current_review_context(cue)
        finally:
            page._updating_editor = False
        if not getattr(getattr(page, '_caption_scene', None), 'active', False):
            self._present_selection(cue, refresh_advanced)
        return True

    def _present_selection(self, cue, refresh_advanced):
        page = self.page
        recipe = self.session.project.style_recipes.get(cue.style_id)
        advanced = bool((isinstance(recipe, Mapping) and recipe and route_recipe(recipe).engine == "remotion")
                        or getattr(page, "_multitrack_composition_active", False)
                        or getattr(page, "_audio_only_subtitle_active", False))
        # Native cues above composed video also own a LIVE foreground raster.
        if advanced or hasattr(page, "ensure_active_subtitle_renderer"):
            page._queue_caption_presentation(advanced=advanced, force=advanced and refresh_advanced,
                                             owner_reason="cue_selected" if hasattr(page, "ensure_active_subtitle_renderer") else None)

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
        self.session.choose(cue_id)
        refresh_target = getattr(page, '_refresh_ai_design_target', None)
        if callable(refresh_target):
            refresh_target()
        timing=getattr(page,"_cue_timing_preview",None)
        if timing is not None and not getattr(page,'_review_fast_select',False):timing.request_warm()
        if cue_id:
            page.selection_model.active_id = cue_id
            scope = page.selection_model.scope
            row = (page.timeline._timeline_row_by_id.get(cue_id)
                   if scope.mode == SelectionMode.ROW_RANGE else None)
            if not scope.contains(cue_id, row=row):
                page.selection_model.set_scope(
                    SelectionScope.explicit((cue_id,), cue_id)
                )
            elif scope.active_id != cue_id:
                page.selection_model.scope = scope.with_active(cue_id)
        else:
            page.selection_model.set_scope(SelectionScope.empty())
        timeline_scope = page.timeline.selection_scope
        timeline_row = (page.timeline._timeline_row_by_id.get(cue_id)
                        if timeline_scope.mode == SelectionMode.ROW_RANGE else None)
        if timeline_scope.contains(cue_id, row=timeline_row):
            prior = page.timeline.selected_id
            page.timeline.selected_id = cue_id
            if prior != cue_id:
                # The active item moved inside an existing multi-selection. Its
                # text layout is unchanged, just repaint the two outlines.
                ids = (prior, cue_id)
                ranges = [(row.start_ms, row.end_ms) for key in ids
                          if (row := page.timeline._timeline_cue_by_id.get(key)) is not None]
                page.timeline.invalidate_ranges(ranges, ids)
            elif not timeline_published:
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
                self._bind_original(cue)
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
        if getattr(page,'_review_fast_select',False):
            row=page.cue_model.row_for_cue_id(cue_id)
            if row>=0:
                with self._mirror_table():
                    page.cue_table.selectRow(row)
                page.cue_table.scrollTo(page.cue_model.index(row,3),QAbstractItemView.ScrollHint.EnsureVisible)
            return
        self._present_selection(cue, refresh_advanced)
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
                with self._mirror_table():
                    page.cue_table.selectRow(row)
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

    def consume_state_delta(self, delta: StateDelta, *, timeline_published: bool = False) -> None:
        """Update only consumers interested in the committed dirty domains."""

        project = self.session.project
        if project is None:
            return
        page = self.page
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
                selected = range(page.cue_model.rowCount())[scope.row_start:scope.row_end + 1]
                ids = (page.cue_model.record_at(row).id for row in selected)
                scope = SelectionScope.explicit((key for key in ids
                    if key in lookup_for_runtime(runtime)), delta.selection_after)
            lookup = lookup_for_runtime(runtime)
            active = delta.selection_after
            if active and active not in lookup:         # Q, W or a ripple cut took the chosen caption away
                active, scope = self.survivors(scope, lookup, next((cue.id for cue in read_cues(project)), ''))
                page._inserted_selection_target = None
            page.selection_model.set_scope(scope)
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
            layer, chosen = page.timeline.active_subtitle_layer, set(page.timeline.translation_selected_ids)
            ordered_splice = (delta.cue_replacement_complete and independent_captions(project)
                              and page.cue_model.refresh_ordered_splice(affected))
            if not ordered_splice and (editor_splice or local_clip_splice or review_splice):
                ordered_splice = page.cue_model.refresh_caption_splice(review_rows)
            if not ordered_splice:
                page.cue_model.refresh()
            if page.timeline.active_subtitle_layer != layer:        # rows came or went: nobody chose the other row
                page.timeline.set_subtitle_layer(layer)
                page.timeline.translation_selected_ids = chosen
            self.follow_edit(active)
            if active != delta.selection_after or any(key not in lookup for key in page.timeline.selected_ids):
                page.timeline.set_selection_scope(scope)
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
                columns = None
                if dirty & DirtyDomain.CUE_CONTENT and not dirty & DirtyDomain.CUE_TIMING:
                    columns = (3, 4)
                if len(affected) > 1 or dirty & DirtyDomain.CUE_STYLE:
                    page.cue_model.refresh_cues(affected, columns,
                        recheck_filter=bool(dirty & (DirtyDomain.CUE_CONTENT | DirtyDomain.CUE_TIMING)))
                else:
                    for cue_id in affected:
                        page.cue_model.refresh_cue(cue_id, columns)

        if dirty & (DirtyDomain.SEQUENCE_STRUCTURE | DirtyDomain.VIDEO_TRACKS):
            page.timeline.drop_gone_clips(project)
        sequence_handled = False
        # A path change keeps edit time. The structural mapper would search
        # for the old path, treat the clip as deleted and seek to the tail.
        if (
            dirty & DirtyDomain.SEQUENCE_STRUCTURE
            and not is_media_relink(delta)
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
        # Going to another place in the history names no caption: any of them may be another one now, the chosen one too.
        selected_affected = bool(selected_id and (
            selected_id in affected or not affected and str(delta.action_id).startswith('history')))
        if (selected_affected and self._timeline_commit != selected_id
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
            # The canonical row and timeline have already committed. Rebind
            # secondary controls after the gesture and fence queued selection.
            words = bool(delta.local_caption_state and dirty & DirtyDomain.CUE_CONTENT
                         and not hydrate_style and not delta.generation_metadata_fields
                         and dirty & DirtyDomain.NATIVE_SUBTITLE)
            request=(project,selected_id,bool(dirty & DirtyDomain.ADVANCED_PREVIEW),hydrate_style,timeline_published,words)
            old=getattr(page,'_pending_edit_hydration',None)
            if old and old[0] is project and old[1] == selected_id:
                request=(project,selected_id,old[2] or request[2],old[3] or request[3],
                         old[4] and timeline_published,old[5] and words)
            page._pending_edit_hydration=request
            timer=getattr(page,'_edit_hydration_timer',None)
            if timer is None:
                timer=page._edit_hydration_timer=QTimer(page)
                timer.setSingleShot(True)
                def deliver():
                    p,key,advance,style,published,words_only=page._pending_edit_hydration
                    page._pending_edit_hydration=None
                    if p is self.session.project and key==self.session.selected_cue_id and not page._close_requested:
                        if words_only and self._refresh_bound_text(key, advance):
                            return
                        self._select_cue_ui(key,refresh_advanced=advance,hydrate_style=style,
                                            timeline_published=published)
                timer.timeout.connect(deliver)
            timer.start(0)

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
        opened = self.session.project
        if not opened:return False
        from .rehearsal import in_step
        project = in_step(self.session.undo_stack, opened)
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
        if origin == MutationOrigin.USER_EDIT:
            # Direct editor commits need not arrive through the global key filter.
            # Suppress speculative find/dialog and neighbour work during first paint.
            self.page._last_editor_input = perf_counter()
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
        if origin==MutationOrigin.USER_EDIT and end_mark is None:
            from .native_text import submit
            accepted=submit(self,cue,str(value),command_text)
            if accepted is not None:
                if accepted:
                    self.page._manual_learning_timer.start()
                return accepted
        def changed(cue_id=cue.id):
            self.cue_changed(cue_id, columns=(3, 4))
        command = SetCueFieldsCommand
        if origin == MutationOrigin.MODEL_ADOPTION and command_text == '采用画面证据修正字幕':
            from .studio_glossary_autosave import visual_command_for
            command = visual_command_for(self.page, opened, cue, str(value), cue_id)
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
        command = self._interval_command(cue, cue.start_ms, cue.end_ms, str(speaker_id), "Change speaker")
        if command is not None:
            self.session.undo_stack.push(command)
            return True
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

    def _interval_command(self, cue, start, end, speaker_id, label):
        """One caption's time and track without reading the others; None where captions follow the source.

        ``SetCueFieldsCommand`` takes the whole caption list for these fields. On a real project with
        captions that overlap, that step and every one after it until the next save took 1-3 s."""
        project = self.session.project
        local = prepare_intervals(project, {cue.id: (start, end, speaker_id)}, label, self.model_changed)
        if local is not None or project.render_settings.get('_cue_domain') != 'timeline' or end - start < 50 or start < 0:
            return local
        from ..timeline.timeline_cue_gesture import CueInterval
        command = EditCueIntervalsCommand(project, {cue.id: CueInterval(start, end, speaker_id)}, self.model_changed)
        command.setText(label)
        return command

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
        command = self._interval_command(cue, start, end, cue.speaker_id, "Adjust timing")
        if command is not None:
            self.session.undo_stack.push(command)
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
        from .listen_check_ui import offer_recognition_fix
        offer_recognition_fix(page, cue_id, before, after)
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
        cue = timeline._timeline_cue_by_id.get(self.take_current_cue())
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
        cue_id = project and self.take_current_cue()
        if not project or not cue_id:
            return
        cue = read_cue_by_id(project, cue_id)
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
        """Q / W: ripple the film at the playhead, whatever caption happens to be selected.

        2026-12-23, user: a caption that was edited a while ago was still selected, and Q / W
        answered to it instead of the film. A selected caption is therefore no target any more.
        Captions are trimmed in their own mode only (:meth:`caption_trim_mode`). A chosen sound
        clip standing on its own gets its own end moved; nothing else does.
        2026-12-27, user: with no picture on the timeline a caption is only ever shortened, so
        one that is not under the playhead stays as it is.
        """
        project = self.session.project
        if not project or getattr(self.page, '_studio_ime_composing', False):
            return
        timeline = self.page.timeline
        if any(getattr(timeline, gesture, None) for gesture in ('_clip_drag', '_group_drag', '_drag', '_razor_drag')):
            note_result('gesture_in_progress')
            return  # Finish the live gesture before editing its input geometry.
        note = getattr(getattr(self.page, "_resource_governor", None), "note_trim", None)
        if callable(note):
            note(edge)
        if not self.caption_trim_mode():
            if not self.page._trim_audio_to_playhead(edge):
                # A direct Q owns just the next revision. History replay,
                # W and any reentrant edits keep the existing grace period.
                page = self.page
                previous = getattr(page, '_ripple_start_owner', None)
                page._ripple_start_owner = ((id(project), self.session.runtime.revision + 1)
                                            if edge == 'start' and self.session.runtime is not None else None)
                try:
                    page._ripple_video_to_playhead(edge)
                finally:
                    page._ripple_start_owner = previous
            else:
                note_result('sound_trimmed')
            return
        header = getattr(timeline, 'selected_track_header', None)
        subtitle_lane = header[1] if header and header[0] == 'subtitle' else ''
        cue = self.explicit_edit_target()
        if cue is not None and self.page._manual_selection_hold and len(self.selected_cue_ids()) != 1:
            note_result('several_captions_selected')
            bind_text(self.page.save_state, 'Q/W 边界编辑请只选中一条字幕')
            return
        point = int(timeline.playhead_ms)
        reach = self.EDIT_TARGET_REACH_MS       # a caption further away was chosen for something else
        if cue is None or not cue.start_ms - reach <= point <= cue.end_ms + reach:
            cue = self.resolve_edit_target(point, speaker_only=subtitle_lane)
            if cue is None:
                note_result('no_caption')
                bind_text(self.page.save_state, '当前字幕轨没有可调整的字幕')
                return
            if self._would_lengthen(project, cue, point):
                return
            self.session.observed_playhead_target_id = cue.id
            self.session.playhead_target_id = cue.id
            self._select_lightly(cue.id)
            self._borrow(cue.id)
            cue = self.session._cue_lookup.get(cue.id) or cue
        if cue.speaker_id in self.page.timeline.locked_speakers:
            note_result('track_locked')
            bind_text(self.page.save_state, '轨道已锁定，请先解锁')
            return
        if self._would_lengthen(project, cue, point):
            return
        start, end = (point, cue.end_ms) if edge == 'start' else (cue.start_ms, point)
        if start < 0 or end - start < MIN_CUE_DURATION_MS:
            note_result('caption_too_short')
            bind_text(self.page.save_state, '字幕时长不能小于 {MIN_CUE_DURATION_MS} 毫秒', MIN_CUE_DURATION_MS=MIN_CUE_DURATION_MS)
            return
        from ..timeline.studio_edit_sequence import map_timing_to_source
        if project.render_settings.get('_cue_domain') != 'timeline' and map_timing_to_source(project, cue_by_id(project, cue.id), start, end) is None:
            note_result('caption_crosses_cut')
            bind_text(self.page.save_state, '字幕跨剪辑边界，无法无损调整时间')
            return
        note_result('caption_trimmed')
        self.set_timing(cue.id, start, end)

    def _would_lengthen(self, project, cue, point) -> bool:
        """Q / W have nothing to shorten: no picture on the timeline, and ``cue`` is beside the playhead."""
        if cue.start_ms <= point <= cue.end_ms or any(track.clips for track in project.video_tracks):
            return False
        note_result('caption_not_here')
        bind_text(self.page.save_state, '时间轴上没有画面时，Q/W 只能剪短播放头处的字幕')
        return True

    def caption_trim_mode(self) -> bool:
        """Q / W belong to captions: a caption track's header is chosen, the review is open, or there is no film."""
        project, page = self.session.project, self.page
        header = getattr(page.timeline, 'selected_track_header', None)
        if header:
            return header[0] == 'subtitle'
        if getattr(page.timeline, 'selected_video_clip_id', '') or getattr(page.timeline, 'selected_audio_clip_ids', ()):
            return False
        return bool(getattr(page, '_review_mode', False)
                    or not any(track.clips for tracks in (project.video_tracks, project.audio_tracks) for track in tracks))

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
        # HistoryStack refuses locked writes without raising. Do not report
        # a successful cut or consume a learning gesture on that path.
        from ..timeline.caption_locks import locked_ids
        if locked_ids(project, self.page, (cue_id,)):
            if getattr(self.page.timeline, 'razor_committed_preview', None) is not None:
                self.page.timeline.razor_committed_preview = None
            bind_text(self.page.save_state, '轨道已锁定，请先解锁')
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
        self.session.undo_stack.push(made_by(command))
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
        cue_id = project and self.take_current_cue()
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
        cue = read_cue_by_id(project, cue_id)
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
        # A text split choice can outlive the lock state of its preview.
        from ..timeline.caption_locks import locked_ids
        if locked_ids(project, self.page, (cue_id,)):
            bind_text(self.page.save_state, '轨道已锁定，请先解锁')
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
        self.session.undo_stack.push(made_by(command))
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
        self.merge_with_neighbor(1)

    @observed('cue.merge')
    def merge_with_neighbor(self, direction: int) -> None:
        """Ripple merge: selected cue absorbs its previous/next neighbour.

        The merged cue keeps the earlier cue's id, so the selection lands on
        the merge result and repeated presses keep absorbing in direction.
        """
        project = self.session.project
        cue_id = project and self.take_current_cue()
        if not project or not cue_id:
            return
        from ..timeline.studio_timing import merge_neighbor_allowed
        anchor = next((cue for cue in read_records_only(project) if cue.id == cue_id), None)
        # Another speaker's caption overlapping the anchor (simultaneous
        # speech) is never a merge neighbour (2026-10-10, as the merge tool).
        ordered = sorted(
            (cue for cue in read_records_only(project)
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

    def _track_locked(self, cue_ids) -> bool:
        from .translation_actions import locked_captions
        if not locked_captions(self.page, self.session.project, cue_ids, layer='original'):
            return False
        bind_text(self.page.save_state, '轨道已锁定，请先解锁')
        return True

    @observed('cue.merge_pair')
    def merge_pair(self, first_id: str, second_id: str) -> None:
        """Merge two explicitly chosen cues (merge tool two-click flow)."""
        project = self.session.project
        if not project:
            return
        rows = read_records_only(project)
        if hasattr(rows, "get_by_id"):
            present = rows.get_by_id(first_id) is not None and rows.get_by_id(second_id) is not None
        else:
            present = {first_id, second_id}.issubset(cue.id for cue in rows)
        if present:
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
        cues = [cue for cue in read_records_only(project) if cue.id in wanted]
        locks = locked_caption_ids(project, timeline)
        if locked := [cue for cue in cues if cue_locked(cue, locks)]:
            self.say_locked(locked)
            return False
        if locked_translations(project, cues, timeline):
            self.page._show_studio_hint(tr('译文轨已锁定，合并会改到译文，请先解锁'))
            return False
        self.session.undo_stack.push(made_by(merge_cues_command(project, cue_ids, self.model_changed)))
        return True

    def merge_with_next(self, cue_id: str) -> None:
        """Merge the given cue with its next neighbour (merge tool entry)."""
        project = self.session.project
        if not project or not cue_id:
            return
        rows = read_records_only(project)
        index = next((i for i, cue in enumerate(rows) if cue.id == cue_id), -1)
        if index >= 0 and index + 1 < len(rows):
            self.merge_captions([rows[index].id, rows[index + 1].id])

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
        from .studio_text_tools import split_locked
        free, locked = split_locked(project, selected, self.page.timeline, recut=True)
        targets, fallback = _caption_delete_plan(
            read_records_only(project), set(free), self.page.timeline.locked_speakers,
        )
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
        borrowed = self.session.borrowed_selection_id in selected
        self.session.selected_cue_id = fallback
        stack = self.session.undo_stack
        command = delete_cues_command(project, targets, self.model_changed)
        if len(targets) >= 10:
            # HistoryStack already asks before_command for the version at
            # push (or the outer macro). A plain QUndoStack has no hook.
            from .history_drawer_ui import HistoryStack
            if not isinstance(stack, HistoryStack) or not getattr(self.page, '_versions_enabled', False):
                from ..projects.version_service import snapshot
                snapshot(self.page, "批量删除前")
        stack.push(command)
        self._say_skipped(locked)
        self.select_cue(fallback, refresh_advanced=False)
        if borrowed:
            self._borrow(fallback)      # the one before was not the user's choice, so the next is not either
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

    def _matches_table_mirror(self, cue_id, stamp):
        project, generation, runtime, revision, scope, layer = stamp
        timeline = self.page.timeline
        return (self.session.project is project and self.session.generation == generation
                and self.session.runtime is runtime and runtime.revision == revision
                and self.session.selected_cue_id == cue_id == timeline.selected_id == scope.active_id
                and timeline.selection_scope is scope is self.page.selection_model.scope
                and timeline.active_subtitle_layer == layer)

    def _first_in_shifted_view(self, model):
        """One early paint per published ripple, including a direct undo."""
        from ..projects.document_read import root_of
        tree = getattr(getattr(model, "_view_cues", None), "tree", None)
        owner = getattr(tree, "_transport_owner", None)
        if owner is None or model.project is not self.session.project:
            return False
        root = owner()
        if (root is None or root is not root_of(model.project) or root.tree is not tree
                or not getattr(root, "native_translate", None)
                or self._last_shift_view is not None and self._last_shift_view() is root):
            return False
        # Keep the weak reference already owned by this immutable tree.
        self._last_shift_view = owner
        return True

    def table_activated(self, index) -> None:
        model = self.page.cue_model
        if isinstance(index, (QModelIndex, QPersistentModelIndex)):
            if not index.isValid() or index.model() is not model:
                return
            # A reset followed by another search can put the very same ID
            # back at this rank. Only a surviving row owns this click.
            target = QPersistentModelIndex(index)
            cue_id = target.data(Qt.ItemDataRole.UserRole)
        else:
            target = None
            cue_id = model.data(model.index(index.row(), 0), Qt.ItemDataRole.UserRole)
        if cue_id and self.session.project:
            # selectionChanged has already published the highlight. Let the
            # current mouse event finish, then bind only its latest target.
            self._table_refresh_serial += 1
            serial = self._table_refresh_serial
            mirror = None
            runtime = self.session.runtime
            scope = getattr(getattr(self.page, "selection_model", None), "scope", None)
            if (os.getenv("TWOBYTE_SELECTION_MIRROR", os.getenv("TWOBYTE_SUBTITLE_INDEX")) == "1"
                    and runtime is not None and scope is not None
                    and self.page.timeline.selection_scope is scope):
                mirror = (self.session.project, self.session.generation, runtime, runtime.revision,
                          scope, self.page.timeline.active_subtitle_layer)
            self._pending_table_activation = (
                self.session.project, self.session.generation, str(cue_id), self.session.selected_cue_id,
                target, mirror)
            self.page._selection_needs_hydration = True
            settle_panels = False

            def activate():
                if serial == self._table_refresh_serial:
                    self.flush_table_activation(settle_panels=settle_panels)
            fast = os.getenv("TWOBYTE_TABLE_ACTIVATION", os.getenv("TWOBYTE_SUBTITLE_INDEX")) == "1"
            table = getattr(self.page, "cue_table", None)
            if fast and table is not None and table.isVisible():
                # Posting directly from clicked() can overtake the table's
                # first UpdateRequest. Only re-request the clicked cell.
                pending = getattr(getattr(self.page, "_caption_seek_preparation", None), "pending", None)
                video = getattr(self.page, "video", None)
                priority = False
                if (getattr(video, "_paused", True) and not getattr(video, "playback_intended", False)
                        and os.getenv("TWOBYTE_SELECTION_FIRST", "1") != "0"):
                    # A post-ripple click also has a new scope to bind. Paint
                    # it before the work starts so that its exact seek can run
                    # in this turn, not during the following user gesture.
                    arriving = isinstance(pending, dict) and pending.get("phase") == "seek"
                    shifted = ((pending is None or arriving)
                               and os.getenv("TWOBYTE_SELECTION_SHIFT", "1") != "0"
                               and self._first_in_shifted_view(model))
                    priority = arriving or shifted
                # The first post-ripple click and pending frames must retain
                # their original order relative to the inspector timer.
                settle_panels = not priority and pending is None
                def current():
                    request = self._pending_table_activation
                    return (serial == self._table_refresh_serial and request is not None
                            and self._table_request_live(request))

                _AfterSelectionPaint(table.viewport(), table.visualRect(index), activate,
                                     pending_frame=priority, current=current if priority else None)
            else:
                QTimer.singleShot(0 if fast else 16, self.page, activate)

    def _table_request_live(self, request):
        project, generation, cue_id, _, target, _ = request
        return (self.session.project is project and self.session.generation == generation
                and not getattr(self.page, "_close_requested", False)
                and (target is None or (target.isValid() and target.model() is self.page.cue_model
                                        and target.data(Qt.ItemDataRole.UserRole) == cue_id)))

    def flush_table_activation(self, *, settle_panels=False):
        request, self._pending_table_activation = self._pending_table_activation, None
        if request is None:
            return
        project, generation, cue_id, previous, target, mirror = request

        def live():
            return self._table_request_live(request)

        if self.session.selected_cue_id not in {cue_id, previous} or not live():
            return
        if self.session.selected_cue_id != cue_id and not self.page.selection_model.scope.contains(
                cue_id, row=self.page.timeline._timeline_row_by_id.get(cue_id)):
            return
        self.select_cue(cue_id, _table_mirror=mirror)
        # Binding inspector controls can synchronously re-enter selection,
        # reset the list or switch documents. Never seek from the retired row.
        if not live() or self.session.selected_cue_id != cue_id or self._pending_table_activation is not None:
            return
        cue = lookup_for_runtime(self._read_runtime(project)).get(cue_id)
        if cue is not None:
            self.page._seek(cue.start_ms / 1000.0)
        if not settle_panels or cue is None:
            return
        # Bind visible controls in the ordinary click's activation turn.
        video = getattr(self.page, "video", None)
        if (not getattr(video, "_paused", False) or getattr(video, "playback_intended", False)
                or os.getenv("TWOBYTE_LIST_SETTLE", "1") == "0"):
            return
        for name in ("_style_selection_refresh", "_motion_selection_refresh"):
            if (not live() or self.session.selected_cue_id != cue_id
                    or self._pending_table_activation is not None):
                return
            refresh = getattr(self.page, name, None)
            if refresh is not None and refresh.pending and refresh.shown():
                refresh.timer.stop()
                refresh.settle()
