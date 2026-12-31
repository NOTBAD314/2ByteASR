"""One step in the history for a change of the transitions alone. It names no clip, so none is copied or compared."""
from __future__ import annotations

from copy import deepcopy
from types import SimpleNamespace

from PySide6.QtGui import QUndoCommand

from ..projects.document_read import read_fields
from ..projects.save_ownership import access
from ..projects.studio_revisions import thaw_json
from ..projects.studio_runtime_state import DirtyDomain as D, state_for
from .studio_edit_sequence import sequence_of
from .studio_transitions import KEY, _graph, reconciled

_DIRTY = D.VIDEO_COMPOSITION | D.AUDIO_GAIN | D.TIMELINE_PIXELS | D.AUTOSAVE


class TransitionsCommand(QUndoCommand):
    """``mutate`` changes the transitions of a project it may only read otherwise. ``shown`` runs after each step."""

    def __init__(self, project, mutate, label, shown=None):
        super().__init__(label)
        self.project, self.shown = project, shown
        with access(project):
            state = read_fields(project, 'studio_state')
            self.had, self.before = KEY in state, thaw_json(state.get(KEY)) or []
            draft = SimpleNamespace(
                video_tracks=project.video_tracks, audio_tracks=project.audio_tracks, media_pool=project.media_pool,
                studio_state={KEY: deepcopy(self.before)})
            mutate(draft)
            lineage = sequence_of(project).segment_lineage
            self.after = reconciled(_graph(draft, lineage=lineage), lineage)

    def studio_proposal(self, project):
        with access(project):
            state = read_fields(project, 'studio_state')
            if project is not self.project or (KEY in state) != self.had or (thaw_json(state.get(KEY)) or []) != self.before:
                raise ValueError('转场已改变，请重新选择')
        same = self.had and self.after == self.before
        return [] if same else [[['studio_state', KEY], [self.before] if self.had else [], [self.after]]], _DIRTY

    def _apply(self, value, present=True):
        with state_for(self.project).transaction(self.project, action_id=self.text(), dirty=_DIRTY, snapshot_cues=False,
                                                 studio_state_keys=(KEY,), media_untouched=True):
            if present:
                self.project.studio_state[KEY] = deepcopy(value)
            else:
                self.project.studio_state.pop(KEY, None)
        self.on_screen()(False)

    def on_screen(self):
        shown = self.shown
        return lambda undone: shown() if shown else None

    def redo(self):
        self._apply(self.after)

    def undo(self):
        self._apply(self.before, self.had)
