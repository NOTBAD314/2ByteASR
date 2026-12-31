"""One undo action changes exactly one persisted subtitle-track eye."""
from PySide6.QtGui import QUndoCommand

KEY = 'subtitle_track_visibility'


def write_visibility(project, key, visible, changed=None):
    # The eye only owns one presentation map. A full metadata snapshot
    # tries to serialize unrelated, lazily loaded recognition evidence.
    from ..projects.studio_runtime_state import DirtyDomain as D
    from ..timeline.studio_commands import _commit_mutation
    visibility = dict(project.studio_state.get(KEY, {}))
    visibility[key] = bool(visible)
    _commit_mutation(project, action_id='字幕轨可见性',
                     dirty=D.PROJECT_METADATA | D.AUTOSAVE | D.CUE_STYLE | D.NATIVE_SUBTITLE | D.ADVANCED_PREVIEW
                     | D.TIMELINE_PIXELS,
                     cue_ids=(), snapshot_cues=False, studio_state_keys=(KEY,), replace_state_keys=(KEY,),
                     mutate=lambda: project.studio_state.__setitem__(KEY, visibility), changed=changed)


class VisibilityCommand(QUndoCommand):
    def __init__(self, page, key, visible):
        super().__init__('字幕轨道显隐')
        self.page, self.project, self.key, self.after = page, page.project, str(key or ''), bool(visible)
        self.before = self.project.studio_state.get(KEY, {}).get(key, True)
        self.changed = getattr(page, '_changed', None)

    def _apply(self, value):
        write_visibility(self.project, self.key, value, self.changed)
        if (show := self.on_screen()) is not None:
            show(value is self.before)

    def on_screen(self):
        page, project, key, before, after = self.page, self.project, self.key, self.before, self.after

        def show(undone):
            if page.project is project:
                page._show_subtitle_visibility(key, before if undone else after)
        return show

    def redo(self):
        self._apply(self.after)

    def undo(self):
        self._apply(self.before)
