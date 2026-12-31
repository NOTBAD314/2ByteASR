"""Undoable decisions shared by the reading list, shortcuts and rough-cut bar."""
from copy import deepcopy
from types import SimpleNamespace
from weakref import ref

from PySide6.QtGui import QUndoCommand

from ..i18n import tr
from ..projects.studio_runtime_state import DirtyDomain
from ..timeline.studio_commands import _commit_mutation
from .ai_rough_cut import ROUGH_CUT_MARKS_KEY, ROUGH_CUT_REASONS_OFF_KEY
from .rough_cut_timeline import INTERVALS

_KEYS = (ROUGH_CUT_MARKS_KEY, ROUGH_CUT_REASONS_OFF_KEY, INTERVALS)


def _copy_value(key, value):
    # Receipts and guard lists are replaced as a unit. Only gap overrides
    # mutate inside an existing analysis, so detach these for each owner.
    if key == INTERVALS and isinstance(value, dict):
        return {**value, "gaps": [dict(g) for g in value.get("gaps", ())]}
    return deepcopy(value)


class _StandaloneUndoOwner:
    """Keep unparented Qt command trees intact until GUI-thread destruction.

    The widget-backed HistoryStack already has a Qt owner. Standalone
    controllers may instead form a Python cycle with a parentless stack.
    The stack itself holds this finalizer, so dropping one of its commands
    or one of several views cannot retire a live history.
    """
    def __init__(self, stack):
        from .rough_cut_lifetime import install
        install()
        self.stack = stack

    from .rough_cut_lifetime import retire as _dispose

    def __del__(self):
        type(self)._dispose(self.stack)


class _MarkDecision(QUndoCommand):
    def __init__(self, page, before, after, cue_ids):
        super().__init__(tr("修改待剪标记"))
        self.page = ref(page)
        self.project = page.project
        self.before, self.after = before, after
        self.cue_ids = tuple(cue_ids)

    def _apply(self, values):
        def update():
            state = self.project.studio_state
            for key in _KEYS:
                if key in values:
                    state[key] = _copy_value(key, values[key])
                else:
                    state.pop(key, None)

        _commit_mutation(
            self.project, action_id=self.text(), dirty=DirtyDomain.PROJECT_METADATA | DirtyDomain.AUTOSAVE,
            cue_ids=(), mutate=update, changed=None, studio_state_keys=_KEYS, replace_state_keys=_KEYS,
            snapshot_cues=False, sync_caption_words=False,
        )
        if (show := self.on_screen()) is not None:
            show(values is self.before)

    def on_screen(self):
        owner, project, ids = self.page, self.project, self.cue_ids

        def show(_undone):
            page = owner()
            if page is not None and page.project is project:
                page._refresh_rough_cut_ui(ids)
        return show

    def journal_delta(self, project, changes):
        """What the edit history keeps of this step, without comparing the whole project before and after."""
        records = []
        changes(self.before, self.after, ["studio_state"], records)
        return deepcopy(records)

    def undo(self):
        self._apply(self.before)

    def redo(self):
        self._apply(self.after)


def protect_standalone_stack(stack):
    """The first background read can collect a previous, never-edited page."""
    from PySide6.QtGui import QUndoStack
    if isinstance(stack, QUndoStack) and stack.parent() is None and not hasattr(stack, '_rough_cut_owner'):
        stack._rough_cut_owner = _StandaloneUndoOwner(stack)


def edit_marks(page, project, operation, *args, refresh_ids=(), **kwargs):
    """Evaluate the existing mark rules off-model and omit no-op commands."""
    if project is not page.project:
        return 0
    state = project.studio_state
    before = {key: _copy_value(key, state[key]) for key in _KEYS if key in state}
    draft = SimpleNamespace(studio_state={k: _copy_value(k,v) for k,v in before.items()})
    result = operation(draft, *args, **kwargs)
    if before != draft.studio_state:
        stack = page.undo_stack
        protect_standalone_stack(stack)
        stack.push(_MarkDecision(page, before, draft.studio_state, refresh_ids))
    return result
