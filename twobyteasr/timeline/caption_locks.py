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
    from .studio_caption_timeline import locked_caption_speakers
    tracks = locked_caption_speakers(project, page)
    singles = set(read_value(project, 'studio_state', 'locked_cue_ids') or ())
    return tracks, singles


def translation_links(project, cue_ids, *, lookup=None):
    """Include cleared/manual records and text shared by the parts of a split caption."""
    if not cue_ids:
        return set()
    from ..projects.document_read import read_lookup
    lookup = read_lookup(project) if lookup is None else lookup
    root = root_of(project)
    if root is None:
        visible = read_value(project, 'generation_metadata', 'translations') or {}
        records = (read_value(project, 'generation_metadata', 'translation_records') or {}).get('records') or {}
    result = set()
    for key in cue_ids:
        cue = lookup.get(key)
        if (getattr(cue, 'appearance_override', None) or {}).get('translation_group'):
            result.add(key)
        elif root is not None:
            if root.translation_at(key, record=True) is not None or root.translation_at(key):
                result.add(key)
        elif key in records or visible.get(key):
            result.add(key)
    return result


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


def locked_ids(project, page=None, ids=None, *, layer='original', beside=()):
    """``beside``: captions that are not on the timeline and would change with it, of ignored speakers."""
    tracks, singles = _locks(project, page)
    if not tracks and not singles:
        return set()
    if layer == 'translation' and 'translation' in tracks:
        away = {row.id for row in beside}
        return away | (set(ids) if ids is not None else {row.id for row in read_records_only(project)})
    away = {row.id for row in beside if row.id in singles or row.speaker_id in tracks}
    return away | _blocked_ids(project, tracks, singles, ids)


def command_blocked(project, command, page=None):
    """Preflight before journal capture. Check both sides of moves and structural edits."""
    describe = getattr(command, 'caption_writes', None)
    if describe is None:
        return False
    tracks, singles = _locks(project, page)
    if not tracks and not singles:
        return False
    writes = describe()
    stored = getattr(command, '_stored_script', None)
    if stored and (not tracks.isdisjoint(stored.speakers) or not singles.isdisjoint(stored.ids)):
        return True
    if 'translation' in tracks and translation_links(project, getattr(command, '_merge_ids', ())):
        return True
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
