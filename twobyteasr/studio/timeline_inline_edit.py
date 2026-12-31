"""Timeline inline text editor: open, commit, split and cancel.

Part of ``WaveformTimeline`` (see ``studio_timeline.py``).
"""

from __future__ import annotations

from PySide6.QtCore import QEvent, Qt, Signal
from PySide6.QtGui import QKeyEvent, QTextOption
from PySide6.QtWidgets import QApplication, QPlainTextEdit
from ..projects.studio_project import StudioCue
from ..i18n import tr
from ..projects.document_read import read_value


class _TimelineInlineEdit(QPlainTextEdit):
    commit_requested = Signal(int)
    cancel_requested = Signal()
    # Ctrl+Enter: split the caption at the text cursor (2026-10-22, MFA plan step 4).
    split_requested = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._finished = False
        self._composing = False
        self.setWordWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        self.setTabChangesFocus(False)

    # Keep the small compatibility surface used by existing Studio tests and
    # integrations while the editor itself is now multiline and readable.
    def setText(self, value: str) -> None:
        self.setPlainText(str(value))

    def text(self) -> str:
        return self.toPlainText()

    def event(self, event) -> bool:
        if event.type() == QEvent.Type.ShortcutOverride:
            event.accept()
            return True
        # QWidget consumes Tab for focus traversal before keyPressEvent.
        if event.type() == QEvent.Type.KeyPress and event.key() in {
            Qt.Key.Key_Tab,
            Qt.Key.Key_Backtab,
        }:
            if self._composing:
                event.accept()
                return True
            self._finished = True
            backwards = (
                event.key() == Qt.Key.Key_Backtab
                or bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
            )
            self.commit_requested.emit(-1 if backwards else 1)
            event.accept()
            return True
        return super().event(event)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if self._composing:
                event.accept()
                return
            if event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
                return super().keyPressEvent(event)
            self._finished = True
            if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
                from ..caption_style.text_marks import python_offset
                self.split_requested.emit(python_offset(self.toPlainText(), self.textCursor().position()))
            else:
                self.commit_requested.emit(0)
            event.accept()
            return
        if event.key() == Qt.Key.Key_Escape and not self._composing:
            self._finished = True
            self.cancel_requested.emit()
            event.accept()
            return
        super().keyPressEvent(event)

    def inputMethodEvent(self, event) -> None:
        self._composing = bool(event.preeditString())
        super().inputMethodEvent(event)

    def focusOutEvent(self, event) -> None:
        if event.reason() == Qt.FocusReason.PopupFocusReason or self.property('workspaceChange'):
            return super().focusOutEvent(event)
        if self._composing:
            QApplication.inputMethod().commit()
        if not self._finished:
            self._finished = True
            self.commit_requested.emit(0)
        super().focusOutEvent(event)


