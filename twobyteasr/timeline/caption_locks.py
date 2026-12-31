"""Caption permissions shared by Studio, assistant tools and standalone commands."""
from dataclasses import dataclass
from typing import Iterable

from ..projects.document_read import read_records_only, read_value, root_of


@dataclass(frozen=True)
class CaptionWrites:
    original: Iterable[str] = ()
    translations: Iterable[str] = ()
    destinations: Iterable[str] = ()


def _locks(project, page):
    timeline = getattr(page, 'timeline', None)
    tracks = set(read_value(project, 'studio_state', 'locked_speakers') or ())
    tracks.update(getattr(timeline, 'locked_speakers', None) or ())
    singles = set(read_value(project, 'studio_state', 'locked_cue_ids') or ())
    return tracks, singles


def _blocked_ids(project, tracks, singles, ids):
    if ids is None:
        rows = read_records_only(project)
    else:
        ids = set(ids)
        if not ids:
            return set()
        root = root_of(project)
        if root is None:
            rows = (row for row in read_records_only(project) if row.id in ids)
        else:
            rows = (row for key in ids if (row := root.tree.get_by_id(key)) is not None)
    return {row.id for row in rows if row.id in singles or row.speaker_id in tracks}


def locked_ids(project, page=None, ids=None, *, layer='original'):
    tracks, singles = _locks(project, page)
    if not tracks and not singles:
        return set()
    if layer == 'translation' and 'translation' in tracks:
        return set(ids) if ids is not None else {row.id for row in read_records_only(project)}
    return _blocked_ids(project, tracks, singles, ids)


def command_blocked(project, command, page=None):
    """Preflight before journal capture. Check both sides of moves and structural edits."""
    describe = getattr(command, 'caption_writes', None)
    if describe is None:
        return False
    tracks, singles = _locks(project, page)
    if not tracks and not singles:
        return False
    writes = describe()
    if not tracks.isdisjoint(writes.destinations):
        return True
    ids = set(writes.translations)
    if ids and 'translation' in tracks:
        return True
    ids.update(writes.original)
    return bool(ids & singles or _blocked_ids(project, tracks, singles, ids))


def begin_caption_edit(command):
    """Check again at first redo, including plain QUndoStack and delayed results.

    Once the step is committed its historical undo/redo must stay reversible.
    An obsolete *new* step leaves no phantom history or learning event.
    """
    if getattr(command, '_caption_committed', False):
        return True
    if command_blocked(command.project, command):
        error = ValueError('字幕轨道已锁定，未修改。')
        if hasattr(command, 'outcome'):
            command.outcome.update(applied=False, error=error)
        command.setObsolete(True)
        return False
    command._caption_committed = True
    return True
