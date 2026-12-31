"""Whose word counts for each entry of a project. One table, read here and by the Rust writer.

``project_fields.json`` sorts every key of ``studio_state`` and ``generation_metadata``, and what a probe finds out
about a media file. Only formal content is compared with Rust at a save, on reopening and in a fingerprint. What the
editor or a background job owns is saved as they have it: a mismatch there never means that an edit was lost.
"""
from functools import lru_cache
import json
from pathlib import Path

TABLE = Path(__file__).with_name('project_fields.json')
FORMAL, VIEW, DERIVED, HISTORY, UNKNOWN = 'formal', 'view', 'derived', 'history', 'unknown'
GROUPS = ('studio_state', 'generation_metadata')


@lru_cache(maxsize=1)
def table():
    return json.loads(TABLE.read_text(encoding='utf-8'))


@lru_cache(maxsize=1)
def _kinds():
    return {group: {key: kind for kind in (FORMAL, VIEW, DERIVED, HISTORY) for key in table()[group][kind]}
            for group in GROUPS}


def kind(group, key):
    return _kinds()[group].get(key, UNKNOWN)


def formal(group, key):
    """Whether only a command may change this entry. An unlisted one is kept, never compared."""
    return kind(group, key) in (FORMAL, HISTORY)


@lru_cache(maxsize=1)
def observed_media():
    """What a look at the file says about it (or that it is away): never a change of the project."""
    return frozenset(table()['media_pool'][DERIVED])


@lru_cache(maxsize=1)
def record_notes():
    """What the program notes beside a translation. Opening a project may note it again."""
    return frozenset(table()['generation_metadata']['record_notes'])


def formal_media(row):
    return {key: value for key, value in row.items() if key not in observed_media()}


def with_observed_media(rows, held):
    """Rust's media rows with what the editor last saw of the same files."""
    seen = {row['asset_id']: row for row in held}
    return [{**formal_media(row), **{key: seen[row['asset_id']][key] for key in observed_media()
                                     if key in seen[row['asset_id']]}} if row['asset_id'] in seen else row
            for row in rows]


def unlisted(path):
    """An entry this version does not know: a later one may have added it. What it holds is never written over."""
    return len(path) >= 2 and path[0] in GROUPS and kind(path[0], path[1]) == UNKNOWN


def owned_by_editor(path):
    """Whether a journal record is about something that is not project content. Such a record is
    replayed as far as it goes; it never refuses an edit, an undo or an opening."""
    if len(path) >= 2 and path[0] in GROUPS:
        return not formal(path[0], path[1])
    return len(path) >= 3 and path[0] == 'media_pool' and path[2] in observed_media()
