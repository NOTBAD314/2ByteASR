"""Client of `subsearch serve`. It lives in the product now: `twobyteasr/studio/caption_search.py` (standard library only).

    with SubtitleSearch("subsearch") as search:
        search.update(op="reconcile", project={...}, rows=[...])
        answer = search.search({"find": {"kind": "text", "text": "迪莫", "match": "smart"}, "expect": [...]})

docs/CONTRACT.md describes every field.
"""
import sys
from pathlib import Path

ROOT = str(Path(__file__).resolve().parents[3])
if ROOT not in sys.path:
    sys.path.append(ROOT)

from twobyteasr.studio.caption_search import CONTRACT, SearchFailed, SubtitleSearch

__all__ = ["CONTRACT", "SearchFailed", "SubtitleSearch"]
