"""Code clips on disk: the pages they were written as, and the pictures drawn from them (2026-12-23).

Library ``<studio data>/code-clips``, copied to ``<project folder>/codeclips`` by a save:

- ``<sha256>.html``: a page. The name is the hash of its bytes, so a changed page is another file.
- ``<digest>.mkv``: a film drawn from one (``exports.code_render`` names it after everything that went in).

A save takes along the pages of the project's clips and of its undo history, and the films of its clips only: an old
version can be drawn again from its page, and ten tries of one card would be half a gigabyte. A film that came with a
project lies in ``library()/came``: its name says what it should show, not what it shows, so nothing is ever taken
from there when a clip is drawn.

Nothing here runs a page. Safe on any thread, no Qt.
"""
from __future__ import annotations

import hashlib
import logging
import os
import re
import shutil
import time
import uuid
from collections.abc import Mapping
from pathlib import Path

from ..storage.atomic_files import write_bytes_atomic
from ..timeline.code_clips import KEY, shows

FOLDER = 'codeclips'
CAME = 'came'
SHA = re.compile(r'[0-9a-f]{64}')
_RUN = re.compile(r'(?<![0-9a-fA-F])[0-9a-f]{64}(?![0-9a-fA-F])')
_log = logging.getLogger(__name__)


def library() -> Path:
    from ..projects.studio_project import studio_data_root
    return studio_data_root() / 'code-clips'


def _beside(project_path) -> Path:
    from ..storage.project_folder import project_folder_for
    return project_folder_for(project_path) / FOLDER


# ---------------------------------------------------------------- pages
def keep_source(text: str) -> str:
    """Stores a page; returns its name."""
    raw = text.encode('utf-8')
    sha = hashlib.sha256(raw).hexdigest()
    if _page(library() / f'{sha}.html', sha) is None:
        library().mkdir(parents=True, exist_ok=True)
        write_bytes_atomic(library() / f'{sha}.html', raw)
    return sha


def _page(path, sha) -> bytes | None:
    """The bytes of a page that are what its name says."""
    try:
        raw = path.read_bytes()
    except OSError:
        return None
    return raw if hashlib.sha256(raw).hexdigest() == sha else None


def read_source(sha) -> str | None:
    if not isinstance(sha, str) or not SHA.fullmatch(sha):
        return None
    raw = _page(library() / f'{sha}.html', sha)
    return None if raw is None else raw.decode('utf-8', 'replace')


# ---------------------------------------------------------------- films
def film(digest) -> Path | None:
    """The drawn film on this computer: drawn here, or come with a project."""
    if not isinstance(digest, str) or not SHA.fullmatch(digest):
        return None
    return next((path for path in (library() / f'{digest}.mkv', library() / CAME / f'{digest}.mkv') if path.is_file()), None)


def _copy(source: Path, target: Path) -> None:
    """A film is large: straight from file to file, and whole or not at all."""
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(f'.{uuid.uuid4().hex}.tmp')
    try:
        shutil.copyfile(source, temporary)
        os.replace(temporary, target)
    finally:
        temporary.unlink(missing_ok=True)


def _same_size(one: Path, other: Path) -> bool:
    try:
        return one.stat().st_size == other.stat().st_size
    except OSError:
        return False


# ---------------------------------------------------------------- with a project
def _records(payload) -> list:
    state = payload.get('studio_state') if isinstance(payload, Mapping) else None
    held = state.get(KEY) if isinstance(state, Mapping) else None
    return [record for record in held.values() if isinstance(record, Mapping)] if isinstance(held, Mapping) else []


def _named(payload, journal) -> tuple[set, set]:
    """(pages, films) by name. An undo step only says hashes; the pages among them are those there is a file of."""
    pages, films = set(), set()
    for record in _records(payload):
        render = record.get('render')
        for found, value in ((pages, record.get('source')), (films, render.get('digest') if isinstance(render, Mapping) else None)):
            if isinstance(value, str) and SHA.fullmatch(value):
                found.add(value)
    if journal:
        from ..projects.edit_journal import texts_mentioning
        for text in texts_mentioning(journal, KEY):
            pages.update(_RUN.findall(text))
    return pages, films


