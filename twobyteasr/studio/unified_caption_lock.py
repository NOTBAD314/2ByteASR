"""Undoable caption permissions on the same Studio history as caption edits."""
import os

from PySide6.QtGui import QUndoCommand

from ..i18n import tr
from ..projects.document_read import read_value
from ..projects.studio_runtime_state import DirtyDomain, state_for
from ..projects.unified_document import attached


_KEY = 'locked_speakers'


class _SetCaptionLocks(QUndoCommand):
    def __init__(self, project, before, after, locking):
        super().__init__(tr('锁定字幕轨道') if locking else tr('解锁字幕轨道'))
        self.project = project
        self.before = None if before is None else list(before)
        self.after = sorted(after)

    def _apply(self, value):
        with state_for(self.project).transaction(
                self.project, action_id='caption.track_locks', dirty=DirtyDomain.AUTOSAVE,
                studio_state_keys={_KEY}, replace_state_keys={_KEY}, snapshot_cues=False):
            if value is None:
                self.project.studio_state.pop(_KEY, None)
            else:
                self.project.studio_state[_KEY] = list(value)

    def redo(self):
        self._apply(self.after)

    def undo(self):
        self._apply(self.before)

    def journal_delta(self, project, changes):
        # No comparison of unrelated captions or recognition evidence. Undo must
        # restore an absent key as absent, including the first lock of a new file.
        old = [] if self.before is None else [self.before]
        return [[['studio_state', _KEY], old, [self.after]]]


def install(page):
    timeline = page.timeline
    timeline.subtitle_lock_changed.connect(page._schedule_autosave)

    def sync(_index):
        # Publish to the timeline and open translation panels only after push,
        # undo, redo or a history jump. A refused proposal must never flash a lock.
        project = timeline.project
        if project is None or page.project is not project or attached(project) is None:
            return
        current = set(read_value(project, 'studio_state', _KEY) or ())
        if current != timeline.locked_speakers:
            timeline.locked_speakers = current
            timeline.update()
            timeline.subtitle_lock_changed.emit()

    page.undo_stack.indexChanged.connect(sync)


def toggle(timeline, members, *, locked):
    project = timeline.project
    if attached(project) is None:
        if os.getenv('TWOBYTE_UNIFIED_STUDIO') == '1':
            timeline.edit_blocked.emit(tr('工程尚未就绪，未修改字幕轨道锁定状态。'))
            return
        current = timeline.locked_speakers
        (current.difference_update if locked else current.update)(members)
        if project:
            project.studio_state[_KEY] = sorted(current)
        timeline.subtitle_lock_changed.emit()
        return
    page = getattr(timeline, '_fx_page', None)
    if page is None or page.project is not project or page.timeline is not timeline:
        timeline.edit_blocked.emit(tr('工程已变化，未修改字幕轨道锁定状态。'))
        return
    before = read_value(project, 'studio_state', _KEY)
    after = set(before or ())
    (after.difference_update if locked else after.update)(members)
    if after == set(before or ()):
        return
    try:
        page.undo_stack.push(_SetCaptionLocks(project, before, after, not locked))
    except (RuntimeError, ValueError) as error:
        timeline.edit_blocked.emit(str(error))
