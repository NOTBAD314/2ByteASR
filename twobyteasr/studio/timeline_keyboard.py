"""Timeline keyboard handling and the rebindable select-all / delete keys.

Part of ``WaveformTimeline`` (see ``studio_timeline.py``).
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import QWidget
from ..i18n import tr


class TimelineKeyboardMixin:
    # The Studio page sets this from the registry's select_all after every
    # rebind (2026-10-17); a timeline used on its own keeps Ctrl+A.
    select_all_key = 'Ctrl+A'
    # Likewise from ``delete``: the key that closes a selected gap, named in its hints.
    delete_key = 'Delete'

    def _delete_key_text(self):
        from .shortcut_registry import display
        return display(self.delete_key) if self.delete_key else tr('未绑定')

    def _is_select_all_key(self, event: QKeyEvent) -> bool:
        from PySide6.QtGui import QKeySequence
        from .shortcut_registry import normalize
        key = normalize(self.select_all_key)
        pressed = QKeySequence(event.keyCombination()).toString(QKeySequence.SequenceFormat.PortableText)
        return bool(key) and normalize(pressed).casefold() == key.casefold()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        from .timeline_track_gain import finish
        if event.key() == Qt.Key_Escape and self.waveform_timing.cancel():
            event.accept()
            return
        if event.key() == Qt.Key_Escape and finish(self, cancel=True):
            event.accept(); return
        if event.key() == Qt.Key_Escape and self._range_release(cancel=True):
            event.accept()
            return
        if event.key() == Qt.Key_Alt and getattr(self, '_feedback_pointer', None) is not None:
            self._update_media_razor(self._feedback_pointer.toPoint(), Qt.AltModifier)
        if event.key() == Qt.Key_Control and self._drag and self._drag[1] != 'roll' and getattr(self, '_seam_candidate', None):
            self._flush_timing_preview()
            cue_id, mode, origin_x, _, _ = self._drag
            current = self._timing_preview.get(cue_id, self._drag_originals[cue_id])
            boundary = current.start_ms if mode == 'left' else current.end_ms
            # Rebase to the current pointer/edge; pressing Ctrl alone has no edit.
            x = getattr(self, '_last_timing_pointer_x', origin_x)
            self._begin_caption_roll(self._seam_candidate, x, boundary)
            event.accept()
            return
        if self._is_select_all_key(event):
            self.select_all_clips()
            event.accept()
            return
        if event.key() == Qt.Key.Key_Escape and self._razor_drag is not None:
            self.cancel_selection_gesture()  # cancel the pending cut
            event.accept()
            return
        if event.key() == Qt.Key.Key_Escape:
            self.selected_gap = None
            self.cancel_selection_gesture()
            if self._clip_drag:
                self._clip_drag = None
                self._clip_scroll_timer.stop()
                self.setToolTip("")
                self.unsetCursor()
                self._snap_target = None
                self.interaction_changed.emit(False)
                self.set_visible_window(self.visible_start_ms, self.visible_duration_ms)
            self.update()
        if event.key() == Qt.Key.Key_Alt and self._drag:
            self._snap_alt_held = True
            self._snap_bypass = True
            self._snap_target = None
            QWidget.update(self)
            event.accept()
            return
        if event.key() == Qt.Key.Key_Escape and self.cancel_timing_edit():
            event.accept()
            return
        super().keyPressEvent(event)

    def keyReleaseEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_Alt:
            self._snap_alt_held = False
            self._snap_bypass = False
            if getattr(self, '_feedback_pointer', None) is not None:
                self._update_media_razor(self._feedback_pointer.toPoint(), Qt.NoModifier)
            event.accept()
            return
        super().keyReleaseEvent(event)

    def hideEvent(self, event) -> None:
        # Navigation/export must not resume or seek into the next project.
        self.finish_scrub(commit=False)
        self._range_release(cancel=True)
        self._clear_media_razor()
        self.cancel_timing_edit()
        super().hideEvent(event)
