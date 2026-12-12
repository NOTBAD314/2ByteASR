"""Puppet documents that travel with a project file.

A save copies the documents its clips name (nested sequences' included), and
those its undo history names when given one, with their textures, into the
``puppets/`` folder of the project the file belongs to
(:func:`store.project_folder_for`: backups and recovery points in the project's
own ``autosave/`` share the project's).  An open copies what that folder has
and the library lacks into the library.  ``projects.studio_project`` imports
this module only for a project that has a puppet or whose history names one,
and never lets it fail a save or an open.  Qt-free.
"""
from __future__ import annotations

import logging
from collections.abc import Mapping
from pathlib import Path

from . import store
from .clip_binding import referenced_docs

_log = logging.getLogger(__name__)


def _history_docs(journal, folder: Path | None = None) -> set[str]:
    """Documents the undo history ``journal`` names that the library holds (``folder``: that project folder).

    Empty (and logged) when the history cannot be read, so the clips' own documents go through all the same."""
    if journal is None:
        return set()
    try:
        from ..projects import edit_journal
        found = set()
        for text in edit_journal.texts_mentioning(journal, 'puppet'):
            found |= store.shas_in_text(text, folder)
        return found
    except Exception:
        _log.exception('撤销历史读不出来，这次只处理片段现在用的木偶文档')
        return set()


def export_for_save(payload: Mapping, target: Path | str, journal=None) -> list[str]:
    """Copy the documents ``payload`` and its undo history ``journal`` name next to ``target``.  Returns the shas
    that could not be copied.

    Of the history only documents the library holds count, so another 64-hex run
    in it is never a failed export.  The store records failures for the project
    folder (:func:`store.export_failures`) until an export there succeeds, and
    keeps the library's copies meanwhile."""
    folder = store.project_folder_for(target)
    failed = store.export_to_project(sorted(referenced_docs(payload) | _history_docs(journal)), folder)
    if failed:
        _log.warning('工程 %s 有 %d 份木偶文档没能写进工程文件夹（文档库里留着，保存照常完成）：%s',
                     target, len(failed), ', '.join(failed))
    return failed


def adopt_for_open(payload: Mapping, project_path: Path | str, journal=None) -> None:
    """Copy into the library the documents ``payload`` and its undo history ``journal`` name that its project
    folder has and the library lacks, so a later save elsewhere carries them along."""
    folder = store.project_folder_for(project_path)
    store.adopt_from_project(sorted(referenced_docs(payload) | _history_docs(journal, folder)), folder)
