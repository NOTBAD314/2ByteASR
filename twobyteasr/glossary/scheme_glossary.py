"""What the 「术语」 page of a scheme card reads and writes (2026-12-10, series folder).

User, 12-10: the scheme should be the series' own term library, with the episode's harvest beside it.
The page lists one library, adds a single word, removes a term and puts it back. Nothing here writes
the store itself: listing is ``term_editing.library_terms`` (the term library page's own records),
removal is ``term_batch.delete_terms`` (with its undo, the one AI 词库校对 and the term library use),
adding is ``subtitle_core.add_learned_mapping``.
"""
from __future__ import annotations

from typing import Any


def _legacy(legacy=None):
    if legacy is not None:
        return legacy
    import subtitle_core
    return subtitle_core


def library_name(glossary_id: str, legacy=None) -> str:
    try:
        return str(_legacy(legacy).glossary_display_name(glossary_id) or glossary_id)
    except Exception:  # noqa: BLE001 - a broken catalog still shows the id
        return str(glossary_id)


def library_rows(glossary_id: str, legacy=None) -> list[dict[str, Any]]:
    """One library's confirmed terms as plain rows: ``term``, ``aliases``, ``category``, ``builtin``.

    Terms the user wrote come first (newest store order is not kept by the term records, so they are
    in the term library's own order), built-in reference words after them."""
    if not glossary_id:
        return []
    from .term_editing import library_terms
    from .terminology import snapshot_glossaries
    try:
        records = library_terms(snapshot_glossaries(_legacy(legacy), [glossary_id]))
    except Exception:  # noqa: BLE001 - an unreadable library shows as empty, never breaks the panel
        return []
    rows = [{"term": record.canonical, "aliases": list(record.aliases), "category": record.category or "其他",
             "builtin": bool(record.builtin), "library_id": record.library_id} for record in records]
    return sorted(rows, key=lambda row: row["builtin"])


def add_word(glossary_id: str, wrong: str, right: str, *, category: str = "其他", legacy=None) -> bool:
    """「加一个词」: ``wrong`` may be empty (just the right spelling)."""
    right = str(right or "").strip()
    wrong = str(wrong or "").strip() or right
    if not glossary_id or not right:
        raise ValueError("请填写规范词")
    return bool(_legacy(legacy).add_learned_mapping(glossary_id, wrong, right, category=category,
                                                    origin="手动"))


def remove_term(glossary_id: str, row: dict[str, Any], legacy=None):
    """× on a row: the whole term (spelling and its wrong spellings) leaves the library.

    Returns ``term_batch.TermBatchEdit`` (falsy when nothing changed); ``undo_removal`` puts it back."""
    from .term_batch import TermRef, delete_terms
    ref = TermRef(str(row.get("library_id") or glossary_id), str(row.get("term") or ""), bool(row.get("builtin")))
    return delete_terms(_legacy(legacy), [ref])


def undo_removal(edit, legacy=None) -> None:
    """Put a removed term back; refused (``ValueError``) when the library changed meanwhile."""
    edit.undo(_legacy(legacy))


def create_library(name: str, legacy=None) -> str:
    """A new, empty library for a series (「新建「X · 专名」」); returns its id."""
    name = " ".join(str(name or "").split())
    if not name:
        raise ValueError("请先给术语库起个名字")
    identity = _legacy(legacy).create_learned_content(name, "series", create_new=True)
    if not identity:
        raise ValueError("没能建好术语库")
    return str(identity)


__all__ = ["add_word", "create_library", "library_name", "library_rows", "remove_term", "undo_removal"]
