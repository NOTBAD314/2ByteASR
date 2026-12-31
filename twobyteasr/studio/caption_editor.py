"""One bound text transaction for original, associated and imported captions."""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from collections import ChainMap
from time import perf_counter
import json
import uuid
from PySide6.QtCore import QEvent, Qt, Signal, QTimer, QSignalBlocker
from PySide6.QtGui import QKeySequence, QTextCursor, QUndoCommand
from PySide6.QtWidgets import QApplication, QLabel, QPushButton, QHBoxLayout, QWidget, QVBoxLayout

from .review_marked_text import ReviewMarkedText, MORE, BASE
from ..subtitle_rules.current_issues import (DECISIONS, published_issue_view, digest, invalidate,
    suggestion_identity, patch_identity, suggestion_handled)
from ..subtitle_rules.review_suggestions import review_suggestions, PRONOUN
from ..subtitle_rules.pronouns import pronoun_positions, toggle_pronoun, edit_pronoun_target
from .caption_split_editor import CaptionSplitEditorMixin


def py_position(text, qt_position):
    return len(text.encode("utf-16-le")[:max(0, qt_position)*2].decode("utf-16-le", errors="ignore"))


def qt_position(text, position):
    return len(text[:position].encode("utf-16-le")) // 2


def stored_span(index_map, start, end):
    """(start, end) in the manuscript of a span of its 添加标点 text, or None when an edge is an
    added mark."""
    inverse = {shown: index for index, shown in enumerate(index_map) if shown is not None}
    if end > start:
        first, last = inverse.get(start), inverse.get(end - 1)
        return None if first is None or last is None else (first, last + 1)
    if start in inverse:
        return inverse[start], inverse[start]
    return (inverse[start - 1] + 1,) * 2 if start - 1 in inverse else None


def _shown_start(index_map, index):
    """Where manuscript position ``index`` begins on its 添加标点 text: a pause space begins at
    its comma (or, dropped, at the next character)."""
    if index < len(index_map) and index_map[index] is not None:
        return index_map[index]
    before = next((index_map[k] for k in range(min(index, len(index_map)) - 1, -1, -1)
                   if index_map[k] is not None), None)
    return 0 if before is None else before + 1


def _shown_end(index_map, index, length):
    """Where manuscript characters ``[..index)`` end on the 添加标点 text (a final pause space
    takes its comma along)."""
    if index <= 0:
        return 0
    if index_map[index - 1] is not None:
        return index_map[index - 1] + 1
    return next((index_map[k] for k in range(index, len(index_map)) if index_map[k] is not None), length)


def shown_suggestion(row, stored, view, render):
    """``row`` (offsets into the manuscript ``stored``) moved onto its 添加标点 text ``view``, with
    each option written as the card shows it after applying; ``render(manuscript)`` is that text.
    An option is kept only when applying it changes nothing but this span on the card.
    Returns (row, [(shown option, option index in ``row``)]) or None."""
    shown = view.text
    start, end = _shown_start(view.index_map, row.start), _shown_end(view.index_map, row.end, len(shown))
    if end < start:
        return None
    tail = len(shown) - end
    options = []
    for number, option in enumerate(row.options):
        after = render(row.apply(stored, number))
        middle = len(after) - tail
        if middle < start or after[:start] != shown[:start] or after[middle:] != shown[end:]:
            continue
        options.append((replace(option, text=after[start:middle]), number))
    if not options:
        return None
    return replace(row, start=start, end=end, original=shown[start:end], options=tuple(o for o, _ in options)), options


@dataclass(frozen=True)
class CaptionEditTarget:
    project_id: str
    cue_id: str
    track_id: str
    layer: str
    language: str
    role: str

    def resolve(self, project):
        if project is None or project.project_id != self.project_id:
            return None
        if project.render_settings.get('_cue_domain')=='timeline':
            from ..projects.document_read import read_cue_by_id
            try: cue=read_cue_by_id(project,self.cue_id)
            except KeyError:return None
            return cue if cue.id==self.cue_id else None
        from ..projects.studio_runtime_state import state_for
        return state_for(project).read_by_id.get(self.cue_id)

    def read(self, project):
        cue = self.resolve(project)
        if cue is None:
            return None
        if self.layer == "translation":
            from ..projects.document_read import read_records, read_value
            from ..subtitle_rules.subtitle_translation import container_target
            if container_target(project) != self.language:
                return None
            record = read_records(project).get(cue.id, {})
            rendered = read_value(project, "generation_metadata", "translations", {}).get(cue.id, "")
            # The compatibility writer can update the render entry before
            # records are reconciled. Match the existing migration contract.
            return str(rendered if str(rendered or '').strip() else record.get('text') or '')
        return cue.text

    @property
    def render_id(self):
        if self.layer == "translation":
            from ..caption_style.bilingual_layout import companion_id
            return companion_id(self.cue_id)
        return self.cue_id


@dataclass
class CaptionDraft:
    project: object
    target: CaptionEditTarget
    before: str
    suggestions: tuple = ()
    suggestion_text: str = ""
    ignored: dict = field(default_factory=dict)
    actions: list = field(default_factory=list)
    # 添加标点: suggestions moved onto the card text -> the manuscript row and option they came from.
    stored_options: dict = field(default_factory=dict)
    stored_texts: dict = field(default_factory=dict)
    session_generation: int | None = None
    edit_session_id: str = field(default_factory=lambda: 'edit-' + uuid.uuid4().hex[:16])
    opened_revision: int = 0
    entity_epoch: int = 0
    state: str = 'editing'
    revision: int = 0
    text: str = ''
    pronoun_cursor: QTextCursor | None = field(default=None, repr=False)

    def owns(self, project, generation):
        return (self.state in {'editing', 'rejected'}
                and project is not None and project.project_id == self.target.project_id
                and (generation == self.session_generation if self.session_generation is not None
                     else project is self.project))

    def suggestion_key(self, row):
        return suggestion_identity(self.target.__dict__, row)


class IssueDecisionsCommand(QUndoCommand):
    def __init__(self, project, changes, changed=None, *, prepared_issue_views=None):
        super().__init__("处理当前建议")
        self.project, self.after, self.changed = project, dict(changes), changed
        decisions = project.studio_state.get(DECISIONS, {})
        self._container_present = DECISIONS in project.studio_state
        self.before = {key: decisions.get(key) for key in changes}
        self.prepared_issue_views = prepared_issue_views

    def _apply(self, values):
        from ..projects.studio_runtime_state import state_for, DirtyDomain
        with state_for(self.project).transaction(self.project, action_id=self.text(),
                dirty=DirtyDomain.AUTOSAVE, affected_cue_ids=(), snapshot_cues=False):
            decisions = dict(self.project.studio_state.get(DECISIONS, {}))
            for key, value in values.items():
                if value is None:
                    decisions.pop(key, None)
                else:
                    decisions[key] = dict(value)
            if decisions or self._container_present:
                self.project.studio_state[DECISIONS] = decisions
            else:
                self.project.studio_state.pop(DECISIONS, None)
            invalidate(self.project)
        if (show := self.on_screen()) is not None:
            show(values is self.before)
        if self.changed:
            self.changed()

    def on_screen(self):
        project, views = self.project, self.prepared_issue_views
        if views is None:
            return None
        from ..subtitle_rules.current_issues import adopt_acknowledged_view
        return lambda undone: adopt_acknowledged_view(project, views, undo=undone)

    def redo(self):
        self._apply(self.after)

    def undo(self):
        self._apply(self.before)


# Compatibility name for integrations that access the editor suggestion view.
from .caption_editor_panel import CaptionSuggestionView as SuggestionText


