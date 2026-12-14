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
                    state[key] = deepcopy(values[key])
                else:
                    state.pop(key, None)

        _commit_mutation(
            self.project, action_id=self.text(), dirty=DirtyDomain.PROJECT_METADATA | DirtyDomain.AUTOSAVE,
            cue_ids=(), mutate=update, changed=None, studio_state_keys=_KEYS,
            snapshot_cues=False, sync_caption_words=False,
        )
        page = self.page()
        if page is not None and page.project is self.project:
            page._refresh_rough_cut_ui(self.cue_ids)

    def undo(self):
        self._apply(self.before)

    def redo(self):
        self._apply(self.after)


def edit_marks(page, project, operation, *args, refresh_ids=(), **kwargs):
    """Evaluate the existing mark rules off-model and omit no-op commands."""
    if project is not page.project:
        return 0
    state = project.studio_state
    before = {key: deepcopy(state[key]) for key in _KEYS if key in state}
    draft = SimpleNamespace(studio_state=deepcopy(before))
    result = operation(draft, *args, **kwargs)
    if before != draft.studio_state:
        page.undo_stack.push(_MarkDecision(page, before, draft.studio_state, refresh_ids))
    return result
