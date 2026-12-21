"""新手教学: which kind of film each project is, and which steps the user ticked (2026-12-21).

A small file of its own beside the other workbench preferences. The project file knows nothing of it.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import tempfile

from .film_recipes import BY_KEY

MOST_FILMS = 200


def _path() -> Path:
    from ..runtime_paths import user_data_root
    return Path(user_data_root()) / 'SubtitleStudioPreview' / 'film-teaching.json'


def load(path=None) -> dict:
    try:
        raw = json.loads(Path(path or _path()).read_text('utf-8-sig'))
    except (OSError, ValueError, TypeError):
        raw = {}
    raw = raw if isinstance(raw, dict) else {}
    films = raw.get('films') if isinstance(raw.get('films'), dict) else {}
    return dict(last=str(raw.get('last') or ''),
                films={str(key): value for key, value in films.items() if isinstance(value, dict)})


def _save(data: dict, path=None) -> None:
    target = Path(path or _path())
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        handle, name = tempfile.mkstemp(prefix=f'.{target.name}.', suffix='.tmp', dir=target.parent)
        with os.fdopen(handle, 'w', encoding='utf-8') as stream:
            json.dump(data, stream, ensure_ascii=False, indent=1)
        os.replace(name, target)
    except OSError:
        pass                      # a note that is not kept never stops the work


def last_kind(path=None) -> str:
    key = load(path)['last']
    return key if key in BY_KEY else ''


def film(project_id: str, path=None) -> tuple[str, tuple[str, ...]]:
    """(kind or '', ticked steps) of a project."""
    note = load(path)['films'].get(str(project_id)) or {}
    kind = str(note.get('kind') or '')
    return kind if kind in BY_KEY else '', tuple(str(step) for step in note.get('ticked') or ())


def _write(project_id: str, path=None, **changes) -> None:
    data = load(path)
    note = data['films'].pop(str(project_id), {})
    note.update(changes)
    data['films'][str(project_id)] = note                  # the newest last
    for old in list(data['films'])[:-MOST_FILMS]:
        del data['films'][old]
    _save(data, path)


def set_kind(kind: str, project_id: str = '', path=None) -> None:
    if kind not in BY_KEY:
        return
    data = load(path)
    if data['last'] != kind:
        _save(dict(data, last=kind), path)
    if project_id:
        _write(project_id, path, kind=kind)


def strip_wanted(project_id: str, path=None) -> bool:
    """The strip of steps in the workbench: only after the user asked for it, until 「收起」."""
    return bool(project_id) and bool((load(path)['films'].get(str(project_id)) or {}).get('strip'))


def set_strip(project_id: str, on: bool, path=None) -> None:
    if project_id:
        _write(project_id, path, strip=bool(on))


def tick(project_id: str, step: str, on: bool = True, path=None) -> None:
    if not project_id:
        return
    kept = [item for item in film(project_id, path)[1] if item != step]
    _write(project_id, path, ticked=kept + [step] if on else kept)


__all__ = ['film', 'last_kind', 'load', 'set_kind', 'set_strip', 'strip_wanted', 'tick']