class CaptionEditorMixin(CaptionSplitEditorMixin):
    def _remember_canvas_edit_target(self, cue_id, layer):
        if layer not in {'original','translation'}:
            return
        target=self._resolve_caption_edit_target(cue_id,layer)
        if target is not None:
            # Text targeting does not narrow the transform/clip multi-selection.
            if self.timeline.active_subtitle_layer != layer:
                self.timeline.set_subtitle_layer(layer)
            self._caption_canvas_edit_target=(id(self.project),self.session.generation,target)

    def _edit_caption_from_canvas(self):
        press=getattr(self,'_canvas_caption_press',None)
        workshop_cue=press.claim_double_click() if press is not None else ''
        if workshop_cue:
            # Double-click on a caption that was not selected: the AI caption
            # workshop, as before press-to-drag showed the box on the first click.
            self.video.workshop_requested.emit(workshop_cue)
            return
        panel=getattr(self,'caption_transform_panel',None)
        if panel is not None:
            self._remember_canvas_edit_target(self.selected_cue_id,panel.language.currentData())
        self._begin_canvas_inline_edit()

    def _install_caption_editor_tools(self):
        if getattr(self, '_caption_tools_installed', False):
            return
        panel = self.subtitle_edit_card
        self.caption_suggestion_text = panel.suggestions
        self.caption_reference = panel.reference
        self.caption_reference_button = panel.reference_button
        self.caption_pronoun_button = panel.pronoun_button
        self.caption_ignore_button = panel.ignore_button
        self.caption_editor_hint = panel.hint
        self.caption_editor_error = panel.error_label
        self.caption_cancel_button = panel.cancel_button
        self.caption_confirm_button = panel.confirm_button
        self.caption_editor_tools = panel
        # This card is built lazily. Connecting undecorated page methods here
        # extends the page's Qt meta-object after it has been polished. The
        # next layout (often the first text commit) then restyles the window.
        panel.suggestions.activated.connect(lambda mark, option: self._apply_editor_suggestion(mark, option))
        panel.suggestions.location_requested.connect(lambda start, end: self._locate_caption_suggestion(start, end))
        panel.pronoun_button.clicked.connect(lambda: self._show_editor_pronouns())
        panel.ignore_button.clicked.connect(lambda: self._ignore_editor_suggestion())
        panel.cancel_button.clicked.connect(lambda: self._cancel_canvas_inline_edit())
        panel.confirm_button.clicked.connect(lambda: self._caption_trigger_commit('button'))
        panel.copy_draft_button.clicked.connect(lambda: QApplication.clipboard().setText(self.subtitle_edit_input.toPlainText()))
        panel.reload_current_button.clicked.connect(lambda: self._reload_current_caption_text())
        panel.split_button.clicked.connect(lambda: self._split_caption_at_cursor())
        panel.split_mode.toggled.connect(lambda checked: self._lock_caption_editor())
        panel.split_previous.clicked.connect(lambda: self._navigate_split_part(-1))
        panel.split_next.clicked.connect(lambda: self._navigate_split_part(1))
        panel.split_undo.clicked.connect(lambda: self._undo_caption_split())
        panel.split_redo.clicked.connect(lambda: self._undo_caption_split(redo=True))
        self.subtitle_edit_input.cursorPositionChanged.connect(lambda: self._caption_body_cursor_changed())
        self._caption_tools_installed = True

    def _locate_caption_suggestion(self, start, end):
        self._lock_caption_editor()
        text = self.subtitle_edit_input.toPlainText()
        cursor = self.subtitle_edit_input.textCursor()
        cursor.setPosition(qt_position(text, start))
        cursor.setPosition(qt_position(text, end), QTextCursor.MoveMode.KeepAnchor)
        self.subtitle_edit_input.setTextCursor(cursor)

    def _resolve_caption_edit_target(self, cue_id=None, layer=None):
        if not self.project:
            return None
        remembered=getattr(self,'_caption_canvas_edit_target',None)
        if (cue_id is None and layer is None and remembered is not None
                and remembered[:2]==(id(self.project),self.session.generation)
                and remembered[2].cue_id == (self.timeline.explicit_subtitle_id or self.timeline.selected_id or self.selected_cue_id)
                and remembered[2].layer == self.timeline.active_subtitle_layer
                and remembered[2].read(self.project) is not None):
            return remembered[2]
        timeline = self.timeline
        layer = layer or timeline.active_subtitle_layer
        cue_id = cue_id or timeline.explicit_subtitle_id or timeline.selected_id or self.selected_cue_id
        # Opening the editor is a read. Asking for a writable cue here
        # retires the indexed document before the first keystroke.
        from ..projects.document_read import read_cue_by_id
        try:
            cue = read_cue_by_id(self.project, str(cue_id))
        except KeyError:
            from ..timeline.studio_edit_sequence import source_cue_id_of
            source = source_cue_id_of(str(cue_id))
            if source == str(cue_id):
                return None
            try:
                cue = read_cue_by_id(self.project, source)
            except KeyError:
                return None
        from ..projects.subtitle_import import imported_track
        from ..subtitle_rules.current_issues import _language
        track = imported_track(self.project, cue.speaker_id)
        role = "translation" if layer == "translation" else track.get("role", "original")
        return CaptionEditTarget(self.project.project_id, cue.id, cue.speaker_id, layer,
                                 _language(self.project, cue, layer), role)

    def _open_caption_editor(self, cue_id=None, layer=None):
        if getattr(self, '_caption_submitting', False) or getattr(self, '_caption_ending', False):
            return False
        if getattr(self, '_caption_following', False) and cue_id is None and layer is None:
            return
        target = self._resolve_caption_edit_target(cue_id, layer)
        if target is None:
            return
        previous = getattr(self, '_caption_draft', None)
        if self._caption_owns_draft(previous):
            if previous.target == target: return
            if (target.track_id in self.timeline.locked_speakers or
                    target.layer == 'translation' and 'translation' in self.timeline.locked_speakers):
                self.save_state.setText('轨道已锁定，请先解锁')
                return
            if getattr(self.subtitle_edit_input, '_preediting', False):
                self.caption_editor_hint.setText('请先完成输入法选字，再切换字幕')
                return
            if (self.subtitle_edit_input.toPlainText() != getattr(previous,"opening_text",previous.before) or previous.actions):
                if not self._submit_caption_draft(): return
        self._caption_following = True
        self.subtitle_edit_card.split_mode.setChecked(False)
        self.subtitle_edit_card.split_playhead.setChecked(False)
        self.subtitle_edit_card.split_status.clear()
        self._caption_edit_locked = False
        self._caption_disk_pending = None
        self._caption_follow_track = target.track_id
        self._caption_follow_layer = target.layer
        self._caption_follow_fallback_original = False
        if not self._bind_caption_editor(target):
            self._caption_following = False
            return
        self.subtitle_edit_card.title.setText('跟随 · 译文' if target.role == 'translation' else '跟随 · 原文')
        self.timeline.setFocus(Qt.FocusReason.ShortcutFocusReason)

    def _focus_caption_text(self):
        """Give the open card's text box the keyboard and its caret (the E key).

        2026-11-20 (user): after E the box had no caret; Ctrl+A or the arrow
        keys needed a click into it first. The card is a tool window shown
        without activating, so activate it and focus the box. That focus locks
        the card on this caption like a click did, so playback can no longer
        swap the caption being typed. With no caption bound (follow card over
        a gap) the keyboard stays on the timeline."""
        editor = self.subtitle_edit_input
        dock = getattr(self, 'subtitle_edit_dock', None)
        if (dock is None or not dock.isVisible() or not editor.isEnabled()
                or not self._caption_owns_draft(getattr(self, '_caption_draft', None))):
            self.timeline.setFocus(Qt.FocusReason.ShortcutFocusReason)
            return False
        dock.activateWindow()
        QApplication.setActiveWindow(dock)
        editor.setFocus(Qt.FocusReason.ShortcutFocusReason)
        return True

    def _bind_caption_editor(self, target, *, edit_session_id=None):
        # Keep the reused native tool atomic while its target, marks and final
        # geometry are prepared. No hide/show, focus grab or event pumping.
        dock = self.subtitle_edit_dock
        dock.setUpdatesEnabled(False)
        try:
            return self._bind_caption_editor_content(target, edit_session_id=edit_session_id)
        finally:
            dock.setUpdatesEnabled(True)
            dock.update()

    def _bind_caption_editor_content(self, target, *, edit_session_id=None):
        started = perf_counter()
        if target is None:
            self.save_state.setText("当前没有可编辑字幕")
            return False
        cue = target.resolve(self.project)
        if cue is None:
            return False
        target = replace(target, track_id=cue.speaker_id)
        if self.cue_controller.keeps_locked(cue, translation=target.layer == "translation"):
            return False
        text = target.read(self.project)
        if text is None:
            return False
        self._install_caption_editor_tools()
        previous = getattr(self, '_caption_draft', None)
        if previous is not None:
            previous.state = 'retired'
        timer = getattr(self, '_caption_suggestion_timer', None)
        if timer is not None:
            timer.stop()
        self._edit_preview_timer.stop()
        if previous is not None:
            self._live_edit_text_overrides.pop(previous.target.render_id, None)
        manuscript = text
        from ..subtitle_rules.punctuation_style import add_mode_editing, editor_text
        if not add_mode_editing(self.project):
            text = self.cue_model.translation_text(cue) if target.layer == 'translation' else self.cue_model.original_text(cue)
        elif target.layer == 'original':
            # 2026-12-13 (user): the automatic 、。 are shown, so they can be seen and deleted.
            text = editor_text(self.project, cue)
        draft = CaptionDraft(self.project, target, manuscript, text=text)
        draft.opening_text = text
        from ..projects.studio_runtime_state import state_for
        runtime = state_for(self.project)
        draft.session_generation = self.session.generation
        draft.opened_revision = runtime.revision
        draft.entity_epoch = runtime.entity_epochs.get(target.cue_id, 0)
        if edit_session_id:
            draft.edit_session_id = edit_session_id
        self._caption_draft = draft
        self._caption_candidate_return = None
        self._caption_follow_bind_ms = int(self.timeline.playhead_ms)
        self._caption_follow_clock_generation = getattr(getattr(self.video, '_playback_clock', None), 'generation', None)
        self._review_edit_lock = None
        self._canvas_editor = self.subtitle_edit_input
        editor = self._canvas_editor
        self._reset_caption_input_method()
        self.subtitle_edit_card.reset()
        editor._diagnostic_context = dict(edit_session_id=draft.edit_session_id, project_id=target.project_id, cue_id=target.cue_id,
                                          track_id=target.track_id, layer=target.layer, language=target.language)
        self._caption_editor_opening = True
        editor.setEnabled(True)
        editor.setPlaceholderText('')
        self.caption_confirm_button.setEnabled(True)
        editor.setPlainText(text)
        editor.moveCursor(QTextCursor.MoveOperation.End)
        from ..projects.subtitle_import import language_label
        from .studio_cue_table import _speaker_name
        from .studio_helpers import _format_ms
        self.subtitle_edit_title.setText("编辑译文" if target.role == 'translation' else "编辑原文")
        self.subtitle_edit_card.role.setText(language_label(target.language))
        self.subtitle_edit_card.role.show()
        from ..projects.subtitle_import import imported_track
        imported = bool(imported_track(self.project, cue.speaker_id))
        origin = ' · 独立导入' if imported else ''
        self.subtitle_edit_card.meta.setText(
            f"{_speaker_name(self.project, cue.speaker_id)}{origin} · {_format_ms(cue.start_ms)}–{_format_ms(cue.end_ms)}")
        self.caption_reference.setText("同条原文（只读）：" + cue.text if target.layer == "translation" else "")
        self.caption_reference.setToolTip(cue.text if target.layer == "translation" else "")
        self.caption_reference.hide()
        self.caption_reference_button.setVisible(target.layer == "translation")
        self.position_overlay._inline_editing = True
        self.position_overlay.hide()
        self.caption_suggestion_text.hide()
        self.caption_ignore_button.hide()
        self.caption_pronoun_button.setEnabled(True)
        self._caption_editor_opening = False
        self._update_split_controls()
        self._schedule_caption_suggestions(delay=0)
        if not self.subtitle_edit_dock.isVisible():
            self._caption_suggestion_timer.stop()
            self._deliver_caption_suggestions()
        self._set_subtitle_editor_visible(True)
        self._studio_trace('EDIT_CARD_OPEN', cue_id=target.cue_id, layer=target.layer,
                           editor_show_ms=(perf_counter()-started)*1000)
        from ..diagnostics.event_log import emit
        emit('caption.edit_open', **self._caption_edit_context(draft), result='opened')
        return True

    def _caption_owns_draft(self, draft):
        return draft is not None and draft.owns(self.project, self.session.generation)

    def _caption_stored_view(self, draft, stored):
        """The 添加标点 text of the manuscript this card shows (with its index map), or None
        when the card shows the stored text itself."""
        from ..subtitle_rules.punctuation_style import add_mode_editing, editor_view
        if stored is None or draft.target.layer != 'original' or not add_mode_editing(self.project):
            return None
        cue = draft.target.resolve(self.project)
        return None if cue is None else editor_view(self.project, cue)

    def _caption_trigger_commit(self, trigger):
        previous = getattr(self, '_caption_submit_trigger', None)
        self._caption_submit_trigger = trigger
        try:
            return self._commit_canvas_inline_edit()
        finally:
            self._caption_submit_trigger = previous

    def _caption_edit_context(self, draft, value=None):
        from ..diagnostics.studio_events import revision
        project = self.project
        cue = draft.target.resolve(project)
        current = draft.target.read(project)
        runtime = getattr(project, '_studio_state_runtime', None)
        scene=getattr(self,'_caption_scene',None)
        locks = self.timeline.locked_speakers
        lock_sources = [key for key in (cue.speaker_id if cue else draft.target.track_id,
                       'translation' if draft.target.layer == 'translation' else None) if key in locks]
        def text_summary(text):
            return dict(length=len(text), digest=digest(text)) if text is not None else None
        return dict(edit_session_id=draft.edit_session_id, **draft.target.__dict__,
                    project_format_version=getattr(project,'schema_version',None),
                    session_generation=self.session.generation, opened_generation=draft.session_generation,
                    opened_revision=draft.opened_revision, revision_current=revision(project),
                    render_revision=getattr(runtime, 'playback_revision', None),
                    opened_entity_epoch=draft.entity_epoch,
                    entity_epoch=getattr(runtime, 'entity_epochs', {}).get(draft.target.cue_id, 0),
                    target_resolved=cue is not None, current_track_id=cue.speaker_id if cue else None,
                    track_locked=bool(lock_sources), lock_sources=lock_sources,
                    baseline_summary=text_summary(draft.before), current_summary=text_summary(current),
                    submitted_summary=text_summary(value),
                    trigger=getattr(self, '_caption_submit_trigger', None) or 'project_save',
                    autosave_generation=getattr(self, '_autosave_generation', None),
                    scene_generation=scene.token[3] if scene is not None and scene.token is not None else None,
                    playback_generation=getattr(getattr(self.video,'_playback_clock',None),'generation',None))

    def _reload_current_caption_text(self):
        draft = getattr(self, '_caption_draft', None)
        if not self._caption_owns_draft(draft) or draft.target.read(self.project) is None:
            return
        # This explicit action gives the user a recoverable copy before rebase.
        QApplication.clipboard().setText(self.subtitle_edit_input.toPlainText())
        self._bind_caption_editor(draft.target, edit_session_id=draft.edit_session_id)
        self._lock_caption_editor()
        self.save_state.setText('草稿已复制；已载入当前文本，可继续编辑。')

    def _lock_caption_editor(self):
        draft = getattr(self, '_caption_draft', None)
        if draft is not None and not getattr(self, '_caption_editor_opening', False):
            self._caption_edit_locked = True
            self._review_edit_lock = dict(cue_id=draft.target.cue_id, project=self.project, layer=draft.target.layer)
            self.subtitle_edit_card.title.setText('编辑译文' if draft.target.role == 'translation' else '编辑原文')

    def _follow_caption_editor(self, milliseconds, *, force=False, clock_sample=False):
        if self._subtitle_navigation_holds_editor():
            return
        if (not getattr(self, '_caption_following', False) or not self.project
                or getattr(self, '_caption_edit_locked', False) or getattr(self, '_caption_submitting', False)):
            return
        draft = getattr(self, '_caption_draft', None)
        if (not force and self._caption_owns_draft(draft)
                and int(milliseconds) == getattr(self, '_caption_follow_bind_ms', None)):
            return  # an unchanged clock sample cannot erase a just-bound target
        from ..projects.studio_runtime_state import state_for
        hidden, locked = self.timeline.hidden_speakers, self.timeline.locked_speakers
        draft = getattr(self, '_caption_draft', None)
        if clock_sample and not force and self._caption_owns_draft(draft):
            cue = draft.target.resolve(self.project)
            generation = getattr(getattr(self.video, '_playback_clock', None), 'generation', None)
            if (cue is not None and getattr(self.video, '_paused', True)
                    and generation == getattr(self, '_caption_follow_clock_generation', None)
                    and not cue.start_ms <= int(milliseconds) < cue.end_ms
                    and cue.speaker_id not in hidden and cue.speaker_id not in locked):
                # A passive sample from before the just-bound paused target
                # cannot clear/rebind it. A real seek has a new generation;
                # direct navigation and normal running playback still follow.
                return
        layer = getattr(self, '_caption_follow_layer', 'original')
        candidates = [c for c in state_for(self.project).cues_at(int(milliseconds))
                      if c.speaker_id not in hidden and c.speaker_id not in locked
                      and getattr(self, '_subtitle_track_visibility', {}).get(c.speaker_id, True)]
        fallback = getattr(self, '_caption_follow_fallback_original', False)
        if layer == 'translation' and 'translation' in locked and not fallback:
            candidates = []
        order = {key: i for i, key in enumerate(self.timeline._speaker_ids)}
        preferred = getattr(self, '_caption_follow_track', '')
        cue = min(candidates, key=lambda c: (c.speaker_id != preferred, order.get(c.speaker_id, len(order)),
                                            c.speaker_id, -c.start_ms, c.id)) if candidates else None
        draft = getattr(self, '_caption_draft', None)
        target = self._resolve_caption_edit_target(cue.id, layer) if cue is not None else None
        if target is not None and layer == 'translation' and fallback and (
                'translation' in locked or 'translation' in hidden
                or not getattr(self, '_subtitle_track_visibility', {}).get('translation', True)
                or not str(target.read(self.project) or '').strip()):
            target = self._resolve_caption_edit_target(cue.id, 'original')
        draft = getattr(self, '_caption_draft', None)
        if not force and ((draft is None and target is None) or
                          (self._caption_owns_draft(draft) and draft.target == target)):
            return
        self._install_caption_editor_tools()
        self._clear_caption_binding()
        if target is not None:
            self._bind_caption_editor(target)
            self.subtitle_edit_card.title.setText('跟随 · 译文' if target.role == 'translation' else '跟随 · 原文')
        else:
            self.subtitle_edit_card.reset()
            self.subtitle_edit_title.setText('当前位置无字幕')
            self.subtitle_edit_card.meta.clear()
            self.subtitle_edit_card.role.clear()
            self.subtitle_edit_card.role.hide()
            self.subtitle_edit_input.setPlaceholderText('当前位置无字幕')
            self.caption_reference.clear()
            self.subtitle_edit_input.setEnabled(False)
            self.caption_confirm_button.setEnabled(False)
            self.caption_pronoun_button.setEnabled(False)
            self.caption_reference_button.hide()
            self.caption_ignore_button.hide()

    def _caption_window_owns(self, widget):
        window = getattr(self, 'subtitle_edit_dock', None)
        while widget is not None:
            if widget is window:
                return True
            widget = widget.parentWidget()
        return False

    def _caption_context_owns(self, widget):
        if self._caption_window_owns(widget):
            return True
        review = getattr(self, 'review_summary_strip', None)
        return bool(self._review_mode and review is not None and widget is not None
                    and (widget is review or review.isAncestorOf(widget)))

    def _caption_float_event(self, watched, event):
        """Observe before dispatch; never swallow or replay an external click."""
        if not getattr(self, '_caption_following', False):
            return
        from PySide6.QtWidgets import QWidget
        if not isinstance(watched, QWidget):
            return
        kind = event.type()
        editor = self.subtitle_edit_input
        inside = self._caption_context_owns(watched)
        if inside:
            if kind == QEvent.Type.FocusOut and (watched is editor or editor.isAncestorOf(watched)):
                draft = getattr(self, '_caption_draft', None)
                QTimer.singleShot(0, lambda: self._caption_focus_out(draft))
            if ((watched is editor or editor.isAncestorOf(watched)) and kind in
                    {QEvent.Type.FocusIn, QEvent.Type.MouseButtonPress, QEvent.Type.InputMethod}):
                self._lock_caption_editor()
                if kind == QEvent.Type.MouseButtonPress:
                    draft = getattr(self, '_caption_draft', None)
                    QTimer.singleShot(0, lambda: self._caption_body_cursor_changed()
                        if getattr(self, '_caption_draft', None) is draft else None)
            elif kind == QEvent.Type.MouseButtonPress and (watched is self.caption_suggestion_text or
                    self.caption_suggestion_text.isAncestorOf(watched) or watched in
                    {self.caption_pronoun_button, self.caption_ignore_button}):
                self._lock_caption_editor()
        elif kind == QEvent.Type.MouseButtonPress and self.isVisible():
            if getattr(self, '_save_capture_in_progress', False):
                return
            popup = QApplication.activePopupWidget()
            if popup is not None and self._caption_window_owns(popup):
                return
            # Native IME candidate windows never reach this QWidget branch.
            self._end_caption_editor(keep_open=False, restore_focus=False)

    def _caption_focus_out(self, draft):
        from ..diagnostics.event_log import emit
        emit('caption.focus_transfer', module=__name__,
             focused_widget=type(QApplication.focusWidget()).__name__,
             draft_current=getattr(self, '_caption_draft', None) is draft,
             capture_running=getattr(self, '_save_capture_in_progress', False),
             ending=getattr(self, '_caption_ending', False),
             popup_widget=type(QApplication.activePopupWidget()).__name__,
             preediting=getattr(self.subtitle_edit_input, '_preediting', False))
        if (draft is None or getattr(self, '_caption_draft', None) is not draft
                or getattr(self, '_caption_ending', False) or getattr(self, '_save_capture_in_progress', False)):
            return
        focus = QApplication.focusWidget()
        if focus is None or self._caption_context_owns(focus):
            return
        # E deliberately leaves playback/navigation focus on the timeline.
        # A queued foreground restore is not an external click or a request
        # to submit the newly opened draft.
        if focus is self.timeline or self.timeline.isAncestorOf(focus):
            return
        popup = QApplication.activePopupWidget()
        if popup is not None or getattr(self.subtitle_edit_input, '_preediting', False):
            return
        self._end_caption_editor(keep_open=False, restore_focus=False)

    def _clear_caption_binding(self, *, terminal_state='retired'):
        draft = getattr(self, '_caption_draft', None)
        if draft is not None:
            draft.state = terminal_state
        self._edit_preview_timer.stop()
        timer = getattr(self, '_caption_suggestion_timer', None)
        if timer is not None: timer.stop()
        self._draft_recovery.discard()
        if draft is not None:
            had_preview = draft.target.render_id in self._live_edit_text_overrides
            self._live_edit_text_overrides.pop(draft.target.render_id, None)
            if had_preview:
                self._caption_transform_preview_serial = getattr(self, '_caption_transform_preview_serial', 0) + 1
        self._caption_draft = None
        self._caption_candidate_return = None
        self.subtitle_edit_card._pronoun_highlight = None
        self.caption_suggestion_text.reset()
        self._canvas_editor = None
        self._review_edit_lock = None
        self._caption_edit_locked = False
        self._reset_caption_input_method()
        self._caption_editor_opening = True
        blocker = QSignalBlocker(self.subtitle_edit_input)
        try:
            self.subtitle_edit_input.clear()
        finally:
            del blocker
            self._caption_editor_opening = False

    def _cancel_bound_caption_editor(self, *, trigger='cancel'):
        """Retire the draft before hiding/resetting widgets can dispatch events."""
        draft = getattr(self, '_caption_draft', None)
        if draft is None and not getattr(self, '_caption_following', False):
            return False
        context = self._caption_edit_context(draft, self.subtitle_edit_input.toPlainText()) if draft else {}
        undo_index, undo_count = self.undo_stack.index(), self.undo_stack.count()
        self._caption_following = False
        self._caption_disk_pending = None
        self._cancel_split_session()
        self._clear_caption_binding(terminal_state='cancelled')
        self.position_overlay._inline_editing = False
        self._set_subtitle_editor_visible(False)
        if not self._present_caption_scene():self._refresh_ass_preview()
        self.timeline.setFocus(Qt.FocusReason.OtherFocusReason)
        from ..diagnostics.event_log import emit
        context['trigger'] = trigger
        emit('caption.edit_cancelled', **context, result='discarded', stage='closed',
             undo_index_before=undo_index, undo_index_after=self.undo_stack.index(),
             undo_count_before=undo_count, undo_count_after=self.undo_stack.count())
        return True

    def _end_caption_editor(self, *, keep_open, restore_focus=True):
        if getattr(self, '_caption_ending', False):
            return False
        self._caption_ending = True
        try:
            if getattr(self.subtitle_edit_input, '_preediting', False):
                QApplication.inputMethod().commit()
                if getattr(self.subtitle_edit_input, '_preediting', False):
                    self._caption_editor_failed('请先完成输入法选字，再重试保存')
                    return False
            if getattr(self, '_caption_draft', None) is not None:
                self._caption_edit_locked = True
                if not self._submit_caption_draft():
                    return False
            if keep_open:
                self._caption_following = True
                self._caption_edit_locked = False
                self._follow_caption_editor(self.timeline.playhead_ms, force=True)
                self._set_subtitle_editor_visible(True)
            else:
                self._caption_following = False
                self._clear_caption_binding()
                self.position_overlay._inline_editing = False
                self._set_subtitle_editor_visible(False)
            if restore_focus:
                self.timeline.setFocus(Qt.FocusReason.ShortcutFocusReason)
            return True
        finally:
            self._caption_ending = False

    def _schedule_caption_suggestions(self, *, delay=80):
        draft = getattr(self, '_caption_draft', None)
        if not self._caption_owns_draft(draft): return
        timer = getattr(self, '_caption_suggestion_timer', None)
        if timer is None:
            timer = self._caption_suggestion_timer = QTimer(self)
            timer.setSingleShot(True)
            timer.timeout.connect(lambda: self._deliver_caption_suggestions())
        self._caption_suggestion_request = (draft, draft.revision)
        timer.start(delay)

    def _deliver_caption_suggestions(self):
        draft, revision = self._caption_suggestion_request
        self._refresh_editor_suggestions(expected_draft=draft, expected_revision=revision)

    def _refresh_editor_suggestions(self, *, expected_draft=None, expected_revision=None):
        draft = getattr(self, "_caption_draft", None)
        if (expected_draft is not None and draft is not expected_draft
                or expected_revision is not None and (draft is None or draft.revision != expected_revision)):
            return
        if not self._caption_owns_draft(draft):
            return
        text = self.subtitle_edit_input.toPlainText()
        if draft.suggestion_text and text!=draft.suggestion_text:
            # A manual change is a new input. Do not carry old model offsets
            # or decisions across it. Local glossary checks are rerun below.
            draft.actions.clear();draft.ignored.clear();draft.suggestions=()
        rows = []
        if text==draft.suggestion_text:
            rows.extend(draft.suggestions)
        decisions = self.project.studio_state.get(DECISIONS, {})
        from ..subtitle_rules.review_suggestions import validated_suggestion
        from ..subtitle_rules.current_issues import unhandled_suggestion
        stored = draft.target.read(self.project)
        shown = self._caption_stored_view(draft, stored)
        # Stored candidates are valid only for the complete text they describe.
        complete = text == stored or shown is not None and text == shown.text
        if complete:
            kept = []
            for issue in published_issue_view(self.project).for_cue(draft.target.cue_id, layer=draft.target.layer):
                kept.extend(issue.suggestions)
            if draft.target.layer=='original':
                from ..subtitle_rules.studio_qc import review_candidates
                cue=draft.target.resolve(self.project)
                if cue is not None:
                    kept.extend(r for r in self._review_suggestions_for(cue,review_candidates(self.project,cue),complete=True) if r.kind!=PRONOUN)
            if text == stored:
                rows.extend(kept)
            else:
                # 添加标点: the card shows the automatic 、。 the manuscript lacks (2026-12-13, user).
                # Settle each stored proposal against the manuscript, then move it onto the shown text.
                from ..subtitle_rules.punctuation_style import add_mode_display, cue_end_mark, display_options
                options = dict(display_options(self.project), end_mark=cue_end_mark(draft.target.resolve(self.project)))
                render = lambda manuscript: add_mode_display(manuscript, **options)
                draft.stored_options, draft.stored_texts = {}, {}
                for row in kept:
                    row = validated_suggestion(stored, row)
                    if row is not None:
                        row = unhandled_suggestion(self.project, draft.target.cue_id, draft.target.layer, row)
                    if row is None or suggestion_handled(draft.target.__dict__, row, stored, decisions):
                        continue
                    moved = shown_suggestion(row, stored, shown, render)
                    if moved is None:
                        continue
                    rows.append(moved[0])
                    draft.stored_texts[moved[0].original] = row.original
                    for option, number in moved[1]:
                        draft.stored_texts[option.text] = row.options[number].text
                        draft.stored_options[(moved[0].start, moved[0].end, moved[0].original, row.kind,
                                              option.text, option.sources)] = (row, number)
        if draft.target.layer!='original' or not complete:
            rows.extend(review_suggestions(text, resolver=self._review_term_resolver(), pronouns=False,max_marks=None))
        combined_decisions=ChainMap(draft.ignored,decisions)
        unique = {}
        for row in rows:
            row = validated_suggestion(text, row)
            if row is not None and text == stored:
                row=unhandled_suggestion(self.project,draft.target.cue_id,draft.target.layer,row)
            if row is None: continue
            key = draft.suggestion_key(row)
            if suggestion_handled(draft.target.__dict__,row,text,combined_decisions):
                continue
            unique[key] = row
        # Merge proposals for the same span, retaining every valid option and
        # its evidence. Distinct occurrences are never deduplicated together.
        merged = {}
        for row in unique.values():
            if row.kind == PRONOUN:
                continue
            key = (row.start,row.end,row.original,row.kind)
            if key in merged:
                prior=merged[key]; options=list(prior.options)
                for option in row.options:
                    found=next((i for i,o in enumerate(options) if (o.text,o.operation)==(option.text,option.operation)),None)
                    if found is None:
                        options.append(option)
                    else:
                        old=options[found]
                        options[found]=replace(old,sources=tuple(dict.fromkeys((*old.sources,*option.sources))),
                            provenance=old.provenance+tuple(p for p in option.provenance if p not in old.provenance))
                row=replace(prior,options=tuple(options))
            merged[key]=row
        from ..subtitle_rules.review_suggestions import ReviewSuggestion, SuggestionOption
        # This editor utility always includes the current value; generic
        # machine-suggestion validation intentionally removes no-op options.
        for at in pronoun_positions(text):
            merged[(at,at+1,text[at],PRONOUN)]=ReviewSuggestion(at,at+1,text[at],
                tuple(SuggestionOption(value) for value in '他她它'),PRONOUN)
        draft.suggestions = tuple(sorted(merged.values(), key=lambda r: (r.start, r.end)))
        draft.suggestion_text = text
        self.caption_suggestion_text.update_rows(text, draft.suggestions)
        self.caption_suggestion_text.setVisible(self.caption_suggestion_text.has_rows() and not self.caption_suggestion_text.dismissed)
        self.subtitle_edit_card._follow_caret()
        self.caption_ignore_button.setVisible(bool(draft.suggestions))
        self.caption_pronoun_button.setEnabled(True)
        self.subtitle_edit_card.update_hint()

    def _apply_editor_suggestion(self, mark=None, option=None):
        draft = getattr(self, "_caption_draft", None)
        if not self._caption_owns_draft(draft) or getattr(self.subtitle_edit_input, '_preediting', False):
            return False
        if draft.target.resolve(self.project) is None or draft.target.read(self.project) is None:
            return False
        text = self.subtitle_edit_input.toPlainText()
        if text != draft.suggestion_text:
            self._schedule_caption_suggestions(delay=0)
            return False
        if mark is None:
            mark, option = self.caption_suggestion_text.selected
        if not 0 <= int(mark) < len(draft.suggestions):
            return False
        row = draft.suggestions[int(mark)]
        if row.kind == PRONOUN:
            if not 0 <= int(option or 0) < len(row.options): return False
            return self._replace_editor_pronoun(row.options[int(option or 0)].text,start=row.start)
        from ..recognition.asr_source_evidence import current_suggestion_option
        cue = draft.target.resolve(self.project)
        checked, number = row, int(option or 0)
        if cue is not None and self._caption_stored_view(draft, cue.text) is not None and text != cue.text:
            # 添加标点: the card text has marks the manuscript lacks; the evidence is kept against the manuscript.
            selected = row.options[number] if 0 <= number < len(row.options) else None
            source = None if selected is None else draft.stored_options.get(
                (row.start, row.end, row.original, row.kind, selected.text, selected.sources))
            if source is not None:
                checked, number = source
            else:
                from difflib import SequenceMatcher
                from ..subtitle_rules.review_suggestions import _map
                operations = SequenceMatcher(None, text, cue.text, autojunk=False).get_opcodes()
                checked = replace(row, start=_map(operations, row.start), end=_map(operations, row.end))
        if not current_suggestion_option(self.project,cue,checked,number):return False
        value = row.apply(text, int(option or 0))
        if value == text:
            return False
        return self._stage_caption_patch(row.start,row.end,row.options[int(option or 0)].text,
            kind=row.kind,options={row.original,*(o.text for o in row.options)})

    def _stage_caption_patch(self,start,end,replacement,*,kind='model',options=()):
        self._lock_caption_editor()
        draft=getattr(self,'_caption_draft',None)
        if not self._caption_owns_draft(draft):
            return False
        editor=self.subtitle_edit_input;text=editor.toPlainText()
        if text != draft.suggestion_text:
            # A cold first click must not synchronously build the project QC
            # view. Retire stale offsets; the command edits this draft now.
            draft.actions.clear(); draft.ignored.clear(); draft.suggestions = ()
            draft.suggestion_text = text
            self.caption_suggestion_text.update_rows(text, ())
        value=text[:start]+replacement+text[end:]
        if value==text:return False
        from ..subtitle_rules.machine_text_policy import machine_text_allowed
        if kind != 'pronoun' and not machine_text_allowed(text,value):return False
        self.caption_suggestion_text.stage_patch(start, end, replacement, value)
        delta=len(replacement)-(end-start)
        saved = getattr(self, '_caption_candidate_return', None)
        if saved and saved[0] is draft:
            def mapped_cursor(position):
                offset = py_position(text, position)
                if offset > start:
                    offset = offset + delta if offset >= end else start + len(replacement)
                return qt_position(value, offset)
            self._caption_candidate_return = (draft, mapped_cursor(saved[1]), mapped_cursor(saved[2]))
        def shifted(a,b):
            if a==b and a in {start,end}:return None
            if b<=start:return a,b
            if a>=end:return a+delta,b+delta
            return None
        remaining=[]
        for row in draft.suggestions:
            location=shifted(row.start,row.end)
            if location is not None and value[location[0]:location[1]]==row.original:
                remaining.append(replace(row,start=location[0],end=location[1]))
        actions=[]
        for action in draft.actions:
            location=shifted(action['start'],action['end'])
            if action['input_text']==text and location is not None and value[location[0]:location[1]]==action['expected']:
                actions.append(dict(action,start=location[0],end=location[1],input_text=value))
        actions.append(dict(start=start,end=start+len(replacement),expected=replacement,
            kind='model' if kind=='pronoun' else kind,options=tuple(sorted(set(options))),status='resolved',input_text=value))
        draft.actions=actions
        draft.suggestions=tuple(remaining);draft.suggestion_text=value
        draft.ignored=self._draft_patch_decisions(draft,value,only_ignored=True)
        cursor=editor.textCursor();cursor.setPosition(qt_position(text,start))
        cursor.setPosition(qt_position(text,end),QTextCursor.MoveMode.KeepAnchor)
        cursor.beginEditBlock()
        cursor.insertText(replacement)
        cursor.endEditBlock()
        editor.setTextCursor(cursor)
        return True

    @staticmethod
    def _draft_patch_decisions(draft,text,*,only_ignored=False):
        changes={}
        for action in draft.actions:
            if (action['input_text']!=text or text[action['start']:action['end']]!=action['expected']
                    or only_ignored and action['status']!='ignored'):
                continue
            key=patch_identity(draft.target.__dict__,action['start'],action['end'],action['expected'],action['kind'])
            changes[key]=dict(input_version=digest(text),status=action['status'],options=list(action['options']))
        return changes

    def _caption_stored_decisions(self, draft, value, stored, end_mark, cue):
        """Accepted and ignored suggestions of a 添加标点 card, moved from the card text onto the
        manuscript the next opening checks them against; one that cannot be placed there is dropped."""
        from ..subtitle_rules.punctuation_style import add_pause_punctuation, cue_end_mark, display_options
        view = add_pause_punctuation(stored, end_mark=cue_end_mark(cue) if end_mark is None else end_mark,
                                     **display_options(self.project))
        if view.text != value:
            return {}
        changes = {}
        texts = draft.stored_texts
        unchanged = stored == draft.target.read(self.project)
        for action in draft.actions:
            if action['input_text'] != value or value[action['start']:action['end']] != action['expected']:
                continue
            expected = texts.get(action['expected'], action['expected'])
            span = stored_span(view.index_map, action['start'], action['end'])
            if span is None or stored[span[0]:span[1]] != expected:
                # An ignored suggestion across a pause: the card span starts or ends on an added comma.
                source = next((row for key, (row, _n) in draft.stored_options.items()
                               if key[:4] == (action['start'], action['end'], action['expected'], action['kind'])), None)
                if source is None or not unchanged or action['status'] != 'ignored':
                    continue
                span, expected = (source.start, source.end), source.original
            key = patch_identity(draft.target.__dict__, span[0], span[1], expected, action['kind'])
            changes[key] = dict(input_version=digest(stored), status=action['status'],
                                options=sorted({texts.get(text, text) for text in action['options']}))
        return changes

    def _ignore_editor_suggestion(self):
        self._lock_caption_editor()
        draft = getattr(self, "_caption_draft", None)
        if draft is None:
            return
        mark, _ = self.caption_suggestion_text.selected
        if 0 <= mark < len(draft.suggestions):
            row = draft.suggestions[mark]
            self.caption_suggestion_text.stage_ignore()
            draft.actions.append(dict(start=row.start,end=row.end,expected=row.original,kind=row.kind,
                options=tuple(o.text for o in row.options),status='ignored',input_text=draft.suggestion_text))
            draft.ignored=self._draft_patch_decisions(draft,draft.suggestion_text,only_ignored=True)
            self._refresh_editor_suggestions()

    def _caption_pronoun_target(self):
        """Resolve in the current document, keeping a live cursor across edits."""
        draft=getattr(self,'_caption_draft',None);editor=self.subtitle_edit_input
        if not self._caption_owns_draft(draft) or getattr(editor,'_preediting',False):return None
        cue = draft.target.resolve(self.project)
        if cue is None or cue.speaker_id != draft.target.track_id or draft.target.read(self.project) is None:return None
        text=editor.toPlainText();cursor=editor.textCursor()
        saved = getattr(draft, 'pronoun_cursor', None)
        previous = (py_position(text, saved.selectionStart()) if saved is not None
                    and saved.hasSelection() and saved.selectedText() in '他她它' else None)
        at = edit_pronoun_target(text, py_position(text,cursor.position()),
                                 py_position(text,cursor.anchor()), previous)
        if at is not None:
            self._remember_pronoun_target(at)
        return at

    def _remember_pronoun_target(self, at):
        draft = getattr(self, '_caption_draft', None)
        if not self._caption_owns_draft(draft):
            return
        text = self.subtitle_edit_input.toPlainText()
        cursor = QTextCursor(self.subtitle_edit_input.document())
        cursor.setPosition(qt_position(text, at))
        cursor.setPosition(qt_position(text, at+1), QTextCursor.MoveMode.KeepAnchor)
        draft.pronoun_cursor = cursor
        self.subtitle_edit_card._pronoun_highlight = cursor
        self.subtitle_edit_card._paint_marks()

    def _caption_body_cursor_changed(self):
        editor = self.subtitle_edit_input
        if (getattr(self, '_caption_patching', False) or not editor.hasFocus()
                or getattr(self, '_caption_editor_opening', False)
                or not self._caption_owns_draft(getattr(self, '_caption_draft', None))):
            return
        text = editor.toPlainText(); cursor = editor.textCursor()
        a,b = sorted((py_position(text,cursor.anchor()),py_position(text,cursor.position())))
        positions = pronoun_positions(text)
        at = a if a in positions and (a == b or b == a+1) else a-1 if a == b and a-1 in positions else None
        if at is not None:
            self._remember_pronoun_target(at)

    def _cycle_editor_pronoun(self, event=None):
        at = self._caption_pronoun_target()
        if at is None:
            return False
        text = self.subtitle_edit_input.toPlainText()
        return self._replace_editor_pronoun('他她它'[('他她它'.index(text[at])+1)%3], start=at, event=event)

    def _show_editor_pronouns(self, checked=False):
        self._remember_candidate_return()
        at=self._caption_pronoun_target()
        if at is None:
            return False
        # Opening this local selector must not force a cold project-wide QC
        # scan on the GUI thread. The owned timer can deliver other proposals.
        from ..subtitle_rules.review_suggestions import ReviewSuggestion,SuggestionOption
        draft=self._caption_draft;text=self.subtitle_edit_input.toPlainText()
        pending=tuple(r for r in draft.suggestions if r.kind!=PRONOUN) if draft.suggestion_text==text else ()
        utility=tuple(ReviewSuggestion(i,i+1,text[i],tuple(SuggestionOption(v) for v in '他她它'),PRONOUN)
                      for i in pronoun_positions(text))
        draft.suggestions=tuple(sorted((*pending,*utility),key=lambda r:(r.start,r.end)))
        draft.suggestion_text=text
        self.caption_suggestion_text.update_rows(text,draft.suggestions)
        for mark,row in enumerate(draft.suggestions):
            if row.kind==PRONOUN and row.start==at:
                self.caption_suggestion_text.selected=(mark,'他她它'.index(row.original))
                self.caption_suggestion_text.focus_current()
                return True
        return False

    def _replace_editor_pronoun(self, value, *, start=None, event=None):
        draft = getattr(self, '_caption_draft', None)
        editor = self.subtitle_edit_input
        if value not in ('他','她','它') or not self._caption_owns_draft(draft) or getattr(editor, '_preediting', False):
            return False
        text=editor.toPlainText()
        at=self._caption_pronoun_target() if start is None else start
        if at is None or at not in pronoun_positions(text):return False
        if text[at]==value:return True  # consumed, without a document/undo mutation
        self._lock_caption_editor()
        original_cursor = editor.textCursor()
        saved_cursor = (original_cursor.anchor(), original_cursor.position())
        item = editor._begin_input('pronoun', event)
        self._caption_patching = True
        try:
            changed=self._stage_caption_patch(at,at+1,value,kind='pronoun',options=('他','她','它'))
            # No forced selection or focus transfer: the target has its own
            # live cursor and an ExtraSelection, separate from text input.
            cursor = editor.textCursor()
            cursor.setPosition(saved_cursor[0])
            cursor.setPosition(saved_cursor[1], QTextCursor.MoveMode.KeepAnchor)
            editor.setTextCursor(cursor)
            self._remember_pronoun_target(at)
        finally:
            editor._input_active = None
            self._caption_patching = False
        self._refresh_editor_suggestions()
        view = self.caption_suggestion_text
        for mark, row in enumerate(draft.suggestions):
            if row.kind == PRONOUN and row.start == at:
                view.selected = (mark, '他她它'.index(value))
                break
        self._flush_caption_editor_preview()
        item['expected_text'] = editor.toPlainText()
        editor.viewport().update()
        return changed

    def _remember_candidate_return(self):
        view = self.caption_suggestion_text
        if not view.candidate_mode:
            cursor = self.subtitle_edit_input.textCursor()
            self._caption_candidate_return = (getattr(self, '_caption_draft', None), cursor.anchor(), cursor.position())

    def _caption_candidate_row(self):
        draft = getattr(self, '_caption_draft', None)
        view = self.caption_suggestion_text
        if not self._caption_owns_draft(draft) or view.dismissed:
            return None
        cue = draft.target.resolve(self.project)
        if cue is None or cue.speaker_id != draft.target.track_id or draft.target.read(self.project) is None:
            return None
        text = self.subtitle_edit_input.toPlainText()
        mark, option = view.selected
        if text != draft.suggestion_text or not 0 <= mark < len(draft.suggestions):
            return None
        row = draft.suggestions[mark]
        if not 0 <= option < len(row.options) or text[row.start:row.end] != row.original:
            return None
        target = getattr(draft, 'pronoun_cursor', None)
        if (view.candidate_mode or row.kind == PRONOUN and target is not None
                and target.hasSelection() and target.selectionStart() == qt_position(text,row.start)):
            return row
        cursor = self.subtitle_edit_input.textCursor()
        a, b = sorted((py_position(text, cursor.anchor()), py_position(text, cursor.position())))
        if (a, b) != (row.start, row.end) and not (a == b and row.start <= a <= row.end):
            return None
        return row

    def _return_from_caption_candidates(self):
        view = self.caption_suggestion_text
        view.dismissed = True
        view.candidate_mode = False
        view.hide()
        editor = self.subtitle_edit_input
        saved = getattr(self, '_caption_candidate_return', None)
        if saved and saved[0] is getattr(self, '_caption_draft', None):
            cursor = editor.textCursor()
            limit = editor.document().characterCount() - 1
            cursor.setPosition(min(saved[1], limit))
            cursor.setPosition(min(saved[2], limit), QTextCursor.MoveMode.KeepAnchor)
            editor.setTextCursor(cursor)
        QApplication.setActiveWindow(self.subtitle_edit_dock)
        editor.setFocus(Qt.FocusReason.ShortcutFocusReason)
        self.subtitle_edit_card.place_bubble()
        self.subtitle_edit_card.update_hint()
        return True

    def _caption_find_shortcut(self, event):
        """The page's find keys (Ctrl+F, Ctrl+H unless rebound) pressed in the editor."""
        if not event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            return False
        pressed = QKeySequence(event.keyCombination())
        values = getattr(self, '_shortcut_values', None) or {}
        for name, default in (('find', 'Ctrl+F'), ('find_replace', 'Ctrl+H')):
            sequence = values.get(name, default)
            if sequence and QKeySequence(sequence) == pressed:
                return True
        return False

    def _find_replace_from_caption_editor(self):
        """2026-11-19 (user): text chosen in the E editor goes straight into
        批量替换's search, with the cursor waiting in 替换为. The draft is
        confirmed first, so the replace sees it and nothing typed is lost; a
        draft that cannot be confirmed keeps the editor open instead."""
        cursor = self.subtitle_edit_input.textCursor()
        chosen = cursor.selectedText() if cursor.hasSelection() else ''
        # A selection over a line break keeps its first line (the search is one line).
        chosen = chosen.replace(' ', ' ').split(' ')[0]
        if not self._caption_trigger_commit('find_replace'):
            return False
        # Move focus to the find panel after the caption key event returns.
        QTimer.singleShot(0, lambda: self._open_find_replace_with(chosen))
        return True

    def _caption_editor_key(self, event, *, text_focus=False):
        if (not getattr(self, '_caption_following', False)
                or not self.subtitle_edit_dock.isVisible()):
            return False
        editor = self.subtitle_edit_input
        mods = event.modifiers()
        shifted = mods == Qt.KeyboardModifier.ShiftModifier
        key = event.key()
        if key == Qt.Key.Key_S and mods == Qt.KeyboardModifier.ControlModifier:
            self.save()
            return True
        if self._caption_find_shortcut(event):
            self._caption_consumed_commit_key = key
            if not event.isAutoRepeat():
                self._find_replace_from_caption_editor()
            return True
        # While composing text, Shift+R observes the same IME guard as Enter.
        # Let the IME finish its candidate first, exactly like Enter.
        ime_key = Qt.Key.Key_Return if shifted and key in {Qt.Key.Key_R, Qt.Key.Key_E} else key
        if editor.consume_ime_exit_key(ime_key):
            self._studio_ime_composing = False
            return True
        plain_c = (key == Qt.Key.Key_C and mods in {
            Qt.KeyboardModifier.NoModifier, Qt.KeyboardModifier.ShiftModifier})
        composing = getattr(editor, '_preediting', False) or getattr(editor, '_ime_commit_key_pending', False)
        if plain_c:
            if composing:
                return not text_focus
            # 2026-11-10 (user): Shift+C always cuts at the caret, like the
            # other Shift letter keys of this editor; plain c cuts only in C mode.
            if shifted or self.subtitle_edit_card.split_mode.isChecked():
                self._caption_consumed_commit_key = key
                if not event.isAutoRepeat():
                    self._split_caption_at_cursor()
                return True
            if not text_focus:
                QApplication.setActiveWindow(self.subtitle_edit_dock)
                editor.setFocus(Qt.FocusReason.ShortcutFocusReason)
                editor.insertPlainText(event.text() or ('C' if shifted else 'c'))
                return True
        if shifted and key in {Qt.Key.Key_F, Qt.Key.Key_A, Qt.Key.Key_D, Qt.Key.Key_E, Qt.Key.Key_S}:
            if composing:
                # A reserved Shift+F never becomes a literal F in the draft;
                # leave the composition and its committed text untouched.
                return key == Qt.Key.Key_F or not text_focus
            view = self.caption_suggestion_text
            row = self._caption_candidate_row()
            if key == Qt.Key.Key_F:
                if not event.isAutoRepeat():
                    self._cycle_editor_pronoun(event)
                return True
            if key == Qt.Key.Key_E:
                self._caption_consumed_commit_key = key
                if not event.isAutoRepeat():
                    self._caption_trigger_commit('shift_e')
                return True
            if key == Qt.Key.Key_S:
                if not event.isAutoRepeat():
                    self._remember_candidate_return()
                    self._return_from_caption_candidates()
                return True
            if row is None:
                # A stale floating selector must never leak E to a default
                # button; ordinary text retains uppercase A/D/E input.
                return view.owns_focus()
            if event.isAutoRepeat():
                return True
            self._remember_candidate_return()
            view.cycle(1 if key == Qt.Key.Key_D else -1)
            return True
        if getattr(editor, '_preediting', False):
            return False
        if (getattr(self, '_caption_split_session', None) is not None
                and mods in {Qt.KeyboardModifier.ControlModifier,
                             Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier}
                and key in {Qt.Key.Key_Z, Qt.Key.Key_Y}):
            redo = key == Qt.Key.Key_Y or bool(mods & Qt.KeyboardModifier.ShiftModifier)
            available = editor.document().isRedoAvailable() if redo else editor.document().isUndoAvailable()
            if text_focus and available:
                (editor.redo if redo else editor.undo)()
            else:
                self._undo_caption_split(redo=redo)
            return True
        suggestions = self.caption_suggestion_text
        candidate_focus = suggestions.owns_focus()
        if shifted and key == Qt.Key.Key_R:
            self._caption_consumed_commit_key = key
            self._caption_trigger_commit('shift_r')
            return True
        if getattr(self, '_caption_draft', None) is None:
            if key in {Qt.Key.Key_Return, Qt.Key.Key_Enter} and not shifted:
                self._caption_consumed_commit_key = key
                self._end_caption_editor(keep_open=False)
                return True
            return False
        if shifted and key == Qt.Key.Key_W:
            if event.isAutoRepeat(): return True
            self._remember_candidate_return()
            if candidate_focus:
                suggestions.navigate(vertical=-1)
            else:
                suggestions.select_first()
            return True
        if key in {Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Escape}:
            if text_focus and key != Qt.Key.Key_Escape and mods & Qt.KeyboardModifier.ShiftModifier:
                return False
            self._caption_consumed_commit_key = key
            if key == Qt.Key.Key_Escape:
                self._cancel_canvas_inline_edit()
            else:
                self._caption_trigger_commit('keypad_enter' if key == Qt.Key.Key_Enter else 'enter')
            return True
        return False

    def _flush_caption_editor_preview(self):
        draft = getattr(self, "_caption_draft", None)
        if not self._caption_owns_draft(draft):
            return
        self._live_edit_text_overrides[draft.target.render_id] = self.subtitle_edit_input.toPlainText()
        self._caption_transform_preview_serial = getattr(self, '_caption_transform_preview_serial', 0) + 1
        # The current scene already knows the bounded visible cue set, fonts
        # and immutable revision. Its prepare() applies draft text locally.
        if self._present_caption_scene():
            return
        self._refresh_ass_preview()

    def _finish_caption_draft(self):
        if getattr(self, '_caption_following', False):
            self._clear_caption_binding(terminal_state='applied')
            return
        draft = getattr(self, "_caption_draft", None)
        if draft:
            draft.state = 'applied'
        self._edit_preview_timer.stop()
        self._draft_recovery.discard()
        if draft:
            self._live_edit_text_overrides.pop(draft.target.render_id, None)
        self._caption_draft = None
        self._canvas_editor = None
        self._review_edit_lock = None
        self._reset_caption_input_method()
        self.position_overlay._inline_editing = False
        self._set_subtitle_editor_visible(False)
        self.subtitle_edit_input.clear()
        self.timeline.setFocus(Qt.FocusReason.OtherFocusReason)

    def _commit_caption_for_manual_save(self):
        """Apply memory once; retain the same target until disk save resolves."""
        draft = getattr(self, '_caption_draft', None)
        if draft is None:
            return None
        text = self.subtitle_edit_input.toPlainText()
        if (self._caption_owns_draft(draft) and text == getattr(draft, 'opening_text', draft.before)
                and not getattr(self.subtitle_edit_input, '_preediting', False)
                and getattr(self, '_caption_split_session', None) is None):
            from ..projects.studio_runtime_state import state_for
            cue = draft.target.resolve(self.project)
            if (cue is None or cue.speaker_id in self.timeline.locked_speakers
                    or state_for(self.project).entity_epochs.get(cue.id, 0) != draft.entity_epoch):
                # Nobody typed here and its caption is gone, locked or another one now: nothing to hand in.
                self._caption_edit_locked = False
                self._follow_caption_editor(int(self.timeline.playhead_ms), force=True)
                return None
        position = self.subtitle_edit_input.textCursor().position()
        if not self._submit_caption_draft():
            return False
        if not self._bind_caption_editor(draft.target, edit_session_id=draft.edit_session_id):
            return False
        cursor = self.subtitle_edit_input.textCursor()
        cursor.setPosition(min(position, self.subtitle_edit_input.document().characterCount()-1))
        self.subtitle_edit_input.setTextCursor(cursor)
        self._caption_edit_locked = False
        return (self.project, self._caption_draft.target, self.session.generation, self._caption_draft)

    def _finish_caption_manual_save(self, token, *, error=None):
        if (not token or self.project is not token[0] or self.session.generation != token[2]
                or getattr(self, '_caption_draft', None) is not token[3]
                or not getattr(self, '_caption_following', False)):
            return
        if error is not None:
            self._caption_disk_pending = token[1]
            self.subtitle_edit_card.set_error('工程尚未写入磁盘，修改和编辑对象已保留，可重试保存。',str(error))
            from ..diagnostics.event_log import emit, exception_info
            emit('caption.persistence', **self._caption_edit_context(token[3]), result='failed',
                 stage='persist', reason_code='disk_write_failed', exception=exception_info(error))
            return
        from ..diagnostics.event_log import emit
        emit('caption.persistence', **self._caption_edit_context(token[3]), result='completed', stage='persist')
        self._caption_disk_pending = None
        # Completion acknowledges this committed version. The user may have
        # typed a new draft or moved focus while the writer was running.

    def _reset_caption_input_method(self):
        editor = self.subtitle_edit_input
        if getattr(editor, '_preediting', False) and editor.hasFocus():
            method = QApplication.inputMethod()
            if method is not None:
                method.reset()
        editor._preediting = False
        editor._ime_commit_key_pending = False
        editor._ime_commit_token = None
        self._studio_ime_composing = False

    def _submit_caption_draft(self):
        if getattr(self, '_caption_submitting', False):
            return False
        self._caption_submitting = True
        started=perf_counter()
        from ..diagnostics.event_log import operation, emit, exception_info
        from ..diagnostics.studio_events import revision
        draft=getattr(self,'_caption_draft',None)
        before_revision=revision(self.project)
        context=self._caption_edit_context(draft, self.subtitle_edit_input.toPlainText()) if draft else {}
        context.update(revision_before=before_revision,source='caption_editor')
        if draft:
            value=self.subtitle_edit_input.toPlainText()
            context['text_summary']=dict(before_length=len(draft.before),draft_length=len(value),
                before_digest=digest(draft.before),draft_digest=digest(value))
        try:
            with operation('cue.editor_commit',**context):
                result=self._submit_caption_draft_impl()
                emit('caption.edit_result',result='applied' if result else 'retained',
                    edit_session_id=draft.edit_session_id if draft else None,
                    revision_before=before_revision,revision_after=revision(self.project),
                    duration_ms=(perf_counter()-started)*1000,
                    text_digest=digest(self.subtitle_edit_input.toPlainText()) if not result else None,
                    stage='memory_applied' if result else 'draft_retained')
                return result
        except Exception as exc:
            emit('caption.edit_failed',level='ERROR',result='failed',**context,
                revision_after=revision(self.project),duration_ms=(perf_counter()-started)*1000,
                exception=exception_info(exc),stage='edit_command')
            self._caption_editor_failed(f'字幕未提交：{exc}')
            return False
        finally:
            self._caption_submitting = False

    def _caption_editor_failed(self, message, *, reason_code=None):
        self._lock_caption_editor()
        summary = '本次修改未提交，输入内容已保留。可直接重试，或取消。'
        if '输入法候选' in message:
            summary = '请先确认输入法候选；当前输入已保留。'
            reason_code = reason_code or 'ime_unconfirmed'
        if reason_code:
            summary = message
        draft = getattr(self, '_caption_draft', None)
        details = str(message)
        if draft:
            draft.state = 'rejected'
            from ..diagnostics.event_log import emit
            context = self._caption_edit_context(draft, self.subtitle_edit_input.toPlainText())
            context.update(reason_code=reason_code or 'edit_command_failed', stage='validate')
            emit('caption.edit_rejected', **context, result='retained', level='WARN')
            details += '\n' + json.dumps(context, ensure_ascii=False, indent=2)
        self.save_state.setText(summary)
        self.subtitle_edit_card.set_error(summary, details)
        self.subtitle_edit_card.reload_current_button.setVisible(reason_code == 'text_conflict')
        if reason_code == 'text_conflict' and draft:
            current=draft.target.read(self.project)
            self.subtitle_edit_card.reference.setText('当前文本（只读）：'+str(current or ''))
            self.subtitle_edit_card.reference.show()
        self.subtitle_edit_card.updateGeometry()

    def _submit_caption_draft_impl(self):
        draft = getattr(self, "_caption_draft", None)
        if draft is None:
            return False
        if getattr(self.subtitle_edit_input,'_preediting',False):
            method=QApplication.inputMethod()
            if method is not None:method.commit()
            if getattr(self.subtitle_edit_input,'_preediting',False):
                self._caption_editor_failed('输入法候选尚未确认，请先确认候选再提交')
                return False
        value = self.subtitle_edit_input.toPlainText()
        def reject(code, message):
            self._caption_editor_failed(message, reason_code=code)
            return False
        if not self._caption_owns_draft(draft):
            return reject('session_changed', '工程会话已切换，输入已保留；可复制草稿到当前工程。')
        cue = draft.target.resolve(self.project)
        if cue is None:
            return reject('target_deleted', '这条字幕已删除或被合并，输入已保留；可复制草稿。')
        from ..projects.studio_runtime_state import state_for
        if state_for(self.project).entity_epochs.get(cue.id, 0) != draft.entity_epoch:
            return reject('entity_restructured', '这条字幕已拆分、合并或重新建立，输入已保留；可复制草稿。')
        current = draft.target.read(self.project)
        if current is None:
            return reject('translation_language_changed', '译文目标语言已变化，输入已保留；可复制草稿。')
        if draft.target.layer == 'translation':
            from ..subtitle_rules.subtitle_translation import clean_translation
            value = clean_translation(value)
        if (cue.speaker_id in self.timeline.locked_speakers or draft.target.layer == 'translation'
                and 'translation' in self.timeline.locked_speakers):
            return reject('track_locked', '当前字幕轨道已锁定，输入已保留；解锁后可直接重试。')
        from .studio_text_tools import caption_locked
        if caption_locked(self.project, cue, self.timeline):
            return reject('caption_locked', '字幕已锁定，请先解锁')
        stored, end_mark = value, None
        from ..subtitle_rules.punctuation_style import add_mode_editing, editor_value
        if draft.target.layer == 'original' and add_mode_editing(self.project):
            # The editor showed the 添加标点 text; the manuscript keeps its pause spaces.
            stored, end_mark = ((current, None) if value == getattr(draft, 'opening_text', None)
                                else editor_value(self.project, cue, value))
        if current != draft.before and current != stored:
            return reject('text_conflict', '同一文本已有其他修改，草稿已保留；请比较当前文本后再保存。')
        changes = self._draft_patch_decisions(draft,value)
        if stored != value and changes:
            changes = self._caption_stored_decisions(draft, value, stored, end_mark, cue)
        if getattr(self, '_caption_split_session', None) is not None:
            if changes:
                from .caption_split_editor import SplitStep
                self._caption_split_session.stage(SplitStep(
                    IssueDecisionsCommand(self.project, changes), draft.target, value,
                    self.subtitle_edit_input.textCursor().position()))
            return self._finish_split_session()
        changed = value != getattr(draft,"opening_text",current) and (current == draft.before or current != stored)
        if not changed and not changes:
            self._finish_caption_draft()
            self._refresh_ass_preview()
            return True
        cue_id = draft.target.cue_id
        applied = True
        label = "编辑译文" if draft.target.layer == "translation" else "编辑原文"

        def write():
            if draft.target.layer == "translation":
                return self.cue_controller.set_translation(cue_id, value, target=draft.target.language)
            return self.cue_controller.set_text(cue_id, stored, command_text=label,
                                                **({} if end_mark is None else {'end_mark': end_mark}))
        from ..timeline.studio_commands import seal_undo_merge
        seal_undo_merge(self.undo_stack)                    # each visit to the editor is an entry of its own
        if changes:
            from .rehearsal import one_step
            with one_step(self.undo_stack, self.project, label) as step:
                applied = write() if changed else True
                if applied:
                    step.push(IssueDecisionsCommand(step.project, changes,
                                                    lambda: self._caption_issue_decisions_changed(cue_id)))
        elif changed:
            applied = write()
        seal_undo_merge(self.undo_stack)
        if not applied or draft.target.read(self.project) != stored:
            self._caption_editor_failed('字幕写入未成功，草稿已保留')
            return False
        self._finish_caption_draft()
        invalidate(self.project)
        self._refresh_ass_preview()
        return True

    def _caption_issue_decisions_changed(self, cue_id):
        self.cue_model.refresh_cues((cue_id,), (4,), recheck_filter=True)
        self._refresh_cue_list_summary()
        self._schedule_autosave()
        if self._review_mode:
            self._refresh_review_summary_strip()

    def _commit_target_text_patch(self,target,start,end,replacement,*,kind='model',options=(),label='采用局部建议'):
        if getattr(self,'_caption_draft',None) is not None or not self.project:
            return False
        text=target.read(self.project)
        if text is None or target.track_id in self.timeline.locked_speakers:
            return False
        value=text[:start]+replacement+text[end:]
        if value==text:return False
        from .rehearsal import one_step
        with one_step(self.undo_stack,self.project,label) as step:
            if target.layer=='translation':
                changed=self.cue_controller.set_translation(target.cue_id,value,target=target.language)
            else:
                changed=self.cue_controller.set_text(target.cue_id,value,command_text=label)
            if changed and target.read(step.project)==value:
                key=patch_identity(target.__dict__,start,start+len(replacement),replacement,
                                   'model' if kind=='pronoun' else kind)
                step.push(IssueDecisionsCommand(step.project,{key:dict(status='resolved',
                    input_version=digest(value),options=sorted(set(options)))},
                    lambda:self._caption_issue_decisions_changed(target.cue_id)))
        return changed
