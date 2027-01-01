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


def _matching_names(page):
    """Note existing mirrors before asking. A new arrival is never part of the answer."""
    from .project_recovery_inspection import signature
    from .studio_project import recovery_points
    project = getattr(page, 'project', None)
    loaded = getattr(project, '_loaded_recovery_source', None)
    if not loaded or not getattr(page, '_recovered_autosave_pending', False):
        return ()
    source = loaded[0]
    peers = getattr(project, '_loaded_recovery_peers', None)
    if peers is not None:
        return tuple((other, files) for other, files in peers if signature(other) == files)
    # Older controllers only supplied a source receipt. Limit discovery
    # to the copies already present before the discard question.
    try:
        return tuple((other, signature(other)) for other in recovery_points(project.project_id, page.project_path)
                     if other.name == source.name and other != source and not other.is_symlink())
    except OSError:
        return ()


def _identical_copies(source, files, mirrors):
    """Explicit discard of one logical draft, including an unchanged exact duplicate.

    Never infer content equality from the session, generation, mtime or file name.
    A different checkpoint, overlay or independent fingerprint is kept.
    """
    from .project_recovery_inspection import recovery_files, signature
    from .studio_project import _recovery_digest
    for other, observed in mirrors:
        if (files[0][3:5] != observed[0][3:5] or files[1][3:5] != observed[1][3:5]
                or observed != signature(other)):
            continue
        try:
            hint = recovery_files(other)[2]
            if hint.exists():
                original = recovery_files(source)[2]
                if (hint.stat().st_size > 64 * 1024 or hint.is_symlink()
                        or hint.stat().st_size != original.stat().st_size
                        or hint.read_bytes() != original.read_bytes()):
                    continue
            if (_recovery_digest(source) == _recovery_digest(other)
                    and signature(source) == files and signature(other) == observed):
                yield other
        except OSError:
            continue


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

    def _discard_autosaves(self, mirrors=()) -> None:
        """「不保存」: this project's recovery point goes too (2026-11-15).

        Opening a project now restores a newer autosave without asking, so an autosave left
        behind would bring back exactly the changes the user just threw away.
        """
        project = getattr(self.page, "project", None)
        if project is None:
            return
        trace = getattr(self.page, "_studio_trace", lambda *args, **kwargs: None)
        from .unified_document import attached
        session = attached(project)
        if session is not None and session.lost:
            # 「不保存」 is the only way out when saving is refused. That is not a wish to lose the work.
            trace("AUTOSAVE_KEPT_WITHOUT_WORKER")
            return
        try:
            from .studio_project import (session_recovery_points, decline_autosave, discard_own_autosave,
                                         autosave_effective_mtime_ns)
            from .project_read_cache import identity
            path = getattr(self.page, "project_path", None) or None
            session_id = vars(self.page).get('_autosave_session_id')
            candidates = session_recovery_points(project.project_id, path, session_id) if session_id else []
            for candidate in candidates:
                if candidate.is_file() and discard_own_autosave(candidate):
                    trace("AUTOSAVE_DISCARDED_WITH_CHANGES", autosave_path=str(candidate))
            loaded = vars(project).get('_loaded_recovery_source')
            if loaded and getattr(self.page, '_recovered_autosave_pending', False):
                source, version, stamp = loaded
                from .project_recovery_inspection import signature
                files = vars(project).get('_loaded_recovery_signature')
                if (source.is_file() and identity(source) == version
                        and autosave_effective_mtime_ns(source) == stamp
                        and (files is None or signature(source) == files)):
                    observed = files or signature(source)
                    for other in _identical_copies(source, observed, mirrors):
                        decline_autosave(other)
                        trace("AUTOSAVE_DISCARDED_WITH_CHANGES", autosave_path=str(other))
                    if observed == signature(source):
                        decline_autosave(source)
                        trace("AUTOSAVE_DISCARDED_WITH_CHANGES", autosave_path=str(source))
        except Exception as exc:  # noqa: BLE001 - leaving must never fail over a recovery point
            trace("AUTOSAVE_DISCARD_FAILED", error=f"{type(exc).__name__}: {exc}"[:200])

    def _prompt(self, action: str) -> DirtyGuardChoice:
        # 2026-11-15 (user): three candies instead of the Windows message box (draft B).
        from .save_changes_dialog import ask_save_changes
        answer = ask_save_changes(self.page, action, self._project_name(),
                                  kept=bool(getattr(self.page, '_versions_enabled', False)))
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
        state = vars(self.page)
        if state.get('_discard_progress') is not None:
            return False
        approved = state.pop('_discard_resume', None)
        if approved is not None:
            token, mirrors = approved
            if token != self._token() or nested_navigation_pending(self.page):
                return False
            return self._finish_discard(token, mirrors, None, approved=True)
        paint = getattr(self.page, 'paint_card', None)
        if paint is not None:
            paint.finish_stroke()           # 2026-12-11 (M3): a stroke under the pen is part of what is asked about
        desk = vars(self.page).get('_review_desk')
        if desk is not None:
            desk.keep_words()               # so is a sentence being written about the AI's edit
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
        mirrors = _matching_names(self.page)
        token = self._token()
        choice = (choice_provider or self._prompt)(str(action))
        if choice == DirtyGuardChoice.CANCEL:
            return False
        if choice == DirtyGuardChoice.DISCARD:
            if token != self._token():
                return False
            return self._begin_discard(token, mirrors, on_saved)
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
        if not self.is_dirty():
            return True
        from .save_refused import still_editing
        still_editing(self.page)
        return False

    def _draft_token(self):
        # A version contains committed rows. Include uncommitted text in the
        # permission check without writing it to the project or to a log.
        page = self.page
        editor = vars(page).get('_list_inline_editor')
        pending = []
        if editor is not None and editor.has_pending_changes():
            pending.append(('list', editor.cue_id, tuple(
                (field.toPlainText(), field.composing) for field in editor.visible_fields())))
        recovery = vars(page).get('_draft_recovery')
        if recovery is not None:
            draft = recovery.snapshot()
            if draft:
                payload = draft.get('payload', {})
                pending.append(('canvas', draft.get('revision'), payload.get('cue_id'), payload.get('text')))
        return tuple(pending)

    def _token(self):
        # A continuation can authorize only the revision the user saw. Checking
        # the undo index alone misses coalesced edits and a new branch at the same depth.
        from .unified_document import attached
        page = self.page
        project = getattr(page, 'project', None)
        session = getattr(page, 'session', None)
        runtime = getattr(project, '_studio_state_runtime', None)
        writer = attached(project) if project is not None else None
        stack = getattr(page, 'undo_stack', None)
        return (id(project), getattr(page, 'project_path', None), getattr(session, 'generation', None),
                getattr(page, '_autosave_session_id', None), getattr(page, '_autosave_generation', None),
                getattr(runtime, 'revision', 0), id(writer), getattr(writer, 'head', None),
                getattr(getattr(writer, 'client', None), 'revision', None),
                getattr(stack, 'index', lambda: None)(), getattr(stack, 'count', lambda: None)(),
                self._draft_token())

    def _begin_discard(self, token, mirrors, on_saved):
        from queue import SimpleQueue
        from .version_service import keep_discarded
        page = self.page
        messages = SimpleQueue()
        future = keep_discarded(page, messages.put)
        if future is None or future is False or future.done():
            return self._finish_discard(token, mirrors, future)

        from .discard_progress import DiscardProgress
        progress = page._discard_progress = DiscardProgress(page, future, messages)
        if on_saved is None:
            # The disk-reload path already holds a checked replacement document
            # in its call frame. Service Qt normally until that decision is made.
            try:
                return bool(progress.exec()) and self._finish_discard(token, mirrors, future)
            finally:
                page._discard_progress = None
                progress.deleteLater()

        def resume(result):
            if vars(page).get('_discard_progress') is not progress:
                return
            try:
                accepted = bool(result) and self._allowed_to_discard(token, future)
            finally:
                page._discard_progress = None
                progress.deleteLater()
            if accepted:
                # Every ordinary close/open continuation re-enters the guard.
                # Do not mark the undo stack clean or leave a reusable permission.
                page._discard_resume = (token, mirrors)
                try:
                    on_saved()
                finally:
                    vars(page).pop('_discard_resume', None)

        progress.finished.connect(resume)
        progress.open()
        return False

    def _allowed_to_discard(self, token, future):
        from .save_refused import drop_anyway
        from .version_service import failure
        if token != self._token():
            return False
        if future is False:
            if not drop_anyway(self.page):
                return False
        elif future is not None:
            if not future.done() or future.cancelled():
                return False
            try:
                future.result()  # already completed, never waits for the worker
            except Exception as error:
                failure(error)
                if not drop_anyway(self.page):
                    return False
            else:
                if token[-1]:
                    from .save_refused import drop_uncommitted
                    if not drop_uncommitted(self.page):
                        return False
        # A second question can run another event loop.
        return self._can_finish(token)

    def _can_finish(self, token):
        if token != self._token():
            return False
        queue = getattr(self.page, '_persistence_queue', None)
        if queue is None or not queue.busy:
            return True
        # A timer can start this session's recovery while the first question
        # is open. Retract that one write, never a formal save or a queued edit.
        active = queue.active
        return (active is not None and active.kind == 'recovery'
                and active.session_id == getattr(self.page, '_autosave_session_id', None)
                and active.revision.project_id == self.page.project.project_id
                and queue.pending is None and not queue.completing)

    def _finish_discard(self, token, mirrors, future, *, approved=False):
        if not (self._can_finish(token) if approved else self._allowed_to_discard(token, future)):
            return False
        queue = getattr(self.page, '_persistence_queue', None)
        if queue is not None and queue.busy:
            queue.active.discarded.set()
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
        self._discard_autosaves(mirrors)
        vars(self.page).pop("_nested_review_project", None)
        return True
