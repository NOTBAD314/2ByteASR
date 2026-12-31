"""Undoable project settings, with a single proposal per user action."""
from copy import deepcopy
import os

from PySide6.QtGui import QUndoCommand

from ..i18n import tr
from ..projects import project_fields
from ..projects.document_read import read_fields
from ..projects.save_ownership import access
from ..projects.studio_runtime_state import DirtyDomain, state_for
from ..projects.unified_document import attached


def _values(project, keys):
    with access(project):
        state = read_fields(project, 'studio_state')
        return {key: deepcopy(state[key]) for key in keys if key in state}


class ProjectDefaultsCommand(QUndoCommand):
    """Replace exact top-level entries of ``studio_state``. None removes one."""
    def __init__(self, project, values, label, dirty=DirtyDomain.NONE):
        super().__init__(str(label))
        if not all(project_fields.formal('studio_state', key) for key in values):
            raise ValueError('无效的工程偏好')
        self.project = project
        self.dirty = dirty | DirtyDomain.AUTOSAVE
        self.keys = tuple(values)
        self.before = _values(project, self.keys)
        self.after = {k: deepcopy(v) for k, v in values.items() if v is not None}

    def journal_delta(self, project, changes):
        def entry(values, key):
            return [values[key]] if key in values else []
        return [[['studio_state', key], entry(self.before, key), entry(self.after, key)]
                for key in self.keys if entry(self.before, key) != entry(self.after, key)]

    def studio_proposal(self, project):
        if self.project is not project or self.before != _values(project, self.keys):
            raise ValueError('工程偏好已变化，请重新选择')
        return self.journal_delta(project, None), self.dirty

    def _apply(self, values):
        keys = set(self.keys)
        with state_for(self.project).transaction(
                self.project, action_id='project.defaults', dirty=self.dirty,
                studio_state_keys=keys, replace_state_keys=keys, snapshot_cues=False):
            state = self.project.studio_state
            for key in self.keys:
                if key in values:
                    state[key] = deepcopy(values[key])
                else:
                    state.pop(key, None)

    def redo(self):
        self._apply(self.after)

    def undo(self):
        self._apply(self.before)


def submit_defaults(page, values, label, dirty=DirtyDomain.NONE):
    project = page.project
    if project is None:
        return False
    try:
        session = attached(project)
        if session is None and os.getenv('TWOBYTE_UNIFIED_STUDIO') == '1':
            raise ValueError('工程尚未就绪，未修改工程偏好')
        command = ProjectDefaultsCommand(project, values, tr(label), dirty)
        if command.before == command.after:
            return True
        if session is not None:
            from .history_drawer_ui import HistoryStack
            if not isinstance(getattr(page, 'undo_stack', None), HistoryStack):
                raise ValueError('工程历史尚未就绪，未修改工程偏好')
            page.undo_stack.push(command)
        else:
            # The legacy editor never put these preferences on its undo stack.
            command.redo()
    except (RuntimeError, ValueError) as exc:
        if getattr(page, 'save_state', None) is not None:
            page.save_state.setText(str(exc))
        return False
    schedule = getattr(page, '_schedule_autosave', None)
    if callable(schedule):
        schedule()
    return True