def export_for_save(payload, target, journal=None) -> list:
    """Copies pages and films next to the project file ``target``. Returns the names it could not copy; the save goes
    on, and they stay in the library."""
    pages, films = _named(payload, journal)
    folder, failed = _beside(target), []
    for sha in sorted(pages):
        source, goal = library() / f'{sha}.html', folder / f'{sha}.html'
        try:
            if source.is_file() and not _same_size(source, goal):
                raw = _page(source, sha)
                if raw is not None:
                    folder.mkdir(parents=True, exist_ok=True)
                    write_bytes_atomic(goal, raw)
        except OSError as error:
            failed.append(sha)
            _log.warning('代码片段的源代码 %s 没能写到工程旁边：%s', sha, error)
    for digest in sorted(films):
        source, goal = film(digest), folder / f'{digest}.mkv'
        try:
            if source is not None and not _same_size(source, goal):
                _copy(source, goal)
        except OSError as error:
            failed.append(digest)
            _log.warning('代码片段的画面 %s 没能写到工程旁边：%s', digest, error)
    return failed


def adopt_for_open(payload, project_path, journal=None) -> None:
    """Takes the pages a project brings into the library, so a save elsewhere has them."""
    folder = _beside(project_path)
    if not folder.is_dir():
        return
    for sha in sorted(_named(payload, journal)[0]):
        raw = None if (library() / f'{sha}.html').is_file() else _page(folder / f'{sha}.html', sha)
        if raw is not None:
            library().mkdir(parents=True, exist_ok=True)
            write_bytes_atomic(library() / f'{sha}.html', raw)


def find_films(project, project_path) -> None:
    """Points the clips of a project that was just read at their films on this computer. Draws nothing: a film that is
    neither in the library nor beside the project stays missing, like any other file."""
    folder = _beside(project_path)
    held = project.studio_state.get(KEY)
    for asset in project.media_pool:
        record = held.get(asset.asset_id) if isinstance(held, Mapping) else None
        render = record.get('render') if isinstance(record, Mapping) else None
        digest = render.get('digest') if isinstance(render, Mapping) else None
        if not isinstance(digest, str) or not SHA.fullmatch(digest) or not shows(asset, digest):
            continue                                     # the person put another file there
        path = film(digest)
        from ..projects.studio_project import require_private_output
        require_private_output(path if path is not None else library() / CAME / f'{digest}.mkv')
        try:
            if path is None and (folder / f'{digest}.mkv').is_file():
                path = library() / CAME / f'{digest}.mkv'
                _copy(folder / f'{digest}.mkv', path)
            if path is not None:
                os.utime(path)                           # still wanted: ``prune`` counts from the last use
        except OSError as error:
            _log.warning('代码片段的画面 %s 没能拿到：%s', digest, error)
            path = path if path is not None and path.is_file() else None
        if path is not None and str(path) != asset.canonical_source:
            asset.canonical_source, asset.offline = str(path), False


def films_in_text(text: str) -> set[str]:
    """The names of films that a text, such as a recovery point, speaks of."""
    return set(re.findall(r'(?<![0-9a-f])[0-9a-f]{64}(?![0-9a-f])', text))


def prune(keep, *, days: int) -> dict:
    """Deletes films nobody used for ``days`` and ``keep`` (names) does not hold. Pages stay: they are small, and from
    one a film can be drawn again."""
    report, limit = dict(deleted=[], bytes=0), time.time() - days * 86400
    for path in [*library().glob('*.mkv'), *(library() / CAME).glob('*.mkv')]:
        try:
            seen = path.stat()
            if path.stem in keep or seen.st_mtime > limit:
                continue
            path.unlink()                                # open elsewhere: next time
            report['deleted'].append(str(path))
            report['bytes'] += seen.st_size
        except OSError:
            continue
    return report