class TimelineInlineEditMixin:
    def _open_inline_editor(self, cue: StudioCue, translation: bool, text: str) -> None:
        if cue.speaker_id in self.locked_speakers or translation and 'translation' in self.locked_speakers:
            self._cancel_inline_edit()
            self.edit_blocked.emit(tr('轨道已锁定，请先解锁'))
            return
        from ..subtitle_rules.punctuation_style import add_mode_editing, editor_text
        if self.project and not add_mode_editing(self.project): text=self._caption_display_text(cue,text,translation)
        elif self.project and not translation: text=editor_text(self.project,cue)  # with the automatic 、。
        self._inline_opening_text=text
        self.set_subtitle_layer("translation" if translation else "original")
        if self._inline_editor is not None:
            self._cancel_inline_edit()
        speaker_rects, translation_rect, _waveform = self._track_layout()
        track = translation_rect if translation else speaker_rects.get(cue.speaker_id)
        if not track:
            return
        if not translation:
            track = self._cue_band(cue, track)
        left = max(self.TRACK_HEADER_WIDTH + 2, self._time_to_x(cue.start_ms))
        right = min(self._content_right() - 2, self._time_to_x(cue.end_ms))
        # Keep the editor inside the visible cue block so wrapped text uses the
        # same geometry as the painted cue.
        width = max(24, round(right - left))
        left = min(left, self._content_right() - width - 2)
        editor = _TimelineInlineEdit(self)
        editor.setObjectName("timelineInlineEditor")
        editor.setPlainText(text)
        editor.setToolTip(tr("Enter 提交 · Shift+Enter 换行 · Esc 取消 · Tab 下一条"))
        editor.selectAll()
        row_height = max(24, round(track.height()))
        font = self._timeline_text_font(row_height, width)
        # Editing should be at least as legible as the painted cue.
        font.setPointSize(min(20, font.pointSize() + 1))
        editor.setFont(font)
        editor.setGeometry(round(left), round(track.top() + 4), width, max(32, row_height - 8))
        palette = self._timeline_palette()
        editor.setStyleSheet(
            f"QPlainTextEdit#timelineInlineEditor {{ background: {palette.inline_editor_bg}; "
            f"border: 2px solid {palette.inline_editor_border}; "
            f"border-radius: 5px; padding: 4px 8px; color: {palette.inline_editor_text}; }}"
        )
        editor.commit_requested.connect(
            lambda direction: self._commit_inline_edit(direction)
        )
        editor.split_requested.connect(self._split_inline_at)
        editor.cancel_requested.connect(self._cancel_inline_edit)
        self._inline_target = (cue.id, translation)
        from ..subtitle_rules.subtitle_translation import container_target, mark_manual_intent
        self._inline_binding = (self.project, container_target(self.project))
        if translation:
            project = self.project
            marked = []
            def changed():
                if not marked:
                    marked.append(True)
                    mark_manual_intent(project, cue.id)
            editor.textChanged.connect(changed)
        self._inline_editor = editor
        editor.show()
        editor.raise_()
        editor.setFocus(Qt.FocusReason.MouseFocusReason)

    def _commit_inline_edit(self, navigate: int = 0) -> None:
        if self._inline_editor is None or self._inline_target is None:
            return
        cue_id, translation = self._inline_target
        if getattr(self._inline_editor,'_composing',False):
            method=QApplication.inputMethod()
            if method is not None:method.commit()
            if getattr(self._inline_editor,'_composing',False):
                self._inline_editor._finished=False
                self.edit_blocked.emit(tr('输入法候选尚未确认，请先确认候选再提交'))
                return
        from ..subtitle_rules.subtitle_translation import container_target
        if (self._inline_binding is None or self.project is not self._inline_binding[0]
                or (translation and container_target(self.project) != self._inline_binding[1])):
            self._cancel_inline_edit()
            self.edit_blocked.emit(tr("工程或译文语言已切换，请重新选择字幕后编辑"))
            return
        text = self._inline_editor.toPlainText()
        if text == getattr(self,'_inline_opening_text',None):
            self._cancel_inline_edit()
            if navigate: self._open_adjacent_inline_editor(cue_id,translation,navigate)
            return
        self._inline_editor._finished=True  # signal handlers can move focus while applying
        expected=self._inline_stored_text(cue_id,translation,text)
        self.text_edit_committed.emit(cue_id, translation, text)
        cue=next((c for c in self.project.cues if c.id==cue_id),None)
        if translation:
            from ..caption_style.bilingual_layout import translations_of
            current=translations_of(self.project.generation_metadata).get(cue_id,'')
        else:current=cue.text if cue is not None else None
        if current!=expected:
            if self._inline_editor is not None:self._inline_editor._finished=False
            self.edit_blocked.emit(tr('字幕未提交；输入内容已保留，可重试'))
            return
        self._cancel_inline_edit()
        if navigate:
            self._open_adjacent_inline_editor(cue_id, translation, navigate)

    def _inline_stored_text(self, cue_id, translation, text):
        """The manuscript a commit of ``text`` stores (添加标点 shows automatic marks the manuscript lacks)."""
        from ..subtitle_rules.punctuation_style import add_mode_editing, editor_value
        cue=next((c for c in self.project.cues if c.id==cue_id),None) if not translation else None
        if cue is None or not add_mode_editing(self.project):
            return text
        return editor_value(self.project,cue,text)[0]

    def _split_inline_at(self, position: int) -> None:
        """Ctrl+Enter: commit an edited text first, then ask to split at the cursor."""
        if self._inline_editor is None or self._inline_target is None:
            return
        cue_id, translation = self._inline_target
        if translation:
            self._commit_inline_edit()
            return
        editor = self._inline_editor
        point = editor.mapToGlobal(editor.cursorRect().bottomLeft())
        text = editor.toPlainText()
        opening = getattr(self, '_inline_opening_text', None)
        self._cancel_inline_edit()
        if translation:
            self.text_edit_committed.emit(cue_id, translation, text)
            return
        cue = next((item for item in self.project.cues if item.id == cue_id), None) if self.project else None
        from ..subtitle_rules.punctuation_style import add_mode_editing, cue_end_mark, editor_position
        shown = add_mode_editing(self.project)
        if cue is not None and text != (opening if shown else cue.text):
            self.text_edit_committed.emit(cue_id, False, text)
        cue = next((item for item in self.project.cues if item.id == cue_id), None) if self.project else None
        if shown and cue is not None:
            # The editor showed the 添加标点 text: the same place in the manuscript.
            position = editor_position(self.project, cue.text, cue_end_mark(cue), position)
        self.text_split_requested.emit(cue_id, int(position), point)

    def open_text_split_editor(self, cue_id: str) -> bool:
        """Open the inline editor with the cursor at the end, for "split at a text position"."""
        cue = next((item for item in self.project.cues if item.id == cue_id), None) if self.project else None
        if cue is None:
            return False
        self.selected_id = cue.id
        self._open_inline_editor(cue, False, cue.text)
        if self._inline_editor is None:
            return False
        cursor = self._inline_editor.textCursor()
        cursor.movePosition(cursor.MoveOperation.End)
        self._inline_editor.setTextCursor(cursor)
        return True

    def _open_adjacent_inline_editor(
        self, cue_id: str, translation: bool, direction: int
    ) -> None:
        if not self.project:
            return
        ordered = sorted(
            self.project.cues, key=lambda item: (item.start_ms, item.end_ms, item.id)
        )
        index = next((i for i, cue in enumerate(ordered) if cue.id == cue_id), -1)
        target_index = index + (-1 if direction < 0 else 1)
        if index < 0 or not 0 <= target_index < len(ordered):
            return
        cue = ordered[target_index]
        if translation:
            self.select_translation(cue.id)
        else:
            self.selected_id = cue.id
            self.explicit_subtitle_id = cue.id
            self.cue_selected.emit(cue.id)
        translations = read_value(self.project, 'generation_metadata', 'translations', {})
        text = (
            str(translations.get(cue.id, ""))
            if translation and isinstance(translations, dict)
            else cue.text
        )
        self._open_inline_editor(cue, translation, text)

    def _cancel_inline_edit(self) -> None:
        editor = self._inline_editor
        self._inline_editor = None
        self._inline_target = None
        if editor is not None:
            editor.hide()
            editor.deleteLater()
