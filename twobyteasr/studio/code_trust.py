"""Which pages of code this computer may draw from (2026-12-23).

A project can come from anybody, and its code clips bring their pages along. Such a page is shown as the film it
already is, and is not run until the person says so here, once for this page. A page written on this computer (by the
person's AI, or in the person's own editor) is on the list from the start.

The list is a file of this computer, by the hash of the page. It is never read from a project nor written to one, and
nothing but the button in the tool panel and the makers of new pages call ``allow``. The page still runs in the drawing
browser, without network or files: the list is there so that opening a project never runs anything.
"""
from __future__ import annotations

import re
import threading
import time
from pathlib import Path

_SHA = re.compile(r'[0-9a-f]{64}')
_lock = threading.Lock()


def _file() -> Path:
    from ..runtime_paths import user_data_root
    return user_data_root() / 'code-clips-allowed.json'


def _read() -> dict:
    from ..storage import kept_copy
    try:
        pages = (kept_copy.load(_file()) or {}).get('pages')
    except (OSError, ValueError):
        return {}
    return pages if isinstance(pages, dict) else {}


def allowed(sha) -> bool:
    return isinstance(sha, str) and sha in _read()


def allow(sha: str, how: str) -> None:
    """``how``: 'made here' for a page written on this computer, 'person' for the button."""
    from ..storage import kept_copy
    if not _SHA.fullmatch(sha):
        raise ValueError(sha)
    with _lock:
        pages = _read()
        if sha not in pages:
            pages[sha] = dict(how=how, at=time.strftime('%Y-%m-%d %H:%M'))
            kept_copy.write_json(_file(), dict(version=1, pages=pages), indent=1)
