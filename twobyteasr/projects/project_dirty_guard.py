"""Single save/discard/cancel gate for every project replacement path."""

from __future__ import annotations

from enum import Enum
from typing import Callable

class DirtyGuardChoice(str, Enum):
    SAVE = "save"
    DISCARD = "discard"
    CANCEL = "cancel"


ChoiceProvider = Callable[[str], DirtyGuardChoice]


def nested_navigation_pending(page) -> bool:
    """Prior permission to replace a project cannot discard a still-open nest."""
    state = vars(page)
    if any(not editor.finished for editor in state.get("_nested_editors", {}).values()):
        return True
    project = getattr(page, "project", None)
    if project is None or state.get("_nested_review_project") != id(project):
        return False
    if page.undo_stack.isClean():
        state.pop("_nested_review_project", None)
        return False
    return True


class ProjectDirtyGuard:
    def __init__(self, page) -> None:
        self.page = page

    def is_dirty(self) -> bool:
        if getattr(self.page, "project", None) is None:
            return False
        editor = vars(self.page).get('_list_inline_editor')
        if editor is not None and editor.has_pending_changes():
            return True
        draft = getattr(self.page, "_draft_recovery", None)
        if draft is not None and draft.snapshot() is not None:
            return True
        stack = getattr(self.page, "undo_stack", None)
        return bool(
            stack is None
            or not stack.isClean()
            or getattr(self.page, "_recovered_autosave_pending", False)
        )

    def _project_name(self) -> str:
        project = getattr(self.page, "project", None)
        name = str(getattr(getattr(project, "media", None), "display_name", "") or "")
        if not name:
            path = getattr(self.page, "project_path", None)
            name = getattr(path, "stem", "") or ""
        return str(name)

    def _discard_autosaves(self) -> None:
        """「不保存」: this project's recovery point goes too (2026-11-15).

        Opening a project now restores a newer autosave without asking, so an autosave left
        behind would bring back exactly the changes the user just threw away.
        """
        project = getattr(self.page, "project", None)
        if project is None:
            return
        trace = getattr(self.page, "_studio_trace", lambda *args, **kwargs: None)
        try:
            from .studio_project import session_autosave_path, discard_autosave, autosave_effective_mtime_ns
            from .project_read_cache import identity
            path = getattr(self.page, "project_path", None) or None
            session_id = vars(self.page).get('_autosave_session_id')
            candidates = ([session_autosave_path(project.project_id, path, session_id)]
                          if session_id else [])
            loaded = vars(project).get('_loaded_recovery_source')
            if loaded and getattr(self.page, '_recovered_autosave_pending', False):
                source, version, stamp = loaded
                if source.is_file() and identity(source) == version and autosave_effective_mtime_ns(source) == stamp:
                    candidates.append(source)
            for candidate in candidates:
                if candidate.is_file():
                    discard_autosave(candidate)
                    trace("AUTOSAVE_DISCARDED_WITH_CHANGES", autosave_path=str(candidate))
        except Exception as exc:  # noqa: BLE001 - leaving must never fail over a recovery point
            trace("AUTOSAVE_DISCARD_FAILED", error=f"{type(exc).__name__}: {exc}"[:200])

    def _prompt(self, action: str) -> DirtyGuardChoice:
        # 2026-11-15 (user): three candies instead of the Windows message box (draft B).
        from .save_changes_dialog import ask_save_changes
        answer = ask_save_changes(self.page, action, self._project_name())
        if answer == "save":
            return DirtyGuardChoice.SAVE
        if answer == "discard":
            return DirtyGuardChoice.DISCARD
        return DirtyGuardChoice.CANCEL

    def confirm(
        self,
        action: str,
        *,
        choice_provider: ChoiceProvider | None = None,
        on_saved: Callable | None = None,
    ) -> bool:
        paint = getattr(self.page, 'paint_card', None)
        if paint is not None:
            paint.finish_stroke()           # 2026-12-11 (M3): a stroke under the pen is part of what is asked about
        queue = getattr(self.page, '_persistence_queue', None)
        if queue is not None and queue.busy:
            if on_saved is not None:
                from .studio_save import queue_navigation_after_save
                queue_navigation_after_save(self.page, on_saved)
            return False
        # Commit every open nest before deciding whether the parent needs saving.
        for editor in tuple(vars(self.page).get("_nested_editors", {}).values()):
            if editor.finished:
                continue
            before = self.page.undo_stack.index()
            closed = editor.close()
            if self.page.undo_stack.index() != before:
                # If the user cancels the parent's dialog, this edit is on its
                # undo stack now and still needs a decision on the next skip.
                self.page._nested_review_project = id(self.page.project)
            if not closed:
                return False
        if not self.is_dirty():
            vars(self.page).pop("_nested_review_project", None)
            return True
        choice = (choice_provider or self._prompt)(str(action))
        if choice == DirtyGuardChoice.CANCEL:
            return False
        if choice == DirtyGuardChoice.DISCARD:
            active = getattr(getattr(self.page, '_persistence_queue', None), 'active', None)
            if (active is not None and active.kind == 'recovery'
                    and active.session_id == getattr(self.page, '_autosave_session_id', None)
                    and active.revision.project_id == self.page.project.project_id):
                active.discarded.set()
            deadline = getattr(self.page, '_autosave_deadline', None)
            if deadline is not None:
                deadline.mark_succeeded()
            editor = vars(self.page).get('_list_inline_editor')
            if editor is not None:
                editor.cancel()
            if getattr(self.page, "_canvas_editor", None) is not None:
                self.page._cancel_canvas_inline_edit()
            timer = getattr(self.page, "_autosave_timer", None)
            if timer is not None:
                timer.stop()
            self.page._discarded_recovery_stamp = (
                id(self.page.project), getattr(self.page, "_autosave_generation", None))
            self._discard_autosaves()
            vars(self.page).pop("_nested_review_project", None)
            return True
        save = getattr(self.page, "save", None)
        if not callable(save):
            return False
        if on_saved is not None:
            from .studio_save import queue_navigation_after_save
            queue_navigation_after_save(self.page, on_saved)
        save()
        queue = getattr(self.page, '_persistence_queue', None)
        if queue is not None and queue.busy:
            return False
        from .studio_save import cancel_navigation_after_save
        cancel_navigation_after_save(self.page)
        return not self.is_dirty()
