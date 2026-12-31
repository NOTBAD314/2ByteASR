"""Which cache folder holds a film's recognition results, whatever the file is called today.

A folder is named after the whole identity of the file: path, size, time of change and content. A film that was renamed,
moved, copied or only given a new time of change therefore got an empty folder, and every cloud answer was asked for and
paid again (2026-12-25). A film without results of its own now takes up the folder of the same content; one that has
results keeps its folder, because an unfinished task is bound to it. ``film.json`` in the folder says which:

    {"identity": {...}, "names": ["file name", ...]}    the results are here; every name the film has had
    {"identity": {...}, "folder": "<24 letters>"}       the results are in that folder

The file name also stands in the requests (the recognizer and the proofreader read it as a hint), so an answer is looked
for under the present name first and then under the earlier ones (``earlier_wordings``).
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import re

NOTE = 'film.json'
NAMES = 12
_FOLDER = re.compile('[0-9a-f]{24}')
# Owner of every folder looked at before, by path. Recognizers that work in pieces open a folder for each piece.
_OWNERS: dict[str, tuple[int, dict]] = {}
# Decoded sound is made again for nothing: a folder with only that has no results yet.
_NO_RESULT = frozenset({NOTE, 'audio_16k.npy', 'audio_meta.json', 'audio_16k.npy.tmp', 'audio_meta.json.tmp'})
# Where the name stands in a text that is sent; the last one is inside a request already written as JSON.
_IN_TEXT = ('素材名称《{}》', '素材标题：{}。', '"project_title":"{}"')
_IN_FIELDS = frozenset({'media_title', 'title'})


def folder_name(identity) -> str:
    from .cache import stable_digest
    return stable_digest(identity)[:24]


def _read(path) -> dict:
    try:
        value = json.loads(Path(path).read_text('utf-8'))
    except (OSError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def _receipts(folder: Path):
    """Files that name the film they were made from, the cheapest to read first."""
    yield folder / NOTE
    yield folder / 'audio_meta.json'
    # Cache clean-up removes the sound together with its note; folders from before film.json then have only results.
    try:
        yield from sorted(folder.glob('*.json'), key=lambda path: path.stat().st_size)[:4]
    except OSError:
        pass
    for pattern in ('api_batches/*/*.json', 'ready-shards/*/api_batches/*/*.json'):
        yield from _first(folder, pattern)


def _first(folder: Path, pattern: str):
    try:
        for path in folder.glob(pattern):
            return [path]
    except OSError:
        pass
    return []


def _owner(folder: Path) -> dict:
    """Identity of the film a folder belongs to, {} when nothing in it proves one."""
    for path in _receipts(folder):
        identity = _read(path).get('identity')
        if isinstance(identity, dict) and folder_name(identity) == folder.name:
            return identity
    return {}


def _known_owner(folder: Path, changed: int) -> dict:
    """``_owner``, read once. A folder that proves nothing is read again when something was added to it."""
    before = _OWNERS.get(str(folder))
    if before and (before[1] or before[0] == changed):
        return before[1]
    owner = _owner(folder)
    _OWNERS[str(folder)] = changed, owner
    return owner


def _same_film(one: dict, other: dict) -> bool:
    return bool(one.get('sha256')) and one['sha256'] == other.get('sha256') and (
        (one.get('selection') or {}) == (other.get('selection') or {}))


def _results(folder: Path) -> int:
    """How many files of results a folder has."""
    return sum(name not in _NO_RESULT or parent != str(folder)
               for parent, _folders, names in os.walk(folder) for name in names)


def _earlier_folder(root: Path, identity: dict) -> Path | None:
    """The folder with the most results among those of the same content, None when there is none."""
    own, found = folder_name(identity), []
    try:
        with os.scandir(root) as entries:
            folders = [(Path(entry.path), entry.stat(follow_symlinks=False).st_mtime_ns) for entry in entries
                       if _FOLDER.fullmatch(entry.name) and entry.name != own and entry.is_dir(follow_symlinks=False)]
    except OSError:
        return None
    for folder, changed in folders:
        if _same_film(_known_owner(folder, changed), identity) and not _read(folder / NOTE).get('folder'):
            found.append((_results(folder), changed, folder))
    best = max(found, default=None)
    return best[2] if best and best[0] else None


def find(root, identity: dict) -> tuple[Path, dict]:
    """(folder with this film's results, the identity they were saved under). Changes nothing on the disk."""
    root = Path(root)
    own = root / folder_name(identity)
    kept = _read(own / NOTE).get('folder')
    if isinstance(kept, str) and _FOLDER.fullmatch(kept):
        owner = _owner(root / kept)
        if _same_film(owner, identity):
            return root / kept, owner
    return own, identity


def _write(folder: Path, note: dict) -> None:
    from ..storage.atomic_files import write_text_atomic
    try:
        write_text_atomic(folder / NOTE, json.dumps(note, ensure_ascii=False))
    except OSError:
        pass        # the folder is only found more slowly, or not again after another rename


def open_folder(root, identity: dict, name: str) -> dict:
    """The film's folder, made if need be: ``cache_dir``, the ``identity`` its results carry, and the ``film`` of today
    (its own identity, its ``name``, its ``earlier_names``, and ``continued_from`` when an earlier folder was just found)."""
    root = Path(root)
    own = root / folder_name(identity)
    own.mkdir(parents=True, exist_ok=True)
    folder, owner = find(root, identity)
    continued = ''
    if folder == own and 'names' not in _read(own / NOTE) and not _results(own):
        earlier = _earlier_folder(root, identity)
        found = _owner(earlier) if earlier is not None else {}
        if found:
            _write(own, dict(identity=identity, folder=earlier.name))
            folder, owner = earlier, found
            continued = str(owner.get('path') or '')
    note = _read(folder / NOTE)
    names = [str(value) for value in note.get('names') or ()]
    if not names and folder != own:
        # From before film.json. Windows paths are kept in small letters there.
        names = [Path(str(owner.get('path') or '')).stem]
    if name not in names or not note.get('names'):
        names = [*(value for value in names if value != name), name][-NAMES:]
        _write(folder, dict(identity=owner, names=names))
    return dict(identity=owner, cache_dir=str(folder),
                film=dict(identity=identity, name=name, continued_from=continued,
                          earlier_names=tuple(value for value in names if value and value != name)))


def earlier_wordings(value, cache_context) -> list:
    """``value`` (a request, or what its key is made of) as it read under each earlier name of the film, newest first."""
    film = (cache_context or {}).get('film') or {}
    name, found = film.get('name') or '', []
    for earlier in reversed(film.get('earlier_names') or ()) if name else ():
        wording = _renamed(value, name, earlier)
        if wording != value and wording not in found:
            found.append(wording)
    return found


def _renamed(value, name, earlier):
    if isinstance(value, str):
        for place in _IN_TEXT:
            value = value.replace(place.format(name), place.format(earlier))
        return value
    if isinstance(value, dict):
        return {key: earlier if key in _IN_FIELDS and item == name else _renamed(item, name, earlier)
                for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        items = [_renamed(item, name, earlier) for item in value]
        return tuple(items) if isinstance(value, tuple) else items
    return value
