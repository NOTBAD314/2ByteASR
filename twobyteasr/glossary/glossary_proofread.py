"""AI glossary proofreading workspace (2026-10-09 M14; reworked 2026-10-10).

2026-10-10 (user report on project 0852f218, 193 captions): the page opened
empty until a library was ticked, previews played unrelated audio, every
correction had to go through the vocabulary column, one caption could fill
the list with several cards, and ordinary words (刚刚, 学聪明了) were treated
as game names.

Now the page is a reading/editing workspace over *every* caption of the
current document (Studio's in-memory project when it is open):

* one row per caption, keyed by its stable id; issues of that caption are
  lines inside the row and are accepted or ignored individually;
* any caption can be edited in place; a manual edit is a pending change of
  its own, independent of adding an alias to a library (offered separately);
* glossary libraries are inherited from the project (id + revision of the
  recognition snapshot); only the local match runs on entry — the paid model
  runs only from its button, with progress and cancel;
* stammer cleanup is a separate, switchable source of deletions;
* audio comes from ``cue_audio_preview`` (the export/recognition mixer at the
  caption's timeline range), never from a private time conversion.

Each edit writes one undoable step to the document Studio and export read.
Ignoring a row records content-scoped review metadata without changing text.
Late results are fenced by generation, project identity and cue revisions.
"""
from __future__ import annotations

import copy
import json
import os
import re
import time
from difflib import SequenceMatcher
from functools import lru_cache
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

from PySide6.QtCore import (QBuffer, QByteArray, QIODevice, QObject, QPointF, QRect, QRectF, QSize, Qt, QThread, QTimer,
                            Signal)
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QIcon, QPainter, QPen, QPolygonF, QUndoStack
from PySide6.QtWidgets import (QApplication, QBoxLayout, QButtonGroup, QCheckBox, QComboBox, QFrame, QGridLayout, QHBoxLayout, QLabel,
                               QLineEdit, QListWidget, QListWidgetItem, QPlainTextEdit, QProgressBar, QPushButton,
                               QScrollArea, QScrollBar, QSizePolicy, QStackedWidget, QStyle, QStyledItemDelegate,
                               QVBoxLayout, QWidget)

import bisect

from ..i18n import bind_text, join_text, tr
from ..design.typography import MONO_FONT_STACK
from ..studio.studio_find_replace import PreviewBinding
from ..design.theme_manager import theme_key
from ..design.themed_icons import paint_cached_icon
from ..design.ui_theme import blend_hex as _blend_hex, theme_definition
from ..design.ui_widgets import SwitchControl
from ..app.lazy_pages import existing_page
from .proofread_policy import issue_enabled, pending_issue, repetition_cleanup, whole_repetition

blend_hex = lru_cache(maxsize=1024)(_blend_hex)

# 2026-10-10: no imports inside paint/scroll paths. PySide's import hook
# re-reads the importing module's source for every executed import
# statement; next to a busy review thread each file access waits for the
# interpreter lock, and a scroll could stall for over a second.


class _TextReviewBinding(PreviewBinding):
    @staticmethod
    def _document_payload(project):
        payload = PreviewBinding._document_payload(project)
        # mpv refreshes cached source durations during page transitions. Text
        # review neither reads nor writes these metadata values. Actual cue
        # timing, media identity, edits, locks and evidence remain fenced.
        payload['media'].pop('duration_ms', None)
        for asset in payload.get('media_pool', ()):
            asset.pop('duration_ms', None)
        return payload


CATEGORIES = ("选手 ID", "人物", "角色", "Boss", "物品", "方块", "阵营", "地点", "模型", "技能", "事件", "其他")
_SPLIT_ITEMS = re.compile(r"[\n、，,；;]+")
_SPLIT_ALIAS = re.compile(r"\s*(?:→|->|=>|=)\s*")
_REPEAT_HINT = re.compile(r"([一-鿿]{1,4})[ ，,、]?\1")

# Issue kinds: where a proposal came from (never a claim that it is right).
KIND_LABELS = {
    "term": "词库写法",       # confirmed alias in a chosen library
    "near": "词库近音",       # near spelling/sound of a library term
    "ai": "AI 校对",          # accepted by the proofreading model + safety gate
    "ai_review": "AI 建议",   # model proposal that needs a decision
    "association": "词库候选",  # suspected name with a library candidate (default on)
    "stutter": "口吃整理",
    "consistency": "统一写法",
    "evidence": "两路识别",
    "merge": "疑似重复",       # repeat no recognizer heard; data issue
    "suspect": "待确认疑点",    # no replacement: listening/human judgement only
}
KIND_TIPS = {
    "term": "按所选词库里已确认的写法匹配；没有核对原音，可试听后决定",
    "near": "读音或写法接近词库里的词；只是候选，默认不采用",
    "ai": "校对模型结合词库和上下文给出，并通过了安全检查；没有核对原音",
    "ai_review": "校对模型的提议，需要你确认",
    "association": "疑似专有名词，词库里有候选写法；默认采用，不对就取消勾选",
    "stutter": "同一人起句重来或卡顿造成的重复；只改显示文字，不删音频",
    "evidence": "FireRed 和 Qwen 两个识别模型在这里听到的和字幕不一样；两者一致时默认采用，不一致时列出两种，先听原声再选",
    "consistency": "同一个读音在全片写成了不同的字；统一成一种写法，方便以后查找和批量替换（不代表这种写法正确）",
    "merge": "各路识别原文都没有这段重复或字级时间重叠，可能是数据合并问题；默认不改",
    "suspect": "有具体疑点但没有可靠替换文本；请结合上下文试听确认",
}
PRIORITY = {"term": 0, "association": 1, "evidence": 1, "ai": 2, "consistency": 2, "stutter": 3, "ai_review": 4, "near": 5, "merge": 6, "suspect": 9}


def _theme():
    return theme_definition(theme_key())


# --------------------------------------------------------------------------
# Colors that stay readable on every theme
# --------------------------------------------------------------------------

def _luminance(value):
    color = QColor(value)
    channels = []
    for channel in (color.redF(), color.greenF(), color.blueF()):
        channels.append(channel / 12.92 if channel <= 0.03928 else ((channel + 0.055) / 1.055) ** 2.4)
    return 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2]


def contrast(foreground, background):
    a, b = _luminance(foreground), _luminance(background)
    return (max(a, b) + 0.05) / (min(a, b) + 0.05)


def legible(foreground, background, theme, ratio=4.5):
    """``foreground`` moved toward the theme's text color until it reads."""
    return _legible_color(foreground, background, theme.text, ratio)


@lru_cache(maxsize=1024)
def _legible_color(foreground, background, text_color, ratio):
    if contrast(foreground, background) >= ratio:
        return foreground
    for amount in (0.25, 0.45, 0.65, 0.85, 1.0):
        candidate = blend_hex(foreground, text_color, amount)
        if contrast(candidate, background) >= ratio:
            return candidate
    return text_color


def mark_colors(theme):
    """Error (what is wrong), fix (the proposed replacement) and applied."""
    error_fill = blend_hex(theme.surface, theme.danger, 0.32)
    fix_fill = blend_hex(theme.surface, theme.success, 0.30)
    applied_fill = blend_hex(theme.surface, theme.success, 0.20)
    return {
        "error_fill": error_fill,
        "error_text": legible(theme.text, error_fill, theme, 7.0),
        "error_line": legible(theme.danger, theme.surface, theme, 3.0),
        "fix_fill": fix_fill,
        "fix_line": legible(theme.success, theme.surface, theme, 3.0),
        "fix_text": legible(blend_hex(theme.success, theme.text, 0.35), fix_fill, theme, 4.5),
        "applied_fill": applied_fill,
        "applied_text": legible(theme.text, applied_fill, theme, 7.0),
        "applied_line": legible(theme.success, theme.surface, theme, 3.0),
    }


# --------------------------------------------------------------------------
# Glossary input: "古龙 - 骨龙", "古龙 骨龙", Tab columns, arrows, one word
# --------------------------------------------------------------------------

_ITEM_SPLIT = re.compile(r"[\n、，,；;]+")
_ARROW = re.compile(r"\s*(?:→|->|=>|＝|=)\s*")
_DASH = re.compile(r"\s+[-–—－]+\s+")
_CJK = re.compile(r"[㐀-鿿豈-﫿]")


def parse_term_entry(item):
    """One typed entry → dict(alias, canonical, how, ambiguous).

    Left is the wrong spelling / alias, right the standard spelling. Names
    keep their own hyphens and inner spaces ("Spider-Man", "Lord of Fire")."""
    item = str(item or "").strip()
    if not item:
        return None
    if "\t" in item:
        parts = [part.strip() for part in item.split("\t") if part.strip()]
        how = "tab"
    elif _ARROW.search(item):
        parts = [part.strip() for part in _ARROW.split(item) if part.strip()]
        how = "arrow"
    elif _DASH.search(item):
        parts = [part.strip() for part in _DASH.split(item) if part.strip()]
        how = "dash"
    else:
        words = item.split()
        if len(words) == 2 and (_CJK.search(words[0]) or _CJK.search(words[1])
                                or words[0].casefold() == words[1].casefold()):
            parts, how = words, "space"
        elif len(words) >= 2 and all(_CJK.search(word) for word in words):
            parts, how = words, "space"
        elif len(words) >= 2:
            # Latin words with spaces are usually one name; ask, never guess.
            return dict(alias=None, canonical=item, how="name", ambiguous=True, pair=(words[0], words[-1]))
        else:
            parts, how = [item], "single"
    if not parts:
        return None
    canonical = parts[-1]
    aliases = [part for part in parts[:-1] if part != canonical]
    if how == "tab" and len(parts) > 2:
        canonical, aliases = parts[1], [parts[0]] if parts[0] != parts[1] else []
    return dict(alias=aliases[0] if aliases else None, aliases=tuple(aliases), canonical=canonical, how=how,
                ambiguous=False)


def parse_term_input(text, overrides=None):
    """Entries in input order without duplicates; ``overrides`` flips
    ambiguous lines ({line: "pair"|"name"})."""
    overrides = dict(overrides or {})
    entries, seen = [], set()
    for line in str(text or "").splitlines():
        items = [line] if "\t" in line else _ITEM_SPLIT.split(line)
        for item in items:
            entry = parse_term_entry(item)
            if entry is None:
                continue
            key = item.strip()
            if entry.get("ambiguous") and overrides.get(key) == "pair":
                alias, canonical = entry["pair"]
                entry = dict(alias=alias, aliases=(alias,), canonical=canonical, how="space", ambiguous=False,
                             flipped=True)
            elif entry.get("ambiguous") and overrides.get(key) == "name":
                entry = dict(entry, ambiguous=False, confirmed=True)
            entry["source"] = key
            pairs = [(alias, entry["canonical"]) for alias in entry.get("aliases") or ()] or [(None, entry["canonical"])]
            for pair in pairs:
                if pair in seen:
                    continue
                seen.add(pair)
                entries.append(dict(entry, alias=pair[0]))
    return entries


def parse_term_lines(text):
    """[(alias_or_None, canonical)] — kept for callers of the old format."""
    return [(entry["alias"], entry["canonical"]) for entry in parse_term_input(text)]


def _occurs(key, texts, fold=None):
    """Cues containing ``key`` with the resolver's ASCII word edges; ``fold``
    (a 繁體 project, 2026-10-19) compares both sides 简/繁 folded."""
    fold = fold or (lambda text: text)
    key = fold(key)
    edge = r"(?<![A-Za-z0-9_])" if re.match(r"[A-Za-z0-9_]", key[:1]) else ""
    tail = r"(?![A-Za-z0-9_])" if re.match(r"[A-Za-z0-9_]", key[-1:]) else ""
    pattern = re.compile(edge + re.escape(key) + tail, re.I | re.ASCII)
    return sum(1 for text in texts if pattern.search(fold(str(text or ""))))


def spelling_conflicts(snapshot, texts, *, script=None):
    """Ambiguous spellings among the chosen libraries that occur in ``texts``."""
    from .terminology import TermResolver
    from ..subtitle_rules.chinese_script import fold
    if snapshot is None:
        return []
    names = {library.id: library.name for library in snapshot.libraries}
    rows = []
    for conflict in TermResolver(snapshot).conflicts:
        if conflict.reason != "ambiguous_mapping" or len(conflict.targets) < 2:
            continue
        count = _occurs(conflict.key, texts, fold if script else None)
        if not count:
            continue
        options = []
        for target in conflict.targets:
            libraries = []
            for library in snapshot.libraries:
                for term in library.terms:
                    sources = {source.casefold() for source in (term.canonical, *term.aliases) if source}
                    if term.confirmed and term.canonical == target and conflict.key in sources:
                        libraries.append(library.id)
                        break
            options.append(dict(target=target, library_ids=tuple(libraries),
                                names=tuple(names.get(identity, identity) for identity in libraries)))
        rows.append(dict(key=conflict.key, count=count, options=options))
    return rows


def prefer_spellings(snapshot, choices):
    """A copy of ``snapshot`` where each chosen claim outranks its tie."""
    from dataclasses import replace
    from .terminology import GlossarySnapshot
    if not choices:
        return snapshot
    libraries = []
    for library in snapshot.libraries:
        terms = []
        for term in library.terms:
            sources = {source.casefold() for source in (term.canonical, *term.aliases) if source}
            boost = any(key in sources and library.id == identity and term.canonical == target
                        for key, (identity, target) in choices.items())
            terms.append(replace(term, priority=term.priority + 100) if boost else term)
        libraries.append(replace(library, terms=tuple(terms)))
    return GlossarySnapshot(tuple(libraries))


def window_text(text, start, end, metrics, width):
    """(prefix, middle, suffix) of ``text`` fitting ``width``, keeping the
    span [start, end) visible; trimmed sides get an ellipsis."""
    prefix, middle, suffix = text[:start], text[start:end], text[end:]
    full = metrics.horizontalAdvance(text)
    if full <= width:
        return prefix, middle, suffix
    room = max(0, width - metrics.horizontalAdvance(middle) - metrics.horizontalAdvance("……"))
    left_room = room // 2
    while prefix and metrics.horizontalAdvance(prefix) > left_room:
        prefix = prefix[1:]
    if prefix != text[:start]:
        prefix = "…" + prefix
    right_room = max(0, width - metrics.horizontalAdvance(prefix + middle) - metrics.horizontalAdvance("…"))
    while suffix and metrics.horizontalAdvance(suffix) > right_room:
        suffix = suffix[:-1]
    if suffix != text[end:]:
        suffix += "…"
    return prefix, middle, suffix


def inherited_library_ids(project):
    from .glossary_binding import applied_library_ids
    return applied_library_ids(project)


def recorded_revisions(project):
    snapshot = (getattr(project, "generation_metadata", None) or {}).get("terminology_snapshot") or {}
    return {str(row.get("id")): str(row.get("revision") or "") for row in snapshot.get("libraries", ())
            if isinstance(row, dict) and row.get("id")}


def single_replacement(before, after):
    """(old, new) when ``after`` changes exactly one contiguous span, else None."""
    if before == after:
        return None
    changes = [op for op in SequenceMatcher(None, before, after, autojunk=False).get_opcodes() if op[0] != "equal"]
    if len(changes) != 1:
        return None
    _tag, a, b, c, d = changes[0]
    if _tag == "delete" and re.fullmatch(r"[\u4e00-\u9fff ]+", before[a:b]):
        return None  # removing a repeat (这这次 → 这次) is not a spelling to remember
    # Remember whole words (古龙 → 骨龙), not the one differing character.
    from ..subtitle_rules.stutter_cleanup import word_span
    for _ in range(3):
        wa, wb = word_span(before, a, b)
        left, right = a - wa, wb - b
        xa, xb = word_span(after, c - left, d + right)
        left, right = max(left, c - xa), max(right, xb - d)
        if (a - left, b + right) == (a, b):
            break
        a, b, c, d = a - left, b + right, c - left, d + right
    old, new = before[a:b].strip(), after[c:d].strip()
    if not old or not new or len(old) > 16 or len(new) > 24:
        return None
    if changes[0][0] == "delete" and re.fullmatch(r"[一-鿿 ]+", old):
        return None  # removing a repeat (这这次 → 这次) is not a spelling to remember
    return old, new


# --------------------------------------------------------------------------
# Audio of one caption
# --------------------------------------------------------------------------

from ..playback.cue_player import CuePlayer, _PreviewThread

# Compatibility for existing page integrations.
ClipPlayer = CuePlayer


# --------------------------------------------------------------------------
# Rows
# --------------------------------------------------------------------------

def _issue(kind, span, original, replacement, *, checked, reason="", hit=None, options=(), evidence=""):
    return dict(kind=kind, span=tuple(span), original=original, replacement=replacement, checked=bool(checked),
                default=bool(checked), reason=reason, hit=hit, options=tuple(options), evidence=evidence,
                stale=False, reviewed=False, ignored=False, proposal_id=uuid4().hex)


def issue_key(row_id, issue):
    return (row_id, issue["kind"] if issue["kind"] != "near" else "term", issue["span"], issue["original"],
            issue["replacement"])


def row_source_text(row):
    return row["base"]


def row_effective_text(row, stutter=True):
    """The caption as it is in the project. Every action on the page is
    written at once (2026-10-10), so nothing is waiting to be applied."""
    return row["base"]


def actionable(issue, stutter=True, text=''):
    return (issue["kind"] != "suspect" and not issue["stale"]
            and issue_enabled(issue, stutter, text))


def relocate_issue(issue, text):
    """Re-anchor ``issue`` to ``text`` or mark it stale (never reuse old indices).

    A name marker whose word is gone was answered by the edit itself."""
    a, b = issue["span"]
    if text[a:b] == issue["original"] and issue["original"]:
        return True
    hits = [m.start() for m in re.finditer(re.escape(issue["original"]), text)] if issue["original"] else []
    if len(hits) == 1:
        issue["span"] = (hits[0], hits[0] + len(issue["original"]))
        return True
    issue["stale"], issue["checked"] = True, False
    return False


TERM_KINDS = {"term", "near", "ai", "ai_review", "association", "consistency", "evidence"}
# Proposals from the page's own background checks, not from the glossary match.
LOCAL_KINDS = {"stutter", "merge", "consistency", "evidence"}


def resolve_overlaps(row):
    """One ticked proposal per character span; the higher-priority one wins.

    A stammer guess yields to any glossary/AI candidate on the same
    characters (对又又盾 may be 优优盾): it stays available, unticked."""
    for issue in row["issues"]:
        if issue["kind"] == "stutter" and issue["checked"] and not issue["reviewed"]:
            a, b = issue["span"]
            if any(other["kind"] in TERM_KINDS and not other["stale"] and other["span"][0] < max(b, a + 1) + 1
                   and a - 1 < other["span"][1] for other in row["issues"]):
                issue["checked"] = False
    taken = []
    for issue in sorted(row["issues"], key=lambda item: PRIORITY.get(item["kind"], 8)):
        if not issue["checked"] or issue["stale"] or issue["kind"] == "suspect":
            continue
        a, b = issue["span"]
        if any(x < b and a < y or (a == b == x) for x, y in taken):
            issue["checked"] = False
            continue
        taken.append((a, max(b, a + 1) if a == b else b))


def _word_char(ch):
    return bool(ch) and ch.isascii() and (ch.isalnum() or ch == "_")


def _expand_ascii(text, a, b):
    """Grow [a, b) over the ASCII words it touches (BerLIN, never just LIN)."""
    if a < b:
        if _word_char(text[a]):
            while a > 0 and _word_char(text[a - 1]):
                a -= 1
        if _word_char(text[b - 1]):
            while b < len(text) and _word_char(text[b]):
                b += 1
    elif 0 < a < len(text) and _word_char(text[a - 1]) and _word_char(text[a]):
        while a > 0 and _word_char(text[a - 1]):
            a -= 1
        while b < len(text) and _word_char(text[b]):
            b += 1
    return a, b


def text_changes(before, after):
    """The real differences between two texts: [(i1, i2, j1, j2)], ``before[i1:i2]``
    became ``after[j1:j2]``.

    2026-10-10 (user, 魔草巫灵 → 魔草乌灵 was described as 草巫 → 草乌): the one
    diff behind every proposal display — the marked characters in the
    sentence, the replacement under them, the short "巫 → 乌" line and the
    range adopting writes. CJK characters are compared one by one, so an
    unchanged neighbour is never part of a change; insertions, deletions,
    unequal lengths, repeated characters and several separate changes come
    out as they are. Latin words stay whole (BerLIN, never just LIN)."""
    if before == after:
        return []
    changes = []
    for tag, i1, i2, j1, j2 in SequenceMatcher(None, before, after, autojunk=False).get_opcodes():
        if tag == "equal":
            continue
        a, b = _expand_ascii(before, i1, i2)
        c, d = _expand_ascii(after, j1, j2)
        # The text around a change is the same on both sides: grow both alike.
        left, right = max(i1 - a, j1 - c), max(b - i2, d - j2)
        left = min(left, i1, j1)
        right = min(right, len(before) - i2, len(after) - j2)
        i1, i2, j1, j2 = i1 - left, i2 + right, j1 - left, j2 + right
        if changes and (i1 <= changes[-1][1] or j1 <= changes[-1][3]):
            p1, _p2, q1, _q2 = changes[-1]
            changes[-1] = (p1, max(i2, changes[-1][1]), q1, max(j2, changes[-1][3]))
            continue
        changes.append((i1, i2, j1, j2))
    return changes


def find_spans(text, needle):
    """[(start, end)] of ``needle`` in ``text``: literal (never a regular
    expression), letters in any case, left to right without overlaps."""
    if not needle or not text:
        return []
    return [(m.start(), m.end()) for m in re.finditer(re.escape(needle), text, re.IGNORECASE)]


def replace_spans(text, spans, new):
    """``text`` with each [start, end) replaced by ``new`` exactly as typed;
    right to left, so earlier positions never shift."""
    for start, end in sorted(spans, reverse=True):
        text = text[:start] + new + text[end:]
    return text


def change_summary(before, after, separator="，"):
    """「巫 → 乌」: only what really changes, for the short proposal line."""
    parts = []
    for i1, i2, j1, j2 in text_changes(before, after):
        old, new = before[i1:i2], after[j1:j2]
        if not new:
            parts.append(tr("删去「{word}」", word=old))
        elif not old:
            parts.append(tr("加上「{word}」", word=new))
        else:
            parts.append(f"{old} → {new}")
    return separator.join(parts)


def suggestion_marks(text, issue):
    """[(start, end, shown)] of ``issue`` inside ``text``: one mark per real
    change. Not adopted: the wrong characters with the replacement shown
    under them. Adopted: the new characters with the old ones under them."""
    a, _b = issue["span"]
    original, replacement = issue["original"], issue["replacement"]
    if issue["checked"]:
        # In the project now: the replacement is what the line shows.
        return [(a + j1, a + j2, original[i1:i2]) for i1, i2, j1, j2 in text_changes(original, replacement)]
    return [(a + i1, a + i2, replacement[j1:j2]) for i1, i2, j1, j2 in text_changes(original, replacement)]


def suggestion_mark(text, issue):
    """(start, end, shown) covering every change of ``issue`` (one box)."""
    marks = suggestion_marks(text, issue)
    a, b = issue["span"]
    if not marks:
        return (a, a + len(issue["replacement"]), issue["original"]) if issue["checked"] else (a, b, issue["replacement"])
    if len(marks) == 1:
        return marks[0]
    start, end = marks[0][0], marks[-1][1]
    if issue["checked"]:
        return start, end, issue["original"][start - a:len(issue["original"]) - (a + len(issue["replacement"]) - end)]
    return start, end, issue["replacement"][start - a:len(issue["replacement"]) - (b - end)]


# --------------------------------------------------------------------------
# Whole names: library terms and reference names (skills, characters…)
# --------------------------------------------------------------------------

CATEGORY_NAMES = {"skill": "技能名", "技能": "技能名", "spirit": "精灵名", "精灵": "精灵名", "character": "角色名",
                  "角色": "角色名", "人物": "人物名", "选手 ID": "选手 ID", "Boss": "Boss 名", "物品": "物品名",
                  "地点": "地名", "阵营": "阵营名", "事件": "事件名"}
_LEXICON_CACHE = {}


def _lexicon_categories(path):
    """{name: category} of one reference lexicon, read once per file version."""
    try:
        stamp = os.stat(path).st_mtime_ns
    except OSError:
        return {}
    cached = _LEXICON_CACHE.get(path)
    if cached is not None and cached[0] == stamp:
        return cached[1]
    try:
        payload = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError, TypeError):
        payload = {}
    category = str(payload.get("category") or "") if isinstance(payload, dict) else ""
    names = {}
    for entry in (payload.get("entries", ()) if isinstance(payload, dict) else ()):
        if isinstance(entry, dict) and entry.get("name"):
            names[str(entry["name"])] = category
    _LEXICON_CACHE[path] = (stamp, names)
    return names


class TermIndex:
    """Whole names of the chosen libraries: confirmed spellings and the
    reference names (skills, spirits, characters…) the libraries list.

    Used to keep one name together (疫病吐息 is one skill, never two separate
    proposals) and to recognize names that are already written right.

    ``script`` (a 繁體 project, 2026-10-19): the names are looked for as the
    project writes them (简体 library names written in 繁體)."""

    def __init__(self, names=(), *, script=None):
        from ..subtitle_rules.chinese_script import convert_text
        self.categories = {}
        for name, category in names:
            name = str(name or "").strip()
            if script:
                name = convert_text(name, script)
            if len(name) >= 2 and name not in self.categories:
                self.categories[name] = str(category or "")
        self._by_first = {}
        for name in sorted(self.categories, key=len, reverse=True):
            self._by_first.setdefault(name[0], []).append(name)
        self.version = digest_names(self.categories)

    @classmethod
    def from_snapshot(cls, snapshot, legacy=None, *, script=None):
        names = []
        if snapshot is None:
            return cls()
        for library in snapshot.libraries:
            for term in library.terms:
                if term.confirmed and term.canonical:
                    names.append((term.canonical, term.category))
            categories = {}
            if legacy is not None and library.profile_json:
                try:
                    profile = json.loads(library.profile_json)
                    for path in getattr(legacy, "_profile_lexicon_paths_for", lambda _p: [])(profile):
                        categories.update(_lexicon_categories(path))
                except (ValueError, TypeError, OSError):
                    pass
            names.extend((name, categories.get(name, "")) for name in library.reference_terms)
        return cls(names, script=script)

    def __bool__(self):
        return bool(self.categories)

    def __contains__(self, name):
        return name in self.categories

    def label(self, name):
        category = self.categories.get(name, "")
        return CATEGORY_NAMES.get(category, "名字" if category in {"", "term", "game_term", "其他"} else category)

    def occurrences(self, text):
        """[(start, end, name)] of names written exactly as the library
        spells them (berlin is not BerLIN written right); longest first,
        never overlapping."""
        found, position = [], 0
        while position < len(text):
            for name in self._by_first.get(text[position], ()):
                if text.startswith(name, position):
                    found.append((position, position + len(name), name))
                    position += len(name)
                    break
            else:
                position += 1
        return found


def digest_names(categories):
    return hash(tuple(sorted(categories.items())))


def _overlaps(a, b, c, d):
    """Spans [a, b) and [c, d) touch the same characters (an insertion point
    inside the other span counts)."""
    if a == b:
        return c < a < d or (c == d == a)
    if c == d:
        return a < c < b
    return a < d and c < b


def issue_groups(row, terms=None, stutter=True):
    """One decision per group of proposals of a caption.

    2026-10-10 (user, 疫病吐息 split into 疫病 → 一命 and 吐息 → 突袭, each with
    its own box, source and long reason): proposals inside one whole name
    of the libraries — written right now, or formed only when they are
    adopted together — are one group with one adopt/ignore action; readings
    for the same characters are options of one group. Unrelated neighbours
    stay separate. Each group says whether it needs a decision (pending):
    a name the library already knows is never "recommended" away, and the
    partial agreements inside a group are never presented as the whole."""
    if terms is None:
        terms = TermIndex()
    key = (row["base"], terms.version, bool(stutter),
           tuple((i["kind"], i["span"], i["original"], i["replacement"], i["checked"], i["stale"], i["reviewed"],
                  i.get("default"), i.get("cleanup"), i.get("lexical"), i.get('_allow_punctuation'),
                  i.get('content_evidence_verified'), i.get('proposal_id'),
                  tuple(i.get('application_parts') or ())) for i in row["issues"]))
    cached = row.get("_groups")
    if cached is not None and cached[0] == key:
        return cached[1]
    text = row["base"]
    usable = [index for index, issue in enumerate(row["issues"])
              if actionable(issue, stutter, text)]
    owner = {index: index for index in usable}

    def find(index):
        while owner[index] != index:
            owner[index] = owner[owner[index]]
            index = owner[index]
        return index

    def join(x, y):
        # Persisted action membership belongs to the user's edit. A later
        # match on adjacent characters must not turn it into a partial group.
        left, right = row["issues"][x], row["issues"][y]
        for applied, peer in ((left, right), (right, left)):
            if (applied.get("checked") and applied.get("application_parts")
                    and peer.get("proposal_id") not in applied["application_parts"]):
                return
        x, y = find(x), find(y)
        if x != y:
            owner[max(x, y)] = min(x, y)

    # Groups are found on the caption as it reads with every proposal taken
    # back, so adopting a group (一命突袭 contains the skill 突袭) or undoing it
    # never splits or merges it.
    adopted = sorted((x for x in usable if row["issues"][x]["checked"]), key=lambda x: row["issues"][x]["span"][0])
    base = rewrite_text(text, [row["issues"][x] for x in adopted], adopted=False)

    def base_span(x):
        issue = row["issues"][x]
        a = issue["span"][0]
        shift = sum(len(row["issues"][y]["original"]) - len(row["issues"][y]["replacement"])
                    for y in adopted if y != x and row["issues"][y]["span"][0] < a)
        return a + shift, a + shift + len(issue["original"])

    def to_text(position):
        """A position of ``base`` in the caption as it reads now."""
        out = position
        for y in adopted:
            a, b = base_span(y)
            if b <= position:
                out += len(row["issues"][y]["replacement"]) - len(row["issues"][y]["original"])
        return out

    spans = {x: base_span(x) for x in usable}
    # Readings of the same characters are options of one decision.
    for x in usable:
        for y in usable:
            if x < y and _overlaps(*spans[x], *spans[y]):
                join(x, y)
    # Inside one name the library knows.
    names = terms.occurrences(base) if terms else []
    anchors = {}
    for x in usable:
        a, b = spans[x]
        for start, end, name in names:
            if start <= a and b <= end and (a < b or start < a < end):
                anchors.setdefault((start, end, name), []).append(x)
                break
    for members in anchors.values():
        for other in members[1:]:
            join(members[0], other)
    # Proposals that only together write a name of the library.
    formed = {}
    if terms:
        for x in usable:
            for y in usable:
                if x >= y or find(x) == find(y):
                    continue
                (a, b), (c, d) = spans[x], spans[y]
                if _overlaps(a, b, c, d) or max(a, c) - min(b, d) > 2:
                    continue
                pair = [dict(row["issues"][x], span=spans[x], checked=False),
                        dict(row["issues"][y], span=spans[y], checked=False)]
                combined = rewrite_text(base, pair, adopted=True)
                lo, hi = min(a, c), max(b, d)
                shift = len(combined) - len(base)
                for start, end, name in terms.occurrences(combined):
                    if start <= lo and hi + shift <= end and name not in base:
                        join(x, y)
                        formed[find(x)] = name
                        break
    groups = {}
    for x in usable:
        groups.setdefault(find(x), []).append(x)
    result = []
    for root, members in sorted(groups.items(), key=lambda item: min(spans[i][0] for i in item[1])):
        members.sort(key=lambda i: (spans[i][0], PRIORITY.get(row["issues"][i]["kind"], 8)))
        issues = [row["issues"][i] for i in members]
        own = [spans[i] for i in members]
        start, end = min(a for a, _b in own), max(b for _a, b in own)
        anchor = next(((s, e, name) for (s, e, name), xs in anchors.items() if set(xs) & set(members)), None)
        if anchor is not None:
            start, end = min(start, anchor[0]), max(end, anchor[1])
        options = any(_overlaps(*own[i], *own[j]) for i in range(len(own)) for j in range(i + 1, len(own)))
        checked = [issue["checked"] for issue in issues]
        if all(checked):
            state = "adopted"
        elif any(checked):
            state = "partial"
        else:
            state = "open"
        before = rewrite_text(text, [issue for issue in issues if issue["checked"]], adopted=False)
        after = None if options else rewrite_text(text, issues, adopted=True)
        name_now = anchor[2] if anchor is not None else ""
        name_after = formed.get(root, "")
        pending = bool(options)
        if not pending and name_now:
            # The library's name was written right here. Asking is right
            # unless the group writes another name of the library in its
            # place (CHIOCHOO → CHICHOO by the user's spelling choice).
            changed = rewrite_text(base, [dict(issue, checked=False, span=spans[i])
                                          for i, issue in zip(members, issues)], adopted=True)
            s, e = anchor[0], anchor[1]
            e_after = e + len(changed) - len(base)
            if changed[s:e_after] != name_now:
                replaced = next((name for a, b, name in terms.occurrences(changed) if a <= s and e_after <= b), "")
                pending = not replaced
                name_after = name_after or replaced
        recommended = bool(not pending and all(issue.get("default") for issue in issues)
                           and (len(issues) == 1 or name_after))
        result.append(dict(parts=members, span=(to_text(start), to_text(end)), name=name_now, formed=name_after,
                           options=options, state=state, pending=pending, recommended=recommended, before=before,
                           after=after, reviewed=all(issue["reviewed"] for issue in issues if not issue["checked"])
                           if state != "adopted" else False))
    row["_groups"] = (key, result)
    return result


def rewrite_text(text, issues, *, adopted):
    """``text`` with every one of ``issues`` adopted (or every one reverted),
    from the positions they have in ``text`` now; right to left, so earlier
    positions never shift."""
    for issue in sorted(issues, key=lambda item: item["span"][0], reverse=True):
        a = issue["span"][0]
        now = issue["replacement"] if issue["checked"] else issue["original"]
        new = issue["replacement"] if adopted else issue["original"]
        if text[a:a + len(now)] == now:
            text = text[:a] + new + text[a + len(now):]
    return text


def group_of(row, index, terms=None, stutter=True):
    """The group that holds proposal ``index`` of ``row`` (or None)."""
    return next((group for group in issue_groups(row, terms, stutter) if index in group["parts"]), None)


def applied_marks(origin, text):
    """Changes made on this page, as marks on ``text`` with the old wording."""
    marks = []
    if origin == text:
        return marks
    for tag, i1, i2, j1, j2 in SequenceMatcher(None, origin, text, autojunk=False).get_opcodes():
        if tag == "equal":
            continue
        x, y = _expand_ascii(text, j1, j2)
        left, right = j1 - x, y - j2
        old = origin[max(0, i1 - left):i2 + right]
        if marks and x <= marks[-1]["end"]:
            last = marks[-1]
            last["end"] = max(last["end"], y)
            last["below"] = origin[last["old_start"]:i2 + right]
            continue
        marks.append(dict(start=x, end=y, below=old, old_start=max(0, i1 - left), style="applied", ref=None))
    return marks


def _plain_units(text, start, end, units):
    index = start
    while index < end:
        ch = text[index]
        if _word_char(ch):
            stop = index
            while stop < end and _word_char(text[stop]):
                stop += 1
            while stop < end and text[stop] == " ":
                stop += 1
            units.append(dict(top=text[index:stop], below="", mark=None, start=index, end=stop))
            index = stop
            continue
        units.append(dict(top=ch, below="", mark=None, start=index, end=index + 1))
        index += 1


def line_units(text, marks):
    """Atomic layout units: plain characters/words and one unit per mark."""
    units = []
    position = 0
    for mark in sorted(marks, key=lambda item: (item["start"], item["end"])):
        if mark["start"] < position:
            continue  # overlapping proposals are listed below the sentence only
        _plain_units(text, position, mark["start"], units)
        units.append(dict(top=text[mark["start"]:mark["end"]], below=mark["below"], mark=mark,
                          start=mark["start"], end=mark["end"]))
        position = mark["end"]
    _plain_units(text, position, len(text), units)
    return units


def _font_advance_cache(metrics):
    """Bound repeated shaping work to this widget's exact font metrics.

    Keep short words/characters only; a long unbroken caption must not fill
    a cache with thousands of large strings. The owner replaces these caches
    with its metrics on font/zoom changes and clears them with the document.
    """
    @lru_cache(maxsize=2048)
    def cached(text):
        return metrics.horizontalAdvance(text)

    def advance(text):
        return cached(text) if len(text) <= 128 else metrics.horizontalAdvance(text)

    advance.cache_clear = cached.cache_clear
    return advance


def wrap_units(units, width, top_metrics, below_metrics, pad, *, advances=None):
    """Greedy line breaking; a marked unit is as wide as its wider half."""
    top_advance, below_advance = advances or (top_metrics.horizontalAdvance, below_metrics.horizontalAdvance)
    lines, line, x = [], [], 0.0
    for unit in units:
        top_w = top_advance(unit["top"]) if unit["top"] else 0.0
        if unit["mark"] is None:
            w = top_w
        else:
            below_w = below_advance(unit["below"]) if unit["below"] else 0.0
            w = max(top_w, below_w, pad * 1.6) + 2 * pad
        unit["w"], unit["top_w"] = w, top_w
        if line and x + w > width:
            lines.append(line)
            line, x = [], 0.0
        unit["x"] = x
        line.append(unit)
        x += w
    if line or not lines:
        lines.append(line)
    return lines


from ..design.ui_theme import contrast_ratio


def _is_translation_row(row):
    return getattr(row.get("target"), "layer", "") == "translation"


class CaptionReviewList(QWidget):
    """Painted caption rows of varying height (one row per caption).

    Each row shows the caption as it is in the project. A proposal marks its
    characters in place and writes only the replacement right under them
    (古 over 骨); changes already written on this page are marked in the
    line with the old wording struck through underneath. Lines wrap; all
    metrics follow the interface zoom.

    Proposals are listed per group (``issue_groups``): one line with one
    adopt box, the short real change (巫 → 乌), a compact source and state;
    reasons open under 详情. The caption text can be selected with the
    mouse (2026-10-10, user: select 布克 in a search result and batch
    replace it); search hits are highlighted, and while replacing each hit
    shows its replacement and can be excluded with a click.

    2026-10-23 (redesign A): number · time · play · speaker share one line
    left of the caption, and captions of hidden speakers leave a thin band
    ("旁白 2 条已隐藏 · 显示") where they would be (``gaps``).

    2026-11-13 (user, bilingual design A): with ``paired`` a caption's source
    and its translation share one painted slot, source left and translation
    right. ``visible`` stays the list of listed text rows; ``slots`` holds
    the (left, right) row indexes actually painted. The meta column is the
    select box · number · time over play · speaker, and each column carries
    its own 已写回 / 还原 line. Proposals are drawn as rounded bubbles with
    ✓ (adopt, again to undo) and ✕ (ignore) inside."""

    # 2026-11-13 (user: the draft's sizes and weights): 17 / 14 / 13 / 12 px.
    BODY_PX = 17
    BELOW_PX = 14
    SMALL_PX = 13
    LABEL_PX = 12

    play_requested = Signal(str)
    edit_requested = Signal(str)
    edit_committed = Signal(str, str)
    issue_toggled = Signal(str, int)
    adopt_requested = Signal()
    remember_requested = Signal(str)
    revert_requested = Signal(str)
    context_requested = Signal(str, object, object)  # cue_id, target, global QPoint
    group_dismissed = Signal(str, int)  # cue_id, a proposal index of the group
    group_ignored = Signal(str, int)  # ✕ in one bubble: only that group (2026-11-13)
    group_manual = Signal(str, int)
    hit_toggled = Signal(str, int)  # cue_id, start of the search hit
    reveal_requested = Signal(object)  # speaker keys of a hidden band
    selection_changed = Signal()
    row_toggled = Signal(str)
    rows_select_all = Signal()
    columns_changed = Signal()
    next_pending_requested = Signal(bool)    # reverse
    adopt_option_requested = Signal(int)     # -1 = single unambiguous group, 0..8 = option 1..9
    dismiss_current_requested = Signal()
    quick_capture_requested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("proofreadSuggestions")
        self.rows = []
        self.visible = []
        self.paired = False
        self.slots = []  # [(left row index | None, right row index | None)]
        self._slot_by_key = {}
        self._columns_seen = None
        # Hidden-speaker bands: slot -> dict(count, names, speakers) for the
        # captions hidden right before that listed row; len(visible) = after
        # the last one.
        self.gaps = {}
        self.heights = []
        self.offsets = [0]
        self.stutter = True
        self.terms = TermIndex()
        # Search: needle, replacement preview (None = not replacing) and
        # excluded hits {(cue_id, start)}.
        self.find = dict(needle="", replace=None, excluded=frozenset())
        self.expanded = set()  # (cue_id, first proposal index) of opened 详情
        self.remember_targets = {}
        self.current = ""
        self.playing = ("", "")
        self.selected_rows = set()
        self.empty_text = ""
        self._offset = 0
        self._hover = -1
        self._hit_boxes = []
        self._chars = {}  # cue_id -> [(top, bottom, [(left, right, index)])] of the painted caption text
        self._selection = None  # (cue_id, anchor, caret)
        self._press = None
        # Hit boxes come from the last paint. A click that arrives after a
        # scroll/filter but before the repaint (a busy UI) would otherwise
        # hit the row that used to be there (2026-10-10).
        self._serial = self._painted_serial = 0
        self._painted_text = {}
        self._editing = ""
        self._layout_cache = {}
        self._height_cache = {}
        self._zoom = None
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.bar = QScrollBar(Qt.Orientation.Vertical, self)
        self.bar.valueChanged.connect(self._scrolled)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setMinimumHeight(120)
        self.editor = QLineEdit(self)
        self.editor.setObjectName("proofreadInlineEditor")
        self.editor.hide()
        self.editor.installEventFilter(self)
        self._metrics()

    # metrics ----------------------------------------------------------
    def _metrics(self):
        """Fonts and row geometry at the current interface zoom."""
        from ..app.ui_zoom import zoom_factor
        zoom = zoom_factor()
        key = (zoom, self.font().key())
        if key == getattr(self, "_metrics_key", None):
            return
        self._metrics_key = key
        self._zoom = zoom
        z = lambda value: max(1, round(value * zoom))
        base = QFont(self.font())
        self.body = QFont(base); self.body.setPixelSize(z(self.BODY_PX))
        self.below = QFont(base); self.below.setPixelSize(z(self.BELOW_PX)); self.below.setWeight(QFont.Weight.DemiBold)
        self.small = QFont(base); self.small.setPixelSize(z(self.SMALL_PX))
        self.label_font = _heavy(QFont(base)); self.label_font.setPixelSize(z(self.LABEL_PX))
        self.change_font = _heavy(QFont(base)); self.change_font.setPixelSize(z(13))
        self.chip_font = _heavy(QFont(base)); self.chip_font.setPixelSize(z(11))
        self.number_font = _heavy(QFont(base)); self.number_font.setPixelSize(z(12))
        self.change_metrics = QFontMetricsF(self.change_font)
        self.chip_metrics = QFontMetricsF(self.chip_font)
        self.mono = QFont(base)
        self.mono.setFamilies([p.strip().strip("'\"") for p in MONO_FONT_STACK.split(",")])
        self.mono.setPixelSize(z(self.SMALL_PX))
        self.body_metrics = QFontMetricsF(self.body)
        self.below_metrics = QFontMetricsF(self.below)
        self._layout_advances = (_font_advance_cache(self.body_metrics), _font_advance_cache(self.below_metrics))
        self.small_metrics = QFontMetricsF(self.small)
        self._speaker_font = QFont(self.small)
        self._speaker_font.setWeight(QFont.Weight.DemiBold)
        self._speaker_metrics = QFontMetricsF(self._speaker_font)
        self.label_metrics = QFontMetricsF(self.label_font)
        self.mono_metrics = QFontMetricsF(self.mono)
        self.PAD = z(8)
        self.LINE = int(self.body_metrics.height() + z(10))
        self.BELOW = int(self.below_metrics.height() + z(8))
        # A proposal is a rounded bubble (2026-11-13): 30 px with 22 px ✓ / ✕ (the draft).
        self.ISSUE = z(40)
        self.DETAIL = int(self.small_metrics.height() + z(8))
        self.ACTION = z(38)
        self.MARK_PAD = z(3)
        self.time_w = self.mono_metrics.horizontalAdvance("00:00:00.0") + z(8)
        self.play_d = z(24)
        self.number_w = self.small_metrics.horizontalAdvance("#0000") + z(6)
        self.speaker_w = z(80)
        self.box_d = z(18)
        self.META_LINE = int(max(self.small_metrics.height(), self.mono_metrics.height()) + z(10))
        self.GAP = z(30)
        # 2026-11-13: select box · number · time on the caption's first line,
        # play · speaker under it; 已写回 · 还原这句 moved under each column.
        self.META_W = int(max(self.box_d + z(8) + self.number_w + self.time_w,
                              self.play_d + z(8) + self.speaker_w))
        self.TEXT_X = int(z(14) + self.META_W + z(16))
        self.COLUMN_GAP = z(30)
        # A small ✎ square (2026-11-13): narrow columns rarely push it to its own line.
        self.EDIT_W = z(22)
        self.editor.setFont(self.body)
        self._layout_cache.clear()

    def changeEvent(self, event):
        super().changeEvent(event)
        from PySide6.QtCore import QEvent
        if event.type() == QEvent.Type.FontChange and self.rows:
            self.apply_ui_zoom(None)

    def apply_ui_zoom(self, _factor):
        """Interface zoom changed: keep the caption at the top in place."""
        anchor = self._top_anchor()
        self._metrics()
        self._layout_rows()
        self._restore_anchor(anchor)
        self._place_editor()

    def _top_anchor(self):
        slot = self._slot_at(0)
        if slot < 0:
            return None
        top = self.offsets[slot]
        span = max(1, self.offsets[slot + 1] - top)
        return self.rows[self._primary(slot)]["cue_id"], (self._offset - top) / span

    def _restore_anchor(self, anchor):
        if anchor is None:
            return
        cue_id, fraction = anchor
        slot = self.slot_of(cue_id)
        if slot < 0:
            return
        top = self.offsets[slot]
        span = max(1, self.offsets[slot + 1] - top)
        self.bar.setValue(int(top + fraction * span))

    # model ------------------------------------------------------------
    def set_rows(self, rows, visible=None):
        self.rows = rows
        self.set_visible(list(range(len(rows))) if visible is None else visible)

    def set_visible(self, visible, gaps=None, changed_ids=None):
        if changed_ids is not None and self.visible == list(visible) and getattr(self, '_raw_gaps', None) == dict(gaps or {}):
            if len(changed_ids) == 1:
                self.refresh_row(next(iter(changed_ids)))
            elif changed_ids:
                self._measure_viewport_rows()
                self._serial += 1
                self.update()
            return
        self._raw_gaps = dict(gaps or {})
        self.visible = list(visible)
        self.slots, self.gaps = self._make_slots(self.visible, dict(gaps or {}))
        self._slot_by_key = {}
        for slot, members in enumerate(self.slots):
            for index in members:
                if index is not None:
                    self._slot_by_key.setdefault(self.rows[index]["cue_id"], slot)
        self._layout_rows(None, changed_ids)

    def set_paired(self, paired):
        """Source and translation side by side (2026-11-13); takes effect at
        the next ``set_rows`` / ``set_visible``."""
        paired = bool(paired)
        if paired != self.paired:
            self.paired = paired
            self._layout_cache.clear()
            self._height_cache.clear()

    def _make_slots(self, visible, gaps):
        """(left, right) row indexes per painted slot and the hidden-speaker
        bands moved onto those slots. Unpaired: one listed row per slot.
        Paired: a translation joins its source caption's slot; a listed row
        brings its partner along as context even when the filter left it out."""
        if not self.paired:
            return [(index, None) for index in visible], gaps
        rows = self.rows
        sources, translations = {}, {}
        for index, row in enumerate(rows):
            if _is_translation_row(row):
                owner = row.get("source_cue_id") or ""
                if owner:
                    translations.setdefault(owner, index)
            else:
                sources.setdefault(row["cue_id"], index)
        slots, where, mapping = [], {}, {}
        for position, index in enumerate(visible):
            row = rows[index]
            if index in where:
                mapping[position] = where[index]
                continue
            if _is_translation_row(row):
                owner = sources.get(row.get("source_cue_id") or "")
                if owner is not None and owner in where and slots[where[owner]][1] is None:
                    slot = where[owner]
                    slots[slot] = (owner, index)
                elif owner is not None and owner not in where and translations.get(rows[owner]["cue_id"]) == index:
                    slot = len(slots)
                    slots.append((owner, index))
                    where[owner] = slot
                else:
                    slot = len(slots)
                    slots.append((None, index))
            else:
                partner = translations.get(row["cue_id"])
                if partner is not None and partner in where:
                    partner = None  # already shown with another caption
                slot = len(slots)
                slots.append((index, partner))
                if partner is not None:
                    where[partner] = slot
            where[index] = slot
            mapping[position] = slot
        moved = {}
        for position, gap in gaps.items():
            slot = mapping.get(position, len(slots))
            if slot in moved:
                merged = moved[slot]
                merged["count"] += gap["count"]
                for speaker, name in zip(gap["speakers"], gap["names"]):
                    if speaker not in merged["speakers"]:
                        merged["speakers"].append(speaker)
                        merged["names"].append(name)
            else:
                moved[slot] = dict(gap, names=list(gap["names"]), speakers=list(gap["speakers"]))
        return slots, moved

    def _primary(self, slot):
        left, right = self.slots[slot]
        return left if left is not None else right

    def _members(self, slot):
        """[(row, column)] painted in ``slot``: column 0 is the source side."""
        left, right = self.slots[slot]
        out = []
        if left is not None:
            out.append((self.rows[left], self._row_column(self.rows[left])))
        if right is not None:
            out.append((self.rows[right], 1 if self.paired else 0))
        return out

    def _row_column(self, row):
        return 1 if self.paired and _is_translation_row(row) else 0

    def _column_width(self):
        full = self._text_width()
        if not self.paired:
            return full
        return max(100.0, (full - self.COLUMN_GAP) / 2)

    def _column_x(self, column):
        return float(self.TEXT_X) if not column else self.TEXT_X + self._column_width() + self.COLUMN_GAP

    def _row_width(self, row):
        return self._column_width()

    def column_geometry(self):
        """[(x, width)] of the text columns, for the header above the list."""
        if not self.paired:
            return [(float(self.TEXT_X), self._text_width())]
        return [(self._column_x(0), self._column_width()), (self._column_x(1), self._column_width())]

    def _row_at(self, slot, x):
        members = self._members(slot)
        if len(members) == 1 or not self.paired:
            return members[0][0]
        return members[1][0] if x >= self._column_x(1) - self.COLUMN_GAP / 2 else members[0][0]

    def _gap_before(self, slot):
        return self.GAP if slot in self.gaps else 0

    def _gap_after(self, slot):
        return self.GAP if slot == len(self.slots) - 1 and len(self.slots) in self.gaps else 0

    def row_by_id(self, cue_id):
        return next((row for row in self.rows if row["cue_id"] == cue_id), None)

    def _visible_issues(self, row):
        return [(index, issue) for index, issue in enumerate(row["issues"])
                if issue_enabled(issue, self.stutter, row['base']) and not (issue["stale"] and issue.get("hidden"))]

    def _text_width(self):
        return max(120.0, self._right() - self.TEXT_X - round(10 * (self._zoom or 1)))

    def groups(self, row):
        return issue_groups(row, self.terms, self.stutter)

    def _hits(self, row):
        needle = self.find.get("needle") or ""
        return find_spans(row["base"], needle) if needle else []

    def _marks(self, row, groups=None):
        """Inline marks: search hits, changes made here, then proposals by
        priority — one mark per real change of a proposal."""
        text = row["base"]
        marks = []
        replace = self.find.get("replace")
        excluded = self.find.get("excluded") or ()
        for start, end in self._hits(row):
            out = (row["cue_id"], start) in excluded
            style = ("find_excluded" if out else "find_replace") if replace is not None else "find"
            below = (tr("不替换") if out else (replace if replace else tr("删去"))) if replace is not None else ""
            marks.append(dict(start=start, end=end, below=below, style=style, ref=start))
        taken = [(mark["start"], max(mark["end"], mark["start"] + 1)) for mark in marks]
        for mark in applied_marks(row.get("origin", text), text):
            if not any(a < max(mark["end"], mark["start"] + 1) and mark["start"] < b for a, b in taken):
                marks.append(mark)
                taken.append((mark["start"], max(mark["end"], mark["start"] + 1)))
        groups = self.groups(row) if groups is None else groups
        group_by_part = {index: group for group in groups for index in group["parts"]}
        ranked = sorted(self._visible_issues(row), key=lambda pair: (PRIORITY.get(pair[1]["kind"], 8), pair[0]))
        for index, issue in ranked:
            if issue["stale"] or issue["checked"] and issue["kind"] == "suspect":
                continue
            group = group_by_part.get(index)
            if issue["kind"] == "suspect":
                spans = [(issue["span"][0], issue["span"][1], "")]
                style = "suspect"
            elif issue["checked"]:
                spans = suggestion_marks(text, issue)
                # Shown by the applied diff already when it came from this page.
                if any(any(a < max(end, start + 1) and start < b for a, b in taken) for start, end, _ in spans):
                    for mark in marks:
                        if mark["style"] == "applied" and any(
                                mark["start"] < max(end, start + 1) and start < max(mark["end"], mark["start"] + 1)
                                for start, end, _ in spans):
                            mark["ref"] = index
                    continue
                style = "applied"
            else:
                spans = suggestion_marks(text, issue)
                # A name the library already knows is not marked as an error.
                style = ("dismissed" if issue["reviewed"] else
                         "pending" if group is not None and group["pending"] else "suggest")
            for start, end, below in spans:
                kind = style
                if style not in {"suspect", "applied"}:
                    if issue["replacement"] == "" or start < end and below == "":
                        kind += "_delete"
                        below = tr("删去")
                    elif start == end:
                        kind += "_insert"
                if any(a < max(end, start + 1) and start < b for a, b in taken):
                    continue
                taken.append((start, max(end, start + 1)))
                marks.append(dict(start=start, end=end, below=below, style=kind, ref=index))
        return marks

    def _row_key(self, row, width=None):
        needle = self.find.get("needle")
        has_hit = needle and needle.casefold() in row["base"].casefold()
        return (row["cue_id"], row["base"], row.get("origin"), self._zoom,
                int(self._row_width(row) if width is None else width), self.stutter,
                bool(row.get("review_retained") and not row.get("review_dismissed")),
                self.terms.version, needle if has_hit else None, self.find.get("replace") if has_hit else None,
                tuple(sorted(start for cue, start in self.find.get("excluded") or () if cue == row["cue_id"])) if has_hit else (),
                tuple(sorted(str(index) for cue, index in self.expanded if cue == row["cue_id"])),
                row.get('group_first', True), row.get('group_last', True), row.get('translation_missing', False),
                self.paired, row["cue_id"] in getattr(self, "held_ids", ()),
                tuple((i["kind"], i["span"], i["checked"], i["stale"], i["reviewed"], i["replacement"],
                       i.get("default")) for i in row["issues"]))

    def _row_layout(self, row):
        width = self._row_width(row)
        key = self._row_key(row, width)
        cached = self._layout_cache.get(row["cue_id"])
        if cached is not None and cached[0] == key:
            return cached[1]
        groups = self.groups(row)
        units = line_units(row["base"], self._marks(row, groups))
        lines = wrap_units(units, width, self.body_metrics, self.below_metrics, self.MARK_PAD,
                           advances=self._layout_advances)
        heights = [self.LINE + (self.BELOW if any(u["mark"] is not None and (u["below"] or u["mark"]["style"].endswith("_delete"))
                                                  for u in line) else 0) for line in lines]
        last_end = (lines[-1][-1]["x"] + lines[-1][-1]["w"]) if lines and lines[-1] else 0.0
        gap = round(12 * (self._zoom or 1))
        edit_newline = last_end + gap + self.EDIT_W > width
        if edit_newline:
            heights.append(self.LINE)
        entries = []
        for group in groups:
            entries.append(("group", group))
            if self._expansion_key(row, group['parts'][0]) in self.expanded or (row['cue_id'],group['parts'][0]) in self.expanded:
                entries.extend(("detail", (group, line)) for line in self._detail_lines(row, group))
        for index, issue in self._visible_issues(row):
            if issue["kind"] == "suspect" and not issue["stale"]:
                entries.append(("suspect", index))
        if row.get('translation_missing') and not self.paired:
            entries.append(('missing', None))
        layout = dict(lines=lines, heights=heights, edit_newline=edit_newline, last_end=last_end, entries=entries)
        self._layout_cache[row["cue_id"]] = (key, layout)
        while len(self._layout_cache) > 1024:
            self._layout_cache.pop(next(iter(self._layout_cache)))
        return layout

    @staticmethod
    def _expansion_key(row, index):
        issue = row['issues'][index]
        return row['cue_id'], issue.get('proposal_id', index)

    def _detail_lines(self, row, group):
        """Why a group is proposed, one line per source: shown under 详情."""
        lines = []
        issues = [row["issues"][index] for index in group["parts"]]
        for index, issue in zip(group["parts"], issues):
            label = tr(KIND_LABELS.get(issue["kind"], issue["kind"]))
            if issue["replacement"] == "":
                change = tr("删去「{word}」", word=issue["original"])
            else:
                change = change_summary(issue["original"], issue["replacement"])
            reason = tr(issue["reason"]) if issue.get("reason") else tr(KIND_TIPS.get(issue["kind"], ""))
            text = f"{label}：{change}"
            if reason:
                text += " · " + reason
            if issue.get("evidence"):
                text += " · " + str(issue["evidence"])
            provenance = issue.get("provenance")
            lines.append(dict(text=text, index=index, option=group["options"]))
            if provenance:
                lines.append(dict(text=tr("来源：{origin}", origin=provenance["source"]), index=None))
                lines.append(dict(text=tr("原词「{original}」→目标「{target}」", original=issue["original"],
                                          target=issue["replacement"]), index=None))
                lines.append(dict(text=tr("命中规则：{rule}", rule=provenance["rule"]), index=None))
        if group["name"]:
            label = tr(self.terms.label(group["name"]))
            if group["pending"] and not group["options"]:
                lines.append(dict(text=tr("「{name}」是所选词库里的{label}；改后不在词库里，先试听再决定", name=group["name"],
                                          label=label), index=None))
            else:
                lines.append(dict(text=tr("「{name}」是所选词库里的{label}", name=group["name"], label=label), index=None))
        if group["formed"] and group["formed"] != group["name"]:
            lines.append(dict(text=tr("这几处一起改，正好是词库里的{label}「{name}」", name=group["formed"],
                                      label=tr(self.terms.label(group["formed"]))), index=None))
        if len(issues) > 1 and not group["options"] and len({issue["kind"] for issue in issues}) > 1:
            lines.append(dict(text=tr("各来源只说明自己那几个字，不代表整个词都得到确认"), index=None))
        lines.append(dict(text=tr("手动改写这一处…"), index=None, manual=True))
        if row.get('source_text'):
            lines.append(dict(text=tr('对应原文：{text}', text=row['source_text']), index=None))
        return lines

    def _meta_lines(self, row):
        """Lines of the meta column: box · number · time, then play · speaker."""
        return 2

    def _has_status(self, row):
        """已写回 · 还原这句, expired proposals or 忽略本行建议 under the text."""
        return bool(row["base"] != row.get("origin", row["base"]) or any(issue["stale"] for issue in row["issues"])
                    or self._row_ignore_shown(row) or row.get('association_missing')
                    or row["cue_id"] in getattr(self, "held_ids", ()))

    def _held_note(self, row):
        """Why an edited caption is still in a list it no longer matches."""
        if row["cue_id"] not in getattr(self, "held_ids", ()):
            return ""
        return tr("已还原 · 切换筛选后移出") if row["base"] == row.get("origin", row["base"]) else tr("切换筛选后移出")

    def _row_ignore_shown(self, row):
        """忽略本行建议 for a retained caption, unless its one open bubble's ✕
        already does exactly that."""
        if not row.get('review_retained') or row.get('review_dismissed'):
            return False
        open_groups = [g for g in self.groups(row) if g["state"] == "open" and not g["reviewed"]]
        return len(open_groups) != 1

    def _row_height(self, row):
        key = (self._metrics_key, self._row_key(row))
        geometry = self._height_geometry(row)
        cached = self._height_cache.get(row['cue_id'])
        if cached is not None and cached[0] == key and cached[2] == geometry:
            return cached[1]
        layout = self._row_layout(row)
        text = max(sum(layout["heights"]), self.LINE)
        text += sum(self.ISSUE if kind != "detail" else self.DETAIL for kind, _value in layout["entries"])
        if self._remember_action(row) is not None:
            text += self.ACTION
        if self._has_status(row):
            text += self.ISSUE
        meta = self.LINE + self.META_LINE * (self._meta_lines(row) - 1)
        height = (self.PAD if row.get('group_first', True) else 0) + max(text, meta) + (self.PAD if row.get('group_last', True) else 0)
        self._height_cache[row['cue_id']] = key, height, geometry
        while len(self._height_cache) > 32768:
            self._height_cache.pop(next(iter(self._height_cache)))
        return height

    def _height_geometry(self, row):
        return bool(self._remember_action(row)), self._has_status(row), self._meta_lines(row)

    def _remember_action(self, row):
        # Word segmentation can initialize a large dictionary. Layout/paint
        # must only read the result prepared by the local-check worker.
        identity = (row.get("origin", row["base"]), row["base"])
        pair = row.get('_remember_pair') if row.get('_remember_input') == identity else None
        if pair is None or row.get("remembered") == pair:
            return None
        return pair

    def _slot_height(self, slot):
        return (self._gap_before(slot) + max(self._row_height(row) for row, _column in self._members(slot))
                + self._gap_after(slot))

    def _layout_rows(self, previous=None, changed_ids=None):
        self._metrics()
        width = self._column_width()
        self._layout_width = width
        estimate = self.PAD * 2 + self.LINE + self.META_LINE
        heights = []
        for slot in range(len(self.slots)):
            height = 0
            for row, _column in self._members(slot):
                cached = self._height_cache.get(row['cue_id'])
                key = (self._metrics_key, self._row_key(row, width))
                height = max(height, cached[1] if cached is not None and cached[0] == key else estimate)
            heights.append(self._gap_before(slot) + self._gap_after(slot) + height)
        self.heights = heights
        self.offsets = [0]
        for height in self.heights:
            self.offsets.append(self.offsets[-1] + height)
        self._sync_bar()
        self._measure_viewport_rows()
        columns = (self.paired, tuple(round(x) for column in self.column_geometry() for x in column))
        if columns != self._columns_seen:
            self._columns_seen = columns
            self.columns_changed.emit()
        self.update()

    def _measure_viewport_rows(self):
        """Shape only the rows about to be painted; keep the scroll anchor stable."""
        if not self.slots:
            return
        anchor = self._top_anchor()
        first = max(0, self._slot_at(0))
        changes = {}
        end = self._offset + self.height() + self.LINE*3
        for slot in range(first, min(len(self.slots), first+64)):
            if self.offsets[slot] > end:
                break
            value = self._slot_height(slot)
            if value != self.heights[slot]:
                changes[slot] = value
        if changes:
            for slot, value in changes.items():
                self.heights[slot] = value
            self.offsets = [0]
            for height in self.heights:
                self.offsets.append(self.offsets[-1] + height)
            self._sync_bar()
            self._restore_anchor(anchor)

    def refresh_row(self, cue_id):
        """Re-measure one caption; the others keep their cached layout."""
        if not cue_id:
            self._layout_rows()
            return
        slot = self.slot_of(cue_id)
        if slot < 0:
            self.update()
            return
        height = self._slot_height(slot)
        delta = height - self.heights[slot]
        if delta:
            self.heights[slot] = height
            for index in range(slot + 1, len(self.offsets)):
                self.offsets[index] += delta
            self._sync_bar()
        self._serial += 1
        self.update()

    # geometry ---------------------------------------------------------
    def _sync_bar(self):
        self._serial += 1
        total = self.offsets[-1] if self.offsets else 0
        self.bar.setRange(0, max(0, total - self.height()))
        self.bar.setPageStep(max(1, self.height()))
        self.bar.setSingleStep(max(20, self.LINE))
        self.bar.setVisible(total > self.height())
        width = max(10, round(10 * (self._zoom or 1)))
        self.bar.setGeometry(self.width() - width, 0, width, self.height())
        self._offset = self.bar.value()
        self._place_editor()

    def _scrolled(self, value):
        self._serial += 1
        self._offset = int(value)
        self._place_editor()
        self.update()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if event.oldSize().width() != event.size().width():
            anchor = self._top_anchor()
            self._layout_rows()
            self._restore_anchor(anchor)
        else:
            self._sync_bar()

    def wheelEvent(self, event):
        from ..design.smooth_scroll import glide_wheel
        glide_wheel(self.bar, event, self.LINE * 3)   # 2026-11-18: glides like every other list

    def _slot_at(self, y):
        y = int(y) + self._offset
        slot = bisect.bisect_right(self.offsets, y) - 1
        return slot if 0 <= slot < len(self.slots) else -1

    def slot_of(self, cue_id):
        return self._slot_by_key.get(cue_id, -1)

    def ensure_visible(self, cue_id):
        slot = self.slot_of(cue_id)
        if slot < 0:
            return
        top, bottom = self.offsets[slot], self.offsets[slot + 1]
        if top < self.bar.value():
            self.bar.setValue(top)
        elif bottom > self.bar.value() + self.height():
            self.bar.setValue(bottom - self.height())

    def _right(self):
        # Always leave the scroll bar's room: measuring with and without it
        # made rows reflow when it appeared, and text ran under it.
        return self.width() - round(16 * (self._zoom or 1))

    def _text_rect(self, slot, row=None):
        y = self.offsets[slot] - self._offset + self._gap_before(slot) + self.PAD
        row = self.rows[self._primary(slot)] if row is None else row
        return QRectF(self._column_x(self._row_column(row)), y, self._column_width(), self.LINE)

    # editing ----------------------------------------------------------
    def start_edit(self, cue_id, text, select=None):
        slot = self.slot_of(cue_id)
        if slot < 0:
            return
        self.ensure_visible(cue_id)
        caret, self._edit_caret = getattr(self, "_edit_caret", None), None
        if select is None and caret is not None and caret[0] == cue_id:
            select = (caret[1], caret[1])
        self._editing = cue_id
        self.current = cue_id
        self.editor.setText(text)
        self._place_editor()
        self.editor.show()
        self.editor.setFocus()
        if select is not None and 0 <= select[0] <= select[1] <= len(text):
            # 只改这一处: the characters chosen in the list stay chosen.
            self.editor.setSelection(select[0], select[1] - select[0])
        else:
            self.editor.end(False)

    # selection --------------------------------------------------------
    def selection(self):
        """(cue_id, start, end, text) of the characters selected with the
        mouse in a caption, or None. Only the caption's own text can be
        selected, never a proposal written under it."""
        if self._selection is None:
            return None
        cue_id, anchor, caret = self._selection
        row = self.row_by_id(cue_id)
        if row is None or anchor == caret:
            return None
        start, end = sorted((anchor, caret))
        end = min(end, len(row["base"]))
        if start >= end:
            return None
        return cue_id, start, end, row["base"][start:end]

    def select_text(self, cue_id, start, end):
        row = self.row_by_id(cue_id)
        if row is None:
            return
        start, end = max(0, int(start)), min(len(row["base"]), int(end))
        self._selection = (cue_id, start, end) if start < end else None
        self.selection_changed.emit()
        self.update()

    def clear_selection(self):
        if self._selection is not None:
            self._selection = None
            self.selection_changed.emit()
            self.update()

    def _char_at(self, cue_id, pos, clamp=False):
        """Caret position (between characters) in ``cue_id``'s caption at
        ``pos``, from the last paint; None outside its text."""
        lines = self._chars.get(cue_id)
        if not lines:
            return None
        y, x = pos.y(), pos.x()
        # Only the caption's own line counts; the proposals written under
        # it are not caption text (a drag may still pass over them).
        line = next((entry for entry in lines if entry[0] <= y < (entry[2] if clamp else entry[1])), None)
        if line is None:
            if not clamp:
                return None
            line = lines[0] if y < lines[0][0] else lines[-1]
        boxes = line[3]
        if not boxes:
            return None
        if not clamp and not (boxes[0][0] - 4 <= x <= boxes[-1][1] + 4):
            return None
        for left, right, index in boxes:
            if x < (left + right) / 2:
                return index
        return boxes[-1][2] + 1

    def editing(self):
        return self._editing

    def _place_editor(self):
        if not self._editing:
            return
        slot = self.slot_of(self._editing)
        if slot < 0:
            self.cancel_edit()
            return
        rect = self._text_rect(slot, self.row_by_id(self._editing))
        pad = round(6 * (self._zoom or 1))
        right = rect.right() + pad if self.paired else self._right()
        self.editor.setGeometry(int(rect.left()) - pad, int(rect.top()), int(right - rect.left()) - pad,
                                int(self.LINE))

    def _commit_edit(self):
        cue_id, text = self._editing, self.editor.text()
        self._editing = ""
        self.editor.hide()
        self.setFocus()
        if cue_id:
            self.edit_committed.emit(cue_id, text)

    def cancel_edit(self):
        self._editing = ""
        self.editor.hide()
        self.setFocus()

    def commit_pending_edit(self):
        if self._editing:
            self._commit_edit()

    def eventFilter(self, watched, event):
        from PySide6.QtCore import QEvent
        if watched is self.editor:
            if event.type() == QEvent.Type.KeyPress and event.key() == Qt.Key.Key_Escape:
                self.cancel_edit()
                return True
            if event.type() == QEvent.Type.KeyPress and event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                # QLineEdit passes Return on to its parent, whose own Return
                # means "edit this row": consume it so Enter only commits.
                self._commit_edit()
                return True
            if event.type() == QEvent.Type.FocusOut and self._editing:
                QTimer.singleShot(0, self.commit_pending_edit)
        return super().eventFilter(watched, event)

    # mouse ------------------------------------------------------------
    def _target_at(self, pos):
        if self._painted_serial != self._serial and self.isVisible():
            self.repaint()
        for rect, action, cue_id, index in reversed(self._hit_boxes):
            if rect.contains(pos):
                return action, cue_id, index
        return None

    def mouseMoveEvent(self, event):
        press = self._press
        if press is not None and event.buttons() & Qt.MouseButton.LeftButton:
            if not press["dragging"] and (event.position() - press["pos"]).manhattanLength() >= \
                    QApplication.startDragDistance():
                press["dragging"] = True
            if press["dragging"] and press["char"] is None:
                return  # started off the caption (a proposal line): neither a click nor a selection
            if press["dragging"]:
                caret = self._drag_caret(press["cue_id"], event.position())
                if caret is not None and press["char"] is not None:
                    self._selection = (press["cue_id"], press["char"], caret)
                    self.update()
                return
        slot = self._slot_at(event.position().y())
        if slot != self._hover:
            self._hover = slot
            self.update()
        target = self._target_at(event.position())
        self._hover_target = target
        self.setCursor(Qt.CursorShape.IBeamCursor if target and target[0] in {"text"}
                       else Qt.CursorShape.PointingHandCursor if target else Qt.CursorShape.ArrowCursor)
        tip = ""
        row = self.row_by_id(target[1]) if target else None
        if target and target[0] == "kind" and row is not None and 0 <= target[2] < len(row["issues"]):
            issue = row["issues"][target[2]]
            group = group_of(row, target[2], self.terms, self.stutter)
            kinds = [row["issues"][i]["kind"] for i in group["parts"]] if group else [issue["kind"]]
            tip = "\n".join(dict.fromkeys(tr(KIND_TIPS.get(kind, "")) for kind in kinds))
            if issue.get("evidence"):
                tip += "\n" + issue["evidence"]
        elif target and target[0] == "mark" and row is not None:
            index = target[2]
            if isinstance(index, int) and 0 <= index < len(row["issues"]):
                issue = row["issues"][index]
                group = group_of(row, index, self.terms, self.stutter)
                whole = (group is not None and len(group["parts"]) > 1 and not group["options"])
                tip = (tr("已写回工程：「{old}」→「{new}」；点一下取消（可撤销），右键可批量替换", old=issue["original"],
                          new=issue["replacement"]) if issue["checked"] else
                       tr("建议：「{old}」→「{new}」；点一下采用（直接写回工程），右键可批量替换", old=issue["original"],
                          new=issue["replacement"]))
                if whole:
                    tip += "\n" + tr("这一处和同一个词里的其他建议是一组，会一起采用或取消")
                tip += "\n" + tr("拖动鼠标可以选字")
            else:
                tip = tr("在本页改过；右键可把同样的改法用到全工程")
        elif target and target[0] == "find" and row is not None:
            excluded = (row["cue_id"], target[2]) in (self.find.get("excluded") or ())
            tip = tr("已排除：这一处不替换；点一下恢复") if excluded else tr("会被替换；点一下排除这一处")
        elif target and target[0] == "text":
            tip = tr("拖动鼠标选字，右键可批量替换相同文字；双击直接修改这句字幕")
        elif target and target[0] == "ignore":
            tip = tr("不采用这一行的建议（不改字幕，只把它们标为已看过）")
        elif target and target[0] == "ignore_group":
            tip = tr("不采用这组建议（不改字幕，只把它标为已看过）")
        elif target and target[0] == "check":
            tip = tr("采用这组建议（直接写回工程）；已采用时再点一下取消")
        elif target and target[0] == "detail":
            tip = tr("展开或收起这组建议的来源和理由")
        elif target and target[0] == "reveal":
            tip = tr("重新显示这些说话人的字幕")
        if row is not None and row.get('layer_label'):
            tip += '\n' + row['layer_label'] + ' · ' + row.get('track_label', '')
            if row.get('source_text'):
                tip += '\n' + tr('对应原文：{text}', text=row['source_text'])
        if self.toolTip() != tip:
            self.setToolTip(tip)

    def leaveEvent(self, event):
        self._hover_target = None
        self._hover = -1
        self.update()

    # Hit boxes over the caption's own characters: a press there may become
    # a text selection, so they act on release (a click), never on press.
    TEXT_TARGETS = frozenset({"text", "mark", "find"})

    def _in_band(self, slot, y):
        """True when ``y`` (widget coordinates) is on a hidden-speaker band of ``slot``."""
        top = self.offsets[slot] - self._offset
        bottom = self.offsets[slot + 1] - self._offset
        return y < top + self._gap_before(slot) or y >= bottom - self._gap_after(slot)

    def mousePressEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton:
            return
        slot = self._slot_at(event.position().y())
        if slot < 0:
            return
        target = self._target_at(event.position())
        if self._in_band(slot, event.position().y()):
            if target is not None and target[0] == "reveal":
                self.reveal_requested.emit(tuple(self.gaps.get(target[2], {}).get("speakers", ())))
            return
        row = self._row_at(slot, event.position().x())
        self.current = row["cue_id"]
        self._press = None
        if target is None or target[0] == "rowcheck":
            # One box per caption; the page toggles the caption's whole group.
            self.row_toggled.emit(self.rows[self._primary(slot)]["cue_id"])
            self.setFocus()
            self.update()
            return
        if target is not None and target[0] not in self.TEXT_TARGETS:
            action, cue_id, index = target
            if action == "play":
                self.play_requested.emit(cue_id)
            elif action == "edit":
                # The editor takes focus; taking it back here closed it
                # again at once ("修改 does nothing", 2026-10-10).
                self.edit_requested.emit(cue_id)
                self.update()
                return
            elif action in {"check", "option"} and isinstance(index, int) and index >= 0:
                self.issue_toggled.emit(cue_id, index)
            elif action == "detail" and isinstance(index, int):
                key = self._expansion_key(self.row_by_id(cue_id), index)
                self.expanded.symmetric_difference_update({key})
                self.refresh_row(cue_id)
            elif action == "ignore" and isinstance(index, int):
                self.group_dismissed.emit(cue_id, index)
            elif action == "ignore_group" and isinstance(index, int):
                self.group_ignored.emit(cue_id, index)
            elif action == "manual" and isinstance(index, int):
                self.group_manual.emit(cue_id, index)
                return
            elif action == "remember":
                self.remember_requested.emit(cue_id)
            elif action == "revert":
                self.revert_requested.emit(cue_id)
        else:
            char = self._char_at(row["cue_id"], event.position())
            if char is None and target is not None and target[0] == "text":
                char = self._char_at(row["cue_id"], event.position(), clamp=True)
            selection = self.selection()
            if (event.modifiers() & Qt.KeyboardModifier.ShiftModifier and selection is not None
                    and selection[0] == row["cue_id"] and char is not None):
                self._selection = (row["cue_id"], self._selection[1], char)
                self.selection_changed.emit()
            else:
                self._press = dict(pos=QPointF(event.position()), cue_id=row["cue_id"], char=char, target=target,
                                   dragging=False)
        self.setFocus()
        self.update()

    def _drag_caret(self, cue_id, pos):
        lines = self._chars.get(cue_id)
        row = self.row_by_id(cue_id)
        if not lines or row is None:
            return None
        if pos.y() < lines[0][0]:
            return 0
        if pos.y() >= lines[-1][2]:
            return len(row["base"])
        caret = self._char_at(cue_id, pos, clamp=True)
        return len(row["base"]) if caret is None else caret

    def mouseReleaseEvent(self, event):
        press, self._press = self._press, None
        if press is None or event.button() != Qt.MouseButton.LeftButton:
            return
        if press["dragging"]:
            self.selection_changed.emit()
            return
        # A click on the caption: deselect, then act on what was clicked.
        self.clear_selection()
        target = press["target"]
        if target is None:
            return
        action, cue_id, index = target
        if action == "mark" and isinstance(index, int) and index >= 0:
            self.issue_toggled.emit(cue_id, index)
        elif action == "find" and isinstance(index, int):
            self.hit_toggled.emit(cue_id, index)

    def mouseDoubleClickEvent(self, event):
        target = self._target_at(event.position())
        if target is not None and target[0] in {'check', 'mark', 'option'}:
            # Qt sends press/release/doubleClick/release for two quick clicks.
            # Treat the second press as its own toggle, once, without a timer
            # that would swallow a legitimate adopt/revert sequence.
            self.mousePressEvent(event)
            return
        slot = self._slot_at(event.position().y())
        if slot >= 0 and self._in_band(slot, event.position().y()):
            return
        if slot >= 0 and (target is None or target[0] in {"text", "kind", "find"}):
            cue_id = target[1] if target is not None and target[1] else self._row_at(slot, event.position().x())["cue_id"]
            char = self._char_at(cue_id, event.position())
            # The editor opens with the caret where the caption was clicked.
            self._edit_caret = (cue_id, char) if char is not None else None
            self.edit_requested.emit(cue_id)

    def contextMenuEvent(self, event):
        slot = self._slot_at(event.pos().y())
        if slot < 0 or self._in_band(slot, event.pos().y()):
            return
        row = self._row_at(slot, event.pos().x())
        self.current = row["cue_id"]
        selection = self.selection()
        if selection is not None and selection[0] != row["cue_id"]:
            self.clear_selection()  # the menu is about the row under the mouse
        self.update()
        target = self._target_at(QPointF(event.pos()))
        self.context_requested.emit(row["cue_id"], target, event.globalPos())
        event.accept()

    def keyPressEvent(self, event):
        if self._editing:
            super().keyPressEvent(event)
            return
        mods = event.modifiers()
        key = event.key()
        if key == Qt.Key.Key_R and mods == Qt.KeyboardModifier.ShiftModifier:
            self.adopt_requested.emit()
            event.accept()
            return
        if key == Qt.Key.Key_A and mods & Qt.KeyboardModifier.ControlModifier:
            self.rows_select_all.emit()
            return
        from PySide6.QtGui import QKeySequence
        if event.matches(QKeySequence.StandardKey.Copy) and self.selection() is not None:
            QApplication.clipboard().setText(self.selection()[3])
            return
        if key == Qt.Key.Key_Escape and self._selection is not None:
            self.clear_selection()
            return
        # 4-key speed review (2026-11-25): Tab/N/P jump strictly across pending rows,
        # A / 1-9 adopt & advance, D ignore & advance, E inline edit, T quick capture.
        if key == Qt.Key.Key_Backtab or (key == Qt.Key.Key_Tab and mods == Qt.KeyboardModifier.ShiftModifier):
            self.next_pending_requested.emit(True)
            event.accept()
            return
        if key == Qt.Key.Key_Tab and mods == Qt.KeyboardModifier.NoModifier:
            self.next_pending_requested.emit(False)
            event.accept()
            return
        if mods == Qt.KeyboardModifier.NoModifier:
            if key == Qt.Key.Key_N:
                self.next_pending_requested.emit(False)
                event.accept()
                return
            if key == Qt.Key.Key_P:
                self.next_pending_requested.emit(True)
                event.accept()
                return
            if key == Qt.Key.Key_T:
                self.quick_capture_requested.emit()
                event.accept()
                return
            if self.current:
                if key == Qt.Key.Key_A:
                    self.adopt_option_requested.emit(-1)
                    event.accept()
                    return
                if Qt.Key.Key_1 <= key <= Qt.Key.Key_9:
                    self.adopt_option_requested.emit(int(key - Qt.Key.Key_1))
                    event.accept()
                    return
                if key == Qt.Key.Key_D:
                    self.dismiss_current_requested.emit()
                    event.accept()
                    return
                if key == Qt.Key.Key_E:
                    self.edit_requested.emit(self.current)
                    event.accept()
                    return
        slot = self.slot_of(self.current)
        if key in (Qt.Key.Key_Down, Qt.Key.Key_Up) and self.slots:
            slot = max(0, min(len(self.slots) - 1, slot + (1 if key == Qt.Key.Key_Down else -1)))
            self.current = self.rows[self._primary(slot)]["cue_id"]
            self.ensure_visible(self.current)
            self.update()
            return
        if self.current and key in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_F2):
            self.edit_requested.emit(self.current)
            return
        if self.current and key == Qt.Key.Key_Space:
            self.play_requested.emit(self.current)
            return
        super().keyPressEvent(event)

    # painting ---------------------------------------------------------
    def _kind_color(self, theme, kind):
        return {"term": theme.danger, "near": theme.warning, "ai": theme.accent, "ai_review": theme.accent,
                "consistency": theme.info, "evidence": theme.warning,
                "association": theme.info, "stutter": theme.warning, "merge": theme.text_muted,
                "suspect": theme.warning}.get(kind, theme.text_secondary)

    def paintEvent(self, event):
        self._measure_viewport_rows()
        theme = _theme()
        colors = mark_colors(theme)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        self._hit_boxes = []
        if self._press is None or not self._press.get("dragging"):
            self._chars = {}  # a drag keeps measuring against the row it started in
        self._painted_serial = self._serial
        z = lambda value: max(1, round(value * (self._zoom or 1)))
        right = self._right()
        if not self.slots:
            top = 0
            if 0 in self.gaps:
                self._paint_band(painter, QRectF(0, 0, right, self.GAP), 0, theme)
                top = self.GAP
            painter.setFont(self.body)
            painter.setPen(QColor(theme.text_muted))
            painter.drawText(QRectF(24, top + 24, self.width() - 48, self.height() - top - 24),
                             int(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop | Qt.TextFlag.TextWordWrap),
                             self.empty_text)
            painter.end()
            return
        first = max(0, self._slot_at(0))
        keys_of = lambda slot: {row["cue_id"] for row, _column in self._members(slot)}
        is_hot = lambda slot: slot == self._hover or self.current in keys_of(slot)
        for slot in range(first, len(self.slots)):
            top = self.offsets[slot] - self._offset
            if top > self.height():
                break
            members = self._members(slot)
            row = members[0][0]
            keys = keys_of(slot)
            band = self._gap_before(slot)
            if band:
                self._paint_band(painter, QRectF(0, top, right, band), slot, theme)
            after = self._gap_after(slot)
            if after:
                self._paint_band(painter, QRectF(0, top + self.heights[slot] - after, right, after),
                                 len(self.slots), theme)
            top += band
            height = self.heights[slot] - band - after
            rect = QRectF(0, top, right, height)
            # Soft fills, no frames (2026-10-23): the current caption is tinted,
            # the hovered one lifted; a hairline only between plain rows.
            current = self.current in keys
            # The draft: open proposals tint the row; the current caption gets
            # a warm fill inside an accent outline; plain rows a hairline.
            waiting = any(group["state"] == "open" and not group["reviewed"]
                          for member, _column in members for group in self.groups(member))
            if current:
                painter.setPen(QPen(QColor(theme.accent), max(1.5, 2.0 * (self._zoom or 1))))
                painter.setBrush(QColor(blend_hex(theme.surface, theme.accent, 0.09)))
                painter.drawRoundedRect(rect.adjusted(z(5), z(2), -z(5), -z(2)), z(14), z(14))
            elif slot == self._hover or waiting:
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor(blend_hex(theme.surface, theme.text, 0.035) if slot == self._hover
                                        else blend_hex(theme.surface, theme.warning, 0.03)))
                painter.drawRect(rect)
            if not current and slot and not band and not (self.current in keys_of(slot - 1)):
                painter.fillRect(QRectF(0, top, right, 1), QColor(blend_hex(theme.surface, theme.text, 0.075)))
            y = top + self.PAD
            line_h = self.LINE
            # meta: select box · number · time, then play · speaker (2026-11-13)
            x = z(14)
            box = self._box(painter, x, QRectF(x, y, self.META_W, line_h),
                            "adopted" if keys & set(self.selected_rows) else "open", theme)
            nx = box.right() + z(8)
            # The box and its number select the caption.
            self._hit_boxes.append((QRectF(box.left() - z(5), y, nx + self.number_w - box.left() + z(5), line_h),
                                    "rowcheck", row["cue_id"], -1))
            painter.setFont(self.number_font)
            painter.setPen(QColor(theme.accent_text if current else theme.text_secondary))
            painter.drawText(QRectF(nx, y, self.number_w, line_h), int(Qt.AlignmentFlag.AlignVCenter), row["number"])
            painter.setFont(self.mono)
            painter.setPen(QColor(legible(theme.text_muted, theme.surface, theme, 4.5)))
            painter.drawText(QRectF(nx + self.number_w, y, self.time_w, line_h), int(Qt.AlignmentFlag.AlignVCenter),
                             row["time"])
            meta_y = y + line_h
            play = QRectF(x, meta_y + (self.META_LINE - self.play_d) / 2, self.play_d, self.play_d)
            state = self.playing[1] if self.playing[0] in keys else ""
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(theme.accent if state else blend_hex(theme.surface, theme.accent_text, 0.16)))
            painter.drawEllipse(play)
            painter.setBrush(QColor(theme.text_on_accent if state else theme.accent_text))
            c = play.center()
            s = self.play_d / 28
            if state == "playing":
                painter.drawRect(QRectF(c.x() - 5 * s, c.y() - 5 * s, 3 * s, 10 * s))
                painter.drawRect(QRectF(c.x() + 2 * s, c.y() - 5 * s, 3 * s, 10 * s))
            elif state == "loading":
                for dot in (-6, 0, 6):
                    painter.drawEllipse(QPointF(c.x() + dot * s, c.y()), 2 * s, 2 * s)
            else:
                painter.drawPolygon(QPolygonF([QPointF(c.x() - 4 * s, c.y() - 6 * s), QPointF(c.x() - 4 * s, c.y() + 6 * s),
                                               QPointF(c.x() + 6 * s, c.y())]))
            self._hit_boxes.append((play.adjusted(-4, -4, 4, 4), "play", row["cue_id"], -1))
            name, color = row["speaker"]
            if name:
                self._speaker_pill(painter, QPointF(play.right() + z(8), meta_y + self.META_LINE / 2), name, color, theme)
            if self.paired:
                divider = self._column_x(1) - self.COLUMN_GAP / 2
                painter.fillRect(QRectF(divider, y + z(4), 1, max(0.0, height - 2 * self.PAD - z(8))),
                                 QColor(blend_hex(theme.surface, theme.text, 0.07)))
            for member, column in members:
                self._paint_row_text(painter, member, column, y, slot, theme, colors, z)
            if self.paired and len(members) == 1 and members[0][1] == 0 and row.get('translation_missing'):
                painter.setFont(self.small)
                painter.setPen(QColor(legible(theme.text_muted, theme.surface, theme, 4.5)))
                painter.drawText(QRectF(self._column_x(1), y, self._column_width(), self.LINE),
                                 int(Qt.AlignmentFlag.AlignVCenter), tr('暂无对应译文'))
        painter.end()

    def _paint_row_text(self, painter, row, column, y, slot, theme, colors, z):
        """One text column of a slot: the caption with its marks, 修改, the
        proposal bubbles, 记住到词库 and the 已写回 line."""
        x0 = self._column_x(column)
        width = self._column_width()
        layout = self._row_layout(row)
        line_y = y
        selection = self.selection()
        selected = (selection[1], selection[2]) if selection is not None and selection[0] == row["cue_id"] else None
        char_lines = []
        advance = self._layout_advances[0]
        for line, line_height in zip(layout["lines"], layout["heights"]):
            boxes = []
            for unit in line:
                self._paint_unit(painter, unit, x0 + unit["x"], line_y, theme, colors, row)
                # Where each character of the caption itself was drawn
                # (never the proposal under it): selection and hit tests.
                left = x0 + unit["x"] + (0.0 if unit["mark"] is None else (unit["w"] - unit["top_w"]) / 2)
                for offset in range(len(unit["top"])):
                    a = left if offset == 0 else b
                    b = left + advance(unit["top"][:offset + 1])
                    boxes.append((a, b, unit["start"] + offset))
            if selected is not None:
                chosen = [(a, b, index) for a, b, index in boxes if selected[0] <= index < selected[1]]
                if chosen:
                    # A solid selection with the characters redrawn on it,
                    # as in an editor: unmistakable over any mark or hit.
                    fill = QColor(blend_hex(theme.surface, theme.accent, 0.78))
                    painter.setPen(Qt.PenStyle.NoPen)
                    painter.setBrush(fill)
                    painter.drawRoundedRect(QRectF(chosen[0][0] - z(1), line_y + z(3),
                                                   chosen[-1][1] - chosen[0][0] + z(2), self.LINE - z(6)), z(3), z(3))
                    painter.setFont(self.body)
                    painter.setPen(QColor(legible(theme.text_on_accent, fill.name(), theme, 4.5)))
                    for a, b, index in chosen:
                        painter.drawText(QRectF(a, line_y, b - a + z(4), self.LINE),
                                         int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft),
                                         row["base"][index])
            char_lines.append((line_y, line_y + self.LINE, line_y + line_height, boxes))
            if line:
                line_box = QRectF(x0, line_y, line[-1]["x"] + line[-1]["w"], self.LINE)
                self._hit_boxes.insert(0, (line_box, "text", row["cue_id"], -1))
            line_y += line_height
        self._chars[row["cue_id"]] = char_lines
        self._painted_text[row["cue_id"]] = QRectF(x0, y, width, self.LINE)
        # 修改 sits right after the sentence it edits (2026-10-10, user).
        edit_h = z(22)
        if layout["edit_newline"]:
            # Its own line under the text (the layout already counted it).
            edit_x, edit_y = x0, line_y + (self.LINE - edit_h) / 2
            line_y += self.LINE
        else:
            last_height = layout["heights"][len(layout["lines"]) - 1] if layout["lines"] else self.LINE
            edit_x = x0 + layout["last_end"] + z(12)
            edit_y = line_y - last_height + (self.LINE - edit_h) / 2
        edit = QRectF(edit_x, edit_y, edit_h, edit_h)
        hot = slot == self._hover or row["cue_id"] == self.current
        self._edit_button(painter, edit, hot, theme)
        self._hit_boxes.append((edit.adjusted(-z(2), -z(2), z(2), z(2)), "edit", row["cue_id"], -1))
        y = line_y if line_y > y else y + self.LINE
        for kind, value in layout["entries"]:
            height = self.DETAIL if kind == "detail" else self.ISSUE
            rect = QRectF(x0, y, width, height)
            if kind == "group":
                self._draw_group(painter, row, value, rect, theme, colors)
            elif kind == "detail":
                self._draw_detail(painter, row, value[0], value[1], rect, theme)
            elif kind == "missing":
                painter.setFont(self.small)
                painter.setPen(QColor(legible(theme.text_muted, theme.surface, theme, 4.5)))
                painter.drawText(rect, int(Qt.AlignmentFlag.AlignVCenter), tr('暂无对应译文'))
            else:
                self._draw_issue(painter, row, value, row["issues"][value], rect, theme, colors)
            y += height
        pair = self._remember_action(row)
        if pair is not None:
            target = self.remember_targets.get("name") or ""
            text = (tr("＋ 记住「{old} → {new}」到「{library}」", old=pair[0], new=pair[1], library=target)
                    if target else tr("＋ 记住「{old} → {new}」到词库…", old=pair[0], new=pair[1]))
            text_w = self.label_metrics.horizontalAdvance(text) + z(28)
            box = QRectF(x0, y + z(5), min(text_w, width), self.ACTION - z(10))
            painter.setPen(QPen(QColor(blend_hex(theme.surface, theme.accent, 0.40)), max(1.0, 1.2 * (self._zoom or 1)),
                                Qt.PenStyle.DashLine))
            painter.setBrush(QColor(blend_hex(theme.surface, theme.accent, 0.10)))
            painter.drawRoundedRect(box, box.height() / 2, box.height() / 2)
            painter.setFont(self.label_font)
            painter.setPen(QColor(theme.accent_text))
            painter.drawText(box, int(Qt.AlignmentFlag.AlignCenter),
                             self.label_metrics.elidedText(text, Qt.TextElideMode.ElideMiddle, box.width() - z(16)))
            self._hit_boxes.append((box, "remember", row["cue_id"], -1))
            y += self.ACTION
        if self._has_status(row):
            self._draw_status(painter, row, QRectF(x0, y, width, self.ISSUE), theme, colors)

    def _edit_button(self, painter, box, hot, theme):
        """修改 as in the draft: a small rounded square, hairline border, pencil."""
        z = lambda value: max(1, round(value * (self._zoom or 1)))
        line = max(1.0, 1.4 * (self._zoom or 1))
        painter.setPen(QPen(QColor(blend_hex(theme.surface, theme.accent, 0.55) if hot
                                   else blend_hex(theme.surface, theme.text, 0.16)), line))
        painter.setBrush(QColor(blend_hex(theme.surface, theme.accent, 0.10) if hot
                                else (theme.surface_elevated if theme.is_light else theme.surface)))
        painter.drawRoundedRect(box.adjusted(line / 2, line / 2, -line / 2, -line / 2), z(8), z(8))
        ink = QColor(theme.accent_text if hot else legible(theme.text_secondary, theme.surface, theme, 4.5))
        pen = QPen(ink, max(1.3, 1.7 * (self._zoom or 1)))
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        k = box.width() / 26
        ox, oy = box.left() + 6 * k, box.top() + 6 * k
        painter.drawPolygon(QPolygonF([QPointF(ox + 0 * k, oy + 14 * k), QPointF(ox + 3.5 * k, oy + 14 * k),
                                       QPointF(ox + 13 * k, oy + 4.5 * k), QPointF(ox + 9.5 * k, oy + 1 * k),
                                       QPointF(ox + 0 * k, oy + 10.5 * k)]))

    def _draw_status(self, painter, row, rect, theme, colors):
        """✓ 已写回 · 还原这句, expired proposals and 忽略本行建议 under the text."""
        z = lambda value: max(1, round(value * (self._zoom or 1)))
        x = rect.left()
        painter.setFont(self.small)
        if row.get('association_missing'):
            text = tr('未关联原文')
            text_w = self.small_metrics.horizontalAdvance(text) + z(12)
            painter.setPen(QColor(legible(theme.text_muted, theme.surface, theme, 4.5)))
            painter.drawText(QRectF(x, rect.top(), text_w, rect.height()), int(Qt.AlignmentFlag.AlignVCenter), text)
            x += text_w
        if row["base"] != row.get("origin", row["base"]):
            # 2026-11-19 (user): 已修改 with what changed (古龙 → 骨龙), so a
            # caption edited under 待确认 shows its own before → after.
            revert = tr("还原这句")
            room = rect.right() - x - self.small_metrics.horizontalAdvance(revert) - z(30)
            written = self.small_metrics.elidedText(
                "✓ " + tr("已修改") + "  " + change_summary(row["origin"], row["base"]),
                Qt.TextElideMode.ElideRight, max(self.small_metrics.horizontalAdvance("✓ " + tr("已修改")), room))
            painter.setPen(QColor(colors["applied_line"]))
            written_w = self.small_metrics.horizontalAdvance(written) + z(8)
            painter.drawText(QRectF(x, rect.top(), written_w, rect.height()), int(Qt.AlignmentFlag.AlignVCenter), written)
            x += written_w
            box = QRectF(x, rect.top() + z(5), self.small_metrics.horizontalAdvance(revert) + z(18), rect.height() - z(10))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(blend_hex(theme.surface, theme.text, 0.06)))
            painter.drawRoundedRect(box, box.height() / 2, box.height() / 2)
            painter.setPen(QColor(theme.text_secondary))
            painter.drawText(box, int(Qt.AlignmentFlag.AlignCenter), revert)
            self._hit_boxes.append((box, "revert", row["cue_id"], -1))
            x = box.right() + z(12)
        stale = sum(issue["stale"] for issue in row["issues"])
        if stale:
            text = tr("{count} 条建议已过期", count=stale)
            text_w = min(self.small_metrics.horizontalAdvance(text) + z(10), max(0.0, rect.right() - x))
            painter.setPen(QColor(legible(theme.warning, theme.surface, theme)))
            painter.drawText(QRectF(x, rect.top(), text_w, rect.height()), int(Qt.AlignmentFlag.AlignVCenter),
                             self.small_metrics.elidedText(text, Qt.TextElideMode.ElideRight, text_w))
            x += text_w + z(8)
        if self._row_ignore_shown(row):
            x = self._text_button(painter, x, rect, tr('忽略本行建议'), 'ignore', row, -1, theme)
        note = self._held_note(row)
        if note and rect.right() - x > z(24):
            painter.setFont(self.small)
            painter.setPen(QColor(legible(theme.text_muted, theme.surface, theme, 4.5)))
            painter.drawText(QRectF(x + z(4), rect.top(), rect.right() - x - z(4), rect.height()),
                             int(Qt.AlignmentFlag.AlignVCenter),
                             self.small_metrics.elidedText(note, Qt.TextElideMode.ElideRight, rect.right() - x - z(4)))

    def _speaker_pill(self, painter, anchor, name, color, theme):
        """A soft pill with the speaker's colour dot, vertically centred on ``anchor``."""
        z = lambda value: max(1, round(value * (self._zoom or 1)))
        tint = QColor(color).name() if QColor(color).isValid() else theme.text_secondary
        metrics = self._speaker_metrics
        dot = z(7)
        shown = metrics.elidedText(name, Qt.TextElideMode.ElideRight, self.speaker_w - dot - z(20))
        height = min(z(22), self.LINE - z(6))
        pill = QRectF(anchor.x(), anchor.y() - height / 2, metrics.horizontalAdvance(shown) + dot + z(19), height)
        fill = blend_hex(theme.surface, tint, 0.18)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(fill))
        painter.drawRoundedRect(pill, height / 2 - 1, height / 2 - 1)
        painter.setBrush(QColor(tint))
        painter.drawEllipse(QRectF(pill.left() + z(8), anchor.y() - dot / 2, dot, dot))
        painter.setFont(self._speaker_font)
        painter.setPen(QColor(legible(blend_hex(tint, theme.text, 0.30), fill, theme)))
        painter.drawText(pill.adjusted(dot + z(12), 0, 0, 0), int(Qt.AlignmentFlag.AlignVCenter), shown)

    def _paint_band(self, painter, rect, key, theme):
        """「旁白 2 条已隐藏 · 显示」where captions of hidden speakers would be."""
        gap = self.gaps.get(key)
        if not gap:
            return
        z = lambda value: max(1, round(value * (self._zoom or 1)))
        muted = legible(theme.text_muted, theme.surface, theme, 4.5)
        icon = z(14)
        x = rect.left() + z(14)
        cy = rect.center().y()
        paint_cached_icon(painter, "fa5s.eye-slash", muted, QRect(int(x), int(cy - icon / 2), icon, icon))
        x += icon + z(8)
        label = (tr("{names} {count} 条有命中，已隐藏", names="、".join(gap["names"]), count=gap["count"])
                 if gap.get("search") else
                 tr("{names} {count} 条已隐藏", names="、".join(gap["names"]), count=gap["count"]))
        painter.setFont(self.small)
        painter.setPen(QColor(muted))
        label_w = self.small_metrics.horizontalAdvance(label) + z(10)
        painter.drawText(QRectF(x, rect.top(), label_w, rect.height()), int(Qt.AlignmentFlag.AlignVCenter), label)
        action = tr("显示")
        action_w = self.small_metrics.horizontalAdvance(action) + z(18)
        button = QRectF(rect.right() - z(12) - action_w, cy - z(11), action_w, z(22))
        dash = QPen(QColor(blend_hex(theme.surface, theme.text, 0.16)), max(1.0, 1.5 * (self._zoom or 1)))
        dash.setStyle(Qt.PenStyle.DashLine)
        painter.setPen(dash)
        if button.left() - z(10) > x + label_w:
            painter.drawLine(QPointF(x + label_w, cy), QPointF(button.left() - z(10), cy))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(blend_hex(theme.surface, theme.text, 0.06)))
        painter.drawRoundedRect(button, z(10), z(10))
        painter.setPen(QColor(theme.text_secondary))
        painter.drawText(button, int(Qt.AlignmentFlag.AlignCenter), action)
        self._hit_boxes.append((button.adjusted(-4, -4, 4, 4), "reveal", "", key))

    def _paint_unit(self, painter, unit, x, y, theme, colors, row):
        mark = unit["mark"]
        top_box = QRectF(x, y, unit["w"], self.LINE)
        if mark is None:
            painter.setFont(self.body)
            painter.setPen(QColor(legible(theme.text_secondary, theme.surface, theme, 7.0) if row.get('group_secondary') else theme.text))
            painter.drawText(top_box, int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft), unit["top"])
            return
        style = mark["style"]
        z = lambda value: max(1, round(value * (self._zoom or 1)))
        # Fills hug the marked characters; a longer replacement below only
        # widens the gap around them, never the colored area.
        hug = unit["top_w"] + 2 * self.MARK_PAD
        inner = QRectF(top_box.center().x() - hug / 2, top_box.top() + z(4), hug, top_box.height() - z(8))
        if style.startswith("find"):
            self._paint_find(painter, unit, mark, style, x, y, top_box, inner, theme, colors, row)
            return
        if style.startswith("suggest") or style.startswith("dismissed") or style.startswith("pending"):
            strong = style.startswith("suggest")
            # A name the library knows, questioned by a source: asked, not
            # painted as an error (2026-10-10, user: 魔草巫灵 / 疫病吐息).
            asked = style.startswith("pending")
            if unit["top"]:
                if strong:
                    painter.setPen(Qt.PenStyle.NoPen)
                    painter.setBrush(QColor(colors["error_fill"]))
                    painter.drawRoundedRect(inner, z(4), z(4))
                painter.setFont(self.body)
                painter.setPen(QColor(colors["error_text"] if strong else theme.text))
                painter.drawText(top_box, int(Qt.AlignmentFlag.AlignCenter), unit["top"])
                pen = QPen(QColor(colors["error_line"] if strong else
                                  legible(theme.warning, theme.surface, theme, 3.0) if asked else theme.text_muted))
                pen.setWidthF(max(1.5, 2.0 * (self._zoom or 1)) if strong or asked else 1.2)
                if not strong:
                    pen.setStyle(Qt.PenStyle.DashLine)
                painter.setPen(pen)
                text_w = unit["top_w"]
                left = top_box.center().x() - text_w / 2
                underline_y = inner.bottom() - z(1)
                painter.drawLine(QPointF(left, underline_y), QPointF(left + text_w, underline_y))
                if style.endswith("_delete"):
                    middle = top_box.center().y()
                    painter.drawLine(QPointF(left, middle), QPointF(left + text_w, middle))
            else:
                self._caret(painter, top_box, colors["error_line"] if strong else theme.text_muted)
            below_box = QRectF(x, y + self.LINE - z(2), unit["w"], self.BELOW)
            text = unit["below"]
            if style.endswith("_insert"):
                text = "+" + text
            if text:
                painter.setFont(self.below if not style.endswith("_delete") else self.label_font)
                metrics = self.below_metrics if not style.endswith("_delete") else self.label_metrics
                width = metrics.horizontalAdvance(text) + 2 * self.MARK_PAD
                chip = QRectF(below_box.center().x() - width / 2, below_box.top() + z(1), width, below_box.height() - z(4))
                if strong:
                    painter.setPen(QPen(QColor(colors["fix_line"]), 1.0))
                    painter.setBrush(QColor(colors["fix_fill"] if not style.endswith("_delete") else colors["error_fill"]))
                    painter.drawRoundedRect(chip, z(4), z(4))
                    painter.setPen(QColor(colors["fix_text"] if not style.endswith("_delete") else colors["error_text"]))
                elif asked:
                    pen = QPen(QColor(legible(theme.warning, theme.surface, theme, 3.0)), 1.0)
                    pen.setStyle(Qt.PenStyle.DashLine)
                    painter.setPen(pen)
                    painter.setBrush(Qt.BrushStyle.NoBrush)
                    painter.drawRoundedRect(chip, z(4), z(4))
                    painter.setPen(QColor(theme.text))
                else:
                    painter.setPen(QColor(theme.text_muted))
                painter.drawText(chip, int(Qt.AlignmentFlag.AlignCenter), text)
                self._hit_boxes.append((chip.united(top_box), "mark", row["cue_id"], mark["ref"] if mark["ref"] is not None else -1))
            else:
                self._hit_boxes.append((top_box, "mark", row["cue_id"], mark["ref"] if mark["ref"] is not None else -1))
            return
        if style == "suspect":
            painter.setFont(self.body)
            painter.setPen(QColor(theme.text))
            painter.drawText(top_box, int(Qt.AlignmentFlag.AlignCenter), unit["top"])
            pen = QPen(QColor(theme.warning))
            pen.setStyle(Qt.PenStyle.DotLine)
            pen.setWidthF(max(1.5, 2.0 * (self._zoom or 1)))
            painter.setPen(pen)
            left = top_box.center().x() - unit["top_w"] / 2
            painter.drawLine(QPointF(left, inner.bottom() - z(1)), QPointF(left + unit["top_w"], inner.bottom() - z(1)))
            self._hit_boxes.append((top_box, "kind", row["cue_id"], mark["ref"] if mark["ref"] is not None else -1))
            return
        # applied (already in the project): new wording in the line, old struck under it
        if unit["top"]:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(colors["applied_fill"]))
            painter.drawRoundedRect(inner, z(4), z(4))
            painter.setFont(self.body)
            painter.setPen(QColor(colors["applied_text"]))
            painter.drawText(top_box, int(Qt.AlignmentFlag.AlignCenter), unit["top"])
        else:
            self._caret(painter, top_box, colors["applied_line"])
        old = unit["below"]
        below_box = QRectF(x, y + self.LINE - z(2), unit["w"], self.BELOW)
        label = old if old else tr("新增")
        font = QFont(self.below); font.setWeight(QFont.Weight.Normal)
        painter.setFont(font)
        muted = legible(theme.text_muted, theme.surface, theme, 4.5)
        painter.setPen(QColor(muted))
        painter.drawText(below_box, int(Qt.AlignmentFlag.AlignCenter), label)
        if old:
            # The old wording, struck through (a drawn line reads at any size).
            old_w = QFontMetricsF(font).horizontalAdvance(old)
            pen = QPen(QColor(muted)); pen.setWidthF(max(1.2, 1.5 * (self._zoom or 1)))
            painter.setPen(pen)
            middle = below_box.center().y()
            left = below_box.center().x() - old_w / 2
            painter.drawLine(QPointF(left - z(1), middle), QPointF(left + old_w + z(1), middle))
        self._hit_boxes.append((top_box.united(below_box), "mark", row["cue_id"],
                                mark["ref"] if mark.get("ref") is not None else -1))

    def _paint_find(self, painter, unit, mark, style, x, y, top_box, inner, theme, colors, row):
        """A search hit; while replacing, its replacement (or 不替换) under it."""
        z = lambda value: max(1, round(value * (self._zoom or 1)))
        excluded = style == "find_excluded"
        hit_fill = blend_hex(theme.surface, theme.info, 0.34)
        current = self.find.get("current") == (row["cue_id"], mark["ref"])
        if unit["top"]:
            if excluded:
                pen = QPen(QColor(theme.text_muted), 1.0)
                pen.setStyle(Qt.PenStyle.DashLine)
                painter.setPen(pen)
                painter.setBrush(Qt.BrushStyle.NoBrush)
            elif current:
                # The hit 上一处 / 下一处 and 替换 act on.
                painter.setPen(QPen(QColor(theme.accent), max(2.0, 2.0 * (self._zoom or 1))))
                painter.setBrush(QColor(hit_fill))
            else:
                painter.setPen(QPen(QColor(legible(theme.info, theme.surface, theme, 3.0)), 1.0))
                painter.setBrush(QColor(hit_fill))
            painter.drawRoundedRect(inner, z(4), z(4))
            painter.setFont(self.body)
            painter.setPen(QColor(theme.text if not excluded else theme.text_muted))
            painter.drawText(top_box, int(Qt.AlignmentFlag.AlignCenter), unit["top"])
        if style == "find":
            return  # plain search: the text stays selectable like any other
        below_box = QRectF(x, y + self.LINE - z(2), unit["w"], self.BELOW)
        text = unit["below"]
        painter.setFont(self.below)
        width = self.below_metrics.horizontalAdvance(text) + 2 * self.MARK_PAD
        chip = QRectF(below_box.center().x() - width / 2, below_box.top() + z(1), width, below_box.height() - z(4))
        if excluded:
            painter.setPen(QColor(theme.text_muted))
        else:
            painter.setPen(QPen(QColor(colors["fix_line"]), 1.0))
            painter.setBrush(QColor(colors["fix_fill"]))
            painter.drawRoundedRect(chip, z(4), z(4))
            painter.setPen(QColor(colors["fix_text"]))
        painter.drawText(chip, int(Qt.AlignmentFlag.AlignCenter), text)
        self._hit_boxes.append((chip.united(top_box), "find", row["cue_id"], mark["ref"]))

    def _caret(self, painter, box, color):
        z = lambda value: max(1, round(value * (self._zoom or 1)))
        pen = QPen(QColor(color))
        pen.setWidthF(max(1.5, 2.0 * (self._zoom or 1)))
        painter.setPen(pen)
        cx = box.center().x()
        painter.drawLine(QPointF(cx, box.top() + z(6)), QPointF(cx, box.bottom() - z(6)))
        painter.drawLine(QPointF(cx - z(4), box.bottom() - z(6)), QPointF(cx + z(4), box.bottom() - z(6)))

    def _chip(self, painter, x, rect, label, color, theme):
        z = lambda value: max(1, round(value * (self._zoom or 1)))
        painter.setFont(self.chip_font)
        chip_w = self.chip_metrics.horizontalAdvance(label) + z(18)
        chip_h = z(22)
        chip = QRectF(x, rect.top() + (rect.height() - chip_h) / 2, chip_w, chip_h)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(blend_hex(theme.surface, color.name(), 0.22)))
        painter.drawRoundedRect(chip, chip_h / 2, chip_h / 2)
        painter.setPen(QColor(legible(blend_hex(color.name(), theme.text, 0.30), blend_hex(theme.surface, color.name(), 0.22), theme, 4.5)))
        painter.drawText(chip, int(Qt.AlignmentFlag.AlignCenter), label)
        return chip

    def _box(self, painter, x, rect, state, theme):
        """Adopt box: empty, ticked (adopted) or a dash (partly adopted)."""
        z = lambda value: max(1, round(value * (self._zoom or 1)))
        box_d = z(16)
        box = QRectF(x, rect.top() + (rect.height() - box_d) / 2, box_d, box_d)
        filled = state in {"adopted", "partial"}
        if filled:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(theme.accent))
        else:
            painter.setPen(QPen(QColor(blend_hex(theme.surface, theme.text, 0.32)), max(1.0, 1.4 * (self._zoom or 1))))
            painter.setBrush(QColor(theme.surface_elevated if theme.is_light else theme.surface))
        painter.drawRoundedRect(box, z(4), z(4))
        pen = QPen(QColor(theme.text_on_accent)); pen.setWidthF(2.0 * (self._zoom or 1)); painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        k = box_d / 18
        if state == "adopted":
            painter.drawPolyline(QPolygonF([QPointF(box.left() + 4 * k, box.top() + 9 * k), QPointF(box.left() + 8 * k, box.top() + 13 * k),
                                            QPointF(box.left() + 14 * k, box.top() + 5 * k)]))
        elif state == "partial":
            painter.drawLine(QPointF(box.left() + 4 * k, box.center().y()), QPointF(box.right() - 4 * k, box.center().y()))
        return box

    def _text_button(self, painter, x, rect, text, action, row, index, theme, *, accent=False):
        z = lambda value: max(1, round(value * (self._zoom or 1)))
        painter.setFont(self.label_font)
        width = self.label_metrics.horizontalAdvance(text) + z(18)
        if x + width > rect.right():
            return x
        box = QRectF(x, rect.top() + (rect.height() - z(26)) / 2, width, z(26))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(blend_hex(theme.surface, theme.accent, 0.14) if accent
                                else blend_hex(theme.surface, theme.text, 0.06)))
        painter.drawRoundedRect(box, box.height() / 2 - 1, box.height() / 2 - 1)
        painter.setPen(QColor(theme.accent_text if accent else theme.text_secondary))
        painter.drawText(box, int(Qt.AlignmentFlag.AlignCenter), text)
        self._hit_boxes.append((box, action, row["cue_id"], index))
        return x + width + z(6)

    def _round_button(self, painter, box, kind, fill, ink):
        """A ✓ / ✕ circle inside a proposal bubble."""
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(fill))
        painter.drawEllipse(box)
        pen = QPen(QColor(ink))
        pen.setWidthF(max(1.6, 2.2 * (self._zoom or 1)))
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        k = box.width() / 22
        c = box.center()
        if kind == "check":
            painter.drawPolyline(QPolygonF([QPointF(c.x() - 5 * k, c.y()), QPointF(c.x() - 1.5 * k, c.y() + 3.5 * k),
                                            QPointF(c.x() + 5.5 * k, c.y() - 4 * k)]))
        else:
            painter.drawLine(QPointF(c.x() - 3.5 * k, c.y() - 3.5 * k), QPointF(c.x() + 3.5 * k, c.y() + 3.5 * k))
            painter.drawLine(QPointF(c.x() + 3.5 * k, c.y() - 3.5 * k), QPointF(c.x() - 3.5 * k, c.y() + 3.5 * k))

    def _draw_group(self, painter, row, group, rect, theme, colors):
        """One rounded bubble per decision (2026-11-13, user: design B's
        bubbles in design A): source chip, the real change, its state, ✓
        adopt (again to undo) and ✕ ignore, with 详情 beside the bubble.
        Reasons stay under 详情 (2026-10-10, user)."""
        z = lambda value: max(1, round(value * (self._zoom or 1)))
        issues = [row["issues"][index] for index in group["parts"]]
        first = group["parts"][0]
        kinds = list(dict.fromkeys(issue["kind"] for issue in issues))
        label = (" · ".join(tr(KIND_LABELS.get(kind, kind)) for kind in kinds) if len(kinds) <= 2
                 else tr("{count} 个来源", count=len(kinds)))
        reviewed = group["reviewed"] and group["state"] == "open"
        adopted = group["state"] in {"adopted", "partial"}
        if group["state"] == "adopted":
            status, tone = tr("已采用"), colors["applied_line"]
        elif group["state"] == "partial":
            status, tone = tr("部分已写回"), colors["applied_line"]
        elif reviewed:
            status, tone = tr("已忽略"), legible(theme.text_muted, theme.surface, theme, 4.5)
        elif group["pending"]:
            status, tone = "● " + tr("待确认"), legible(theme.warning, theme.surface, theme)
        elif group["recommended"]:
            status, tone = tr("推荐"), theme.accent_text
        else:
            status, tone = "", theme.text_muted
        success = getattr(theme, "success", theme.accent)
        # The draft (B): a warm sand bubble with a clear edge, 30 px tall,
        # 22 px circles, Heavy text — noticeable at first glance.
        if adopted:
            fill = blend_hex(theme.surface, success, 0.16)
        elif group["pending"] and not reviewed:
            fill = blend_hex(theme.surface, theme.warning, 0.16)
        else:
            fill = blend_hex(theme.surface, theme.accent, 0.15)
        bubble_h = z(30)
        top = rect.top() + (rect.height() - bubble_h) / 2
        circle = z(22)
        metrics = self.change_metrics
        chip_w = self.chip_metrics.horizontalAdvance(label) + z(18)
        status_w = self.label_metrics.horizontalAdvance(status) + z(8) if status else 0
        can_check = not group["options"]
        can_ignore = not adopted and not reviewed
        buttons_w = (circle + z(5)) * (int(can_check) + int(can_ignore))
        opened = self._expansion_key(row, first) in self.expanded or (row["cue_id"], first) in self.expanded
        detail = tr("收起") if opened else tr("详情")
        detail_w = self.label_metrics.horizontalAdvance(detail) + z(18)
        if group["options"]:
            a, b = group["span"]
            stem = group["before"][a:b] if group["before"][a:b] else issues[0]["original"]
            prefix = f"{stem} →"
            texts = [issue["replacement"] or tr("删去") for issue in issues]
            main_w = (metrics.horizontalAdvance(prefix) + z(8)
                      + sum(metrics.horizontalAdvance(text) + z(22) for text in texts))
            text = prefix
        else:
            if group["after"] is not None and group["before"] != group["after"]:
                text = (f"{issues[0]['original']} → {issues[0]['replacement']}" if len(issues) == 1
                        and len(issues[0]["original"]) >= 2 and len(issues[0]["replacement"]) >= 2
                        else change_summary(group["before"], group["after"]))
            else:
                text = change_summary(issues[0]["original"], issues[0]["replacement"])
            main_w = metrics.horizontalAdvance(text) + z(6)
        fixed = z(4) + chip_w + z(8) + z(8) + status_w + buttons_w + z(2)
        room = rect.width() - detail_w - z(6) - fixed
        if status and room < main_w and not group["pending"]:
            # A narrow column keeps the change readable before the word 推荐.
            fixed -= status_w
            room += status_w
            status, status_w = "", 0
        compact = room < main_w
        if compact:
            # …and 详情 shrinks to a round ⋯ beside the bubble.
            room += detail_w - (circle + z(4))
            detail_w = circle + z(4)
        main_w = max(min(main_w, room), float(z(40)))
        bubble = QRectF(rect.left(), top, min(fixed + main_w, rect.width() - detail_w - z(6)), bubble_h)
        if reviewed:
            pen = QPen(QColor(blend_hex(theme.surface, theme.text, 0.22)), max(1.0, 1.2 * (self._zoom or 1)))
            pen.setStyle(Qt.PenStyle.DashLine)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
        else:
            edge = (blend_hex(theme.surface, success, 0.40) if adopted else
                    blend_hex(theme.surface, theme.warning, 0.45) if group["pending"] else
                    blend_hex(theme.surface, theme.warning, 0.42))
            painter.setPen(QPen(QColor(edge), max(1.0, 1.2 * (self._zoom or 1))))
            painter.setBrush(QColor(fill))
        painter.drawRoundedRect(bubble, bubble_h / 2, bubble_h / 2)
        x = bubble.left() + z(4)
        chip = self._chip(painter, x, QRectF(x, top, chip_w, bubble_h), label,
                          QColor(self._kind_color(theme, kinds[0])), theme)
        self._hit_boxes.append((chip, "kind", row["cue_id"], first))
        x = chip.right() + z(8)
        painter.setFont(self.change_font)
        ink = theme.text if not reviewed else legible(theme.text_muted, theme.surface, theme, 4.5)
        if group["options"]:
            painter.setPen(QColor(ink))
            width = metrics.horizontalAdvance(prefix) + z(8)
            painter.drawText(QRectF(x, top, width, bubble_h), int(Qt.AlignmentFlag.AlignVCenter), prefix)
            x += width
            end = bubble.left() + fixed - z(8) + main_w
            for index, issue, option in zip(group["parts"], issues, texts):
                pill_w = metrics.horizontalAdvance(option) + z(16)
                if x + pill_w > end + z(2):
                    break
                pill = QRectF(x, top + z(4), pill_w, bubble_h - z(8))
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor(success if issue["checked"] else blend_hex(theme.surface, theme.text, 0.09)))
                painter.drawRoundedRect(pill, pill.height() / 2, pill.height() / 2)
                painter.setPen(QColor(theme.on_vivid if issue["checked"] and hasattr(theme, "on_vivid")
                                      else theme.text_on_accent if issue["checked"] else theme.text))
                painter.drawText(pill, int(Qt.AlignmentFlag.AlignCenter), option)
                self._hit_boxes.append((pill, "option", row["cue_id"], index))
                x += pill_w + z(6)
            x = max(x, end)
        else:
            main = QRectF(x, top, main_w, bubble_h)
            painter.setPen(QColor(ink))
            painter.drawText(main, int(Qt.AlignmentFlag.AlignVCenter),
                             metrics.elidedText(text, Qt.TextElideMode.ElideRight, main_w))
            self._hit_boxes.append((main, "mark", row["cue_id"], first))
            x += main_w
        x += z(8)
        if status:
            painter.setFont(self.label_font)
            painter.setPen(QColor(legible(tone, fill, theme, 4.5)))
            painter.drawText(QRectF(x, top, status_w, bubble_h), int(Qt.AlignmentFlag.AlignVCenter), status)
            x += status_w
        cy = top + bubble_h / 2
        if can_check:
            box = QRectF(x, cy - circle / 2, circle, circle)
            on = getattr(theme, "on_vivid", theme.text_on_accent)
            solid = success if contrast_ratio(success, on) >= 3.0 else blend_hex(success, theme.text, 0.3)
            self._round_button(painter, box, "check", solid, on)
            self._hit_boxes.append((box.adjusted(-z(3), -z(3), z(3), z(3)), "check", row["cue_id"], first))
            x += circle + z(5)
        if can_ignore:
            box = QRectF(x, cy - circle / 2, circle, circle)
            soft = blend_hex(theme.surface, theme.text, 0.13)
            self._round_button(painter, box, "cross", soft, legible(theme.text, soft, theme, 4.5))
            self._hit_boxes.append((box.adjusted(-z(3), -z(3), z(3), z(3)), "ignore_group", row["cue_id"], first))
        if compact:
            box = QRectF(bubble.right() + z(6), cy - circle / 2, circle, circle)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(blend_hex(theme.surface, theme.accent, 0.14) if opened
                                    else blend_hex(theme.surface, theme.text, 0.06)))
            painter.drawEllipse(box)
            painter.setFont(self.label_font)
            painter.setPen(QColor(theme.accent_text if opened else theme.text_secondary))
            painter.drawText(box, int(Qt.AlignmentFlag.AlignCenter), "⋯")
            self._hit_boxes.append((box.adjusted(-z(3), -z(3), z(3), z(3)), "detail", row["cue_id"], first))
        else:
            self._text_button(painter, bubble.right() + z(6), rect, detail, "detail", row, first, theme)

    def _draw_detail(self, painter, row, group, line, rect, theme):
        z = lambda value: max(1, round(value * (self._zoom or 1)))
        x = rect.left() + z(16)
        width = rect.right() - x
        painter.setFont(self.small)
        if line.get("manual"):
            self._text_button(painter, x - z(7), rect, line["text"], "manual", row, group["parts"][0], theme, accent=True)
            return
        painter.setPen(QColor(legible(theme.text_muted, theme.surface, theme, 4.5)))
        painter.drawText(QRectF(x, rect.top(), width, rect.height()), int(Qt.AlignmentFlag.AlignVCenter),
                         self.small_metrics.elidedText("· " + line["text"], Qt.TextElideMode.ElideRight, width))

    def _draw_issue(self, painter, row, index, issue, rect, theme, colors):
        """A suspected name without a candidate: shown, never changed by itself."""
        z = lambda value: max(1, round(value * (self._zoom or 1)))
        x = rect.left() + z(4)
        chip = self._chip(painter, x, rect, tr(KIND_LABELS.get(issue["kind"], issue["kind"])),
                          QColor(self._kind_color(theme, issue["kind"])), theme)
        self._hit_boxes.append((chip, "kind", row["cue_id"], index))
        x = chip.right() + z(10)
        text = tr("「{word}」像专有名词，所选词库里没有收录；写错了就双击这句修改", word=issue["original"])
        painter.setFont(self.small)
        painter.setPen(QColor(theme.text_secondary))
        width = rect.right() - x
        painter.drawText(QRectF(x, rect.top(), width, rect.height()), int(Qt.AlignmentFlag.AlignVCenter),
                         self.small_metrics.elidedText(text, Qt.TextElideMode.ElideRight, width))


# --------------------------------------------------------------------------
# Spelling conflicts
# --------------------------------------------------------------------------
class ConflictPanel(QFrame):
    """'词条冲突 N 项' — expands into one decision per conflicting spelling.

    Each option names the libraries that use it; the user keeps one spelling
    for this project's proofreading or skips the word this time. Nothing is
    written to the glossary store (M15, user request)."""

    changed = Signal(str, object)  # key, (library_id, target) or None = skip

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("proofreadConflicts")
        self._rows = []
        self._choices = {}
        self._mine = set()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 8, 10, 8)
        layout.setSpacing(6)
        top = QHBoxLayout()
        top.setSpacing(10)
        self.header = QPushButton()
        self.header.setObjectName("proofreadConflictHeader")
        self.header.setCursor(Qt.CursorShape.PointingHandCursor)
        self.header.setCheckable(True)
        self.header.toggled.connect(self._expand)
        top.addWidget(self.header, 0, Qt.AlignmentFlag.AlignTop)
        self.explain = QLabel()
        self.explain.setObjectName("proofreadConflictExplain")
        self.explain.setWordWrap(True)
        self.explain.setMinimumWidth(0)
        top.addWidget(self.explain, 1)
        layout.addLayout(top)
        self.body = QWidget()
        self.body.setObjectName("proofreadConflictBody")
        self.body_layout = QVBoxLayout(self.body)
        self.body_layout.setContentsMargins(0, 2, 0, 0)
        self.body_layout.setSpacing(8)
        self.scroll = QScrollArea()
        self.scroll.setObjectName("proofreadConflictScroll")
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setWidget(self.body)
        self.scroll.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Expanding)
        self.scroll.hide()
        layout.addWidget(self.scroll)
        self.note = QLabel(tr("选择只用于本工程的 AI 词库校对，词库本身不变；要长期统一写法，请在术语库中修改。"))
        self.note.setObjectName("proofreadNote")
        self.note.setWordWrap(True)
        self.hide()

    def set_conflicts(self, rows, choices, mine=()):
        self._rows = list(rows)
        self._choices = dict(choices)
        self._mine = set(mine)
        self._rebuild()
        self.setVisible(bool(self._rows))

    def unresolved(self):
        return [row for row in self._rows if row["key"] not in self._choices]

    def _expand(self, expanded):
        self.scroll.setVisible(expanded)
        arrow = "▾" if expanded else "▸"
        self.header.setText(tr("{arrow}  词条冲突 {count} 项", arrow=arrow, count=len(self._rows)))
        self.explain.setText(tr("这些词在所选词库里写法不同，选定写法前不会生成对应建议") if self.unresolved()
                             else tr("已全部选定写法"))
        self.header.setProperty("resolved", not self.unresolved())
        self.header.style().unpolish(self.header)
        self.header.style().polish(self.header)
        if expanded:
            content = self.body.sizeHint().height() + 4
            self.scroll.setMaximumHeight(min(340, content))
            self.scroll.setMinimumHeight(min(100, content))

    def _rebuild(self):
        while self.body_layout.count():
            item = self.body_layout.takeAt(0)
            if item.widget() is not None and item.widget() is not self.note:
                item.widget().deleteLater()
        for row in self._rows:
            self.body_layout.addWidget(self._row_widget(row))
        self.note.setParent(None)
        self.body_layout.addWidget(self.note)
        self._expand(self.header.isChecked())

    def _row_widget(self, row):
        frame = QFrame()
        frame.setObjectName("proofreadConflictRow")
        grid = QGridLayout(frame)
        grid.setContentsMargins(12, 8, 12, 8)
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(4)
        title = QLabel(tr("「{key}」 · 出现在 {count} 条字幕", key=self._display_key(row), count=row["count"]))
        title.setObjectName("proofreadConflictTitle")
        grid.addWidget(title, 0, 0, 1, 3)
        skip = QPushButton(tr("本次跳过"))
        skip.setObjectName("proofreadConflictChoice")
        skip.setCheckable(True)
        skip.setChecked(self._choices.get(row["key"]) is None)
        skip.clicked.connect(lambda _=False, key=row["key"]: self._choose(key, None))
        grid.addWidget(skip, 0, 4, Qt.AlignmentFlag.AlignRight)
        chosen = self._choices.get(row["key"])
        mine_targets = {option["target"] for option in row["options"]
                        if any((identity, option["target"]) in self._mine for identity in option["library_ids"])}
        line = 1
        for option in row["options"]:
            is_mine = option["target"] in mine_targets
            libraries = "、".join(f"「{name}」" for name in option["names"]) or tr("（未知词库）")
            caption = (tr("你添加的规范写法 {libraries}：", libraries=libraries) if is_mine
                       else tr("{libraries} 采用：", libraries=libraries))
            label = QLabel(caption)
            label.setObjectName("proofreadNote")
            value = QLabel(option["target"])
            value.setObjectName("proofreadConflictValue")
            text = (tr("使用我的写法（仅本工程）") if is_mine else tr("保留这个写法") if mine_targets
                    else tr("采用这个写法"))
            button = QPushButton(text)
            button.setObjectName("proofreadConflictChoice")
            button.setCheckable(True)
            identity = option["library_ids"][0] if option["library_ids"] else ""
            button.setChecked(chosen == (identity, option["target"]))
            button.clicked.connect(lambda _=False, key=row["key"], value=(identity, option["target"]): self._choose(key, value))
            grid.addWidget(label, line, 0)
            grid.addWidget(value, line, 1)
            grid.addWidget(button, line, 2)
            line += 1
        grid.setColumnMinimumWidth(1, 120)
        grid.setColumnStretch(3, 1)
        return frame

    @staticmethod
    def _display_key(row):
        for option in row["options"]:
            if option["target"].casefold() == row["key"]:
                return option["target"]
        return row["key"]

    def _choose(self, key, value):
        if value is None:
            self._choices.pop(key, None)
        else:
            self._choices[key] = tuple(value)
        self._rebuild()
        self.changed.emit(key, value)


# --------------------------------------------------------------------------
# Background review
# --------------------------------------------------------------------------

class _ReviewThread(QThread):
    ready = Signal(object)
    failed = Signal(str)
    progress = Signal(int, int)
    partial = Signal(object, object)  # result, cue ids of one local chunk

    # 2026-11-22 (user, 1 h stream: suggestions appeared 3 → 34 → 55 over two
    # minutes): a whole-transcript local match now reports per chunk, from
    # the top, so the first rows fill in while the rest is matched.
    LOCAL_CHUNK = 160

    def __init__(self, project, cue_ids, snapshot, settings, use_ai, parent, stand_in=None):
        super().__init__(parent)
        from ..recognition.service import CancellationToken
        self.token = CancellationToken()
        self.inputs = (project, cue_ids, snapshot, settings)
        self.use_ai = use_ai
        self.stand_in = stand_in
        self.chunked = False

    def run(self):
        try:
            if self.stand_in is not None:  # the tutorial's offline stand-in for the AI request
                result = self.stand_in(*self.inputs, cancel_token=self.token)
                self.token.raise_if_cancelled()
                self.ready.emit(result)
                return
            from .studio_glossary_service import preview_glossary_correction
            from ..storage.project_stage_history import record_stage
            project, cue_ids, snapshot, settings = self.inputs
            if not self.use_ai and len(cue_ids) > self.LOCAL_CHUNK:
                self.chunked = True
                from uuid import uuid4
                from .studio_glossary_service import save_review_diagnostic
                diagnostic = dict(job_id=uuid4().hex, kind='local_chunked_review',
                                  project_id=project.project_id, chunks=[], requested_cues=len(cue_ids))
                suggestions = 0
                for start in range(0, len(cue_ids), self.LOCAL_CHUNK):
                    chunk = list(cue_ids[start:start+self.LOCAL_CHUNK])
                    result = preview_glossary_correction(project, chunk, snapshot, settings,
                                                         cancel_token=self.token, use_ai=False, write_diagnostic=False)
                    self.token.raise_if_cancelled()
                    suggestions += len(result.hits)
                    receipt = dict(result.receipt)
                    snapshot_data = receipt.pop('snapshot', None)
                    if 'snapshot' not in diagnostic:
                        diagnostic['snapshot'] = snapshot_data
                    diagnostic['chunks'].append(receipt)
                    self.partial.emit(result, chunk)
                    self.progress.emit(min(len(cue_ids), start+len(chunk)), len(cue_ids))
                self.token.raise_if_cancelled()
                save_review_diagnostic(diagnostic)
                record_stage(getattr(project, "project_id", ""), "proofread",
                             "suggestion" if suggestions else "unchanged", suggested=suggestions, checked=len(cue_ids))
                self.ready.emit(None)
                return
            result = preview_glossary_correction(*self.inputs, cancel_token=self.token, use_ai=self.use_ai,
                                                 progress=lambda done, total: self.progress.emit(done, total))
            self.token.raise_if_cancelled()
            state = result.receipt.get("run_state")
            outcome = state if state in {"partial", "failed"} else ("suggestion" if result.hits else "unchanged")
            record_stage(getattr(project, "project_id", ""), "proofread", outcome,
                         suggested=len(result.hits), checked=len(cue_ids))
            self.ready.emit(result)
        except Exception as exc:
            if self.stand_in is None:
                from ..storage.project_stage_history import record_stage
                record_stage(getattr(self.inputs[0], "project_id", ""), "proofread",
                             "cancelled" if self.token.is_cancelled else "failed")
            self.failed.emit("cancelled" if self.token.is_cancelled else str(exc))


_RESPONSIVE = {"count": 0, "visible": True}


def _sync_responsive():
    # 2026-10-28: only while the page is on screen. Its check may run on after
    # the user goes back to Studio; at 0.3 ms there every filter click took
    # 1.4 s and Ctrl+S 7.6 s (Studio asks for 1 ms itself).
    from ..studio.gui_thread_handoff import release_switch_interval, request_switch_interval
    if _RESPONSIVE["count"] > 0 and _RESPONSIVE["visible"]:
        request_switch_interval("glossary-proofread", 0.0003)
    else:
        release_switch_interval("glossary-proofread")


def responsive_visible(visible):
    _RESPONSIVE["visible"] = bool(visible)
    _sync_responsive()


def responsive_background(active):
    """While the page's review threads run, hand the interpreter lock back to
    the window every 0.3 ms instead of 5 ms (2026-10-10: a busy review made
    scrolling stall ~1.3 s, because every small file access of PySide's
    import hook during repaint waited a full switch interval). Every Qt
    event passes the app's Python filters, so one repaint asks for the lock
    hundreds of times: at 1 ms the window still paused ~0.33 s mid-check,
    at 0.3 ms ~0.1 s; the checks take ~5 s instead of ~3 s for 193
    captions, while the page stays usable throughout."""
    if active:
        _RESPONSIVE["count"] += 1
    elif _RESPONSIVE["count"] > 0:
        _RESPONSIVE["count"] -= 1
    _sync_responsive()


def _review_copy(project, cue_ids=None):
    """A read-only view for the review worker without re-serializing the project.

    The review reads captions, evidence and metadata. Captions are copied
    (the page may apply while it runs); evidence and metadata are only ever
    replaced, never edited in place, by text edits (2026-10-10: the former
    to_dict/from_dict round trip blocked the window ~1 s per match)."""
    from dataclasses import fields
    from ..projects.project_snapshot import copy_json_value
    view = object.__new__(type(project))
    view.__dict__.update({field.name: getattr(project,field.name) for field in fields(project)})
    view.cues = [copy.copy(cue) for cue in project.cues if cue_ids is None or cue.id in cue_ids]
    view.studio_state = dict(project.studio_state or {})
    view.generation_metadata = dict(project.generation_metadata or {})
    view.asr_evidence = dict(project.asr_evidence or {})
    for key in ('manual_caption_text','term_word_overrides'):
        value = view.studio_state.get(key)
        if isinstance(value,dict):
            view.studio_state[key] = copy_json_value({k:v for k,v in value.items() if cue_ids is None or k in cue_ids})
    timeline = view.studio_state.get('caption_timeline')
    if isinstance(timeline,dict):
        view.studio_state['caption_timeline'] = dict(timeline,
            instances=copy_json_value({k:v for k,v in (timeline.get('instances') or {}).items()
                       if cue_ids is None or k in cue_ids}))
    for key in ('translations','translation_records','asr_cue_states'):
        value=view.generation_metadata.get(key)
        if isinstance(value,dict):view.generation_metadata[key]=copy_json_value(value)
    view._review_detached_fields=frozenset(('translations','translation_records','asr_cue_states'))
    return view


def compute_stutter(project, cue_ids, protected, *, cancel_check=None):
    """{cue_id: (text, [TextOccurrence])} for captions that repeat something."""
    from ..subtitle_rules.stutter_cleanup import stutter_occurrences
    found = {}
    for cue in project.cues:
        if cancel_check is not None and cancel_check():
            return {}
        if cue_ids is not None and cue.id not in cue_ids:
            continue
        if _REPEAT_HINT.search(cue.text):
            found[cue.id] = (cue.text, stutter_occurrences(project, cue, protected))
        else:
            found[cue.id] = (cue.text, [])
    return found


class _StutterThread(QThread):
    """Local checks off the UI thread (2026-10-10): stammer repeats per
    caption and one spelling per sound across the transcript."""
    ready = Signal(object)

    def __init__(self, project, protected, entries=(), drafts=None, preferred=(), parent=None, *, cleanup=True):
        super().__init__(parent)
        self.project, self.protected = project, protected
        self.entries, self.drafts, self.preferred = list(entries), dict(drafts or {}), set(preferred)
        self.cleanup = bool(cleanup)

    def run(self):
        result = {"stutter": {}, "consistency": {}, "evidence": {},
                  "texts": {cue_id: text for cue_id, _start, text in self.entries}}
        result['remember'] = {}
        for cue_id, pair in getattr(self, 'remember_inputs', {}).items():
            if self.isInterruptionRequested():
                return
            result['remember'][cue_id] = (pair, single_replacement(*pair))
        try:
            from ..recognition.transcript_evidence import project_evidence
            result["evidence"] = project_evidence(self.project, self.protected, cancel_check=self.isInterruptionRequested)
        except Exception:
            pass
        try:
            if self.isInterruptionRequested():
                return
            if self.cleanup:
                result["stutter"] = compute_stutter(self.project, None, self.protected, cancel_check=self.isInterruptionRequested)
            from ..subtitle_rules.stutter_cleanup import consistency_occurrences, word_tokens
            preferred = set(self.preferred)
            words = lambda text: {word for word, _a, _b in word_tokens(text)}
            # A spelling someone chose is the one to follow: words the user is
            # typing now, and words already changed from the recognized text
            # (an applied edit must never be "unified" back).
            for base, draft in self.drafts.values():
                preferred |= words(draft) - words(base)
            for cue in self.project.cues:
                if cue.original_text and cue.text != cue.original_text:
                    preferred |= words(cue.text) - words(cue.original_text)
            result["consistency"] = consistency_occurrences(self.entries, preferred=preferred,
                                                            cancel_check=self.isInterruptionRequested)
        except Exception:
            pass
        if not self.isInterruptionRequested():
            self.ready.emit(result)


class _SaveThread(QThread):
    """Write a private snapshot while the proofreading page keeps editing."""
    done = Signal(str)

    def __init__(self, project, path, parent=None):
        runtime = getattr(project, "_studio_state_runtime", None)
        if runtime is not None and runtime._active is not None:
            raise RuntimeError("不能在媒体编辑事务提交前保存工程")
        # The caller is the GUI thread. Capture before starting the worker:
        # asdict/save_project walks cues and receipts separately, so sharing
        # the live project could save pre-edit text with post-undo metadata.
        # Keep the existing validated, backed-up atomic save in the worker.
        import marshal
        from ..projects.studio_project import _private_project_payload
        from ..timeline.studio_edit_sequence import persist_sequence
        persist_sequence(project)
        # Recognition evidence and proofreading receipts dominate large
        # projects. Reuse the transaction snapshot copier for those JSON
        # fields, together so aliases within/between them stay consistent.
        # It falls back to deepcopy for values marshal cannot preserve.
        # One immutable byte snapshot of persisted fields. Runtime subscribers,
        # caches and Qt objects never cross this worker boundary. Materializing
        # every cue a second time belongs on the writer, not the input thread.
        payload = _private_project_payload(project)
        try:
            frozen = marshal.dumps(payload, 2)
        except (ValueError, TypeError):
            # Legacy/imported JSON-compatible Mapping subclasses cannot be
            # marshalled. Keep the old deepcopy compatibility on that rare
            # path; never pass their live references to the writer.
            frozen = copy.deepcopy(payload)
        super().__init__(parent)
        self.payload, self.path = frozen, path
        self.error = ''

    def _materialize_snapshot(self):
        import marshal
        from ..projects.studio_project import SubtitleProject
        payload = marshal.loads(self.payload) if isinstance(self.payload, bytes) else self.payload
        return SubtitleProject.from_dict(payload, owned=True)

    def run(self):
        try:
            from ..projects.studio_project import save_project
            project = self._materialize_snapshot()
            save_project(project, self.path, compact=True, owned=True)
            self.done.emit("")
        except Exception as exc:  # reported in the page
            self.error = str(exc) or type(exc).__name__
            self.done.emit(self.error)


class _StandalonePage:
    """The minimal Studio-page surface a text command needs, for a project
    that Studio does not have open (one undo step on a private stack, then an
    atomic save)."""

    def __init__(self, project):
        self.session = SimpleNamespace(project=project, undo_stack=QUndoStack())
        self.cue_controller = None

    def _changed(self, *_args, **_kwargs):
        return None


def _time_label(ms):
    seconds, millis = divmod(max(0, int(ms)), 1000)
    minutes, seconds = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours}:{minutes:02d}:{seconds:02d}" if hours else f"{minutes:02d}:{seconds:02d}.{millis // 100}"


# --------------------------------------------------------------------------
# Page
# --------------------------------------------------------------------------

FILTERS = (("all", "全部字幕"), ("suggested", "有修改建议"), ("pending", "待确认"), ("changed", "已修改"))
FILTER_SHORT = {"all": "全部", "suggested": "有建议"}


def _zoomed(value):
    from ..app.ui_zoom import zoom_factor
    return max(1, round(value * zoom_factor()))


def _heavy(font):
    """The bundled 思源黑体 Heavy face (2026-11-13, user: emphasis must be
    really heavy, not Medium made bold)."""
    from ..design.typography import TITLE_FONT_FAMILIES
    font.setFamilies(list(TITLE_FONT_FAMILIES))
    font.setWeight(QFont.Weight.Black)
    return font


def _ui_font(widget, px, weight):
    font = QFont(widget.font())
    font.setPixelSize(_zoomed(px))
    font.setWeight(weight)
    if weight >= QFont.Weight.Bold:
        _heavy(font)
    return font


class _TermDelegate(QStyledItemDelegate):
    """规范词 as the draft's soft chips: the word, then 别名 … · 命中 N 处.
    The item's text stays the bare canonical word (audits read it)."""

    def __init__(self, page):
        super().__init__(page)
        self.page = page

    def sizeHint(self, option, index):
        return QSize(max(80, option.rect.width()), _zoomed(48))

    def paint(self, painter, option, index):
        theme = _theme()
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(option.rect).adjusted(0, _zoomed(1), -_zoomed(2), -_zoomed(1))
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hover = bool(option.state & QStyle.StateFlag.State_MouseOver)
        fill = blend_hex(theme.surface, theme.text, 0.10 if selected else 0.075 if hover else 0.055)
        if selected:
            painter.setPen(QPen(QColor(blend_hex(theme.surface, theme.accent, 0.55)), max(1.0, _zoomed(1.4))))
        else:
            painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(fill))
        painter.drawRoundedRect(rect, _zoomed(10), _zoomed(10))
        record = index.data(Qt.ItemDataRole.UserRole + 1)
        name = str(index.data(Qt.ItemDataRole.DisplayRole) or "")
        fresh = index.data(Qt.ItemDataRole.ForegroundRole) is not None
        inner = rect.adjusted(_zoomed(10), _zoomed(5), -_zoomed(8), -_zoomed(5))
        title = _ui_font(self.page, 13, QFont.Weight.Bold)
        painter.setFont(title)
        painter.setPen(QColor(theme.accent_text if fresh else theme.text))
        half = inner.height() / 2
        metrics = QFontMetricsF(title)
        painter.drawText(QRectF(inner.left(), inner.top(), inner.width(), half), int(Qt.AlignmentFlag.AlignVCenter),
                         metrics.elidedText(name, Qt.TextElideMode.ElideRight, inner.width()))
        aliases = list(getattr(record, "aliases", ()) or ())
        sub = tr("别名 {names}", names="、".join(aliases)) if aliases else tr("没有别名")
        hits = getattr(self.page, "_term_hits", {}).get(name, 0)
        if hits:
            sub += " · " + tr("命中 {count} 处", count=hits)
        small = _ui_font(self.page, 11, QFont.Weight.Normal)
        painter.setFont(small)
        painter.setPen(QColor(legible(theme.text_muted, fill, theme, 4.5)))
        painter.drawText(QRectF(inner.left(), inner.top() + half, inner.width(), half), int(Qt.AlignmentFlag.AlignVCenter),
                         QFontMetricsF(small).elidedText(sub, Qt.TextElideMode.ElideRight, inner.width()))
        painter.restore()


class _LibraryDelegate(QStyledItemDelegate):
    """A chosen library row is tinted under its box and name (the draft)."""

    def paint(self, painter, option, index):
        if index.data(Qt.ItemDataRole.CheckStateRole) == Qt.CheckState.Checked.value or \
                index.data(Qt.ItemDataRole.CheckStateRole) == Qt.CheckState.Checked:
            theme = _theme()
            painter.save()
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(blend_hex(theme.surface, theme.accent, 0.12)))
            painter.drawRoundedRect(QRectF(option.rect).adjusted(0, 0, -_zoomed(2), 0), _zoomed(10), _zoomed(10))
            painter.restore()
        super().paint(painter, option, index)


class _CountButton(QPushButton):
    """A filter segment as in the draft: the label, then its count in a
    small round badge. ``text()`` keeps the full 「有修改建议 3 条」."""

    def __init__(self, label, tone="plain", parent=None):
        super().__init__(label, parent)
        self.label, self.count, self.tone = label, 0, tone
        self.setMouseTracking(True)

    def set_parts(self, label, count):
        if (label, count) != (self.label, self.count):
            self.label, self.count = label, count
            self.updateGeometry()
            self.update()

    def _fonts(self):
        return (_ui_font(self, 13, QFont.Weight.Bold if self.isChecked() else QFont.Weight.Medium),
                _ui_font(self, 11, QFont.Weight.Bold))

    def sizeHint(self):
        label, badge = self._fonts()
        width = (QFontMetricsF(label).horizontalAdvance(self.label) + QFontMetricsF(badge).horizontalAdvance(str(self.count))
                 + _zoomed(14) + _zoomed(6) + _zoomed(24))
        return QSize(int(width), _zoomed(32))

    def minimumSizeHint(self):
        return self.sizeHint()

    def paintEvent(self, _event):
        theme = _theme()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect())
        if self.isChecked():
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(blend_hex(theme.app_background, theme.text, 0.10)))
            painter.drawRoundedRect(rect.adjusted(0, 1.5, 0, 0), _zoomed(10), _zoomed(10))
            painter.setBrush(QColor(theme.surface_elevated if theme.is_light else theme.surface))
            painter.drawRoundedRect(rect.adjusted(0, 0, 0, -1.5), _zoomed(10), _zoomed(10))
        elif self.underMouse():
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(blend_hex(theme.app_background, theme.text, 0.05)))
            painter.drawRoundedRect(rect, _zoomed(10), _zoomed(10))
        label_font, badge_font = self._fonts()
        label_w = QFontMetricsF(label_font).horizontalAdvance(self.label)
        badge_text = str(self.count)
        badge_w = QFontMetricsF(badge_font).horizontalAdvance(badge_text) + _zoomed(14)
        x = (rect.width() - label_w - _zoomed(6) - badge_w) / 2
        painter.setFont(label_font)
        painter.setPen(QColor(theme.text if self.isChecked() else theme.text_secondary))
        painter.drawText(QRectF(x, 0, label_w + 2, rect.height()), int(Qt.AlignmentFlag.AlignVCenter), self.label)
        badge_h = _zoomed(17)
        badge = QRectF(x + label_w + _zoomed(6), (rect.height() - badge_h) / 2, badge_w, badge_h)
        if self.tone == "dark":
            fill, ink = theme.text, (theme.surface_elevated if theme.is_light else theme.surface)
        elif self.tone == "amber" and self.count:
            from ..app.completion_widgets import soft_hue
            on = getattr(theme, "on_vivid", "#ffffff")
            fill, ink = soft_hue(theme.warning, on), on
        else:
            fill = blend_hex(theme.app_background, theme.text, 0.15)
            ink = legible(theme.text_secondary, fill, theme, 4.5)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(fill))
        painter.drawRoundedRect(badge, badge_h / 2, badge_h / 2)
        painter.setFont(badge_font)
        painter.setPen(QColor(ink))
        painter.drawText(badge, int(Qt.AlignmentFlag.AlignCenter), badge_text)
        if self.hasFocus() and self.focusPolicy() != Qt.FocusPolicy.NoFocus:
            pen = QPen(QColor(theme.accent), 1.5)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(rect.adjusted(1, 1, -1, -1), _zoomed(10), _zoomed(10))
        painter.end()


class _AdoptAllButton(QPushButton):
    """采用全部建议 as in the draft: green, a tick, the number left in a
    white round badge."""

    def __init__(self, text, parent=None):
        super().__init__(text, parent)
        self.badge = ""
        self.colors = ("#2f6a3d", "#285c35", "#ffffff")
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def set_badge(self, value):
        value = str(value or "")
        if value != self.badge:
            self.badge = value
            self.updateGeometry()
            self.update()

    def _fonts(self):
        return _ui_font(self, 15, QFont.Weight.Black), _ui_font(self, 12, QFont.Weight.Bold)

    def sizeHint(self):
        text, badge = self._fonts()
        width = _zoomed(16) + _zoomed(18) + _zoomed(8) + QFontMetricsF(text).horizontalAdvance(self.text()) + _zoomed(18)
        if self.badge:
            width += _zoomed(8) + QFontMetricsF(badge).horizontalAdvance(self.badge) + _zoomed(16)
        return QSize(int(width), max(self.minimumHeight(), _zoomed(44)))

    def minimumSizeHint(self):
        return self.sizeHint()

    def paintEvent(self, _event):
        theme = _theme()
        base, hover, ink = self.colors
        if not self.isEnabled():
            base = blend_hex(theme.surface, theme.text, 0.08)
            ink = theme.disabled
        elif self.underMouse() or self.isDown():
            base = hover
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect())
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(base))
        painter.drawRoundedRect(rect, _zoomed(14), _zoomed(14))
        text_font, badge_font = self._fonts()
        text_w = QFontMetricsF(text_font).horizontalAdvance(self.text())
        badge_w = (QFontMetricsF(badge_font).horizontalAdvance(self.badge) + _zoomed(16)) if self.badge else 0
        total = _zoomed(18) + _zoomed(8) + text_w + ((_zoomed(8) + badge_w) if badge_w else 0)
        x = (rect.width() - total) / 2
        cy = rect.height() / 2
        pen = QPen(QColor(ink), max(2.0, _zoomed(3) * 0.85))
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        k = _zoomed(18) / 24
        painter.drawPolyline(QPolygonF([QPointF(x + 5 * k, cy + 0 * k), QPointF(x + 10 * k, cy + 5 * k),
                                        QPointF(x + 19 * k, cy - 5 * k)]))
        x += _zoomed(18) + _zoomed(8)
        painter.setFont(text_font)
        painter.setPen(QColor(ink))
        painter.drawText(QRectF(x, 0, text_w + 2, rect.height()), int(Qt.AlignmentFlag.AlignVCenter), self.text())
        if badge_w:
            x += text_w + _zoomed(8)
            badge_h = _zoomed(20)
            badge = QRectF(x, cy - badge_h / 2, badge_w, badge_h)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor("#ffffff" if self.isEnabled() else blend_hex(theme.surface, theme.text, 0.14)))
            painter.drawRoundedRect(badge, badge_h / 2, badge_h / 2)
            painter.setFont(badge_font)
            painter.setPen(QColor(base if self.isEnabled() else theme.disabled))
            painter.drawText(badge, int(Qt.AlignmentFlag.AlignCenter), self.badge)
        if self.hasFocus():
            painter.setPen(QPen(QColor(ink), 1.5, Qt.PenStyle.DotLine))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(rect.adjusted(3, 3, -3, -3), _zoomed(11), _zoomed(11))
        painter.end()


class _ProgressLine(QWidget):
    """A thin bar under the bulk bar's counts: adopted / ignored / open."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("proofreadProgress")
        self.parts = (0, 0, 0)
        self.setFixedHeight(6)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setMaximumWidth(320)

    def set_parts(self, adopted, ignored, remaining):
        parts = (max(0, int(adopted)), max(0, int(ignored)), max(0, int(remaining)))
        if parts != self.parts:
            self.parts = parts
            self.update()

    def paintEvent(self, _event):
        theme = _theme()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        rect = QRectF(self.rect())
        radius = rect.height() / 2
        painter.setBrush(QColor(blend_hex(theme.surface, theme.text, 0.10)))
        painter.drawRoundedRect(rect, radius, radius)
        total = sum(self.parts)
        if total:
            adopted, ignored, _remaining = self.parts
            done = rect.width() * (adopted + ignored) / total
            if done > 0:
                painter.setBrush(QColor(blend_hex(theme.surface, theme.text, 0.26)))
                painter.drawRoundedRect(QRectF(rect.left(), rect.top(), max(done, rect.height()), rect.height()), radius, radius)
            if adopted:
                painter.setBrush(QColor(getattr(theme, "success", theme.accent)))
                painter.drawRoundedRect(QRectF(rect.left(), rect.top(), max(rect.width() * adopted / total, rect.height()),
                                               rect.height()), radius, radius)
        painter.end()


class _ColumnHeader(QWidget):
    """The draft's strip over the captions (2026-11-13): select-all box ·
    序号 · 时间 | 原文 · 英语 ☐ 参与校对 | 译文 · 简体中文 ▾ ☐ 参与校对.

    The two 参与校对 boxes say whether that side takes part (and is listed);
    both make the paired view. The page's ``TextTargetSelector`` stays the
    model: the boxes set its mode and its track combo moves in here."""

    def __init__(self, page):
        super().__init__(page)
        self.page = page
        self.setObjectName("proofreadColumns")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setFixedHeight(36)
        self.select_all = QCheckBox(self)
        self.select_all.setObjectName("proofreadSelectAll")
        self.select_all.setToolTip(tr("全选当前列表"))
        self.select_all.clicked.connect(self._select_all)
        self.meta = QLabel(tr("序号 · 时间"), self)
        self.meta.setObjectName("proofreadColumnLabel")
        self.source_label = QLabel(tr("原文"), self)
        self.source_label.setObjectName("proofreadColumnLabel")
        self.source = QCheckBox(tr("参与校对"), self)
        self.source.setObjectName("proofreadColumnCheck")
        self.translation_label = QLabel(tr("译文"), self)
        self.translation_label.setObjectName("proofreadColumnLabel")
        self.translation = QCheckBox(tr("参与校对"), self)
        self.translation.setObjectName("proofreadColumnCheck")
        self.track = page.text_targets.track
        outer = page.text_targets.layout()
        if outer is not None:
            outer.removeWidget(self.track)
        for index in range(outer.count() if outer is not None else 0):
            nested = outer.itemAt(index).layout()
            if nested is not None:
                nested.removeWidget(self.track)
        self.track.setParent(self)
        self.track.setObjectName("proofreadTrackCombo")
        self.track.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        bind_text(self.track, "译文语言 / 轨道", property="toolTip")
        self.note = QLabel(self)
        self.note.setObjectName("proofreadColumnNote")
        for box, tip in ((self.source, "原文参与校对并列出；取消后只校对译文"),
                         (self.translation, "译文参与校对并列在原文右边；取消后只校对原文")):
            box.setToolTip(tr(tip))
            box.toggled.connect(lambda _checked=False, which=box: self._toggled(which))
        page.list.columns_changed.connect(self.place)

    def _select_all(self):
        if self.page._batch_selected:
            self.page._batch_clear()
        else:
            self.page._batch_select_all()
        self.sync_selection()

    def sync_selection(self):
        chosen = set(getattr(self.page, "_batch_selected", ()))
        state = Qt.CheckState.Unchecked
        if chosen:
            eligible = self.page._batch_eligible_ids()
            state = Qt.CheckState.Checked if eligible and eligible <= chosen else Qt.CheckState.PartiallyChecked
        self.select_all.blockSignals(True)
        self.select_all.setTristate(state == Qt.CheckState.PartiallyChecked)
        self.select_all.setCheckState(state)
        self.select_all.blockSignals(False)

    def sync(self):
        targets = self.page.text_targets
        mode = targets.mode_value()
        has_translation = targets.track.count() > 1
        rows = getattr(self.page, "_rows", ())
        language = next((getattr(row.get("target"), "language", "") for row in rows if not _is_translation_row(row)), "")
        from ..projects.subtitle_import import language_label
        source_text = tr("原文") + (f" · {language_label(language)}" if language else "")
        self.source_label.setText(source_text)
        tabs = getattr(self.page, "rail_tabs", ())
        if tabs:
            tabs[0].setText(source_text)
            target = targets.track.currentText().split(" · ")[0] if has_translation and targets.track.currentData() else ""
            tabs[1].setText(tr("译文") + (f" · {target}" if target else ""))
        for box, value in ((self.source, mode in {"original", "both"}), (self.translation, mode in {"translation", "both"})):
            box.blockSignals(True)
            box.setChecked(value)
            box.blockSignals(False)
        self.translation.setEnabled(has_translation)
        for widget in (self.translation, self.translation_label):
            widget.setVisible(has_translation)
        self.track.setVisible(has_translation and mode != "original")
        self.note.setText(tr("暂无译文；仍可校对原文。"))
        self.note.setVisible(not has_translation)
        self.sync_selection()
        self.place()

    def _toggled(self, which):
        source, translation = self.source.isChecked(), self.translation.isChecked()
        if not source and not translation:
            which.blockSignals(True)
            which.setChecked(True)
            which.blockSignals(False)
            return
        mode = "both" if source and translation else "original" if source else "translation"
        combo = self.page.text_targets.mode
        combo.setCurrentIndex(combo.findData(mode))

    def place(self, *_args):
        """Put each label over its column of the list."""
        lst = self.page.list
        offset = lst.mapTo(self.page, lst.rect().topLeft()).x() - self.mapTo(self.page, self.rect().topLeft()).x()
        columns = lst.column_geometry()
        height = self.height()
        zoom = lst._zoom or 1

        def put(widget, x, max_w=None):
            if not widget.isVisibleTo(self):
                return int(x)
            hint = widget.sizeHint()
            width = hint.width() if max_w is None else min(hint.width(), int(max_w))
            widget.setGeometry(int(x), (height - hint.height()) // 2, max(0, width), hint.height())
            return int(x) + width

        end = put(self.select_all, offset + round(14 * zoom))
        put(self.meta, end + round(8 * zoom))
        mode = self.page.text_targets.mode_value()

        def side(label, box, x, limit, combo=False):
            end = put(label, x, limit)
            if combo and self.track.isVisibleTo(self):
                end = put(self.track, end + 2, max(60, limit - (end - x) - 90))
            return put(box, end + round(10 * zoom))

        first_x, first_w = columns[0]
        if lst.paired and len(columns) > 1:
            side(self.source_label, self.source, offset + first_x, first_w)
            second_x, second_w = columns[1]
            side(self.translation_label, self.translation, offset + second_x, second_w, combo=True)
            return
        right = self.width() - round(14 * zoom)
        if mode == "translation":
            side(self.translation_label, self.translation, offset + first_x, first_w, combo=True)
            spare = [self.source_label, self.source]
        else:
            side(self.source_label, self.source, offset + first_x, first_w)
            spare = [self.translation_label, self.translation] if self.translation.isVisibleTo(self) else [self.note]
        width = sum(widget.sizeHint().width() for widget in spare) + round(10 * zoom) * (len(spare) - 1)
        x = right - width
        for widget in spare:
            x = put(widget, x) + round(10 * zoom)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.place()

    def showEvent(self, event):
        super().showEvent(event)
        QTimer.singleShot(0, self.place)


class _CompactSwitch(SwitchControl):
    """The app's switch, as wide as its label (the toolbar has no room for
    the form layout's 155 px)."""

    def sizeHint(self):
        return QSize(62 + self.fontMetrics().horizontalAdvance(self.text()) + 6, 36)


class _SpeakerDot(QWidget):
    """A speaker's colour: filled when shown, a ring when hidden."""

    def __init__(self, color, parent=None):
        super().__init__(parent)
        self.color = color
        self.hollow = False
        self.setFixedSize(12, 12)

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        color = QColor(self.color) if QColor(self.color).isValid() else QColor(_theme().text_muted)
        size = min(self.width(), self.height())
        rect = QRectF((self.width() - size) / 2 + 1, (self.height() - size) / 2 + 1, size - 2, size - 2)
        if self.hollow:
            painter.setPen(QPen(color, max(1.5, size / 6)))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            rect = rect.adjusted(1, 1, -1, -1)
        else:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(color)
        painter.drawEllipse(rect)
        painter.end()


def _map_position(opcodes, position, *, end=False, before_insert=False):
    """Index in the new text for ``position`` of the old text.

    At an insertion point the position has two places; ``before_insert``
    picks the one in front of the inserted text."""
    for tag, i1, i2, j1, j2 in opcodes:
        if before_insert and tag == "insert" and position == i1 and not end:
            return j1
        if tag == "equal":
            if i1 <= position < i2 or end and i1 < position <= i2:
                return j1 + (position - i1)
        elif tag in {"replace", "delete"}:
            if i1 <= position < i2:
                return j2 if end else j1
            if end and position == i2:
                return j2
        elif tag == "insert" and position == i1 and not end:
            continue
    return opcodes[-1][4] if opcodes else position


def _context(text, a, b, size=2):
    return text[max(0, a - size):a], text[b:b + size]


def rebase_issue(issue, old_text, new_text, opcodes=None):
    """Follow ``issue`` from ``old_text`` to ``new_text``.

    Whether a proposal is in the project is read from the text itself, so
    writes from this page, Studio, undo and redo all land in the same state:
    the original wording at its place = not adopted, the replacement there =
    adopted; neither = stale (never reuse old indices)."""
    original, replacement = issue["original"], issue["replacement"]
    a, b = issue["span"]
    current = replacement if issue["checked"] else original
    left, right = issue.get("context") or _context(old_text, a, b)
    if old_text == new_text:
        return True
    opcodes = opcodes if opcodes is not None else SequenceMatcher(None, old_text, new_text, autojunk=False).get_opcodes()
    start = _map_position(opcodes, a)
    end = _map_position(opcodes, b, end=True) if b > a else start
    starts = list(dict.fromkeys((start, _map_position(opcodes, a, before_insert=True))))

    def place(position, applied):
        length = len(replacement if applied else original)
        issue["span"] = (position, position + length)
        issue["checked"] = applied
        issue["context"] = _context(new_text, position, position + length)
        issue["stale"] = False
        issue.pop("anchor", None)
        return True

    # 1) The same place with its neighbours: decide adopted / not adopted.
    order = sorted((True, False), key=lambda flag: -len(replacement if flag else original))
    for applied in order:
        word = replacement if applied else original
        for candidate in starts:
            anchor = candidate - len(left)
            if anchor >= 0 and new_text.startswith(left + word + right, anchor):
                return place(candidate, applied)
    # 2) The place itself, without neighbours (a neighbour changed too).
    # A diff can align either surviving copy of a repeated fragment.
    ambiguous = bool(current and old_text.count(current) > 1 and old_text.count(current) != new_text.count(current))
    for applied in order:
        word = replacement if applied else original
        for candidate in starts:
            unchanged = any(tag == 'equal' and x1 <= a and b <= x2
                            and candidate == y1+a-x1 for tag,x1,x2,y1,y2 in opcodes)
            if word and new_text.startswith(word, candidate) and (unchanged and not ambiguous or applied and word != current):
                return place(candidate, applied)
    if not replacement and original and start == end and current == original:
        return place(start, True)  # the characters this deletion named are gone
    # A unique word elsewhere alone does not establish its identity.
    for applied, word in ((False, original), (True, replacement)):
        if not word:
            continue
        hits = [m.start() for m in re.finditer(re.escape(word), new_text)]
        if len(hits) == 1 and (left or right) and new_text[max(0,hits[0]-len(left)):hits[0]+len(word)+len(right)] == left+word+right:
            return place(hits[0], applied)
    # Keep the text it was last valid in: undo/redo may bring that back.
    issue["anchor"] = (old_text, issue["checked"])
    issue["stale"], issue["checked"] = True, False
    return False


def rebase_issues(issues, old_text, new_text):
    """``rebase_issue`` for a caption's proposals. A stale one is checked
    again against the text it was last valid in, so a replacement that is
    undone (or redone) shows the proposal as it was, not as expired."""
    opcodes = SequenceMatcher(None, old_text, new_text, autojunk=False).get_opcodes()
    for issue in issues:
        if not issue["stale"]:
            rebase_issue(issue, old_text, new_text, opcodes)
            continue
        anchor = issue.get("anchor")
        if anchor is None:
            continue
        anchor_text, checked = anchor
        issue["stale"], issue["checked"] = False, checked
        if anchor_text == new_text:
            issue.pop("anchor", None)
        else:
            rebase_issue(issue, anchor_text, new_text)


def adopt_text(text, issues, adopt=True):
    """``text`` with ``issues`` adopted (or reverted), right to left."""
    for issue in sorted(issues, key=lambda item: item["span"][0], reverse=True):
        a, b = issue["span"]
        if adopt and not issue["checked"] and text[a:b] == issue["original"]:
            text = text[:a] + issue["replacement"] + text[b:]
        elif not adopt and issue["checked"] and text[a:a + len(issue["replacement"])] == issue["replacement"]:
            text = text[:a] + issue["original"] + text[a + len(issue["replacement"]):]
    return text


def issue_pair(row, issue):
    """(old, new) words of a proposal, e.g. 古龙 → 骨龙 for a 古 → 骨 hit.

    Used for the batch replace offered on right click and for the proposal
    line: whole words (like 记住), never a lone character that would replace
    every 古 in the project. None for deletions."""
    if not issue["replacement"]:
        return None
    key = (row["base"], issue["checked"], issue["span"])
    cached = issue.get("_pair")
    if cached is not None and cached[0] == key:
        return cached[1]
    text = row["base"]
    before, after = ((adopt_text(text, [issue], adopt=False), text) if issue["checked"]
                     else (text, adopt_text(text, [issue], adopt=True)))
    pair = single_replacement(before, after) if before != after else None
    pair = pair or (issue["original"], issue["replacement"])
    issue["_pair"] = (key, pair)
    return pair


def group_pair(row, group):
    """(old, new) for a batch replace started from a proposal group: the
    whole name when the group belongs to one (魔草巫灵 → 魔草乌灵), else the
    whole word (古龙 → 骨龙); never a lone character. None for deletions."""
    if group is None or group["options"] or group["after"] is None:
        return None
    before, after = group["before"], group["after"]
    changes = text_changes(before, after)
    if not changes:
        return None
    if len(group["parts"]) == 1 and not (group["name"] or group["formed"]):
        return issue_pair(row, row["issues"][group["parts"][0]])
    i1, i2, j1, j2 = changes[0][0], changes[-1][1], changes[0][2], changes[-1][3]
    for name, text, (x1, x2) in ((group["name"], before, (i1, i2)), (group["formed"], after, (j1, j2))):
        if not name:
            continue
        at = text.find(name)
        while at >= 0:
            if at <= x1 and x2 <= at + len(name):
                # The text around the changes is the same on both sides.
                left, right = x1 - at, at + len(name) - x2
                left = min(left, i1, j1)
                right = min(right, len(before) - i2, len(after) - j2)
                i1, i2, j1, j2 = i1 - left, i2 + right, j1 - left, j2 + right
                break
            at = text.find(name, at + 1)
        break
    old, new = before[i1:i2], after[j1:j2]
    if not old or not new:
        return None
    return old, new


class GlossaryProofreadPage(QWidget):
    SAVE_DRAIN_TIMEOUT_MS = 15_000
    back_requested = Signal()
    applied = Signal(str)
    saving_changed = Signal(bool, str, str)
    # Set by the first-run tutorial while it runs: "AI 校对" then uses this offline
    # stand-in (same arguments as preview_glossary_correction) instead of a request.
    ai_stand_in = None

    def __init__(self, window):
        super().__init__()
        self.setObjectName("glossaryProofreadPage")
        self._window = window
        self._project_path = ""
        self._project = None
        self._studio_project = None
        self._standalone = None
        self._stack = None
        self._writing = False
        self._binding = None
        self._snapshot = None
        self._empty_source_notice = ''
        self._snapshot_digest = None
        self._library_ids = ()
        self._inherit_origin = ""
        self._receipt = None
        self._worker = None
        self._worker_ai = False
        self._worker_scope_all = True
        self._generation = 0
        self._rows = []
        self._by_id = {}
        self._flash = ""
        self._queued = None
        self._conflict_choices = {}
        self._conflict_rows = []
        self._review_choices = {}
        self._session_added = set()
        self._session_added_labels = set()
        self._ai_status = ""
        self._term_overrides = {}
        self._delete_confirm = None
        self._ime_commit_at = 0.0
        self._ime_composing = False
        self._player = CuePlayer(self)
        self._player.state_changed.connect(self._playing_changed)
        self._player.failed.connect(self._set_status)
        self._library_dirty = False
        self._library_edits = []
        self._save_thread = None
        self._save_again = False
        self._save_error = ""
        self._terms = TermIndex()
        self._search_aliases = {}
        self._search_selected_term = ""
        self._excluded = set()  # search hits the user excluded: {(cue_id, start)}
        self._batch_selected = set()
        self._sticky = ("", set())  # (needle, captions just replaced): kept listed
        # (filter key, needle, speaker) and captions edited while listed there:
        # they stay in place until the user leaves or re-picks that filter.
        self._held = (None, set())
        self._hits = []  # listed search hits in list order: [(cue_id, start, end)]
        self._hidden_speakers = set()  # speaker ids whose captions this page hides (per project)
        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.setInterval(700)
        self._save_timer.timeout.connect(self._save_now)
        self._filter_timer = QTimer(self)
        self._filter_timer.setSingleShot(True)
        self._filter_timer.setInterval(140)
        self._filter_timer.timeout.connect(self._apply_search_view)
        self._count_timer = QTimer(self)
        self._count_timer.setSingleShot(True)
        self._count_timer.setInterval(120)
        self._count_timer.timeout.connect(self._refresh_replace_count)
        self._rematch_ids = set()
        self._local_check_ids = set()
        self._cue_versions = {}
        self._row_states = {}
        self._row_summaries = {}
        self._filter_counts = {}
        self._proposal_totals = {}
        self._filter_context = None
        self._scope_members = set()
        self._scope_held_only = set()
        self._rematch_timer = QTimer(self)
        self._rematch_timer.setSingleShot(True)
        self._rematch_timer.setInterval(500)
        self._rematch_timer.timeout.connect(self._rematch_changed)
        self._build()
        self.refresh_theme_palette()
        # Normally already loaded after Studio opened its project.
        from ..subtitle_rules.stutter_cleanup import warm_text_analysis
        warm_text_analysis()

    # compatibility views ----------------------------------------------
    @property
    def _entries(self):
        """Flat list of (row, issue) proposals, for diagnostics and audits."""
        return [dict(issue, cue_id=row["cue_id"], before=row["base"], after=self._issue_after(row, issue))
                for row in self._rows for issue in row["issues"] if issue["kind"] != "suspect"]

    @staticmethod
    def _issue_after(row, issue):
        return adopt_text(row["base"], [issue], adopt=not issue["checked"]) if not issue["checked"] else row["base"]

    @property
    def suggestions(self):
        return self.list

    def pending_values(self):
        """{cue_id: text} still waiting to be written — always empty now:
        every action on this page is written to the project at once."""
        return {}

    def changed_values(self):
        """{cue_id: text} changed in the project since the page opened."""
        return {row["cue_id"]: row["base"] for row in self._rows if row["base"] != row["origin"]}

    # build ------------------------------------------------------------
    def _caption(self, text):
        label = QLabel(text)
        label.setObjectName("proofreadCaption")
        return label

    def _note(self, text=""):
        label = QLabel(text)
        label.setObjectName("proofreadNote")
        label.setWordWrap(True)
        return label

    def _card(self):
        """A soft-filled section of the side column (no frame, 2026-10-23)."""
        card = QFrame()
        card.setObjectName("proofreadCard")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(6)
        return card, layout

    def _section_header(self, title, extra=None):
        row = QHBoxLayout()
        row.setSpacing(8)
        row.addWidget(self._caption(title))
        row.addStretch(1)
        if extra is not None:
            row.addWidget(extra)
        return row

    def _build(self):
        """2026-11-13 bilingual design A (user picked it on the canvas, with
        design B's proposal bubbles): the checks — 口吃整理 · 按词库匹配 ·
        AI 校对 — sit at the right of the title row; filters, find and
        replace share one row; a column header names 原文 / 译文 over the
        list (and chooses which take part); every bulk action lives in the
        bar under the list with 采用全部建议 last. The side column keeps the
        soft cards (词库 / 说话人 / 规范词) and gains the 译文术语库 card.
        (2026-10-23 redesign A: one resident find-and-replace bar, undo/redo
        in the title row.)"""
        from ..design.themed_icons import install_themed_icon
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0,0,0,0)
        self.page_scroll = QScrollArea(self)
        self.page_scroll.setObjectName('proofreadPageScroll')
        self.page_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.page_scroll.setWidgetResizable(True)
        self.page_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        page_body = QWidget()
        page_body.setObjectName('proofreadPageBody')
        self.page_scroll.setWidget(page_body)
        outer.addWidget(self.page_scroll)
        root = QVBoxLayout(page_body)
        root.setContentsMargins(20, 10, 20, 14)
        root.setSpacing(10)
        from ..studio.studio_toolbar_layout import CommandBar, CommandFlowLayout
        header_bar = CommandBar()
        header_bar.setObjectName("proofreadHeader")
        header = CommandFlowLayout(header_bar)
        header.setContentsMargins(0, 0, 0, 0)
        header.expand = {2}
        header.stretch_after = {2}
        header.setSpacing(10)
        self.back_button = QPushButton("返回结果")
        self.back_button.setObjectName("proofreadNav")
        self.back_button.setFixedHeight(38)
        self.back_button.clicked.connect(self._back)
        install_themed_icon(self.back_button, "fa5s.arrow-left", "secondary")
        header.addWidget(self.back_button)
        heading_box = QWidget()
        heading = QVBoxLayout(heading_box)
        heading.setContentsMargins(0, 0, 0, 0)
        heading.setSpacing(0)
        title = QLabel("AI 词库校对")
        title.setObjectName("proofreadTitle")
        heading.addWidget(title)
        self.file_label = QLabel()
        self.file_label.setObjectName("proofreadFile")
        self.file_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        heading.addWidget(self.file_label)
        header.addWidget(heading_box)
        # What just happened, as a quiet line beside the title (no bubble).
        self.status_label = QLabel()
        self.status_label.setObjectName("proofreadStatus")
        self.status_label.setWordWrap(True)
        self.status_label.setMinimumWidth(120)
        self.status_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.status_label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        header.addWidget(self.status_label)
        self.sidebar_button = QPushButton(tr('词库与说话人'))
        self.sidebar_button.setObjectName('proofreadContent')
        self.sidebar_button.setFixedHeight(38)
        self.sidebar_button.clicked.connect(self._open_sidebar)
        self.sidebar_button.hide()
        header.addWidget(self.sidebar_button)
        self.undo_button = QPushButton()
        self.redo_button = QPushButton()
        for button, icon, name, handler in ((self.undo_button, "fa5s.undo", "撤销（Ctrl+Z）", self._undo),
                                            (self.redo_button, "fa5s.redo", "重做（Ctrl+Y）", self._redo)):
            button.setObjectName("proofreadIcon")
            button.setFixedSize(38, 38)
            button.setAccessibleName(tr(name))
            button.setToolTip(tr(name))
            install_themed_icon(button, icon, "secondary")
            button.clicked.connect(handler)
            button.setEnabled(False)
            header.addWidget(button)
        divider = QFrame()
        divider.setObjectName("proofreadDivider")
        divider.setFixedSize(1, 26)
        header.addWidget(divider)
        self.stutter_toggle = _CompactSwitch(tr("口吃整理"))
        self.stutter_toggle.setObjectName("proofreadToggle")
        self.stutter_toggle.setToolTip(tr("列出同一人卡顿、起句重来的重复字（只改显示文字，不删音频）；"
                                          "采用后才写回"))
        self.stutter_toggle.setChecked(self._stored_stutter())
        self.stutter_toggle.toggled.connect(self._stutter_toggled)
        header.addWidget(self.stutter_toggle)
        self.punctuation_toggle = _CompactSwitch(tr('标点建议'))
        self.punctuation_toggle.setObjectName('proofreadToggle')
        self.punctuation_toggle.setChecked(False)
        self.punctuation_toggle.setToolTip(tr('仅在工程已选择“添加标点”时允许标点建议；与口吃整理独立。'))
        self.punctuation_toggle.toggled.connect(self._edit_policy_changed)
        header.addWidget(self.punctuation_toggle)
        self.local_button = QPushButton("按词库匹配")
        self.local_button.setObjectName("proofreadContent")
        self.local_button.setFixedHeight(40)
        install_themed_icon(self.local_button, "fa5s.book", "zone_content")
        bind_text(self.local_button, '只用所选词库里已确认的写法在本机匹配，不调用 AI', property='toolTip')
        self.local_button.clicked.connect(lambda: self._restart_review(False))
        header.addWidget(self.local_button)
        self.ai_button = QPushButton("AI 校对")
        self.ai_button.setObjectName("proofreadAI")
        self.ai_button.setFixedHeight(40)
        install_themed_icon(self.ai_button, "fa5s.magic", "on_accent")
        bind_text(self.ai_button, '用已配置的校对模型结合所选词库和上下文生成建议（会调用付费模型）；不会直接修改字幕',
                  property='toolTip')
        self.ai_button.clicked.connect(self._run_ai)
        header.addWidget(self.ai_button)
        self.retry_ai_button = QPushButton(tr('重试未完成项'))
        self.retry_ai_button.setObjectName('proofreadGhost')
        self.retry_ai_button.setFixedHeight(40)
        self.retry_ai_button.clicked.connect(self._retry_failed_review)
        self.retry_ai_button.hide()
        header.addWidget(self.retry_ai_button)
        self.cancel_button = QPushButton("取消")
        self.cancel_button.setObjectName("proofreadGhost")
        self.cancel_button.setFixedHeight(40)
        self.cancel_button.clicked.connect(self._cancel_run)
        self.cancel_button.hide()
        header.addWidget(self.cancel_button)
        root.addWidget(header_bar)

        # The 原文 / 译文 choice is driven from the column header above the
        # list; the selector stays the model (tests, audits and callers).
        from ..studio.text_target_widgets import TextTargetSelector
        self.text_targets = TextTargetSelector(self, compact=True)
        self.text_targets.changed.connect(self._text_scope_changed)
        self.text_targets.hide()
        root.addWidget(self.text_targets)

        body = QHBoxLayout()
        self._body_layout = body
        body.setSpacing(14)
        # ---------------------------------------------------------- left
        left = QFrame()
        left.setObjectName("proofreadSide")
        # Sized by _fit_left_panel: grows with the interface zoom but never
        # takes the captions' room (at most ~0.3 of the page).
        left.setProperty("uiZoomOwnSize", True)
        self.left_panel = left
        left_outer = QVBoxLayout(left)
        left_outer.setContentsMargins(0, 0, 0, 0)
        left_scroll = QScrollArea()
        left_scroll.setObjectName("proofreadLeftScroll")
        left_scroll.setWidgetResizable(True)
        left_scroll.setFrameShape(QFrame.Shape.NoFrame)
        left_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        left_body = QWidget()
        left_body.setObjectName("proofreadLeftBody")
        left_scroll.setWidget(left_body)
        left_outer.addWidget(left_scroll)
        left_layout = QVBoxLayout(left_body)
        left_layout.setContentsMargins(0, 0, 0, 0)
        left_layout.setSpacing(10)
        # 术语库 (2026-11-13, the user's draft): one card, 原文 / 译文 tabs; the
        # libraries are rows of boxes, the chosen ones tinted; adding a name
        # is one field with 加入, where it goes is one quiet line under it.
        card, layout = self._card()
        self.library_card = card
        head = QHBoxLayout()
        head.setSpacing(8)
        head.addWidget(self._caption("术语库"))
        head.addStretch(1)
        self.source_terms_enabled = QCheckBox(tr('校对时启用'))
        self.source_terms_enabled.setObjectName("proofreadEnabled")
        self.source_terms_enabled.setToolTip(tr('启用原文校对术语库'))
        self.source_terms_enabled.setChecked(True)
        self.source_terms_enabled.toggled.connect(self._source_terms_toggled)
        head.addWidget(self.source_terms_enabled)
        layout.addLayout(head)
        tabs = QFrame()
        tabs.setObjectName("proofreadRailTabs")
        tabs_row = QHBoxLayout(tabs)
        tabs_row.setContentsMargins(3, 3, 3, 3)
        tabs_row.setSpacing(3)
        self.rail_tab_group = QButtonGroup(self)
        self.rail_tab_group.setExclusive(True)
        self.rail_tabs = []
        for index, label in enumerate(("原文", "译文")):
            button = QPushButton(tr(label))
            button.setObjectName("proofreadRailTab")
            button.setCheckable(True)
            button.setFixedHeight(30)
            self.rail_tab_group.addButton(button, index)
            self.rail_tabs.append(button)
            tabs_row.addWidget(button, 1)
        self.rail_tabs[0].setChecked(True)
        layout.addWidget(tabs)
        layout.addSpacing(2)
        self.rail_pages = QStackedWidget()
        self.rail_pages.setObjectName("proofreadRailPages")
        self.rail_tab_group.idClicked.connect(self.rail_pages.setCurrentIndex)
        layout.addWidget(self.rail_pages)
        source_page = QWidget()
        source_page.setObjectName("proofreadRailPage")
        source = QVBoxLayout(source_page)
        source.setContentsMargins(0, 0, 0, 0)
        source.setSpacing(6)
        self.library_list = QListWidget()
        self.library_list.setObjectName("proofreadLibraries")
        self.library_list.setProperty("uiZoomOwnSize", True)  # whole rows: _fit_library_list
        self.library_list.setFixedHeight(110)
        self.library_list.setSpacing(1)
        self.library_list.setItemDelegate(_LibraryDelegate(self.library_list))
        self.library_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.library_list.itemChanged.connect(self._libraries_changed)
        source.addWidget(self.library_list)
        self.library_note = self._note()
        self.library_note.hide()
        source.addWidget(self.library_note)
        add_row = QHBoxLayout()
        add_row.setSpacing(6)
        self.term_input = QPlainTextEdit()
        self.term_input.setObjectName("proofreadInput")
        self.term_input.setFixedHeight(36)
        self.term_input.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        bind_text(self.term_input, '风丹→枫丹', property='placeholderText')
        self.term_input.setToolTip(tr("只想改一句字幕，在右侧双击修改即可；这里把写法存进词库。每行一个：左边写常被听错的写法，"
                                      "右边写正确写法，用空格、“-”或 Tab 隔开（可直接从表格粘贴）；只写一个词就是标准写法。"))
        self.term_input.textChanged.connect(self._preview_terms)
        add_row.addWidget(self.term_input, 1)
        self.add_button = QPushButton("加入")
        self.add_button.setObjectName("proofreadAdd")
        self.add_button.setFixedHeight(36)
        bind_text(self.add_button, '把上面的专有名词加入所选词库', property='toolTip')
        self.add_button.clicked.connect(self._add_terms)
        add_row.addWidget(self.add_button)
        self.quick_capture_button = QPushButton(tr("✨ 随手贴"))
        self.quick_capture_button.setObjectName("proofreadSoft")
        self.quick_capture_button.setFixedHeight(36)
        bind_text(self.quick_capture_button, '贴上百科、人名表或错词清单，本机拆词或用文字 AI 整理并补易听错别名，加入后立刻重扫全片（快捷键 T）', property='toolTip')
        self.quick_capture_button.clicked.connect(lambda: self._open_quick_capture())
        add_row.addWidget(self.quick_capture_button)
        source.addLayout(add_row)
        self.term_preview = QLabel()
        self.term_preview.setObjectName("proofreadTermPreview")
        self.term_preview.setWordWrap(True)
        self.term_preview.setTextFormat(Qt.TextFormat.RichText)
        self.term_preview.linkActivated.connect(self._flip_term)
        self.term_preview.hide()
        source.addWidget(self.term_preview)
        target_row = QHBoxLayout()
        target_row.setSpacing(2)
        into = QLabel(tr("加到"))
        into.setObjectName("proofreadTiny")
        target_row.addWidget(into)
        self.target_combo = QComboBox()
        self.target_combo.setEditable(True)
        self.target_combo.setObjectName("proofreadTinyCombo")
        self.target_combo.lineEdit().setPlaceholderText(tr("词库（可输入新名称）"))
        self.target_combo.currentIndexChanged.connect(self._target_changed)
        self.target_combo.editTextChanged.connect(self._target_changed)
        target_row.addWidget(self.target_combo, 1)
        kind = QLabel(tr("· 分类"))
        kind.setObjectName("proofreadTiny")
        target_row.addWidget(kind)
        self.category_combo = QComboBox()
        self.category_combo.setObjectName("proofreadTinyCombo")
        for category in CATEGORIES:
            self.category_combo.addItem(category, category)
        self.category_combo.setCurrentIndex(self.category_combo.findData("其他"))
        target_row.addWidget(self.category_combo)
        # The narrow column decides their width, not their longest entry.
        for combo, letters in ((self.target_combo, 6), (self.category_combo, 2)):
            combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            combo.setMinimumContentsLength(letters)
        source.addLayout(target_row)
        self.target_note = self._note()
        self.target_note.setObjectName("proofreadTiny")
        source.addWidget(self.target_note)
        self.add_status = self._note()
        self.add_status.hide()
        source.addWidget(self.add_status)
        # Kept for its tooltip and audits; the draft shows no summary line.
        self.library_summary = QLabel()
        self.library_summary.setObjectName("proofreadTiny")
        self.library_summary.hide()
        source.addWidget(self.library_summary)
        self.variant_review = QPushButton(tr('同音 / 近形变体…'))
        self.variant_review.clicked.connect(self._open_variant_review)
        source.addWidget(self.variant_review)
        self.rail_pages.addWidget(source_page)
        # 译文 tab: the translation libraries (was a full-width row above the page).
        translation_page = QWidget()
        translation_page.setObjectName("proofreadRailPage")
        translation = QVBoxLayout(translation_page)
        translation.setContentsMargins(0, 0, 0, 0)
        translation.setSpacing(6)
        self.translation_card = translation_page
        from .translation_terms_ui import TranslationTermsWidget
        from .translation_terms import policy_of
        self.translation_term_libraries = TranslationTermsWidget(
            lambda: policy_of(self._live_project()[0]), self._store_translation_terms, self)
        self.translation_term_libraries.setObjectName("proofreadTranslationTerms")
        self.translation_term_libraries.layout().setDirection(QBoxLayout.Direction.TopToBottom)
        self.translation_term_libraries.layout().setSpacing(6)
        self.translation_term_libraries.summary.setObjectName("proofreadNote")
        self.translation_term_libraries.manage.setObjectName("proofreadSoft")
        self.translation_term_libraries.manage.setFixedHeight(32)
        translation.addWidget(self.translation_term_libraries)
        self.recheck_translation_button = QPushButton('使用当前词库重新校对译文')
        self.recheck_translation_button.setObjectName('proofreadSoft')
        self.recheck_translation_button.setFixedHeight(32)
        def recheck_translation():
            self.text_targets.mode.setCurrentIndex(self.text_targets.mode.findData('translation'))
            self._restart_review(False)
        self.recheck_translation_button.clicked.connect(recheck_translation)
        translation.addWidget(self.recheck_translation_button)
        self.term_conflicts_button = QPushButton(tr('查看术语冲突…'))
        self.term_conflicts_button.setObjectName('proofreadSoft')
        self.term_conflicts_button.setFixedHeight(32)
        self.term_conflicts_button.clicked.connect(self._show_term_conflicts)
        self.term_conflicts_button.hide()
        translation.addWidget(self.term_conflicts_button)
        translation.addStretch(1)
        self.rail_pages.addWidget(translation_page)
        left_layout.addWidget(card)
        # 说话人 (2026-10-23, user): hide narration and the like.
        card, layout = self._card()
        self.speaker_card = card
        self.speaker_badge = QLabel()
        self.speaker_badge.setObjectName("proofreadBadge")
        self.speaker_badge.hide()
        layout.addLayout(self._section_header("说话人", self.speaker_badge))
        self.speaker_rows = QVBoxLayout()
        self.speaker_rows.setSpacing(2)
        layout.addLayout(self.speaker_rows)
        self.speaker_note = self._note(tr("隐藏的说话人不列出；采用全部、AI 校对和「当前列表」的替换都会跳过它"))
        layout.addWidget(self.speaker_note)
        self.speaker_card.hide()
        left_layout.addWidget(card)
        self._speaker_widgets = {}
        # 规范词: each a soft chip — the word, then 别名 … · 命中 N 处.
        card, layout = self._card()
        self.term_count = QLabel()
        self.term_count.setObjectName("proofreadHeadNote")
        layout.addLayout(self._section_header("规范词", self.term_count))
        self.term_filter = QLineEdit()
        self.term_filter.setObjectName("proofreadSearch")
        self.term_filter.setPlaceholderText(tr("筛选规范词或别名"))
        self.term_filter.setClearButtonEnabled(True)
        self.term_filter.textChanged.connect(self._fill_terms)
        layout.addWidget(self.term_filter)
        self.term_list = QListWidget()
        self.term_list.setObjectName("proofreadTerms")
        self.term_list.setMinimumHeight(150)
        self.term_list.setSpacing(2)
        self.term_list.setItemDelegate(_TermDelegate(self))
        self.term_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.term_list.itemClicked.connect(self._term_clicked)
        layout.addWidget(self.term_list, 1)
        self.term_list.itemDoubleClicked.connect(lambda *_: self._edit_current_term())
        term_actions = QHBoxLayout()
        term_actions.setSpacing(4)
        self.term_edit = QPushButton(tr("编辑"))
        self.term_delete = QPushButton(tr("删除"))
        self.term_undo = QPushButton(tr("撤销修改"))
        self.term_edit.setToolTip(tr("编辑词条"))
        self.term_undo.setToolTip(tr("撤销词库修改"))
        for button, handler, name in ((self.term_edit, self._edit_current_term, "proofreadSoft"),
                                      (self.term_delete, self._delete_current_term, "proofreadSoft"),
                                      (self.term_undo, self._undo_term_edit, "proofreadMini")):
            button.setObjectName(name)
            button.setFixedHeight(30)
            button.clicked.connect(handler)
            term_actions.addWidget(button, 1)
        self.term_delete.setToolTip(tr("删除整个词条及其别名；只删错误别名请点编辑词条。可撤销。"))
        self.term_undo.setEnabled(False)
        layout.addLayout(term_actions)
        left_layout.insertWidget(1, card, 1)
        body.addWidget(left, 0)

        # ---------------------------------------------------------- right
        right = QFrame()
        right.setObjectName("proofreadPanel")
        right_layout = QVBoxLayout(right)
        # The draft: filters and find sit above the columns; the panel holds
        # the column header, the captions and the bulk bar edge to edge.
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(0)
        from ..studio.studio_toolbar_layout import CommandBar, CommandFlowLayout
        tools = CommandBar()
        tools.setObjectName("proofreadFilterBar")
        flow = CommandFlowLayout(tools)
        flow.setContentsMargins(0, 0, 0, 0)
        flow.setSpacing(8)
        # Filters and speakers, then find-and-replace; groups wrap when narrow.
        filters = QWidget()
        filters.setObjectName("proofreadFilters")
        filters_layout = QHBoxLayout(filters)
        filters_layout.setContentsMargins(0, 0, 0, 0)
        filters_layout.setSpacing(8)
        segment = QFrame()
        segment.setObjectName("proofreadSeg")
        segment_layout = QHBoxLayout(segment)
        segment_layout.setContentsMargins(3, 3, 3, 3)
        segment_layout.setSpacing(2)
        self.filter_group = QButtonGroup(self)
        self.filter_group.setExclusive(True)
        self.filter_buttons = {}
        for key, label in FILTERS:
            # The draft: short label plus a round count badge.
            button = _CountButton(tr(FILTER_SHORT.get(key, label)),
                                  tone={"all": "dark", "suggested": "amber"}.get(key, "plain"))
            button.setObjectName("proofreadFilter")
            button.setCheckable(True)
            button.setFixedHeight(32)
            button.setProperty("filterKey", key)
            button.setToolTip(tr({"all": "本工程全部字幕（条）",
                                  "suggested": "有修改建议的字幕条数；一条字幕可以有几处建议",
                                  "pending": "需要你看一眼的字幕条数：还没决定的建议，或疑似专名",
                                  "changed": "打开本页以来改过的字幕条数"}[key]))
            self.filter_group.addButton(button)
            self.filter_buttons[key] = button
            segment_layout.addWidget(button)
        self.filter_buttons["all"].setChecked(True)
        self.filter_group.buttonClicked.connect(self._filter_clicked)
        filters_layout.addWidget(segment)
        self.speaker_filter = QComboBox()
        self.speaker_filter.setObjectName("proofreadCombo")
        self.speaker_filter.addItem(tr("全部说话人"), "")
        self.speaker_filter.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        self.speaker_filter.currentIndexChanged.connect(lambda *_: self._apply_filter())
        filters_layout.addWidget(self.speaker_filter)
        flow.addWidget(filters)
        # One resident find-and-replace bar (2026-10-23, user: replacing
        # needed Ctrl+H first). An empty 替换为 only searches.
        self.replace_bar = QFrame()
        self.replace_bar.setObjectName("proofreadReplaceBar")
        self.replace_bar.installEventFilter(self)  # resizes fit the bar (_fit_find_bar)
        self.replace_bar.setMinimumWidth(420)
        bar = QGridLayout(self.replace_bar)
        bar.setContentsMargins(4, 4, 4, 4)
        bar.setSpacing(6)
        self.find_field = QFrame()
        self.find_field.setObjectName("proofreadField")
        find_layout = QHBoxLayout(self.find_field)
        find_layout.setContentsMargins(4, 0, 4, 0)
        find_layout.setSpacing(2)
        self.search = QLineEdit()
        self.search.setObjectName("proofreadFieldEdit")
        self.search.setPlaceholderText(tr("查找字幕或词条（Ctrl+F）"))
        self.search.setClearButtonEnabled(True)
        install_themed_icon(self.search.addAction(QIcon(), QLineEdit.ActionPosition.LeadingPosition),
                            "fa5s.search", "muted")
        self.search.textChanged.connect(self._search_changed)
        self.search.installEventFilter(self)
        find_layout.addWidget(self.search, 1)
        self.hit_label = QLabel()
        self.hit_label.setObjectName("proofreadHitCount")
        find_layout.addWidget(self.hit_label)
        self.hit_prev = QPushButton()
        self.hit_next = QPushButton()
        for button, icon, tip, delta in ((self.hit_prev, "fa5s.chevron-up", "上一处（Shift+Enter）", -1),
                                         (self.hit_next, "fa5s.chevron-down", "下一处（Enter）", 1)):
            button.setObjectName("proofreadMini")
            button.setFixedSize(28, 28)
            button.setToolTip(tr(tip))
            button.setAccessibleName(tr(tip))
            install_themed_icon(button, icon, "secondary")
            button.clicked.connect(lambda _=False, step=delta: self._step_hit(step))
            button.setEnabled(False)
            find_layout.addWidget(button)
        bar.addWidget(self.find_field, 0, 0)
        bar.setColumnStretch(0, 1)
        self.replace_field = QFrame()
        self.replace_field.setObjectName("proofreadField")
        replace_layout = QHBoxLayout(self.replace_field)
        replace_layout.setContentsMargins(4, 0, 8, 0)
        replace_layout.setSpacing(4)
        self.replace_input = QLineEdit()
        self.replace_input.setObjectName("proofreadFieldEdit")
        self.replace_input.setPlaceholderText(tr("替换为（留空只查找）"))
        install_themed_icon(self.replace_input.addAction(QIcon(), QLineEdit.ActionPosition.LeadingPosition),
                            "fa5s.exchange-alt", "muted")
        self.replace_input.installEventFilter(self)
        self.replace_input.textChanged.connect(lambda *_: self._replace_input_changed())
        replace_layout.addWidget(self.replace_input, 1)
        self.replace_key = QLabel("Ctrl+H")
        self.replace_key.setObjectName("proofreadKey")
        replace_layout.addWidget(self.replace_key)
        bar.addWidget(self.replace_field, 0, 1)
        bar.setColumnStretch(1, 1)
        # 2026-10-10 (user): replacing in a filtered list never quietly grows
        # to captions that are not listed; the whole project is a choice.
        self.replace_scope = QComboBox()
        self.replace_scope.setObjectName("proofreadScopeCombo")
        self.replace_scope.addItem(tr("在当前列表里"), "list")
        self.replace_scope.addItem(tr("在整个工程里"), "project")
        # Follows its words when the interface language changes.
        self.replace_scope.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        bind_text(self.replace_scope, '替换范围：当前列表＝上面的筛选、查找结果和显示的说话人（包括还没滚动到的字幕）；整个工程＝全部字幕',
                  property='toolTip')
        self.replace_scope.currentIndexChanged.connect(lambda *_: self._refresh_replace_count())
        bar.addWidget(self.replace_scope, 0, 2)
        self.replace_one = QPushButton(tr("替换"))
        self.replace_one.setObjectName("proofreadBarButton")
        self.replace_one.setFixedHeight(36)
        bind_text(self.replace_one, '替换带框的这一处，然后跳到下一处；可撤销', property='toolTip')
        self.replace_one.clicked.connect(self._replace_current)
        self.replace_one.setEnabled(False)
        bar.addWidget(self.replace_one, 0, 3)
        self.replace_go = QPushButton(tr("全部替换"))
        self.replace_go.setObjectName("proofreadAccent")
        self.replace_go.setFixedHeight(36)
        bind_text(self.replace_go, '按范围替换列出的命中（排除的不改）；一步完成，可撤销', property='toolTip')
        self.replace_go.clicked.connect(self._replace_enter)
        self.replace_go.setEnabled(False)
        bar.addWidget(self.replace_go, 0, 4)
        flow.addWidget(self.replace_bar)
        flow.stretch_after = set()
        flow.expand = {1}
        root.addWidget(tools)
        self.replace_count = QLabel()
        self.replace_count.setObjectName("proofreadReplaceCount")
        self.replace_count.setWordWrap(True)
        self.replace_count.hide()
        root.addWidget(self.replace_count)
        from PySide6.QtGui import QKeySequence, QShortcut
        # Keys come from the shared shortcut registry (customizable, 2026-10-13).
        page_shortcuts = {}
        for action_id, keys, handler in (("proofread.find", "Ctrl+F", self._focus_find),
                                         ("proofread.replace", "Ctrl+H", self._open_replace),
                                         ("proofread.undo", "Ctrl+Z", self._undo),
                                         ("proofread.redo", "Ctrl+Y", self._redo),
                                         ("proofread.redo_alt", "Ctrl+Shift+Z", self._redo)):
            shortcut = QShortcut(QKeySequence(keys), self)
            shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            shortcut.activated.connect(handler)
            page_shortcuts[action_id] = shortcut
        from ..studio.shortcut_registry import keep_keys
        keep_keys(page_shortcuts)
        self.hint_label = QLabel()
        self.hint_label.setObjectName("proofreadHint")
        self.hint_label.setWordWrap(True)
        self.hint_label.hide()
        root.addWidget(self.hint_label)
        # 2026-10-13: what this page checks right now, and the next step when
        # the project brought no glossary (never a blank page to puzzle over).
        self.scope_banner = QFrame()
        self.scope_banner.setObjectName("proofreadScope")
        scope_row = QHBoxLayout(self.scope_banner)
        scope_row.setContentsMargins(12, 4, 6, 4)
        self.scope_text = QLabel()
        self.scope_text.setObjectName("proofreadScopeText")
        self.scope_text.setWordWrap(True)
        scope_row.addWidget(self.scope_text, 1)
        self.scope_use_home = QPushButton(tr("用首页启用的词库检查"))
        self.scope_use_home.setObjectName("proofreadScopeUseHome")
        self.scope_use_home.clicked.connect(self._use_home_libraries)
        scope_row.addWidget(self.scope_use_home)
        self.scope_add = QPushButton()
        bind_text(self.scope_add, '添加词条')
        self.scope_add.setObjectName("proofreadScopeUseHome")
        self.scope_add.clicked.connect(self._focus_term_input)
        scope_row.addWidget(self.scope_add)
        self.scope_add.hide()
        self.scope_dismiss = QPushButton(tr("知道了"))
        self.scope_dismiss.setObjectName("proofreadGhost")
        self.scope_dismiss.clicked.connect(self._dismiss_scope_banner)
        scope_row.addWidget(self.scope_dismiss)
        self.scope_banner.hide()
        root.addWidget(self.scope_banner)
        self.conflicts = ConflictPanel()
        self.conflicts.changed.connect(self._conflict_chosen)
        root.addWidget(self.conflicts)
        self.conflicts.header.toggled.connect(
            lambda expanded: root.setStretchFactor(self.conflicts, 3 if expanded else 0))
        self.list = CaptionReviewList()
        self.list.setProperty("uiZoomOwnSize", True)
        self.list.stutter = self.stutter_toggle.isChecked()
        self.list.play_requested.connect(self._play)
        self.list.edit_requested.connect(self._edit)
        self.list.edit_committed.connect(self._edit_committed)
        self.list.issue_toggled.connect(self._toggle_issue)
        self.list.adopt_requested.connect(self._adopt_current_suggestion)
        self.list.remember_requested.connect(self._remember)
        self.list.revert_requested.connect(self._revert)
        self.list.context_requested.connect(self._context_menu)
        self.list.group_dismissed.connect(self._dismiss_group)
        self.list.group_ignored.connect(self._ignore_group)
        self.list.group_manual.connect(self._manual_group)
        self.list.hit_toggled.connect(self._toggle_hit)
        self.list.reveal_requested.connect(self._reveal_speakers)
        self.list.row_toggled.connect(self._batch_toggle_row)
        self.list.rows_select_all.connect(self._batch_select_all)
        self.list.next_pending_requested.connect(self._jump_next_pending)
        self.list.adopt_option_requested.connect(self._speed_adopt_and_advance)
        self.list.dismiss_current_requested.connect(self._speed_dismiss_and_advance)
        self.list.quick_capture_requested.connect(lambda: self._open_quick_capture())
        # 原文 · 英语 | 译文 · 简体中文 over the list's columns (2026-11-13).
        self.columns_header = _ColumnHeader(self)
        right_layout.addWidget(self.columns_header)
        right_layout.addWidget(self.list, 1)
        # Compact 1-row Speed-Review keycap legend + auto-play toggle (2026-11-25)
        self.speed_bar = QFrame()
        self.speed_bar.setObjectName("proofreadSpeedBar")
        speed_row = QHBoxLayout(self.speed_bar)
        speed_row.setContentsMargins(14, 4, 12, 4)
        speed_row.setSpacing(10)
        self.speed_hint = QLabel(tr("键盘秒审：Tab 跳下一待审 · Space 听原声 · A / 1-3 采纳并跳下条 · D 忽略 · E 手改 · T 随手贴 · 右键 删误判别名"))
        self.speed_hint.setObjectName("proofreadTiny")
        self.speed_hint.setWordWrap(True)
        speed_row.addWidget(self.speed_hint, 1)
        self.auto_play_next = QCheckBox(tr("跳条自动播原声"))
        self.auto_play_next.setObjectName("proofreadTiny")
        self.auto_play_next.setChecked(False)
        speed_row.addWidget(self.auto_play_next)
        right_layout.addWidget(self.speed_bar)
        # Every bulk action under the list; 采用全部建议 last (2026-11-13).
        self.ai_progress_bar = QProgressBar()
        self.ai_progress_bar.setFixedHeight(6)
        self.ai_progress_bar.setTextVisible(False)
        bind_text(self.ai_progress_bar, 'AI 校对进度', property='accessibleName')
        self.ai_progress_bar.hide()
        right_layout.addWidget(self.ai_progress_bar)
        self.ai_review_outcome = ''
        # Three groups that wrap whole: counts | selection | the list actions.
        self.bulk_bar = CommandBar()
        self.bulk_bar.setObjectName("proofreadBulkBar")
        self.bulk_bar.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.bulk_bar.setToolTip(tr("本页的修改会直接写回工程（字幕工作台、预览和导出同时更新）；"
                                    "建议要点一下或勾选才采用。可撤销 / 重做（Ctrl+Z / Ctrl+Y）。"))
        bulk = CommandFlowLayout(self.bulk_bar)
        bulk.setContentsMargins(14, 8, 8, 8)
        bulk.setSpacing(10)
        counts_box = QWidget()
        counts_box.setObjectName("proofreadCounts")
        progress = QVBoxLayout(counts_box)
        progress.setContentsMargins(0, 0, 0, 0)
        progress.setSpacing(5)
        self.count_label = self._note()
        self.count_label.setObjectName("proofreadCount")
        self.count_label.setWordWrap(False)
        self.count_label.setTextFormat(Qt.TextFormat.RichText)
        progress.addWidget(self.count_label)
        self.progress_bar = _ProgressLine()
        progress.addWidget(self.progress_bar)
        bulk.addWidget(counts_box)
        self.batch_group = QFrame()
        self.batch_group.setObjectName("proofreadBatch")
        batch = QHBoxLayout(self.batch_group)
        batch.setContentsMargins(4, 3, 3, 3)
        batch.setSpacing(4)
        self.batch_all = QPushButton(tr("全选当前列表"))
        self.batch_count = QLabel()
        self.batch_count.setObjectName("proofreadBatchCount")
        self.batch_adopt = QPushButton(tr("采用所选"))
        self.batch_ignore = QPushButton(tr("忽略所选"))
        self.batch_clear = QPushButton(tr("清空选择"))
        for button, handler, name in ((self.batch_all, self._batch_select_all, "proofreadPill"),
                                      (self.batch_adopt, self._batch_adopt, "proofreadPillGo"),
                                      (self.batch_ignore, self._batch_ignore, "proofreadPill"),
                                      (self.batch_clear, self._batch_clear, "proofreadPillGhost")):
            button.setObjectName(name)
            button.setFixedHeight(32)
            button.clicked.connect(handler)
        batch.addWidget(self.batch_all)
        batch.addWidget(self.batch_count)
        batch.addWidget(self.batch_adopt)
        batch.addWidget(self.batch_ignore)
        batch.addWidget(self.batch_clear)
        self.batch_adopt.setEnabled(False)
        self.batch_ignore.setEnabled(False)
        bulk.addWidget(self.batch_group)
        actions = QWidget()
        actions.setObjectName("proofreadListActions")
        actions_row = QHBoxLayout(actions)
        actions_row.setContentsMargins(0, 0, 0, 0)
        actions_row.setSpacing(8)
        self.hidden_note = QLabel()
        self.hidden_note.setObjectName("proofreadHiddenNote")
        self.hidden_note.hide()
        actions_row.addWidget(self.hidden_note)
        self.show_speakers_button = QPushButton(tr("显示全部"))
        self.show_speakers_button.setObjectName("proofreadBarButton")
        self.show_speakers_button.setFixedHeight(36)
        bind_text(self.show_speakers_button, '重新显示所有说话人的字幕', property='toolTip')
        self.show_speakers_button.clicked.connect(lambda: self._reveal_speakers(None))
        self.show_speakers_button.hide()
        actions_row.addWidget(self.show_speakers_button)
        self.select_none = QPushButton(tr('忽略当前列表'))
        self.select_all = _AdoptAllButton(tr("采用全部建议"))
        bind_text(self.select_all, '把列表中显示的建议全部写回工程（一步，可撤销）', property='toolTip')
        bind_text(self.select_none, '列表中显示的、已采用的建议改回原文；其余建议标为不采用（一步，可撤销）', property='toolTip')
        for button, state, name, height in ((self.select_none, False, "proofreadQuiet", 40),
                                            (self.select_all, True, "proofreadAdoptAll", 42)):
            button.setObjectName(name)
            button.setFixedHeight(height)
            button.clicked.connect(lambda _=False, value=state: self._set_all(value))
            actions_row.addWidget(button)
        bulk.addWidget(actions)
        bulk.expand = {0}
        bulk.stretch_after = {1}
        bulk.push_right = {1, 2}
        right_layout.addWidget(self.bulk_bar)
        body.addWidget(right, 1)
        root.addLayout(body, 1)
        # Kept for audits and old callers: there is nothing left to apply.
        self.apply_button = QPushButton("应用修改")
        self.apply_button.setObjectName("proofreadPrimary")
        self.apply_button.hide()
        self._fit_left_panel()

    def refresh_theme_palette(self):
        t = _theme()
        colors = mark_colors(t)
        # Soft fills, no hairlines (2026-10-23, the home and Studio redesigns'
        # 「柔和填色」): fields and buttons are tinted areas on their card.
        fill = blend_hex(t.surface, t.text, 0.06)
        fill_hover = blend_hex(t.surface, t.text, 0.10)
        field = t.surface_elevated if t.is_light else t.input_surface
        chip = blend_hex(t.surface, t.accent, 0.14)
        chip_hover = blend_hex(t.surface, t.accent, 0.22)
        content = t.zone_colors.get("content", t.accent_text)
        content_fill = blend_hex(t.surface, content, 0.17)
        warn_fill = blend_hex(t.surface, t.warning, 0.16)
        info_fill = blend_hex(t.surface, t.info, 0.10)
        selection = blend_hex(t.surface, t.accent, 0.45)
        assets = Path(__file__).resolve().parents[2] / "assets" / "controls"
        check = (assets / f"check-{'light' if t.on_accent_is_light else 'dark'}.svg").as_posix()
        chevron = (assets / f"chevron-{'dark' if t.is_light else 'light'}.svg").as_posix()
        # 2026-11-13: AI 校对 in the AI identity hue, 采用全部建议 in success,
        # both quieted like the completion page's cards (soft_hue).
        from ..app.completion_widgets import soft_hue
        from ..design.ui_theme import contrast_ratio
        on_vivid = getattr(t, "on_vivid", t.text_on_accent)
        ai = soft_hue(t.zone_colors.get("ai", t.accent_text), on_vivid)
        go_base = getattr(t, "success", t.accent)
        go = soft_hue(go_base, on_vivid)
        ai_ink = go_ink = on_vivid
        ai_hover = blend_hex(ai, t.text, 0.12)
        go_hover = blend_hex(go, t.text, 0.12)
        go_soft = blend_hex(t.surface, go_base, 0.20)
        go_soft_ink = legible(blend_hex(go_base, t.text, 0.25), go_soft, t)
        ai_check = (assets / f"check-{'light' if QColor(on_vivid).lightnessF() > 0.5 else 'dark'}.svg").as_posix()
        from ..design.typography import TITLE_FONT_STACK
        heavy_stack = TITLE_FONT_STACK
        line = blend_hex(t.surface, t.text, 0.13)
        line_app = blend_hex(t.app_background, t.text, 0.15)
        chrome = blend_hex(t.app_background, t.text, 0.07)
        chrome_hover = blend_hex(t.app_background, t.text, 0.12)
        chrome_line = blend_hex(t.app_background, t.text, 0.26)
        seg = blend_hex(t.app_background, t.text, 0.09)
        strip = blend_hex(t.surface, t.text, 0.045)
        bulk = blend_hex(t.surface, t.text, 0.03)
        soft = blend_hex(t.surface, t.text, 0.04)
        chosen = blend_hex(t.surface, t.accent, 0.12)
        rail_tabs = blend_hex(t.surface, t.text, 0.06)
        input_fill = blend_hex(t.surface, t.text, 0.025)
        box_line = blend_hex(t.surface, t.text, 0.32)
        batch_line = blend_hex(t.surface, t.text, 0.16)
        track_ink = legible(blend_hex(t.info, t.text, 0.25), strip, t)
        success_ink = legible(go_base, t.surface, t)
        if contrast_ratio(go_base, on_vivid) >= 4.5:
            go, go_hover = go_base, blend_hex(go_base, t.text, 0.15)
        self.select_all.colors = (go, go_hover, on_vivid)
        self.select_all.update()
        self.setStyleSheet(f"""
QWidget#glossaryProofreadPage {{ background: transparent; }}
QScrollArea#proofreadPageScroll, QWidget#proofreadPageBody {{ background: transparent; border: 0; }}
QScrollArea#proofreadPageScroll > QWidget#qt_scrollarea_viewport {{ background: transparent; }}
QScrollArea#proofreadLeftScroll, QWidget#proofreadLeftBody, QFrame#proofreadSide {{ background: transparent; border: 0; }}
QScrollArea#proofreadLeftScroll > QWidget#qt_scrollarea_viewport {{ background: transparent; }}
QFrame#proofreadPanel, QFrame#proofreadCard {{ background: {t.surface}; border: 0; border-radius: 16px; }}
QLabel#proofreadTitle {{ color: {t.text}; font-size: 24px; font-family: {heavy_stack}; font-weight: 800; background: transparent; }}
QLabel#proofreadFile {{ color: {t.text_muted}; font-size: 13px; background: transparent; }}
QLabel#proofreadStatus {{ color: {t.text_secondary}; font-size: 13px; background: transparent; padding: 0 6px; }}
QFrame#proofreadDivider {{ background: {blend_hex(t.app_background, t.text, 0.14)}; border: 0; }}
QPushButton#proofreadAI {{ background: {ai}; color: {ai_ink}; border: 0; border-radius: 13px;
    font-size: 15px; font-family: {heavy_stack}; font-weight: 800; padding: 0 18px; }}
QPushButton#proofreadAI:hover {{ background: {ai_hover}; }}
QPushButton#proofreadAdoptAll {{ background: {go}; color: {go_ink}; border: 0; border-radius: 13px;
    font-size: 15px; font-family: {heavy_stack}; font-weight: 800; padding: 0 18px; }}
QPushButton#proofreadAdoptAll:hover {{ background: {go_hover}; }}
QPushButton#proofreadAI:disabled, QPushButton#proofreadAdoptAll:disabled {{ background: {fill}; color: {t.disabled}; }}
QPushButton#proofreadQuiet {{ background: transparent; color: {t.text_secondary}; border: 0; border-radius: 12px;
    font-size: 14px; font-family: {heavy_stack}; font-weight: 800; padding: 0 12px; }}
QPushButton#proofreadQuiet:hover {{ background: {fill_hover}; color: {t.text}; }}
QPushButton#proofreadQuiet:disabled {{ color: {t.disabled}; }}
QFrame#proofreadBatch {{ background: {t.surface}; border: 0; border-radius: 18px; }}
QLabel#proofreadBatchCount {{ color: {t.text}; font-size: 13px; font-family: {heavy_stack}; font-weight: 800; background: transparent; padding: 0 6px; }}
QPushButton#proofreadPill, QPushButton#proofreadPillGo, QPushButton#proofreadPillGhost {{ border: 0; border-radius: 16px;
    font-size: 13px; font-family: {heavy_stack}; font-weight: 800; padding: 0 12px; }}
QPushButton#proofreadPill {{ background: {fill}; color: {t.text}; }}
QPushButton#proofreadPill:hover {{ background: {fill_hover}; }}
QPushButton#proofreadPillGo {{ background: {go_soft}; color: {go_soft_ink}; }}
QPushButton#proofreadPillGo:hover {{ background: {blend_hex(t.surface, go_base, 0.30)}; }}
QPushButton#proofreadPillGhost {{ background: transparent; color: {t.text_secondary}; font-weight: 600; }}
QPushButton#proofreadPillGhost:hover {{ background: {fill_hover}; color: {t.text}; }}
QPushButton#proofreadPill:disabled, QPushButton#proofreadPillGo:disabled {{ background: {fill}; color: {t.disabled}; }}
QLabel#proofreadCount {{ color: {t.text_secondary}; font-size: 13px; background: transparent; }}
QWidget#proofreadColumns {{ background: {fill}; border: 0; border-radius: 11px; }}
QLabel#proofreadColumnLabel, QLabel#proofreadColumnNote {{ color: {t.text_muted}; font-size: 12px; font-family: {heavy_stack}; font-weight: 800;
    background: transparent; }}
QCheckBox#proofreadColumnCheck {{ color: {t.text}; font-size: 13px; font-family: {heavy_stack}; font-weight: 800; background: transparent; spacing: 6px; }}
QCheckBox#proofreadColumnCheck::indicator {{ width: 16px; height: 16px; border-radius: 5px; border: 0;
    background: {blend_hex(t.surface, t.text, 0.16)}; }}
QCheckBox#proofreadColumnCheck::indicator:checked {{ background: {ai}; image: url({ai_check}); }}
QLabel#proofreadCaption {{ color: {t.text}; font-size: 15px; font-family: {heavy_stack}; font-weight: 800; background: transparent; }}
QLabel#proofreadNote {{ color: {t.text_muted}; font-size: 13px; background: transparent; }}
QLabel#proofreadHeadNote {{ color: {t.text_muted}; font-size: 12px; font-weight: 600; background: transparent; }}
QLabel#proofreadBadge {{ color: {legible(t.warning, warn_fill, t)}; background: {warn_fill}; border-radius: 11px;
    font-size: 12px; font-family: {heavy_stack}; font-weight: 800; padding: 2px 10px; }}
QLabel#proofreadReplaceCount {{ color: {t.text_secondary}; font-size: 13px; background: transparent; padding: 0 4px; }}
QLabel#proofreadReplaceCount[warn="true"] {{ color: {legible(t.warning, t.surface, t)}; font-family: {heavy_stack}; font-weight: 800; }}
QLabel#proofreadHiddenNote {{ color: {legible(t.warning, fill, t)}; font-size: 13px; font-family: {heavy_stack}; font-weight: 800; background: transparent; }}
QLabel#proofreadTermPreview {{ color: {t.text}; font-size: 13px; background: {fill}; border: 0; border-radius: 10px;
    padding: 6px 10px; }}
QLabel#proofreadHitCount {{ color: {t.text_muted}; font-size: 12px; font-family: {heavy_stack}; font-weight: 800; background: transparent; padding: 0 4px; }}
QLabel#proofreadKey {{ color: {t.text_muted}; background: {blend_hex(t.surface, t.text, 0.10)}; border-radius: 6px;
    font-size: 11px; font-family: {heavy_stack}; font-weight: 800; padding: 1px 6px; }}
QFrame#proofreadReplaceBar {{ background: {fill}; border: 0; border-radius: 14px; }}
QFrame#proofreadField {{ background: {field}; border: 2px solid transparent; border-radius: 11px; min-height: 34px; }}
QFrame#proofreadField[focused="true"] {{ border-color: {t.accent}; }}
QLineEdit#proofreadFieldEdit {{ background: transparent; border: 0; color: {t.text}; font-size: 14px; padding: 0 2px;
    min-height: 32px; selection-background-color: {selection}; selection-color: {t.text}; }}
QFrame#proofreadSeg {{ background: {fill}; border: 0; border-radius: 12px; }}
QWidget#proofreadBulkBar {{ background: {fill}; border: 0; border-radius: 16px; }}
QWidget#proofreadCounts, QWidget#proofreadListActions {{ background: transparent; }}
QFrame#proofreadSpeakerRow {{ background: transparent; border-radius: 10px; }}
QFrame#proofreadSpeakerRow:hover {{ background: {fill}; }}
QLabel#proofreadSpeakerName {{ color: {t.text}; font-size: 14px; font-family: {heavy_stack}; font-weight: 800; background: transparent; }}
QLabel#proofreadSpeakerName[hiddenSpeaker="true"] {{ color: {t.text_muted}; }}
QLabel#proofreadSpeakerId, QLabel#proofreadSpeakerCount {{ color: {t.text_muted}; font-size: 12px; background: transparent; }}
QListWidget#proofreadLibraries, QListWidget#proofreadTerms {{ background: transparent; border: 0; color: {t.text};
    font-size: 14px; padding: 0; outline: 0; }}
QListWidget#proofreadLibraries::item {{ padding: 4px 6px; border-radius: 9px; min-height: 24px; }}
QListWidget#proofreadTerms::item {{ padding: 5px 8px; border-radius: 9px; }}
QListWidget#proofreadLibraries::item:hover, QListWidget#proofreadTerms::item:hover {{ background: {fill}; }}
QListWidget#proofreadLibraries::item:selected, QListWidget#proofreadTerms::item:selected {{ background: {fill_hover};
    color: {t.text}; }}
QListWidget#proofreadLibraries::indicator {{ width: 18px; height: 18px; border-radius: 6px; border: 0;
    background: {blend_hex(t.surface, t.text, 0.13)}; }}
QListWidget#proofreadLibraries::indicator:checked {{ background: {t.accent}; image: url({check}); }}
QPlainTextEdit#proofreadInput, QLineEdit#proofreadSearch {{ background: {fill}; border: 2px solid transparent;
    border-radius: 11px; color: {t.text}; font-size: 14px; padding: 4px 8px;
    selection-background-color: {selection}; selection-color: {t.text}; }}
QPlainTextEdit#proofreadInput:focus, QLineEdit#proofreadSearch:focus {{ border-color: {t.accent}; }}
QLineEdit#proofreadInlineEditor {{ background: {field}; border: 2px solid {t.accent}; border-radius: 8px;
    color: {t.text}; padding: 0 4px; selection-background-color: {selection}; selection-color: {t.text}; }}
QComboBox#proofreadCombo, QComboBox#proofreadScopeCombo {{ font-size: 14px; min-height: 30px; color: {t.text};
    border: 2px solid transparent; border-radius: 11px; padding: 0 8px 0 10px; }}
QComboBox#proofreadCombo {{ background: {fill}; }}
QComboBox#proofreadScopeCombo {{ background: {field}; font-weight: 600; min-height: 34px; }}
QComboBox#proofreadCombo:hover, QComboBox#proofreadCombo:focus, QComboBox#proofreadScopeCombo:hover,
QComboBox#proofreadScopeCombo:focus {{ border-color: {chip_hover}; }}
QComboBox#proofreadCombo:disabled {{ color: {t.disabled}; }}
QComboBox#proofreadCombo QLineEdit {{ background: transparent; color: {t.text}; border: 0; padding: 0;
    selection-background-color: {blend_hex(t.surface, t.accent, 0.35)}; }}
QComboBox#proofreadCombo::drop-down, QComboBox#proofreadScopeCombo::drop-down {{ border: 0; width: 22px; }}
QComboBox#proofreadCombo::down-arrow, QComboBox#proofreadScopeCombo::down-arrow {{ image: url({chevron}); width: 10px;
    height: 10px; }}
QComboBox#proofreadCombo QAbstractItemView, QComboBox#proofreadScopeCombo QAbstractItemView {{ background: {t.surface_elevated};
    color: {t.text}; border: 0; border-radius: 10px; padding: 4px; selection-background-color: {chip};
    selection-color: {t.accent_text}; outline: 0; }}
QPushButton#proofreadNav {{ background: {t.surface}; color: {t.text}; border: 0; border-radius: 11px; font-size: 14px;
    font-weight: 600; padding: 0 14px; }}
QPushButton#proofreadNav:hover, QPushButton#proofreadIcon:hover {{ background: {t.selected}; }}
QPushButton#proofreadIcon {{ background: {t.surface}; border: 0; border-radius: 11px; }}
QPushButton#proofreadIcon:disabled {{ background: {blend_hex(t.app_background, t.surface, 0.5)}; }}
QPushButton#proofreadSecondary, QPushButton#proofreadBarButton {{ background: {field}; color: {t.text}; border: 0;
    border-radius: 10px; font-size: 13px; font-weight: 600; padding: 0 12px; }}
QPushButton#proofreadSecondary:hover, QPushButton#proofreadBarButton:hover {{ background: {t.selected}; }}
QPushButton#proofreadContent {{ background: {content_fill}; color: {t.text}; border: 0; border-radius: 11px;
    font-size: 14px; font-weight: 600; padding: 0 14px; }}
QPushButton#proofreadContent:hover {{ background: {blend_hex(t.surface, content, 0.26)}; }}
QPushButton#proofreadAccent {{ background: {t.accent}; color: {t.text_on_accent}; border: 0; border-radius: 11px;
    font-size: 14px; font-family: {heavy_stack}; font-weight: 800; padding: 0 16px; }}
QPushButton#proofreadAccent:hover {{ background: {t.accent_hover}; }}
QPushButton#proofreadTint {{ background: {chip}; color: {t.accent_text}; border: 0; border-radius: 10px; font-size: 13px;
    font-family: {heavy_stack}; font-weight: 800; padding: 0 12px; }}
QPushButton#proofreadTint:hover {{ background: {chip_hover}; }}
QPushButton#proofreadGhost {{ background: {fill}; color: {t.text_secondary}; border: 0; border-radius: 10px;
    font-size: 13px; font-weight: 600; padding: 0 12px; }}
QPushButton#proofreadGhost:hover {{ color: {t.text}; background: {fill_hover}; }}
QPushButton#proofreadMini {{ background: transparent; color: {t.text_secondary}; border: 0; border-radius: 8px;
    font-size: 12px; font-weight: 600; padding: 0 8px; }}
QPushButton#proofreadMini:hover {{ background: {fill_hover}; color: {t.text}; }}
QPushButton#proofreadEye {{ background: transparent; border: 0; border-radius: 9px; }}
QPushButton#proofreadEye:hover {{ background: {fill_hover}; }}
QPushButton#proofreadEye:!checked {{ background: {warn_fill}; }}
QPushButton#proofreadFilter {{ background: transparent; color: {t.text_secondary}; border: 0; border-radius: 9px;
    font-size: 13px; font-weight: 600; padding: 0 12px; }}
QPushButton#proofreadFilter:hover {{ color: {t.text}; background: {fill_hover}; }}
QPushButton#proofreadFilter:checked {{ background: {t.accent}; color: {t.text_on_accent}; }}
QPushButton#proofreadPrimary {{ background: {t.accent}; color: {t.text_on_accent}; border: 0; border-radius: 11px;
    font-size: 15px; font-family: {heavy_stack}; font-weight: 800; padding: 0 22px; }}
QPushButton#proofreadPrimary:hover {{ background: {t.accent_hover}; }}
QPushButton#proofreadPrimary:disabled, QPushButton#proofreadAccent:disabled, QPushButton#proofreadSecondary:disabled,
QPushButton#proofreadBarButton:disabled, QPushButton#proofreadTint:disabled, QPushButton#proofreadContent:disabled,
QPushButton#proofreadGhost:disabled, QPushButton#proofreadMini:disabled {{ background: {fill}; color: {t.disabled}; }}
QLabel#proofreadHint {{ background: {info_fill}; color: {t.text}; border: 0; border-radius: 12px; font-size: 14px;
    padding: 8px 12px; }}
QFrame#proofreadScope {{ background: {fill}; border: 0; border-radius: 12px; }}
QFrame#proofreadScope[empty="true"] {{ background: {warn_fill}; border: 1px solid {t.warning}; }}
QFrame#proofreadScope[empty="true"] QLabel {{ color: {legible(t.warning, warn_fill, t)}; font-weight: 700; }}
QLabel#proofreadScopeText {{ color: {t.text_secondary}; font-size: 13px; background: transparent; }}
QPushButton#proofreadScopeUseHome {{ background: {chip}; color: {t.accent_text}; border: 0; border-radius: 9px;
    font-size: 13px; font-family: {heavy_stack}; font-weight: 800; padding: 4px 12px; }}
QPushButton#proofreadScopeUseHome:hover {{ background: {chip_hover}; }}
QFrame#proofreadConflicts {{ background: {blend_hex(t.surface, t.warning, 0.10)}; border: 0; border-radius: 12px; }}
QPushButton#proofreadConflictHeader {{ background: transparent; border: 0; color: {legible(t.warning, t.surface, t)}; font-size: 15px;
    font-family: {heavy_stack}; font-weight: 800; text-align: left; padding: 4px 2px; }}
QPushButton#proofreadConflictHeader[resolved="true"] {{ color: {t.text_secondary}; }}
QPushButton#proofreadConflictHeader:hover {{ color: {t.text}; }}
QLabel#proofreadConflictExplain {{ color: {t.text_secondary}; font-size: 14px; background: transparent; padding-top: 5px; }}
QScrollArea#proofreadConflictScroll, QWidget#proofreadConflictBody {{ background: transparent; border: 0; }}
QFrame#proofreadConflictRow {{ background: {t.surface}; border: 0; border-radius: 10px; }}
QLabel#proofreadConflictTitle {{ color: {t.text}; font-size: 15px; font-family: {heavy_stack}; font-weight: 800; background: transparent; }}
QLabel#proofreadConflictValue {{ color: {t.text}; font-size: 15px; font-family: {heavy_stack}; font-weight: 800; background: transparent; }}
QPushButton#proofreadConflictChoice {{ background: {fill}; color: {t.text_secondary}; border: 0;
    border-radius: 9px; font-size: 13px; padding: 4px 12px; min-height: 26px; }}
QPushButton#proofreadConflictChoice:hover {{ background: {fill_hover}; color: {t.text}; }}
QPushButton#proofreadConflictChoice:checked {{ background: {chip}; color: {t.accent_text}; font-family: {heavy_stack}; font-weight: 800; }}
QMenu#proofreadMenu {{ background: {t.surface_elevated}; color: {t.text}; border: 1px solid {t.border};
    border-radius: 10px; padding: 6px; font-size: 14px; }}
QMenu#proofreadMenu::item {{ padding: 7px 18px; border-radius: 7px; }}
QMenu#proofreadMenu::item:selected {{ background: {chip}; color: {t.text}; }}
QMenu#proofreadMenu::item:disabled {{ color: {t.disabled}; }}
QMenu#proofreadMenu::separator {{ height: 1px; background: {t.border}; margin: 4px 8px; }}
/* 2026-11-13: the user's draft (bilingual design A) — hairline-bordered cards,
   the draft's sizes and weights, controls on the page background outlined. */
QFrame#proofreadCard {{ background: {t.surface}; border: 1.5px solid {line}; border-radius: 18px; }}
QFrame#proofreadPanel {{ background: {t.surface}; border: 1.5px solid {line}; border-radius: 20px; }}
QLabel#proofreadTitle {{ font-size: 21px; font-family: {heavy_stack}; font-weight: 800; }}
QLabel#proofreadFile {{ font-size: 13px; font-weight: 400; }}
QLabel#proofreadCaption {{ font-size: 15px; font-family: {heavy_stack}; font-weight: 800; }}
QLabel#proofreadHeadNote {{ color: {t.text_muted}; font-size: 12px; font-weight: 400; }}
QLabel#proofreadNote {{ font-size: 12px; font-weight: 400; }}
QPushButton#proofreadNav {{ background: {chrome}; border-radius: 18px; font-size: 13px; font-family: {heavy_stack}; font-weight: 800;
    padding: 0 14px 0 10px; }}
QPushButton#proofreadIcon {{ background: {chrome}; border-radius: 12px; }}
QPushButton#proofreadNav:hover, QPushButton#proofreadIcon:hover {{ background: {chrome_hover}; }}
QPushButton#proofreadIcon:disabled {{ background: {chrome}; }}
QPushButton#proofreadContent {{ background: {field}; color: {t.text}; border: 1.5px solid {line_app}; border-radius: 14px;
    font-size: 14px; font-family: {heavy_stack}; font-weight: 800; padding: 0 14px; }}
QPushButton#proofreadContent:hover {{ background: {t.surface}; border-color: {chrome_line}; }}
QPushButton#proofreadAI {{ border-radius: 14px; font-size: 15px; font-family: {heavy_stack}; font-weight: 800; padding: 0 16px; }}
QFrame#proofreadSeg {{ background: {seg}; border: 0; border-radius: 14px; }}
QFrame#proofreadReplaceBar {{ background: transparent; border: 0; border-radius: 0; }}
QFrame#proofreadField {{ background: {field}; border: 1.5px solid {line_app}; border-radius: 12px; min-height: 34px; }}
QFrame#proofreadField[focused="true"] {{ border-color: {t.accent}; }}
QLineEdit#proofreadFieldEdit {{ font-size: 13px; }}
QComboBox#proofreadScopeCombo, QWidget#proofreadFilters QComboBox#proofreadCombo {{ background: {field};
    border: 1.5px solid {line_app}; border-radius: 12px; font-size: 13px; font-weight: 400; min-height: 34px; }}
QPushButton#proofreadBarButton {{ background: {chrome}; border-radius: 12px; font-family: {heavy_stack}; font-weight: 800; }}
QWidget#proofreadColumns {{ background: {strip}; border: 0; border-top-left-radius: 18px; border-top-right-radius: 18px;
    border-bottom-left-radius: 0; border-bottom-right-radius: 0; }}
QLabel#proofreadColumnLabel {{ color: {t.text_secondary}; font-size: 12px; font-family: {heavy_stack}; font-weight: 800; background: transparent; }}
QLabel#proofreadColumnNote {{ color: {t.text_muted}; font-size: 12px; font-weight: 400; background: transparent; }}
QCheckBox#proofreadColumnCheck {{ color: {t.text_muted}; font-size: 12px; font-weight: 400; spacing: 4px; }}
QCheckBox#proofreadColumnCheck::indicator {{ width: 13px; height: 13px; border-radius: 4px; border: 1.5px solid {box_line};
    background: {field}; }}
QCheckBox#proofreadColumnCheck::indicator:checked {{ background: {ai}; border-color: {ai}; image: url({ai_check}); }}
QCheckBox#proofreadSelectAll {{ background: transparent; spacing: 0; }}
QCheckBox#proofreadSelectAll::indicator, QListWidget#proofreadLibraries::indicator {{ width: 16px; height: 16px;
    border-radius: 4px; border: 1.5px solid {box_line}; background: {field}; image: none; }}
QCheckBox#proofreadSelectAll::indicator:checked, QListWidget#proofreadLibraries::indicator:checked {{
    background: {t.accent}; border-color: {t.accent}; image: url({check}); }}
QCheckBox#proofreadSelectAll::indicator:indeterminate {{ background: {chosen}; border-color: {t.accent}; }}
QComboBox#proofreadTrackCombo {{ background: transparent; border: 0; color: {track_ink}; font-size: 12px; font-family: {heavy_stack}; font-weight: 800;
    padding: 0 2px; min-height: 22px; }}
QComboBox#proofreadTrackCombo::drop-down {{ border: 0; width: 14px; }}
QComboBox#proofreadTrackCombo::down-arrow {{ image: url({chevron}); width: 9px; height: 9px; }}
QComboBox#proofreadTrackCombo QAbstractItemView {{ background: {t.surface_elevated}; color: {t.text}; border: 0;
    border-radius: 10px; padding: 4px; selection-background-color: {chip}; selection-color: {t.accent_text}; outline: 0; }}
QWidget#proofreadBulkBar {{ background: {bulk}; border: 0; border-top: 1.5px solid {line}; border-radius: 0;
    border-bottom-left-radius: 18px; border-bottom-right-radius: 18px; }}
QLabel#proofreadCount {{ color: {t.text}; font-size: 13px; font-weight: 400; }}
QFrame#proofreadBatch {{ background: {field}; border: 1.5px solid {batch_line}; border-radius: 19px; }}
QLabel#proofreadBatchCount {{ font-size: 13px; font-family: {heavy_stack}; font-weight: 800; padding: 0 2px 0 8px; }}
QPushButton#proofreadPill, QPushButton#proofreadPillGo, QPushButton#proofreadPillGhost {{ border-radius: 16px;
    font-size: 13px; padding: 0 12px; }}
QPushButton#proofreadPill {{ font-weight: 400; }}
QPushButton#proofreadPillGo {{ font-family: {heavy_stack}; font-weight: 800; }}
QPushButton#proofreadPillGhost {{ font-weight: 400; color: {t.text_muted}; }}
QPushButton#proofreadQuiet {{ font-size: 14px; font-family: {heavy_stack}; font-weight: 800; color: {t.text_secondary}; }}
QCheckBox#proofreadEnabled {{ color: {t.text_muted}; font-size: 12px; font-family: {heavy_stack}; font-weight: 800; spacing: 5px; background: transparent; }}
QCheckBox#proofreadEnabled:checked {{ color: {success_ink}; }}
QCheckBox#proofreadEnabled::indicator {{ width: 7px; height: 7px; border-radius: 3px; border: 0; background: {box_line}; }}
QCheckBox#proofreadEnabled::indicator:checked {{ background: {success_ink}; }}
QFrame#proofreadRailTabs {{ background: {rail_tabs}; border: 0; border-radius: 12px; }}
QPushButton#proofreadRailTab {{ background: transparent; color: {t.text_secondary}; border: 0; border-radius: 9px;
    font-size: 12px; font-weight: 400; padding: 0 6px; }}
QPushButton#proofreadRailTab:hover {{ color: {t.text}; }}
QPushButton#proofreadRailTab:checked {{ background: {field}; color: {t.text}; font-family: {heavy_stack}; font-weight: 800; }}
QStackedWidget#proofreadRailPages, QWidget#proofreadRailPage, QWidget#proofreadTranslationTerms {{ background: transparent; }}
QListWidget#proofreadLibraries {{ font-size: 13px; }}
QListWidget#proofreadLibraries::item {{ padding: 0 8px; border-radius: 10px; min-height: 30px; color: {t.text}; }}
QListWidget#proofreadLibraries::item:selected {{ color: {t.text}; }}
QListWidget#proofreadTerms::item, QListWidget#proofreadTerms::item:hover, QListWidget#proofreadTerms::item:selected {{
    background: transparent; padding: 0; }}
QPlainTextEdit#proofreadInput, QLineEdit#proofreadSearch {{ background: {input_fill}; border: 1.5px solid {line};
    border-radius: 10px; font-size: 12px; padding: 4px 8px; }}
QPushButton#proofreadAdd {{ background: {t.accent}; color: {t.text_on_accent}; border: 0; border-radius: 10px;
    font-size: 12px; font-family: {heavy_stack}; font-weight: 800; padding: 0 13px; }}
QPushButton#proofreadAdd:hover {{ background: {t.accent_hover}; }}
QPushButton#proofreadAdd:disabled {{ background: {fill}; color: {t.disabled}; }}
QLabel#proofreadTiny {{ color: {t.text_muted}; font-size: 11px; font-weight: 400; background: transparent; }}
QComboBox#proofreadTinyCombo {{ background: transparent; border: 0; color: {t.text_muted}; font-size: 11px; font-weight: 400;
    padding: 0 2px; min-height: 18px; }}
QComboBox#proofreadTinyCombo QLineEdit {{ background: transparent; border: 0; color: {t.text_secondary}; padding: 0; }}
QComboBox#proofreadTinyCombo::drop-down {{ border: 0; width: 12px; }}
QComboBox#proofreadTinyCombo::down-arrow {{ image: url({chevron}); width: 8px; height: 8px; }}
QComboBox#proofreadTinyCombo QAbstractItemView {{ background: {t.surface_elevated}; color: {t.text}; border: 0;
    border-radius: 10px; padding: 4px; selection-background-color: {chip}; selection-color: {t.accent_text}; outline: 0; }}
QPushButton#proofreadSoft {{ background: {fill}; color: {t.text}; border: 0; border-radius: 9px; font-size: 12px;
    font-weight: 400; padding: 0 10px; }}
QPushButton#proofreadSoft:hover {{ background: {fill_hover}; }}
QPushButton#proofreadSoft:disabled {{ color: {t.disabled}; }}
QPushButton#proofreadMini {{ font-weight: 400; }}
""")
        self._term_colors = colors
        self._sync_speaker_rows()
        self.list.update()

    def _fit_left_panel(self):
        from ..app.ui_zoom import zoom_factor
        width = min(round(292 * zoom_factor()), max(244, int(self.width() * 0.26)))
        if self.left_panel.width() != width or self.left_panel.minimumWidth() != width:
            self.left_panel.setFixedWidth(width)
        narrow = self.width() < round(1250 * zoom_factor())
        self.sidebar_button.setVisible(narrow)
        if not getattr(self, '_sidebar_open', False):
            self.left_panel.setVisible(not narrow)
        self.status_label.setMinimumWidth(160 if narrow else 260)

    def _open_sidebar(self):
        from PySide6.QtWidgets import QDialog, QDialogButtonBox
        dialog = QDialog(self)
        dialog.setWindowTitle(tr('词库与说话人'))
        layout = QVBoxLayout(dialog)
        self._sidebar_open = True
        layout.addWidget(self.left_panel)
        self.left_panel.show()
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        dialog.resize(self.left_panel.width()+28, min(680,self.window().height()-40))
        try:
            dialog.exec()
        finally:
            layout.removeWidget(self.left_panel)
            self._body_layout.insertWidget(0,self.left_panel)
            self._sidebar_open = False
            self._fit_left_panel()
            dialog.deleteLater()

    def _fit_find_bar(self):
        """A narrow bar keeps its room for the two fields: the key hint goes first."""
        from ..app.ui_zoom import zoom_factor
        self.replace_key.setVisible(self.replace_bar.width() >= round(900 * zoom_factor()))
        grid = self.replace_bar.layout()
        compact = self.replace_bar.width() < round(800 * zoom_factor())
        if compact != getattr(self, '_compact_find', None):
            self._compact_find = compact
            for widget in (self.find_field,self.replace_field,self.replace_scope,self.replace_one,self.replace_go):
                grid.removeWidget(widget)
            if compact:
                grid.addWidget(self.find_field,0,0,1,5)
                grid.addWidget(self.replace_field,1,0,1,2)
                grid.addWidget(self.replace_scope,1,2)
                grid.addWidget(self.replace_one,1,3)
                grid.addWidget(self.replace_go,1,4)
            else:
                for column, widget in enumerate((self.find_field,self.replace_field,self.replace_scope,self.replace_one,self.replace_go)):
                    grid.addWidget(widget,0,column)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit_left_panel()

    def apply_ui_zoom(self, _factor):
        self._fit_left_panel()
        self._fit_find_bar()
        QTimer.singleShot(0, self._fit_library_list)  # after the zoomed sheet sets the row height

    # settings -----------------------------------------------------------
    @staticmethod
    def _stored_stutter():
        from PySide6.QtCore import QSettings
        value = QSettings("2ByteASR", "2ByteASR").value("glossary_proofread/stutter_cleanup", False)
        return str(value).lower() not in {"false", "0"}

    def _stutter_toggled(self, enabled):
        from PySide6.QtCore import QSettings
        QSettings("2ByteASR", "2ByteASR").setValue("glossary_proofread/stutter_cleanup", bool(enabled))
        self.list.stutter = bool(enabled)
        self._edit_policy_changed()
        self._refresh_view()
        # Disabled pending proposals stay in memory without becoming a user
        # decision. Newly enabled cleanup is checked against the current text.
        if enabled and self._rows:
            self._schedule_local_checks()

    def _effective_edit_policy(self):
        from .proofread_constraints import policy_of
        project, _ = self._live_project()
        from ..subtitle_rules.punctuation_style import project_mode, MODE_ADD
        self.punctuation_toggle.setEnabled(project_mode(project) == MODE_ADD)
        if project is not None:
            project._proofread_edit_policy = dict(cleanup=self.stutter_toggle.isChecked(),
                                                 punctuation=self.punctuation_toggle.isChecked())
        return policy_of(project)

    def _edit_policy_changed(self, *_args):
        self._generation += 1
        self._cancel_worker()
        self._filter_context = None
        self._apply_filter()

    # task -------------------------------------------------------------
    def open_task(self, project_path, project=None, hint="", *, studio=None):
        """Show every caption of ``project_path``; match locally right away."""
        if studio is not None and project is not studio.session.project:
            raise ValueError('Proofreading must bind the open Studio document')
        if not self.settle_writes():
            return  # the user keeps the unsaved edits of the open project
        self._rematch_timer.stop()
        if getattr(self, "_local_timer", None) is not None:
            self._local_timer.stop()
        self._rematch_ids.clear()
        self._local_check_ids.clear()
        self._match_on_show = False
        self._local_on_show = False
        self._save_error = ""
        self._batch_selected.clear()
        self._player.stop()
        self._cancel_worker()
        self._generation += 1
        self._stutter_generation = getattr(self, "_stutter_generation", 0) + 1
        self._studio_project = project if studio is not None else None
        self._project_path = str(project_path or "")
        self._project = project
        self._standalone = None
        self._receipt = None
        self._ai_status = ""
        self._failed_review_targets = set()
        self.retry_ai_button.hide()
        live, studio_page = self._live_project()
        self._text_row_cache = {}
        self._by_id = {}
        self.text_targets.bind(live, studio)
        self._prefer_both()
        if live is not None and studio_page is None:
            self._standalone = _StandalonePage(live)
        self._bind_stack(getattr(studio_page.session, "undo_stack", None) if studio_page is not None
                         else (self._standalone.session.undo_stack if self._standalone is not None else None))
        name = Path(getattr(getattr(live, "media", None), "path", "") or self._project_path).name
        self.file_label.setText(name + tr(" · {count} 条字幕", count=len(getattr(live, "cues", ()) or ())))
        self.hint_label.setText(str(hint or ""))
        self.hint_label.setVisible(bool(hint))
        self._conflict_choices = self._load_choices(live)
        self._hidden_speakers = self._load_hidden_speakers(live)
        inherited, origin = inherited_library_ids(live) if live is not None else ((), "")
        self._inherit_origin = origin
        self._scope_dismissed = False
        self._search_selected_term = ""
        self._search_aliases = {}
        self._snapshot = None
        self._snapshot_digest = None
        self._terms = self.list.terms = TermIndex()
        self.term_filter.clear()
        self._fill_terms()
        self._fill_libraries(live, keep=inherited)
        self.term_input.clear()
        self.add_status.hide()
        self._build_rows(live, start_checks=False, populate=False)
        self.filter_buttons["all"].setChecked(True)
        self.search.blockSignals(True)
        self.search.clear()
        self.search.blockSignals(False)
        self._refresh_view()
        studio_cue = str(getattr(studio_page, "selected_cue_id", "") or "") if studio_page is not None else ""
        if studio_cue and studio_cue in self._by_id:
            self.list.current = studio_cue
            self.list.ensure_visible(studio_cue)
            self.list.update()
        from ..app.ui_zoom import apply_to
        apply_to(self)
        # The captions paint first; the local checks start right after. Both
        # threads starting with the page held its first paint back ~1 s
        # (2026-10-10 measurement: 1.25 s → 0.29 s to the first paint).
        generation = self._generation
        self._checks_pending = True
        QTimer.singleShot(150, lambda: self._start_checks(generation))
        if self._empty_source_notice:
            self._set_status(tr('已载入 {count} 条字幕', count=len(self._rows)))
        elif self._selected_ids():
            self._set_status(tr("已显示保存的校对结果 · 正在后台检查 {count} 条字幕（本地）…", count=len(self._rows)))
        else:
            self._set_status(tr("未选择术语库，仍可进行 AI 校对；选择术语库可额外检查专名和固定译法。"))

    def checks_running(self):
        """True while local checks are scheduled or running (tests, audits)."""
        return bool(getattr(self, "_checks_pending", False) or self._worker is not None
                    or getattr(self, "_stutter_threads", None) or self._queued
                    or self._rematch_timer.isActive()
                    or (getattr(self, "_local_timer", None) is not None and self._local_timer.isActive()))

    def _start_checks(self, generation):
        if generation != self._generation:
            return  # another project was opened meanwhile
        self._checks_pending = False
        if getattr(self, '_page_left', False):
            self._local_on_show = True
            self._defer_match(None)
            return
        live, _studio = self._live_project()
        if live is None:
            return

        # One after the other: Python threads do not run in parallel anyway,
        # and two busy threads left the window about a third of the
        # interpreter lock (every Qt event passes Python filters).
        # 2026-11-22 (user): the glossary match goes first; it is what the
        # page is opened for, and it now reports chunk by chunk. Repeats,
        # spelling consistency and evidence follow.
        if self._selected_ids():
            self._run(False)
            match_generation = self._generation

            def then():
                current, _studio = self._live_project()
                if match_generation == self._generation and current is live:
                    self._start_stutter(current)

            if self._worker is None:  # nothing to match: the local checks run now
                self._after_local_match = None
                self._start_stutter(live)
            else:
                self._after_local_match = then
        else:
            self._start_stutter(live)

    def _bind_stack(self, stack):
        previous = self._stack
        if previous is stack:
            self._update_undo_buttons()
            return
        if previous is not None:
            for signal, slot in ((previous.indexChanged, self._stack_changed),
                                 (previous.canUndoChanged, self._update_undo_buttons),
                                 (previous.canRedoChanged, self._update_undo_buttons)):
                try:
                    signal.disconnect(slot)
                except (RuntimeError, TypeError):
                    pass
        self._stack = stack
        if stack is not None:
            getattr(stack, 'captionsIndexChanged', stack.indexChanged).connect(self._stack_changed)
            stack.canUndoChanged.connect(self._update_undo_buttons)
            stack.canRedoChanged.connect(self._update_undo_buttons)
        self._update_undo_buttons()

    def _live_stack(self):
        """The bound undo stack, or None once its owner has destroyed it
        (a stack being destroyed still emits its signals into our slots)."""
        stack = self._stack
        if stack is not None:
            from shiboken6 import isValid
            if not isValid(stack):
                self._stack = stack = None
        return stack

    def _update_undo_buttons(self, *_args):
        stack = self._live_stack()
        can_undo = bool(stack is not None and stack.canUndo())
        can_redo = bool(stack is not None and stack.canRedo())
        self.undo_button.setEnabled(can_undo)
        self.redo_button.setEnabled(can_redo)
        self.undo_button.setToolTip(tr("撤销：{what}", what=stack.undoText()) if can_undo else tr("撤销（Ctrl+Z）"))
        self.redo_button.setToolTip(tr("重做：{what}", what=stack.redoText()) if can_redo else tr("重做（Ctrl+Y）"))

    def _studio_page(self):
        studio = existing_page(self._window, "studio")
        path = str(getattr(studio, "project_path", "") or "")
        project = getattr(getattr(studio, "session", None), "project", None)
        if self._studio_project is not None:
            return studio if project is self._studio_project else None
        if (studio is not None and project is not None and path and self._project_path
                and os.path.normcase(os.path.abspath(path)) == os.path.normcase(os.path.abspath(self._project_path))):
            return studio
        return None

    def _live_project(self):
        """Studio's open project when it has this file open, else our copy."""
        studio = self._studio_page()
        if studio is not None:
            return studio.session.project, studio
        if self._studio_project is not None:
            return None, None  # The editor replaced the document; never write to its old copy.
        if self._project is None and self._project_path:
            from ..projects.studio_project import load_project
            self._project = load_project(self._project_path)
        return self._project, None

    # rows -------------------------------------------------------------
    def _text_entries(self, project=None):
        return self.text_targets.entries(project or self._live_project()[0])

    def _text_lookup(self, project=None):
        return {entry.key: entry for entry in self._text_entries(project)}

    def _prefer_both(self):
        """2026-11-13 (user): with a translation, the page opens on 原文＋译文
        side by side; the track the entry chose (bind) stays selected."""
        targets = self.text_targets
        if targets.track.count() > 1 and targets.mode_value() != "both":
            targets.mode.blockSignals(True)
            targets.mode.setCurrentIndex(targets.mode.findData("both"))
            targets.mode.blockSignals(False)
            targets._changed(emit=False)

    def _text_scope_changed(self):
        self.list.commit_pending_edit()
        self._cancel_worker()
        self._generation += 1
        self._queued = None
        self._stutter_generation = getattr(self, '_stutter_generation', 0) + 1
        self._rematch_timer.stop()
        self._rematch_ids.clear()
        project, _studio = self._live_project()
        if project is not None:
            self._build_rows(project, start_checks=False)
            self._apply_filter()
            self._run(False)

    def _glossary_script(self):
        """zh-Hant when the project's subtitles are 繁體 (2026-10-19, ADR 0132), else None."""
        from ..subtitle_rules.chinese_script import glossary_script
        try:
            return glossary_script(self._live_project()[0])
        except Exception:
            return None

    def _protected_terms(self):
        if self._snapshot is None:
            return ()
        values = {value for library in self._snapshot.libraries for term in library.terms
                  for value in (term.canonical, *term.aliases) if value}
        script = self._glossary_script()
        if script:
            # 繁體 captions: the names as the captions write them too.
            from ..subtitle_rules.chinese_script import convert_text
            values |= {convert_text(value, script) for value in values}
        return tuple(values)

    def _build_rows(self, project, *, start_checks=True, populate=True):
        from ..studio.studio_cue_table import _speaker_color, _speaker_name
        rows = []
        entries = []
        if project is not None:
            if getattr(self.text_targets, '_project', None) is not project:
                self.text_targets.bind(project)
            from ..studio.subtitle_text_targets import target_label, track_label
            entries = sorted(self._text_entries(project), key=lambda e: (e.start_ms, e.end_ms, e.key))
            cache = getattr(self, '_text_row_cache', {})
            cache.update(self._by_id)
            speaker_labels = {}
            track_labels = {}
            target_labels = {}
            # One number per caption: its translation shares it (2026-11-13).
            captions = {}
            for entry in entries:
                owner = (entry.source_cue_id if entry.target.layer == 'translation' and entry.source_cue_id
                         else entry.target.cue_id)
                number = captions.setdefault(owner, len(captions) + 1)
                row = cache.get(entry.key)
                if row is None:
                    row = dict(cue_id=entry.key, number=f"#{number}", time=_time_label(entry.start_ms),
                               start_ms=entry.start_ms, end_ms=entry.end_ms, base=entry.text, origin=entry.text,
                               issues=[], applied=False, remembered=None)
                elif row['base'] != entry.text:
                    self._rebase_row(row, entry.text)
                if entry.speaker_id not in speaker_labels:
                    speaker_labels[entry.speaker_id] = (_speaker_name(project, entry.speaker_id),
                                                       _speaker_color(project, entry.speaker_id).name())
                track_key = (entry.target.layer, entry.target.track_id)
                if track_key not in track_labels:
                    track_labels[track_key] = track_label(project, entry.target)
                target_key = (entry.target.layer,entry.target.language)
                if target_key not in target_labels:
                    target_labels[target_key] = target_label(entry.target)
                row.update(target=entry.target, layer_label=target_labels[target_key], source_text=entry.source_text,
                           source_cue_id=entry.source_cue_id,
                           number=f'#{number}', time=_time_label(entry.start_ms),
                           start_ms=entry.start_ms, end_ms=entry.end_ms,
                           track_label=track_labels[track_key],
                           speaker_id=entry.speaker_id,
                           speaker=speaker_labels[entry.speaker_id])
                row['association_missing'] = bool(entry.target.layer=='translation' and entry.target.storage=='cue' and not entry.source_cue_id)
                if row['association_missing']:row['layer_label'] += tr(' · 未关联原文')
                cache[entry.key] = row
                rows.append(row)
            self._text_row_cache = cache
        from .proofread_groups import group_rows
        rows, self._group_indices = group_rows(rows, entries, project, bilingual=self.text_targets.mode_value() == 'both')
        self._rows = rows
        self._row_order = tuple(row['cue_id'] for row in rows)
        name = Path(getattr(getattr(project,'media',None),'path','') or self._project_path).name
        self.file_label.setText(name + tr(' · {count} 条字幕',count=len(self._group_indices)))
        self._by_id = {row["cue_id"]: row for row in rows}
        if project is not None:
            from .recognition_review_import import existing_review
            imported = existing_review(project, entries)
            self._recognition_review_receipt = imported.receipt
            for hit in imported.hits:
                row = self._by_id.get(hit.target_key)
                if row is not None and not any(i['span']==hit.span and i['replacement']==hit.replacement for i in row['issues']):
                    issue = _issue('ai_review', hit.span, hit.original, hit.replacement, checked=False,
                                   reason=hit.reason, hit=hit, evidence=hit.evidence)
                    issue['recognition_import'] = True
                    if hit.proposal_id:
                        issue['proposal_id'] = hit.proposal_id
                    row['issues'].append(issue)
            for pending in imported.receipt['pending_rows']:
                row = self._by_id.get(pending['cue_id'])
                if row is not None and not any(i['kind']=='suspect' and tuple(i['span'])==tuple(pending['span']) for i in row['issues']):
                    issue = _issue('suspect', tuple(pending['span']), pending['surface'], '', checked=False,
                                   reason=pending['reason'])
                    issue['recognition_import'] = True
                    row['issues'].append(issue)
        from .proofread_retention import restore_row, review_state
        edit_policy = self._effective_edit_policy()
        self._review_round_id = review_state(project)['round_id']
        for row in rows:
            row['_edit_policy'] = edit_policy
            previous = restore_row(project, row)
            if previous is not False and previous != row['base']:
                rebase_issues(row['issues'], previous, row['base'])
            row['applied'] = row['base'] != row['origin']
        self._row_states = {}
        self._cue_versions = dict(getattr(self, '_cue_versions', {}))
        self._row_summaries = {}
        self._filter_context = None
        self._held = (None, set())
        self._row_indexes = {row['cue_id']: index for index, row in enumerate(rows)}
        self._scope_members = set()
        self._scope_held_only = set()
        self._filter_included = {}
        # 原文＋译文: each translation beside its caption (2026-11-13).
        self.list.set_paired(self.text_targets.mode_value() == "both" and any(_is_translation_row(r) for r in rows))
        if populate:
            self.list.set_rows(self._rows)
        else:
            self.list.rows = self._rows
        if hasattr(self, "columns_header"):
            self.columns_header.sync()
        if self._player.cue_id:
            self._playing_changed(self._player.cue_id,self._player.state)
        self._fill_speakers()
        self._batch_selected.intersection_update(self._by_id)
        selected_speaker = self.speaker_filter.currentData()
        self.speaker_filter.blockSignals(True)
        self.speaker_filter.clear()
        self.speaker_filter.addItem(tr("全部说话人"), "")
        for identity in dict.fromkeys(row["speaker_id"] for row in rows):
            name = next(r["speaker"][0] for r in rows if r["speaker_id"] == identity)
            self.speaker_filter.addItem(name or tr("未指定说话人"), identity or "__none__")
        found = self.speaker_filter.findData(selected_speaker)
        self.speaker_filter.setCurrentIndex(max(0, found))
        self.speaker_filter.blockSignals(False)
        if project is not None and start_checks:
            self._start_stutter(project)

    def _preferred_spellings(self):
        if self._snapshot is None:
            return ()
        script = self._glossary_script()
        from ..subtitle_rules.chinese_script import convert_text
        # A 繁體 project unifies toward the 繁體 spelling of each name.
        return tuple({convert_text(term.canonical, script) if script else term.canonical
                      for library in self._snapshot.libraries for term in library.terms
                      if term.confirmed and term.canonical})

    def _schedule_local_checks(self, cue_ids=None):
        self._local_check_ids |= set(cue_ids or self._by_id)
        timer = getattr(self, "_local_timer", None)
        if timer is None:
            timer = self._local_timer = QTimer(self)
            timer.setSingleShot(True)
            timer.timeout.connect(self._run_local_checks)
        timer.start(600)

    def _run_local_checks(self):
        if getattr(self, '_page_left', False):
            self._local_on_show = True
            return
        ids, self._local_check_ids = self._local_check_ids, set()
        self._start_stutter(self._live_project()[0], cue_ids=ids)

    def _start_stutter(self, project, then=None, cue_ids=None):
        if project is None:
            return
        if getattr(self, '_page_left', False):
            self._local_on_show = True
            return
        for previous in getattr(self, "_stutter_threads", ()):
            previous.requestInterruption()
        self._stutter_generation = getattr(self, "_stutter_generation", 0) + 1
        generation = self._stutter_generation
        from ..studio.subtitle_text_targets import review_project
        original_entries = [entry for entry in self._text_entries(project) if entry.target.layer == 'original']
        entries = [(entry.key, entry.start_ms, entry.text) for entry in original_entries]
        scope = None if cue_ids is None else set(cue_ids)
        if scope is not None:
            original_entries = [entry for entry in original_entries if entry.key in scope]
        entries = [(entry.key, entry.start_ms, entry.text) for entry in original_entries]
        view = review_project(_review_copy(project, {entry.target.cue_id for entry in original_entries}), original_entries)
        texts = {cue.id: cue.text for cue in view.cues}
        thread = _StutterThread(view, self._protected_terms(), entries, {},
                                self._preferred_spellings(), self, cleanup=self.stutter_toggle.isChecked())
        thread.remember_inputs = {row['cue_id']: (row['origin'], row['base']) for row in self._rows
                                  if row['origin'] != row['base'] and (scope is None or row['cue_id'] in scope)}
        self._stutter_threads = getattr(self, "_stutter_threads", set()) | {thread}

        def ready(result):
            if generation != self._stutter_generation:
                return
            live, _studio = self._live_project()
            if live is None:
                return
            decisions = self._decisions()
            current = {entry.key: entry.text for entry in self._text_entries(live)}
            for cue_id, (pair, replacement) in result.get('remember', {}).items():
                row = self._by_id.get(cue_id)
                if row is not None and (row['origin'], row['base']) == tuple(pair):
                    row['_remember_input'], row['_remember_pair'] = tuple(pair), replacement
            fresh = {cue_id: hits for cue_id, (text, hits) in result.get("stutter", {}).items()
                     if current.get(cue_id) == text}
            self._add_stutter_issues(live, set(fresh), fresh)
            consistency_ids = self._set_consistency(result.get("consistency", {}), result.get("texts", {}))
            self._set_evidence(result.get("evidence", {}), texts, scope)
            for row in self._rows:
                self._apply_decisions(row, decisions)
            self._apply_filter(cue_ids=None if scope is None else scope | consistency_ids)

        def finished():
            self._stutter_threads.discard(thread)
            responsive_background(False)
            thread.deleteLater()
            if then is not None:
                then()

        thread.ready.connect(ready)
        thread.finished.connect(finished)
        responsive_background(True)
        thread.start()

    def _decisions(self):
        """Proposals the user already answered (dismissed), by identity."""
        return {issue_key(row["cue_id"], issue): issue["checked"] for row in self._rows
                for issue in row["issues"] if issue["reviewed"] and not issue["checked"]}

    def _apply_decisions(self, row, decisions):
        from .proofread_rules import is_ignored
        project, _ = self._live_project()
        from .proofread_retention import review_state
        saved = review_state(project)['rows'].get(row['cue_id'])
        if saved is not None:
            row['review_retained'] = bool(saved.get('retained'))
            row['review_dismissed'] = bool(saved.get('dismissed'))
        for issue in row["issues"]:
            ignored = not issue['checked'] and (row.get('review_dismissed', False)
                or not issue['stale'] and is_ignored(project, row, issue))
            if issue.get("ignored") and not ignored:
                issue["reviewed"] = False
            issue["ignored"] = ignored
            key = issue_key(row["cue_id"], issue)
            if ignored or key in decisions and not issue["checked"]:
                issue["reviewed"] = True

    @staticmethod
    def _keep_applied(row, kinds):
        """Proposals already written stay attached while their check reruns."""
        return [issue for issue in row["issues"] if issue["kind"] in kinds
                and (issue.get('application_parts') or issue["checked"] and not issue["stale"])]

    def _set_evidence(self, found, texts=None, scope=None):
        """Two-recognizer readings, anchored to the caption as it is now."""
        for row in self._rows:
            if scope is not None and row["cue_id"] not in scope or texts is not None and texts.get(row["cue_id"]) != row["base"]:
                continue
            kept = self._keep_applied(row, {"evidence"})
            row["issues"] = [issue for issue in row["issues"] if issue["kind"] != "evidence"] + kept
            source, hits = found.get(row["cue_id"], ("", ()))
            text = row["base"]
            for span, original, replacement, agreed, provider in hits:
                if agreed:
                    reason = tr("FireRed 和 Qwen 都听成「{text}」", text=replacement)
                else:
                    reason = tr("{model} 听成「{text}」；两个模型不一致，请听原声后选择", model=provider, text=replacement)
                issue = _issue("evidence", span, original, replacement, checked=False, reason=reason)
                issue["default"] = bool(agreed)
                if text != source and not relocate_issue(issue, text):
                    continue  # the caption was edited there; the edit decides
                if any(issue_key(row["cue_id"], other) == issue_key(row["cue_id"], issue) for other in kept):
                    continue
                issue["context"] = _context(text, *issue["span"])
                row["issues"].append(issue)

    def _set_consistency(self, found, texts, scope=None):
        """Spelling-consistency proposals, anchored to the text they were found in."""
        changed = set()
        for row in self._rows:
            if scope is not None and row["cue_id"] not in scope:
                continue
            before = [issue_key(row["cue_id"], issue) for issue in row["issues"] if issue["kind"] == "consistency"]
            kept = self._keep_applied(row, {"consistency"})
            row["issues"] = [issue for issue in row["issues"] if issue["kind"] != "consistency"] + kept
            if texts.get(row["cue_id"]) != row["base"]:
                continue  # the caption changed since; the next check covers it
            for hit in found.get(row["cue_id"], ()):
                issue = _issue("consistency", hit.span, hit.original, hit.replacement, checked=False,
                               reason=hit.reason, hit=hit)
                issue["default"] = bool(hit.default_selected)
                issue["context"] = _context(row["base"], *issue["span"])
                row["issues"].append(issue)
            after = [issue_key(row["cue_id"], issue) for issue in row["issues"] if issue["kind"] == "consistency"]
            if before != after:
                changed.add(row["cue_id"])
        return changed

    def _add_stutter_issues(self, project, cue_ids=None, found=None):
        if project is None or not self.stutter_toggle.isChecked():
            return
        if found is None:
            found = {cue_id: hits for cue_id, (_text, hits) in
                     compute_stutter(project, cue_ids, self._protected_terms()).items()}
        for row in self._rows:
            if cue_ids is not None and row["cue_id"] not in cue_ids:
                continue
            kept = self._keep_applied(row, {"stutter", "merge"})
            row["issues"] = [issue for issue in row["issues"] if issue["kind"] not in {"stutter", "merge"}] + kept
            for hit in found.get(row["cue_id"], ()):
                kind = "stutter" if hit.source == "stutter" else "merge"
                issue = _issue(kind, hit.span, hit.original, "", checked=False,
                               reason=hit.reason, hit=hit, evidence=hit.evidence)
                issue["default"] = bool(hit.default_selected)
                issue["context"] = _context(row["base"], *issue["span"])
                row["issues"].append(issue)

    def _refresh_view(self):
        self.list.stutter = self.stutter_toggle.isChecked()
        self._apply_filter()

    def _groups(self, row):
        return issue_groups(row, self._terms, self.stutter_toggle.isChecked())

    def _row_state(self, row, groups=None):
        """(has proposals, needs a look, changed here) of one caption.

        A group is one proposal (one decision); a suspected name without a
        candidate is something to look at, not a proposal."""
        if groups is None:
            groups = self._groups(row)
        current = any(group['state'] != 'adopted' and not group['reviewed'] for group in groups)
        if current and not row.get('review_dismissed'):
            row['review_retained'] = True
        suggested = bool(current) and not row.get('review_dismissed')
        pending = any(group["state"] != "adopted" and not group["reviewed"] for group in groups) or any(
            issue["kind"] == "suspect" and not issue["stale"] and not issue["reviewed"] for issue in row["issues"])
        changed = row["base"] != row["origin"]
        return suggested, pending, changed

    def _needle(self):
        text = self.search.text()
        return text if text.strip() else ""

    def _search_changed(self, *_args):
        if self._needle() != self._search_selected_term:
            self._search_selected_term = ""
        self._excluded = set()
        self._sticky = ("", set())
        self._delete_confirm = None
        self.list.find = dict(self.list.find, current=None)
        self._held = (None, set())
        self._scope_members.difference_update(self._scope_held_only)
        self._scope_held_only.clear()
        if self._needle():
            self._filter_timer.start()
        else:
            self._filter_timer.stop()
            self._apply_search_view()

    def _speaker_hidden(self, row):
        return row.get("speaker_id", "") in self._hidden_speakers

    def _hold_context(self):
        button = self.filter_group.checkedButton()
        key = str(button.property("filterKey")) if button is not None else "all"
        return key, self._needle(), self.speaker_filter.currentData() or ""

    def _hold_row(self, cue_id):
        """2026-11-19 (user): a caption edited under 有修改建议 / 待确认 stays
        where it is, marked 已修改, instead of leaving the list under the
        cursor; a second spot on it stays reachable. Held until the user
        picks a filter again, changes the search or speaker, or reloads."""
        index = self._row_indexes.get(cue_id)
        context = self._hold_context()
        if index is None or context[0] == "all" or index not in set(self.list.visible):
            return
        held_context, held = self._held
        self._held = (context, (set(held) if held_context == context else set()) | {cue_id})

    def _release_row(self, cue_id):
        """Explicitly ignoring a caption sends it away at once (unchanged
        contract: 主动忽略才移出)."""
        self._held[1].discard(cue_id)

    def _filter_clicked(self, *_args):
        """Picking a filter (even the current one) is moving on: held rows go."""
        self._held = (None, set())
        self._filter_context = None
        self._apply_filter()

    def _apply_filter(self, *_args, cue_ids=None, committed_rows=()):
        self._filter_timer.stop()
        order = tuple(row['cue_id'] for row in self._rows) if cue_ids is None else None
        if order is not None and order != getattr(self, '_row_order', order):
            from .proofread_groups import regroup_rows
            self._rows,self._group_indices = regroup_rows(self._rows)
            self.list.rows=self._rows
            self._row_indexes={row['cue_id']:i for i,row in enumerate(self._rows)}
            self._row_order=tuple(row['cue_id'] for row in self._rows)
            self._filter_context=None
        edit_policy = self._effective_edit_policy()
        button = self.filter_group.checkedButton()
        key = str(button.property("filterKey")) if button is not None else "all"
        raw = self._needle()
        speaker = self.speaker_filter.currentData() or ""
        project, _studio = self._live_project()
        project_hidden = project.hidden_speaker_ids() if project is not None else frozenset()
        held_context, held = getattr(self, "_held", (None, set()))
        if held_context != (key, raw, speaker):
            held = set()
            self._held = ((key, raw, speaker), held)
        context = (key, self.stutter_toggle.isChecked(), frozenset(self._hidden_speakers), speaker, project_hidden)
        incremental = cue_ids is not None and context == self._filter_context and bool(self._filter_counts)
        counts = dict(self._filter_counts) if incremental else dict(all=0, suggested=0, pending=0, changed=0)
        totals = dict(self._proposal_totals) if incremental else dict(captions=len(self._rows), proposals=0,
            adopted=0, asked=0, suspects=0, changed=0, ignored=0, remaining=0)
        members = self._scope_members if incremental else set()
        held_only = self._scope_held_only if incremental else set()
        if not incremental:
            self._filter_included = {}
            self._search_documents = {}
        indices = [self._row_indexes[c] for c in cue_ids if c in self._row_indexes] if incremental else range(len(self._rows))
        records = {}
        from .proofread_retention import review_state, row_record, put_records
        from .proofread_constraints import issue_allowed
        saved_rows = review_state(project)['rows']
        for index in indices:
            row = self._rows[index]
            row['_edit_policy'] = edit_policy
            for issue in row['issues']:
                issue['_allow_punctuation'] = edit_policy['punctuation']
                if 'proposal_id' not in issue:
                    issue['proposal_id'] = uuid4().hex
            row['issues'][:] = [issue for issue in row['issues'] if issue_allowed(issue, row['base'], edit_policy)
                               or not edit_policy['cleanup'] and repetition_cleanup(issue, row['base'])]
            identity = row["cue_id"]
            if incremental:
                _old_suggested, _old_pending, _old_changed = self._row_states.get(identity, (False,False,False))
                for label, value in zip(('all', 'suggested', 'pending', 'changed'), (1, _old_suggested, _old_pending, _old_changed)):
                    counts[label] -= value * self._filter_included.get(identity, False)
                for label, value in self._row_summaries.get(identity, {}).items():
                    totals[label] -= value
                members.discard(index)
                held_only.discard(index)
            groups = self._groups(row)
            self._row_states[identity] = self._row_state(row, groups)
            self._search_documents[identity] = (row["base"] + " " + row["origin"] + " " + " ".join(
                f"{issue['original']} {issue['replacement']}" for issue in row["issues"] if not issue["stale"])).casefold()
            if identity not in committed_rows and (row.get('review_retained') or row.get('review_dismissed') or identity in saved_rows):
                record = row_record(row)
                if record != saved_rows.get(identity):
                    records[identity] = record
            summary = dict(proposals=len(groups), adopted=sum(g['state'] == 'adopted' for g in groups),
                remaining=sum(g['state']!='adopted' and not g['reviewed'] for g in groups),
                asked=sum(g['pending'] and g['state'] != 'adopted' and not g['reviewed'] for g in groups),
                suspects=sum(i['kind'] == 'suspect' and not i['stale'] for i in row['issues']),
                changed=int(row['base'] != row['origin']), ignored=int(bool(row.get('review_dismissed')) or any(i.get('ignored') for i in row['issues'])))
            self._row_summaries[identity] = summary
            for label, value in summary.items():
                totals[label] += value
            suggested, pending, changed = self._row_states[identity]
            if speaker and (row.get("speaker_id") or "__none__") != speaker:
                self._filter_included[identity] = False
                continue
            hidden = self._speaker_hidden(row) or row.get("speaker_id") in project_hidden
            self._filter_included[identity] = not hidden
            if not hidden:
                counts["all"] += 1
                counts["suggested"] += suggested
                counts["pending"] += pending
                counts["changed"] += changed
            outside = key == "suggested" and not suggested or key == "pending" and not pending or key == "changed" and not changed
            if outside and identity not in held:
                continue
            if outside:
                held_only.add(index)
            members.add(index)
        self._scope_members, self._scope_held_only = members, held_only
        counted = {'all': set(), 'suggested': set(), 'pending': set(), 'changed': set()}
        for row in self._rows:
            identity = row['cue_id']
            group = row.get('group_id', identity)
            if self._filter_included.get(identity, False):
                counted['all'].add(group)
                for label, flag in zip(('suggested','pending','changed'), self._row_states.get(identity,(False,False,False))):
                    if flag: counted[label].add(group)
        counts = {label: len(values) for label, values in counted.items()}
        totals['captions'] = len(self._group_indices)
        totals['changed'] = len({r.get('group_id',r['cue_id']) for r in self._rows if r['base'] != r['origin']})
        totals['ignored'] = len({r.get('group_id',r['cue_id']) for r in self._rows if self._row_summaries.get(r['cue_id'],{}).get('ignored')})
        if records and project is not None:
            from ..projects.studio_runtime_state import state_for, DirtyDomain
            state = state_for(project)
            with state.transaction(project, action_id='proofread_review_rows', dirty=DirtyDomain.AUTOSAVE,
                                   affected_cue_ids=records, snapshot_cues=False):
                put_records(project, records)
            self._persist_soon(project, _studio)
        self._review_round_id = review_state(project)['round_id']
        self._filter_context, self._filter_counts, self._proposal_totals = context, counts, totals
        shown_counts = counts  # by caption group (proofread_groups)
        for filter_key, label in FILTERS:
            button = self.filter_buttons[filter_key]
            button.setText(tr("{label} {count} 条", label=tr(label), count=shown_counts[filter_key]))
            button.set_parts(tr(FILTER_SHORT.get(filter_key, label)), shown_counts[filter_key])
        hits = {}
        if not incremental:
            self._row_term_hits = {}
        else:
            hits.update(getattr(self, '_term_hits', {}))
        for index in indices:
            row = self._rows[index]
            identity = row['cue_id']
            for value in self._row_term_hits.get(identity, ()):
                hits[value] -= 1
                if not hits[value]:
                    del hits[value]
            names = tuple(issue['replacement'] for issue in row['issues']
                if issue['kind'] in {'term', 'near', 'consistency', 'merge'}
                and not issue['stale'] and issue['replacement'])
            self._row_term_hits[identity] = names
            for value in names:
                hits[value] = hits.get(value, 0) + 1
        self._term_hits = hits
        self.term_list.viewport().update()
        self._apply_search_view(changed_ids=cue_ids if incremental else None)
        self._selection_changed()

    def _apply_search_view(self, *, changed_ids=None):
        """Project the current literal query over existing review rows."""
        from bisect import bisect_left

        if self._filter_context is None:
            return
        key = self._filter_context[0]
        raw, visible, hidden, gaps = self._needle(), set(), [], {}
        needle = raw.casefold()
        aliases = self._search_aliases.get(needle, ())
        sticky_needle, sticky = self._sticky
        held = self._held[1]
        kept = {self._rows[i]['cue_id'] for i in self._scope_held_only}
        for index in self._scope_members:
            row = self._rows[index]
            identity = row['cue_id']
            document = self._search_documents[identity]
            if needle and needle not in document and not any(alias in document for alias in aliases) and not (
                    raw == sticky_needle and identity in sticky):
                if identity not in held:
                    continue
                kept.add(identity)
            if self._filter_included.get(identity, False):
                visible.add(row.get('group_id', identity))
            elif row.get('group_first', True):
                hidden.append(index)
        self.list.held_ids = frozenset(kept)
        shown = sorted(i for group in visible for i in self._group_indices.get(group, ()))
        for index in sorted(hidden):
            row = self._rows[index]
            gap = gaps.setdefault(bisect_left(shown, index), dict(count=0, names=[], speakers=[], search=bool(needle)))
            gap['count'] += 1
            if row.get('speaker_id', '') not in gap['speakers']:
                gap['speakers'].append(row.get('speaker_id', ''))
                gap['names'].append(row['speaker'][0] or tr('未标说话人'))
        empty = {"all": tr("这个工程没有字幕"),
                 "suggested": tr("目前没有修改建议；可点击AI校对"),
                 "pending": tr("没有需要你确认的地方"), "changed": tr("本页还没有修改")}
        if gaps and not visible:
            self.list.empty_text = tr("这里的字幕都属于已隐藏的说话人；点上面的「显示」或左侧说话人旁的眼睛重新显示")
        else:
            self.list.empty_text = tr("没有符合搜索条件的字幕") if needle else empty.get(key, "")
        anchor = self.list._top_anchor() if self.list.visible else None
        self.list.find = dict(needle=raw, replace=self._replace_preview(), current=self.list.find.get("current"),
                              excluded=frozenset(getattr(self, "_excluded", ())))
        self.list.set_visible(shown, gaps, changed_ids=changed_ids)
        self.list._restore_anchor(anchor)
        if self._batch_selected:
            self._batch_selected.intersection_update(self._batch_eligible_ids())
        self._sync_hits()
        self._sync_hidden_note()
        self._refresh_replace_count()

    def checked_hits(self):
        stutter = self.stutter_toggle.isChecked()
        return [issue["hit"] for row in self._rows for issue in row["issues"]
                if issue["checked"] and actionable(issue, stutter) and issue["hit"] is not None]

    def proposal_counts(self):
        """Units shown above the list: proposals are groups (one decision
        each), suspected names are counted apart, captions by caption."""
        return dict(self._proposal_totals)

    def _selection_changed(self, *_args):
        counts = self._proposal_totals or self.proposal_counts()
        # 2026-11-13: one short line under the list; the whole sentence is its tooltip.
        text = tr('共 {total} 条字幕 · 建议 {proposals} 处（未处理 {remaining} · 已采用 {adopted}）',
                  total=counts['captions'], proposals=counts['proposals'], remaining=counts.get('remaining',0),adopted=counts['adopted'])
        if counts["suspects"]:
            text += tr(' · 无候选疑点 {count} 处', count=counts["suspects"])
        text += tr(' · 本页已改 {changed} 条', changed=counts["changed"])
        if counts["ignored"]:
            text += tr(' · 已忽略 {count} 条', count=counts["ignored"])
        short = tr('<b>{proposals}</b> 处建议 · 已采用 <b>{adopted}</b> · 待处理 <b>{remaining}</b> · 本页已改 {changed} 条',
                   proposals=counts['proposals'], remaining=counts.get('remaining', 0), adopted=counts['adopted'],
                   changed=counts["changed"])
        self.count_label.setText(short)
        self.count_label.setToolTip(text + "\n" + tr('有修改建议按本轮保留的字幕行计数；采用和改字后仍保留，主动忽略才移出。已修改只计实际改字。待确认只计尚未处理的建议。'))
        remaining = int(counts.get('remaining', 0) or 0)
        self.progress_bar.set_parts(counts['adopted'], max(0, counts['proposals'] - counts['adopted'] - remaining), remaining)
        self.progress_bar.setVisible(bool(counts['proposals']))
        self.select_all.set_badge(remaining or "")
        self.list.remember_targets = {"name": self._target_name()}
        self._batch_update()
        self.list.update()

    def _unresolved(self, row):
        return [i for i in row["issues"] if pending_issue(i, self.stutter_toggle.isChecked(), row['base'])]

    def _batch_eligible_ids(self):
        project, _ = self._live_project()
        from ..studio.studio_text_tools import cue_locked
        locked = set((getattr(project, "studio_state", {}) or {}).get("locked_cue_ids", ()))
        cues = {c.id: c for c in getattr(project, "cues", ())}
        return {self._rows[n]["cue_id"] for n in self.list.visible if (self._unresolved(self._rows[n])
                or self._rows[n].get('review_retained') and not self._rows[n].get('review_dismissed'))
                and self._rows[n]['target'].cue_id in cues and not cue_locked(cues[self._rows[n]['target'].cue_id], locked)}

    def _batch_update(self):
        count = sum(len(self._unresolved(self._by_id[c])) for c in self._batch_selected if c in self._by_id)
        from .proofread_groups import subtitle_count
        self.batch_count.setText(tr("已选 {rows} 条字幕 · {issues} 处建议", rows=subtitle_count([self._by_id[k] for k in self._batch_selected if k in self._by_id]), issues=count))
        self.batch_adopt.setEnabled(bool(count))
        self.batch_ignore.setEnabled(bool(self._batch_selected))
        # 2026-11-13: nothing chosen → only 全选当前列表; chosen → the count,
        # 采用所选 / 忽略所选 and 清空选择 in one pill.
        chosen = bool(self._batch_selected)
        self.batch_all.setVisible(not chosen)
        for widget in (self.batch_count, self.batch_adopt, self.batch_ignore, self.batch_clear):
            widget.setVisible(chosen)
        if hasattr(self, "columns_header"):
            self.columns_header.sync_selection()
        self.list.selected_rows = self._batch_selected
        self.list.update()

    def _batch_select_all(self):
        self._batch_selected = self._batch_eligible_ids()
        self._batch_update()

    def _batch_clear(self):
        self._batch_selected.clear()
        self._batch_update()

    def _batch_toggle_row(self, cue_id):
        eligible = self._batch_eligible_ids()
        row = self._by_id.get(cue_id)
        members = set(row.get('group_fields',(cue_id,))) & eligible if row else set()
        if not members:
            return
        if members <= self._batch_selected:
            self._batch_selected.difference_update(members)
        else:
            self._batch_selected.update(members)
        self._batch_update()

    def _batch_ignore(self):
        self.list.commit_pending_edit()
        from .proofread_rules import DECISIONS_KEY, decision_for
        from .proofread_decisions import IgnoreProofreadRowsCommand
        project, studio = self._live_project()
        if project is None:
            return
        current = {key: entry.text for key, entry in self._text_lookup(project).items()}
        wanted = self._batch_selected & self._batch_eligible_ids()
        decisions, skipped, total = {}, [], 0
        for cue_id in wanted:
            row = self._by_id[cue_id]
            if current.get(cue_id) != row["base"]:
                skipped.append(row["number"])
                continue
            issues = self._unresolved(row)
            decisions[cue_id] = [*(project.studio_state.get(DECISIONS_KEY) or {}).get(cue_id, ()),
                                 *(decision_for(row, i) for i in issues)]
            total += len(issues)
        if decisions:
            page = studio or self._standalone
            if page is None:
                self._standalone = page = _StandalonePage(project)
                self._bind_stack(page.session.undo_stack)
            self._writing = True
            try:
                page.session.undo_stack.push(IgnoreProofreadRowsCommand(project, decisions, changed=page._changed,
                    label=tr("忽略 {count} 行的全部建议", count=len(decisions))))
            finally:
                self._writing = False
            for cue_id in decisions:
                self._cue_versions[cue_id] = self._cue_versions.get(cue_id, 0)+1
                self._apply_decisions(self._by_id[cue_id], {})
                self._release_row(cue_id)
            self._persist_soon(project, studio)
            self._apply_filter(cue_ids=set(decisions))
        self._set_status(tr("已忽略 {rows} 行、{issues} 处建议，保留当前文字 · 可一次撤销", rows=len(decisions), issues=total)
                         + (tr("；原文已改变，未处理：{rows}", rows="、".join(skipped)) if skipped else ""))

    def _batch_adopt(self):
        self.list.commit_pending_edit()
        from .proofread_batch import adoption_text
        values, kinds, skipped, adopted = {}, {}, [], {}
        for cue_id in self._batch_selected & self._batch_eligible_ids():
            row = self._by_id[cue_id]
            chosen = []
            for group in self._groups(row):
                if group["state"] == "adopted" or group["reviewed"]:
                    continue
                issues = [row["issues"][i] for i in group["parts"]]
                if group["pending"] or group["options"] or any(i["kind"] == "merge" for i in issues):
                    skipped.append(row["number"] + "（重叠或需单独确认）")
                    continue
                chosen.extend(i for i in issues if i in self._unresolved(row))
            if not chosen:
                continue
            try:
                text = adoption_text(row["base"], chosen)
            except ValueError as exc:
                skipped.append(f"{row['number']}（{exc}）")
                continue
            if text != row["base"]:
                values[cue_id] = text
                kinds[cue_id] = {i["kind"] for i in chosen}
                adopted[cue_id]=[i for i,issue in enumerate(row['issues']) if any(issue is part for part in chosen)]
        written = self._write(values, label=tr("采用所选 {count} 行的建议", count=len(values)),
                              kinds=kinds, operation="adopt_selected", adopted=adopted) if values else 0
        suffix = tr("；未处理 {count} 项：{rows}", count=len(skipped), rows="、".join(skipped[:8])) if skipped else ""
        if written or not values:
            self._set_status(tr("已采用 {count} 行建议 · 可一次撤销", count=written) + suffix)

    # writing ------------------------------------------------------------
    def _write(self, values, *, label, kinds=None, manual=False, operation="edit", focus=None, adopted=None, operation_id=None):
        """Write {cue_id: text} into the current project as one undo step.

        The single path for a direct edit, an adopted (or reverted) proposal,
        a batch replace and Ctrl+H: Studio, previews, exports, undo/redo and
        save all see the same document."""
        values = {cue_id: str(text) for cue_id, text in values.items()
                  if cue_id in self._by_id and str(text) != self._by_id[cue_id]["base"]}
        if not values:
            return 0
        project, studio = self._live_project()
        if project is None:
            self._set_status(tr("工程已关闭或被替换；本次没有修改字幕"))
            return 0
        targets = self._text_lookup(project)
        current = {key: entry.text for key, entry in targets.items()}
        stale = [cue_id for cue_id in values if current.get(cue_id) != self._by_id[cue_id]["base"]
                 or targets[cue_id].target != self._by_id[cue_id]['target']]
        if stale:
            self._sync_from_project()
            self._set_status(tr("{count} 条字幕已在别处改变，已按工程里的文字刷新；本次没有修改", count=len(stale)))
            return 0
        kinds = kinds or {}
        target_dicts = {cue_id: targets[cue_id].target.to_dict() for cue_id in values}
        changes = [{"cue_id": cue_id, "from": self._by_id[cue_id]["base"], "to": text, "manual": bool(manual),
                    "target": target_dicts[cue_id], "kinds": sorted(kinds.get(cue_id, ()))} for cue_id, text in values.items()]
        # Keep the review's lineage; do not copy the entire 1600-cue pending
        # report into every one-cue edit. The full report has diagnostic_path.
        lineage = {key: value for key, value in (self._receipt or {}).items() if key in
                   {"job_id", "project_id", "parent_snapshot_digest", "diagnostic_path", "provider", "mode", "asr_run"}}
        receipt = {**lineage, "kind": "proofread_workspace_apply", "source": "user_confirmed",
                   "operation": operation, "changes": changes, "library_ids": list(self._selected_ids())}
        receipt.pop("segments", None)
        if self._review_choices:
            receipt["spelling_choices"] = [
                {"key": key, "library_id": identity, "target": target, "scope": "project_proofreading"}
                for key, (identity, target) in sorted(self._review_choices.items())]
        glossary_ids = list(dict.fromkeys([*(project.glossary_ids or ()), *self._selected_ids()]))
        page = studio if studio is not None else self._standalone
        if page is None:
            self._standalone = page = _StandalonePage(project)
            self._bind_stack(page.session.undo_stack)
        from .proofread_retention import row_record
        stutter_checked = self.stutter_toggle.isChecked()
        records, prepared = {}, {}
        for cue_id, text in values.items():
            source = self._by_id[cue_id]
            for issue in source['issues']:
                if 'proposal_id' not in issue:
                    issue['proposal_id'] = uuid4().hex
            future_parts = [issue.copy() for issue in source['issues']]
            future = dict(source, issues=future_parts)
            indices = (adopted or {}).get(cue_id, ())
            if indices and len(indices) == len(future_parts):
                future.update(base=text, applied=text != source['origin'])
                if future.get('remembered') is not None and single_replacement(future['origin'], text) != future['remembered']:
                    future['remembered'] = None
            else:
                self._rebase_row(future, text)
            edits = [source['issues'][i] for i in indices]
            if edits and rewrite_text(source['base'], edits, adopted=True) != text:
                self._set_status(tr('建议内容已变更 · 请重新核对'))
                return 0
            single_simple = len(source['issues']) == 1 and not source['issues'][0].get('options')
            for index in indices:
                old = source['issues'][index]
                a,b = old['span']
                if source['base'][a:b] != old['original']:
                    raise ValueError('建议正文版本已改变，不能采用旧偏移')
                start = a + sum(len(other['replacement'])-(other['span'][1]-other['span'][0])
                                for other in edits if other['span'][1]<=a and other is not old)
                issue=future_parts[index]
                issue.update(span=(start,start+len(old['replacement'])),checked=True,stale=False,reviewed=False,ignored=False,
                             context=_context(text,start,start+len(old['replacement'])))
                if single_simple:
                    peers = [index]
                else:
                    group = group_of(source, index, self._terms, stutter_checked)
                    peers = group['parts'] if group and not group['options'] else [index]
                issue['application_parts'] = [source['issues'][i]['proposal_id'] for i in peers if i in indices]
                issue.pop('anchor',None)
            records[cue_id] = row_record(future)
            prepared[cue_id] = future
        if adopted:
            from .proofread_rules import text_version
            from .source_review_policy import VERSION
            receipt['approval'] = {'actor': 'user', 'policy': VERSION, 'operation': operation,
                'patches': [dict(cue_id=cue_id, target=target_dicts[cue_id],
                                 base_text_revision=text_version(current[cue_id]),
                                 proposal_id=self._by_id[cue_id]['issues'][index]['proposal_id'],
                                 span=list(self._by_id[cue_id]['issues'][index]['span']),
                                 before=self._by_id[cue_id]['issues'][index]['original'],
                                 after=self._by_id[cue_id]['issues'][index]['replacement'])
                    for cue_id in values for index in adopted.get(cue_id, ())]}
        from ..studio.text_edit_submission import submit_text_changes
        self._writing = True
        try:
            result = submit_text_changes(page, values, targets, label=label, operation=operation, operation_id=operation_id,
                glossary_ids=glossary_ids, review_receipt=receipt, proofread_records=records)
            self._last_text_edit_result = result
        finally:
            self._writing = False
        changed = result.changed
        if not changed:
            self._sync_from_project(set(values))
            self._set_status(tr('没有写入修改：{reason}', reason=result.error or '目标内容未改变或建议已过期'))
            return 0
        needle = self._needle()
        if needle:
            previous_needle, previous = self._sticky
            self._sticky = (needle, set(values) | (previous if previous_needle == needle else set()))
        self._sync_from_project(set(values), prepared={key: prepared[key] for key in changed})
        self._persist_soon(project, studio)
        if studio is not None and adopted:
            from ..studio.studio_realign import schedule_proofread_alignment

            schedule_proofread_alignment(studio, project, [
                targets[key].target.cue_id for key in changed
                if key in adopted and targets[key].target.storage == "cue"])
        if focus:
            self.list.ensure_visible(focus)
        from ..diagnostics.event_log import emit
        emit('text_edit.views', module=__name__, operation_id=result.operation_id,
             project_id=project.project_id, changed_count=len(changed),
             row_text_matches=all(self._by_id[key]['base'] == values[key] for key in changed),
             counts=dict(self._proposal_totals), search_hits=len(getattr(self, '_find_hits', ())))
        return len(changed)

    def _stack_changed(self, *_args):
        if self._live_stack() is None:
            self._update_undo_buttons()
            return
        if not self._writing:
            # Undo/redo here or in Studio: re-read every caption it touched.
            from .proofread_retention import review_state
            project, _ = self._live_project()
            if project is not None and review_state(project)['round_id'] != getattr(self, '_review_round_id', ''):
                self._build_rows(project, start_checks=False)
            self._sync_from_project(refresh_unchanged=True)
            project, studio = self._live_project()
            if project is not None:
                self._persist_soon(project, studio)
        self._update_undo_buttons()

    def _sync_from_project(self, cue_ids=None, *, prepared=None, refresh_unchanged=False):
        """Follow the project's text: rows, proposals and their state."""
        project, _studio = self._live_project()
        if project is None:
            return
        refs = (id(project.generation_metadata.get('translation_terminology')),
                tuple(project.glossary_ids), project.generation_metadata.get('source_glossary_enabled', True))
        previous = getattr(self, '_term_setting_refs', refs)
        self._term_setting_refs = refs
        if refs != previous:
            prepared = None
            source_changed = refs[1:] != previous[1:]
            translation_changed = refs[0] != previous[0]
            layers = (None if source_changed and (translation_changed or 'translation_terminology' not in project.generation_metadata)
                      else {'translation'} if translation_changed else {'original'})
            self._fill_libraries(project, keep=project.glossary_ids)
            self._reset_library_proposals(layers=layers)
        targets = self._text_lookup(project)
        texts = {key: entry.text for key, entry in targets.items()}
        if set(texts) != set(self._by_id):
            # Captions were added or removed (Studio): rebuild, keep answers.
            decisions, origins = self._decisions(), {row["cue_id"]: row["origin"] for row in self._rows}
            self._build_rows(project)
            for row in self._rows:
                row["origin"] = origins.get(row["cue_id"], row["origin"])
                self._apply_decisions(row, decisions)
            if self._selected_ids():
                self._run(False)
            self._apply_filter()
            return
        changed, committed = set(), set()
        from .proofread_retention import review_state
        saved_rows = review_state(project)['rows']
        policy = self._effective_edit_policy()
        for cue_id in (cue_ids if cue_ids is not None else texts):
            row = self._by_id.get(cue_id)
            if row is None or texts.get(cue_id) is None or texts[cue_id] == row["base"]:
                continue
            future = prepared.get(cue_id) if prepared else None
            saved = saved_rows.get(cue_id)
            if future is not None and texts[cue_id] == future['base'] and targets[cue_id].target == future['target']:
                original = {issue.get('proposal_id'): issue for issue in row['issues']}
                parts = []
                for part in future['issues']:
                    issue = original.get(part.get('proposal_id'))
                    if issue is not None:
                        issue.clear()
                        issue.update(part)
                    parts.append(part if issue is None else issue)
                row.update(future, issues=parts)
                if saved and saved['base'] == future['base'] and saved.get('edit_policy') == policy:
                    committed.add(cue_id)
            else:
                if self._rebase_row(row, texts[cue_id]) and saved.get('edit_policy') == policy:
                    committed.add(cue_id)
            changed.add(cue_id)
            self._cue_versions[cue_id] = self._cue_versions.get(cue_id, 0) + 1
        if refresh_unchanged:
            for row in self._rows:
                if row['cue_id'] not in changed:
                    self._apply_decisions(row, {})
        if not changed:
            if refresh_unchanged:
                self._apply_filter()
            return
        # Excluded search hits were positions in the old text.
        self._excluded = {key for key in self._excluded if key[0] not in changed}
        self._rematch_ids |= set(changed)
        self._rematch_timer.start()
        self._stutter_generation = getattr(self, "_stutter_generation", 0) + 1
        self._schedule_local_checks(changed)
        for thread in getattr(self, "_stutter_threads", ()):
            thread.requestInterruption()
        for cue_id in changed:
            self._apply_decisions(self._by_id[cue_id], {})
        self._apply_filter(cue_ids=None if refresh_unchanged and len(changed) < len(targets) else changed,
                           committed_rows=committed)

    def _rebase_row(self, row, text):
        from .proofread_retention import review_state, restore_row
        project,_ = self._live_project()
        saved = review_state(project)['rows'].get(row['cue_id'])
        restored = saved is not None and saved.get('base') == text and restore_row(project, row) is not False
        if not restored:
            checked = {id(issue): issue['checked'] for issue in row['issues']}
            rebase_issues(row['issues'], row['base'], text)
            for issue in row['issues']:
                if checked.get(id(issue)) != issue['checked'] and not issue.get('ignored'):
                    issue['reviewed'] = False
            row['issues'] = [issue for issue in row['issues'] if not (issue['kind'] == 'suspect' and issue['stale'])]
        row['base'] = text
        row["applied"] = text != row["origin"]
        if row.get("remembered") is not None and single_replacement(row["origin"], text) != row["remembered"]:
            row["remembered"] = None
        return restored

    def _rematch_changed(self):
        ids, self._rematch_ids = self._rematch_ids, set()
        if ids and self._selected_ids():
            self._run(False, ids)

    def _persist_soon(self, project, studio):
        """With Studio open the change is an ordinary edit of its document:
        Studio autosaves it and Ctrl+S saves the project file. Without Studio
        the project file is written here, off the UI thread, after a pause."""
        if studio is not None:
            schedule = getattr(studio, "_schedule_autosave", None)
            if getattr(self, '_save_to_result', False):
                timer = getattr(studio, '_autosave_timer', None)
                if timer is not None:
                    timer.stop()
            elif callable(schedule):
                schedule()
            self.applied.emit(self._project_path)
            if not getattr(self, '_save_to_result', False):
                return
        self._save_timer.start()
        self.saving_changed.emit(True, str(self._project_path), '')

    def _save_now(self):
        project, studio = self._live_project()
        if (project is None or (studio is not None and not getattr(self, '_save_to_result', False))
                or not self._project_path):
            return
        if self._save_thread is not None and self._save_thread.isRunning():
            self._save_again = True
            return
        try:
            thread = _SaveThread(project, self._project_path, self)
        except Exception as exc:
            self._save_error = str(exc) or type(exc).__name__
            self._set_status(tr("修改还在本页，但没有保存到工程文件：{reason}。可以再试一次保存（离开本页时也会再试）",
                                reason=self._save_error[:200]))
            self.saving_changed.emit(False, str(self._project_path), self._save_error)
            return
        self._save_thread = thread
        saved_path = str(self._project_path)
        owner = studio
        saved_index = owner.undo_stack.index() if owner is not None else None
        saved_revision = getattr(getattr(project, '_studio_state_runtime', None), 'revision', None)
        self.saving_changed.emit(True, saved_path, '')

        def done(error):
            if self._save_thread is thread:
                self._save_thread = None
            self._save_error = error or ""
            if error:
                self._set_status(tr("修改还在本页，但没有保存到工程文件：{reason}。可以再试一次保存（离开本页时也会再试）",
                                    reason=error[:200]))
                self.saving_changed.emit(False, saved_path, error)
            if self._save_again or self._save_timer.isActive():
                self._save_again = False
                # Let pending paints/edits run before capturing the next large
                # snapshot. A close/export flush explicitly drains this timer.
                self._save_timer.start()
                return
            if not error:
                if (owner is not None and owner.project is project
                        and str(getattr(owner, 'project_path', '')) == saved_path
                        and owner.undo_stack.index() == saved_index
                        and getattr(getattr(project, '_studio_state_runtime', None), 'revision', None) == saved_revision):
                    owner.undo_stack.setClean()
                self.status_label.setText(self.status_label.text().replace(
                    tr("工程已更新（自动保存中）"), tr("工程已自动保存")))
                self.applied.emit(self._project_path)
                self.saving_changed.emit(False, saved_path, '')

        # done is emitted before run() returns. Keep the owner/ref until the
        # actual QThread finished signal, including close/navigation races.
        thread.finished.connect(lambda: done(getattr(thread, 'error', '')))
        thread.finished.connect(thread.deleteLater)
        thread.finished.connect(lambda: responsive_background(False))
        responsive_background(True)
        thread.start()

    def _flush_save(self):
        """Write any pending save before the page lets go of the project.

        True when everything written on this page is in the project file (or
        Studio owns the document); False when the last save failed."""
        for _attempt in range(3):
            if self._save_timer.isActive():
                self._save_timer.stop()
                self._save_now()
            thread = self._save_thread
            if thread is None:
                break
            # The finished signal is queued; deliver it so the error is known.
            from PySide6.QtCore import QEventLoop
            from shiboken6 import isValid
            loop = QEventLoop(self)
            deadline = QTimer(loop)
            deadline.setSingleShot(True)
            deadline.timeout.connect(loop.quit)
            thread.finished.connect(loop.quit)
            if thread.isRunning():
                deadline.start(self.SAVE_DRAIN_TIMEOUT_MS)
                loop.exec(QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents)
            deadline.stop()
            finished = not isValid(thread) or not thread.isRunning()
            if isValid(thread):
                try: thread.finished.disconnect(loop.quit)
                except (RuntimeError,TypeError): pass
            loop.deleteLater()
            QApplication.processEvents()
            if not finished:
                # Still writing (slow or network drive): never report the
                # file as saved or let Studio read it half-written. The
                # thread stays tracked; its finished signal clears this.
                self._save_error = tr("工程文件仍在写入（磁盘较慢），请稍候重试")
                return False
            if self._save_thread is thread:
                self._save_thread = None
            if self._save_again:
                self._save_again = False
                self._save_now()
        if self._save_timer.isActive() or self._save_thread is not None:
            self._save_error = tr("最新修改仍在等待保存，请稍候重试")
        return not getattr(self, "_save_error", "")

    def settle_writes(self, project_path=None):
        """Finish this page's writes before something else reads the file.

        Called when the page is left and before Studio opens a project. When
        the newest edits could not be saved the user decides: retry, or stay
        here with the edits (they are never dropped silently). False = stay."""
        self.list.commit_pending_edit()
        if getattr(self, '_return_save_pending', False) and self._save_thread is not None:
            self._set_status(tr('工程仍在保存；完成后可以打开工作台或导出。'))
            return False
        if self._flush_save():
            return True
        if project_path and self._project_path and (
                os.path.normcase(os.path.abspath(str(project_path)))
                != os.path.normcase(os.path.abspath(self._project_path))):
            return True  # another project: this one's edits stay on the page
        from PySide6.QtWidgets import QMessageBox
        while True:
            box = QMessageBox(self.window() if self.isVisible() else None)
            box.setIcon(QMessageBox.Icon.Warning)
            box.setWindowTitle(tr("校对修改没有保存"))
            box.setText(tr("本页的修改还没有写进工程文件：{reason}\n\n修改仍保留在校对页，可以重试保存。",
                           reason=str(getattr(self, "_save_error", ""))[:200]))
            retry = box.addButton(tr("重试保存"), QMessageBox.ButtonRole.AcceptRole)
            box.addButton(tr("留在校对页"), QMessageBox.ButtonRole.RejectRole)
            box.setDefaultButton(retry)
            self._show_message(box)
            if box.clickedButton() is not retry:
                return False
            self._save_error = ""
            self._save_now()
            if self._flush_save():
                self._set_status(tr("已保存到工程文件"))
                return True

    def _show_message(self, box):
        box.exec()

    def _undo(self):
        self.list.commit_pending_edit()
        stack = self._live_stack()
        if stack is not None and stack.canUndo():
            what = stack.undoText()
            stack.undo()
            self._set_status(tr("已撤销：{what}", what=what))

    def _redo(self):
        stack = self._live_stack()
        if stack is not None and stack.canRedo():
            what = stack.redoText()
            stack.redo()
            self._set_status(tr("已重做：{what}", what=what))

    def _saved_note(self):
        return (tr("工作台已更新；自动恢复点另行保存，Ctrl+S 正式保存") if self._live_project()[1] is not None
                else tr("工程已更新（自动保存中）"))

    # proposals ----------------------------------------------------------
    def _set_all(self, adopt):
        """Adopt each eligible group, or explicitly dismiss the visible rows.

        Groups that need a decision (several readings, or a change that
        would replace a name the library already knows) are never adopted
        in bulk: they stay listed as 待确认."""
        if not adopt:
            previous=set(self._batch_selected)
            self._batch_selected=self._batch_eligible_ids()
            self._batch_ignore()
            self._batch_selected=previous & self._batch_eligible_ids()
            self._batch_update()
            return
        values, kinds, skipped, adopted = {}, {}, 0, {}
        for index in self.list.visible:
            row = self._rows[index]
            chosen = []
            for group in self._groups(row):
                if group['reviewed'] or row.get('review_dismissed'):
                    continue
                issues = [row["issues"][i] for i in group["parts"]]
                if adopt:
                    if group["state"] == "adopted" or any(issue["kind"] == "merge" for issue in issues):
                        continue
                    if group["options"] or group["pending"]:
                        skipped += 1
                        continue
                    chosen.extend(issue for issue in issues if not issue["checked"])
                else:
                    for issue in issues:
                        if not issue["checked"]:
                            issue["reviewed"] = True
                    chosen.extend(issue for issue in issues if issue["checked"])
            text = rewrite_text(row["base"], chosen, adopted=adopt)
            if text != row["base"]:
                values[row["cue_id"]] = text
                kinds[row["cue_id"]] = {issue["kind"] for issue in chosen}
                adopted[row['cue_id']] = [i for i,issue in enumerate(row['issues']) if any(issue is selected for selected in chosen)]
            for issue in chosen:
                issue['reviewed'] = False
        left = tr("；{count} 处待确认的建议没有自动采用，请逐个决定", count=skipped) if adopt and skipped else ""
        if not values:
            self._apply_filter()
            self._set_status((tr("列表中没有可采用的建议") if adopt else tr("已把列表中的建议标为不采用")) + left)
            return
        label = tr("采用 {count} 条文本的建议", count=len(values)) if adopt else tr("改回 {count} 条文本的原文", count=len(values))
        written = self._write(values, label=label, kinds=kinds, operation="adopt_all", adopted=adopted)
        if written:
            self._set_status(tr("已写回 {count} 条字幕（{texts} 条文本）：{what} · {saved} · 可撤销",
                                count=self._last_text_edit_result.cue_count, texts=written, what=label,
                                saved=self._saved_note()) + left)

    def _adopt_current_suggestion(self):
        """Shift+R applies a hovered option, or the next unambiguous group."""
        cue_id=self.list.current
        row=self._by_id.get(cue_id)
        if row is None:
            self._set_status(tr('请先选择字幕行或具体建议'))
            return
        hovered=getattr(self.list,'_hover_target',None)
        if hovered and hovered[1]==cue_id and hovered[0] in {'check','mark','option'} and isinstance(hovered[2],int):
            self._toggle_issue(cue_id,hovered[2])
            return
        group=next((g for g in self._groups(row) if g['state']!='adopted' and not g['reviewed']),None)
        if group is None:
            self._set_status(tr('当前字幕没有待处理建议'))
        elif group['options']:
            self._set_status(tr('请先高亮一个具体候选，再按 Shift+R'))
        else:
            self._toggle_issue(cue_id,group['parts'][0])

    def _toggle_issue(self, cue_id, index):
        """Adopt or take back the whole group that holds proposal ``index``.

        One click never leaves half a name changed (疫病吐息, 2026-10-10); for
        readings of the same characters it picks that reading."""
        row = self._by_id.get(cue_id)
        if row is None or not 0 <= index < len(row["issues"]):
            return
        issue = row["issues"][index]
        if not issue.get('checked'):
            from ..app.newbie_tasks import mark
            mark('proofread')
        from uuid import uuid4
        from ..diagnostics.event_log import emit
        operation_id = uuid4().hex
        issue.setdefault('proposal_id', uuid4().hex)
        emit('text_edit.click', module=__name__, operation_id=operation_id, page='proofread',
             target=row['target'].to_dict(), proposal_id=issue['proposal_id'], span=issue['span'],
             generation=self._generation, action='revert' if issue['checked'] else 'adopt')
        if not actionable(issue, self.stutter_toggle.isChecked(), row['base']):
            self._set_status(tr('这处文字已变化，建议已过期；没有覆盖现在的文字'))
            return
        self.list.commit_pending_edit()
        adopt = not issue["checked"]
        if not adopt:
            # Revert the exact word-sized proposal that was applied, never a
            # newly regrouped neighbor or an unrelated suggestion in a batch.
            identities = set(issue.get('application_parts') or [issue.get('proposal_id')])
            parts = [part for part in row['issues'] if part is issue or part.get('proposal_id') in identities]
        else:
            group = group_of(row, index, self._terms, self.stutter_toggle.isChecked())
            parts = ([row['issues'][i] for i in group['parts']]
                     if group is not None and not group['options'] else [issue])
        if any(part.get('stale') for part in parts):
            self._set_status(tr('这处文字已变化，建议已过期；没有覆盖现在的文字'))
            return
        moving = [part for part in parts if part["checked"] != adopt]
        text = rewrite_text(row["base"], moving, adopted=adopt)
        if text == row["base"]:
            for part in moving:
                part["stale"], part["checked"] = True, False  # its words are no longer there
            self.list.refresh_row(cue_id)
            self._set_status(tr("这处建议已对不上现在的字幕（已过期）"))
            self._apply_filter()
            return
        for part in parts:
            part['reviewed'] = False
        # The proposal's direction either way: 巫 → 乌.
        summary = change_summary(row["base"], text) if adopt else change_summary(text, row["base"])
        label = tr("采用建议：{what}", what=summary) if adopt else tr("取消采用：{what}", what=summary)
        self._hold_row(cue_id)
        if self._write({cue_id: text}, label=label, kinds={cue_id: {part["kind"] for part in parts}},
                       operation="adopt" if adopt else "revert", focus=cue_id,
                       operation_id=operation_id,
                       adopted={cue_id:[i for i,part in enumerate(row['issues']) if any(part is selected for selected in moving)]} if adopt else None):
            self._set_status(tr("{what}（{number}）· {saved}", what=label, number=row["number"],
                                saved=self._saved_note()) + tr(' · 再次点击可撤回' if adopt else ' · 可再次点击采用'))

    def _dismiss_group(self, cue_id, index):
        """Ignore every unresolved proposal on this caption as one undo step."""
        self.list.commit_pending_edit()
        row = self._by_id.get(cue_id)
        if row is None or row.get('review_dismissed'):
            return
        from .proofread_rules import DECISIONS_KEY, decision_for
        from .proofread_decisions import IgnoreProofreadRowCommand
        project, studio = self._live_project()
        if project is None or next((c.text for c in project.cues if c.id == cue_id), None) != row["base"]:
            self._sync_from_project()
            return
        unresolved = self._unresolved(row)
        if not unresolved and not row.get('review_retained'):
            return
        previous = (project.studio_state.get(DECISIONS_KEY) or {}).get(cue_id, ())
        decisions = [*previous, *(decision_for(row, issue) for issue in unresolved)]
        page = studio if studio is not None else self._standalone
        if page is None:
            self._standalone = page = _StandalonePage(project)
            self._bind_stack(page.session.undo_stack)
        self._writing = True
        try:
            page.session.undo_stack.push(IgnoreProofreadRowCommand(project, cue_id, decisions,
                changed=page._changed, label=tr("忽略 {number} 的建议", number=row["number"])))
        finally:
            self._writing = False
        self._cue_versions[cue_id] = self._cue_versions.get(cue_id, 0) + 1
        self._apply_decisions(row, {})
        self._persist_soon(project, studio)
        self._set_status(tr("已忽略本行 {count} 处建议（{number}，保留当前文字）· 可撤销", count=len(unresolved), number=row["number"]))
        self._release_row(cue_id)
        self._apply_filter(cue_ids={cue_id})

    def _ignore_group(self, cue_id, index):
        """✕ in one bubble: ignore that group only; the whole caption when it
        was the last open one (then it leaves this round like 忽略本行建议)."""
        self.list.commit_pending_edit()
        row = self._by_id.get(cue_id)
        if row is None or row.get('review_dismissed'):
            return
        group = group_of(row, index, self.list.terms, self.stutter_toggle.isChecked())
        unresolved = self._unresolved(row)
        chosen = [issue for issue in unresolved if group is not None
                  and any(issue is row["issues"][part] for part in group["parts"])]
        if not chosen:
            return
        if len(chosen) == len(unresolved):
            self._dismiss_group(cue_id, index)
            return
        from .proofread_rules import DECISIONS_KEY, decision_for
        from .proofread_decisions import IgnoreProofreadGroupCommand
        project, studio = self._live_project()
        if project is None or next((c.text for c in project.cues if c.id == cue_id), row["base"]) != row["base"]:
            self._sync_from_project()
            return
        previous = (project.studio_state.get(DECISIONS_KEY) or {}).get(cue_id, ())
        decisions = [*previous, *(decision_for(row, issue) for issue in chosen)]
        page = studio if studio is not None else self._standalone
        if page is None:
            self._standalone = page = _StandalonePage(project)
            self._bind_stack(page.session.undo_stack)
        self._writing = True
        try:
            page.session.undo_stack.push(IgnoreProofreadGroupCommand(project, cue_id, decisions,
                changed=page._changed, label=tr("忽略 {number} 的一处建议", number=row["number"])))
        finally:
            self._writing = False
        self._cue_versions[cue_id] = self._cue_versions.get(cue_id, 0) + 1
        self._apply_decisions(row, {})
        self._persist_soon(project, studio)
        self._set_status(tr("已忽略 {number} 的 {count} 处建议，保留当前文字 · 可撤销", number=row["number"], count=len(chosen)))
        self._apply_filter(cue_ids={cue_id})

    def _manual_group(self, cue_id, index):
        """手动改写: the editor opens with the group's whole word selected."""
        row = self._by_id.get(cue_id)
        group = group_of(row, index, self._terms, self.stutter_toggle.isChecked()) if row is not None else None
        if group is None:
            return
        self.list.start_edit(cue_id, row["base"], select=group["span"])
        self._set_status(tr("直接输入完整写法，按 Enter 写回；Esc 取消"))

    def _toggle_hit(self, cue_id, start):
        """Exclude one search hit from the replacement, or bring it back."""
        key = (cue_id, int(start))
        self._excluded.symmetric_difference_update({key})
        self.list.find = dict(self.list.find, excluded=frozenset(self._excluded))
        self.list.refresh_row(cue_id)
        self._refresh_replace_count()

    # editing ----------------------------------------------------------
    def _edit(self, cue_id):
        row = self._by_id.get(cue_id)
        if row is None:
            return
        selection = self.list.selection()
        select = (selection[1], selection[2]) if selection is not None and selection[0] == cue_id else None
        self.list.start_edit(cue_id, row["base"], select=select)

    def _edit_committed(self, cue_id, text):
        row = self._by_id.get(cue_id)
        if row is None:
            return
        text = re.sub(r"[\r\n]+", " ", str(text)).strip()
        if not text:
            self._set_status(tr("字幕文字不能为空；如需删除这条字幕，请在字幕工作台操作"))
            return
        if text == row["base"]:
            return
        self._hold_row(cue_id)
        if self._write({cue_id: text}, label=tr("修改字幕 {number}", number=row["number"]), manual=True,
                       operation="manual_edit", focus=cue_id):
            self._set_status(tr("已写回 {number}：{text} · {saved}", number=row["number"], text=text[:40],
                                saved=self._saved_note()))

    def _revert(self, cue_id):
        row = self._by_id.get(cue_id)
        if row is None or row["base"] == row["origin"]:
            return
        self._hold_row(cue_id)
        if self._write({cue_id: row["origin"]}, label=tr("还原 {number}", number=row["number"]), manual=True,
                       operation="restore", focus=cue_id):
            self._set_status(tr("已把 {number} 还原为打开本页时的文字 · 可撤销", number=row["number"]))

    # batch replace ----------------------------------------------------------
    def replace_counts(self, old, new=None):
        """(occurrences, captions) of ``old`` in the whole current project
        (literal, letters in any case, the same rule as the replacement)."""
        project, _studio = self._live_project()
        if project is None or not old:
            return 0, 0
        hits = captions = 0
        for entry in self._text_entries(project):
            count = len(find_spans(entry.text, old))
            if count:
                hits += count
                captions += 1
        return hits, captions

    def replace_everywhere(self, old, new, *, operation="batch_replace"):
        """Replace every ``old`` with ``new`` in every caption of the project
        (not just the visible rows), as one undo step."""
        old, new = str(old or ""), str(new or "")
        if not old:
            self._set_status(tr("先输入要查找的文字"))
            return 0
        if old == new:
            self._set_status(tr("查找和替换的文字相同，没有修改"))
            return 0
        project, _studio = self._live_project()
        if project is None:
            self._set_status(tr("工程已关闭或被替换；本次没有修改字幕"))
            return 0
        self.list.commit_pending_edit()
        values = {}
        hits = 0
        for entry in self._text_entries(project):
            spans = find_spans(entry.text, old)
            if spans:
                values[entry.key] = replace_spans(entry.text, spans, new)
                hits += len(spans)
        if not values:
            self._set_status(tr("本工程没有「{old}」，没有修改", old=old))
            return 0
        label = (tr("替换「{old}」→「{new}」", old=old, new=new) if new else tr("删去「{old}」", old=old))
        written = self._write(values, label=label, manual=True, operation=operation)
        if written:
            self._set_status(tr("已在本工程 {captions} 条字幕里把「{old}」{action}（{hits} 处）· {saved} · 可撤销（Ctrl+Z）",
                                captions=written, old=old, hits=hits,
                                action=tr("替换为「{new}」", new=new) if new else tr("删去"),
                                saved=self._saved_note()))
        return written

    def replace_plan(self, scope=None):
        """What the replace box would write now: {cue_id: text}, counted.

        "list" is every caption the filter and search list (also those not
        scrolled to yet), "project" every caption. Hits are found in the
        caption text itself (never in times, speakers or labels), literally,
        and replaced right to left; excluded hits stay as they are.
        ``hidden``: hits in captions of hidden speakers (part of ``outside``
        for the list, replaced with the whole project)."""
        needle, new = self._needle(), self.replace_input.text()
        scope = scope or self.replace_scope.currentData() or "list"
        listed = {self._rows[index]["cue_id"] for index in self.list.visible}
        values, hits, captions, excluded, outside, hidden = {}, 0, 0, 0, 0, 0
        for row in self._rows:
            spans = find_spans(row["base"], needle) if needle else []
            if not spans:
                continue
            if self._speaker_hidden(row):
                hidden += len(spans)
            if scope == "list" and row["cue_id"] not in listed:
                outside += len(spans)
                continue
            keep = [span for span in spans if (row["cue_id"], span[0]) not in self._excluded]
            excluded += len(spans) - len(keep)
            if keep:
                values[row["cue_id"]] = replace_spans(row["base"], keep, new)
                hits += len(keep)
                captions += 1
        return dict(values=values, hits=hits, captions=captions, excluded=excluded, outside=outside, hidden=hidden,
                    needle=needle, new=new, scope=scope)

    def start_batch_replace(self, old, new=None):
        """批量替换相同文字: ``old`` becomes the search and the cursor goes to
        替换为 — the old wording is never typed again."""
        old = str(old or "")
        if not old:
            return
        self.list.commit_pending_edit()
        anchor = self.list.current
        self.list.clear_selection()
        self.search.blockSignals(True)
        self.search.setText(old)
        self.search.blockSignals(False)
        self._excluded = set()
        self._sticky = ("", set())
        self._delete_confirm = None
        self.list.find = dict(self.list.find, current=None)
        self.replace_input.blockSignals(True)
        self.replace_input.setText("" if new is None else str(new))
        self.replace_input.blockSignals(False)
        self._sync_replace_key()
        self._apply_filter()
        if anchor:
            self.list.ensure_visible(anchor)
        self._focus_replace_input()
        # Started from a context menu: the closing menu hands the focus back
        # to where it was; take it again once the menu is gone.
        QTimer.singleShot(0, self._focus_replace_input)

    def _focus_replace_input(self):
        if self.replace_input.isVisible():
            self.replace_input.setFocus(Qt.FocusReason.OtherFocusReason)
            self.replace_input.selectAll()

    def _context_menu(self, cue_id, target, global_pos):
        from PySide6.QtWidgets import QMenu
        row = self._by_id.get(cue_id)
        if row is None:
            return
        menu = QMenu(self)
        menu.setObjectName("proofreadMenu")
        selection = self.list.selection()
        if selection is not None and selection[0] == cue_id:
            _cue, start, end, chosen = selection
            hits, captions = self.replace_counts(chosen)
            batch = menu.addAction(tr("批量替换相同文字「{text}」…（{hits} 处，{captions} 条字幕）", text=chosen,
                                      hits=hits, captions=captions))
            batch.triggered.connect(lambda _=False, t=chosen: self.start_batch_replace(t))
            single = menu.addAction(tr("只改这一处…"))
            single.triggered.connect(lambda _=False, c=cue_id, s=(start, end): self.list.start_edit(
                c, self._by_id[c]["base"], select=s))
            copy_selected = menu.addAction(tr("复制「{text}」", text=chosen))
            copy_selected.triggered.connect(lambda _=False, t=chosen: QApplication.clipboard().setText(t))
            add_sel_term = menu.addAction(tr("把「{text}」快添到词库…", text=chosen))
            add_sel_term.triggered.connect(lambda _=False, t=chosen: self._open_quick_capture(initial_text=t))
            menu.addSeparator()
        pair = None
        stutter = self.stutter_toggle.isChecked()
        if target is not None and target[0] in {"mark", "check", "kind", "option"} and isinstance(target[2], int) \
                and 0 <= target[2] < len(row["issues"]):
            index = target[2]
            issue = row["issues"][index]
            group = group_of(row, index, self._terms, stutter)
            if group is not None and actionable(issue, stutter, row['base']):
                if group["options"]:
                    text = (tr('已采用；再次点击撤回这处修改') if issue["checked"] else
                            tr("采用这个写法「{new}」（写回工程）", new=issue["replacement"] or tr("删去")))
                else:
                    text = tr('已采用；再次点击撤回这处修改') if group["state"] == "adopted" else tr("采用这组建议（写回工程）")
                action = menu.addAction(text)
                action.setEnabled(not issue['checked'])
                action.triggered.connect(lambda _=False, c=cue_id, i=index: self._toggle_issue(c, i))
                if row.get('review_retained') and not row.get('review_dismissed'):
                    ignore = menu.addAction(tr("忽略本行建议"))
                    ignore.triggered.connect(lambda _=False, c=cue_id, i=index: self._dismiss_group(c, i))
                manual = menu.addAction(tr("手动改写这一处…"))
                manual.triggered.connect(lambda _=False, c=cue_id, i=index: self._manual_group(c, i))
                pair = issue_pair(row, issue) if group["options"] else group_pair(row, group)
        elif target is not None and target[0] == "mark":
            pair = single_replacement(row["origin"], row["base"])
        if pair is not None:
            old, new = pair
            hits, captions = self.replace_counts(old)
            text = (tr("批量替换「{old}」→「{new}」…（{hits} 处，{captions} 条字幕）", old=old, new=new,
                       hits=hits, captions=captions) if hits else
                    tr("本工程已没有『{old}』可替换", old=old))
            action = menu.addAction(text)
            action.setEnabled(bool(hits))
            action.triggered.connect(lambda _=False, o=old, n=new: self.start_batch_replace(o, n))
            remember = menu.addAction(tr("把『{old} → {new}』加入词库…", old=old, new=new))
            remember.triggered.connect(lambda _=False, o=old, n=new: self._remember_pair(o, n))
            from .proofread_speed_review import find_term_record_for_issue
            matched_record = find_term_record_for_issue(self._snapshot, new, old)
            if matched_record is not None:
                if any(a.casefold() == old.casefold() for a in matched_record.aliases):
                    drop_alias = menu.addAction(tr("删掉误判别名「{old}」（保留「{new}」，可撤销）", old=old, new=matched_record.canonical))
                    drop_alias.triggered.connect(lambda _=False, rec=matched_record, a=old: self._remove_term_alias(rec, a))
                edit_rec = menu.addAction(tr("就地编辑词条「{name}」…", name=matched_record.canonical))
                edit_rec.triggered.connect(lambda _=False, rec=matched_record: self._edit_term_record(rec))
                del_rec = menu.addAction(tr("删除整个词条「{name}」（可撤销）", name=matched_record.canonical))
                del_rec.triggered.connect(lambda _=False, rec=matched_record: self._delete_term_record(rec))
            copy_action = menu.addAction(tr("复制『{new}』", new=new))
            copy_action.triggered.connect(lambda _=False, n=new: QApplication.clipboard().setText(n))
            menu.addSeparator()
        edit = menu.addAction(tr("修改这句…"))
        edit.triggered.connect(lambda _=False, c=cue_id: self._edit(c))
        play = menu.addAction(tr("试听这句"))
        play.triggered.connect(lambda _=False, c=cue_id: self._play(c))
        if row["base"] != row["origin"]:
            restore = menu.addAction(tr("还原这句"))
            restore.triggered.connect(lambda _=False, c=cue_id: self._revert(c))
        from ..app.ui_zoom import apply_to
        apply_to(menu)
        self._show_menu(menu, global_pos)

    def _show_menu(self, menu, global_pos):
        menu.exec(global_pos)

    # find / replace bar ------------------------------------------------------
    def _focus_find(self):
        self.search.setFocus()
        self.search.selectAll()

    def _open_replace(self):
        """Ctrl+H: the selected characters (in the list or the inline editor)
        become the search; otherwise the cursor goes to 替换为 (the bar is
        always there since 2026-10-23)."""
        selection = self.list.selection()
        chosen = selection[3] if selection is not None else (
            self.list.editor.selectedText() if self.list.editing() else "")
        if chosen:
            self.start_batch_replace(chosen)
            return
        if not self.search.text():
            self.search.setFocus()
        else:
            self.replace_input.setFocus()
            self.replace_input.selectAll()
        self._refresh_replace_count()

    def _replace_preview(self):
        """What each hit shows under it: the replacement, 删去 once an empty
        replacement was confirmed with Enter, or None (plain search)."""
        if not self._needle():
            return None
        new = self.replace_input.text()
        return new if new or self._delete_confirm is not None else None

    def _sync_replace_key(self):
        has_text = bool(self.replace_input.text())
        self.replace_key.setText(tr("Enter 全部替换") if has_text else "Ctrl+H")

    def _replace_input_changed(self):
        self._delete_confirm = None
        self._count_timer.start()
        self._sync_replace_key()
        replace = self._replace_preview()
        if self.list.find.get("replace") != replace:
            self.list.find = dict(self.list.find, replace=replace)
            self._preview_timer().start()

    def _preview_timer(self):
        timer = getattr(self, "_replace_preview_timer", None)
        if timer is None:
            timer = self._replace_preview_timer = QTimer(self)
            timer.setSingleShot(True)
            timer.setInterval(120)
            timer.timeout.connect(self.list._layout_rows)
        return timer

    # hits: 第 N / M 处, 上一处 / 下一处, 替换 one ------------------------------
    def _listed_hits(self):
        needle = self._needle()
        if not needle:
            return []
        return [(self._rows[index]["cue_id"], start, end) for index in self.list.visible
                for start, end in find_spans(self._rows[index]["base"], needle)]

    def _sync_hits(self):
        """Hits after the list changed; the current one stays when it still exists."""
        self._hits = self._listed_hits()
        current = self.list.find.get("current")
        self._set_current_hit(current if any((c, s) == current for c, s, _e in self._hits) else None, scroll=False)

    def _set_current_hit(self, key, scroll=True):
        self.list.find = dict(self.list.find, current=key)
        keys = [(cue_id, start) for cue_id, start, _end in self._hits]
        if not self._needle():
            text = ""
        elif not keys:
            text = tr("无结果")
        elif key in keys:
            text = tr("第 {index} / {total} 处", index=keys.index(key) + 1, total=len(keys))
            matched = self._by_id.get(key[0])
            if matched is not None:text += ' · ' + matched.get('layer_label','')
        else:
            text = tr("{total} 处", total=len(keys))
        self.hit_label.setText(text)
        self.hit_prev.setEnabled(bool(keys))
        self.hit_next.setEnabled(bool(keys))
        if key is not None and scroll:
            self.list.current = key[0]
            self.list.ensure_visible(key[0])
        self.list.update()
        self._sync_replace_buttons()

    def _step_hit(self, delta):
        keys = [(cue_id, start) for cue_id, start, _end in self._hits]
        if not keys:
            return
        current = self.list.find.get("current")
        if current in keys:
            index = (keys.index(current) + delta) % len(keys)
        else:
            # From the caption in focus, else from the top (or the bottom).
            slot = self.list.slot_of(self.list.current) if self.list.current else -1
            slots = [self.list.slot_of(cue_id) for cue_id, _start in keys]
            if slot >= 0 and delta > 0:
                index = next((i for i, value in enumerate(slots) if value >= slot), 0)
            elif slot >= 0:
                index = next((i for i in range(len(slots) - 1, -1, -1) if slots[i] <= slot), len(keys) - 1)
            else:
                index = 0 if delta > 0 else len(keys) - 1
        self._set_current_hit(keys[index])

    def _sync_replace_buttons(self):
        new, old = self.replace_input.text(), self._needle()
        self.replace_one.setEnabled(bool(old and new and old != new and self._hits))

    def _replace_current(self):
        """替换: the framed hit only, then on to the next one (one undo step each).
        The first press with no framed hit only shows which one it would be."""
        old, new = self._needle(), self.replace_input.text()
        if not old or not new or old == new or not self._hits:
            self._refresh_replace_count()
            return
        keys = [(cue_id, start) for cue_id, start, _end in self._hits]
        current = self.list.find.get("current")
        if current not in keys or current in self._excluded:
            following = keys[keys.index(current) + 1:] + keys if current in keys else keys
            target = next((key for key in following if key not in self._excluded), None)
            if target is not None:
                self._set_current_hit(target)
            return
        cue_id, start = current
        row = self._by_id.get(cue_id)
        if row is None:
            return
        end = next(e for c, s, e in self._hits if (c, s) == current)
        position = (self.list.slot_of(cue_id), start + len(new))
        self.list.commit_pending_edit()
        sticky_needle, sticky = self._sticky
        self._sticky = (old, (set(sticky) if sticky_needle == old else set()) | {cue_id})
        self._hold_row(cue_id)
        label = tr("替换「{old}」→「{new}」（{hits} 处）", old=old, new=new, hits=1)
        if not self._write({cue_id: row["base"][:start] + new + row["base"][end:]}, label=label, manual=True,
                           operation="find_replace"):
            self._sticky = (sticky_needle, sticky)
            return
        self._apply_filter()
        following = [(c, s) for c, s, _e in self._hits if (self.list.slot_of(c), s) >= position]
        target = next((key for key in following + [(c, s) for c, s, _e in self._hits] if key not in self._excluded), None)
        self._set_current_hit(target)
        self._set_status(tr("已替换 {number} 的 1 处 · {saved} · 可撤销（Ctrl+Z）", number=row["number"],
                            saved=self._saved_note()))

    def _refresh_replace_count(self):
        self._count_timer.stop()
        self.replace_count.setProperty("warn", False)
        old, new = self._needle(), self.replace_input.text()
        if not old:
            self.replace_go.setEnabled(False)
            self.replace_go.setText(tr("全部替换"))
            self.replace_count.setText("")
            self.replace_count.hide()
            self._sync_replace_buttons()
            return
        plan = self.replace_plan()
        listed_all = (self.filter_group.checkedButton() is self.filter_buttons["all"]
                      and not plan["outside"])
        self.replace_go.setEnabled(bool(plan["hits"]) and old != new)
        self.replace_go.setText(tr("全部替换 {hits} 处", hits=plan["hits"]) if plan["hits"] and new and old != new
                                else tr("全部替换"))
        hidden = plan["hidden"] if plan["scope"] == "list" else 0
        elsewhere = plan["outside"] - hidden
        if old == new:
            text = tr("查找和替换相同，不会修改")
        elif not plan["hits"]:
            text = tr("没有要替换的「{old}」", old=old)
            if plan["excluded"]:
                text += tr("（{count} 处已排除）", count=plan["excluded"])
            if hidden:
                text += tr(" · 隐藏的说话人里还有 {count} 处：显示说话人或范围选「整个工程」才会替换", count=hidden)
            if elsewhere:
                text += tr(" · 当前列表以外还有 {count} 处：范围选「整个工程」才会替换", count=elsewhere)
        elif self._delete_confirm == (old, new, plan["scope"]):
            text = tr("替换为空会删去 {hits} 处「{old}」（{captions} 条字幕）；再按一次 Enter 确认删除",
                      hits=plan["hits"], old=old, captions=plan["captions"])
            self.replace_count.setProperty("warn", True)
        elif not new:
            text = tr("找到 {hits} 处（{captions} 条字幕）· 在「替换为」输入新写法即可替换", hits=plan["hits"],
                      captions=plan["captions"])
            if hidden:
                text += tr(" · 隐藏的说话人里还有 {count} 处", count=hidden)
        else:
            text = tr("将替换 {hits} 处（{captions} 条字幕）", hits=plan["hits"], captions=plan["captions"])
            if plan["scope"] == "project" or listed_all:
                text += tr("，即全部字幕里的「{old}」", old=old) if not plan["excluded"] else ""
                if plan["scope"] == "project" and plan["hidden"]:
                    text += tr("（含隐藏的说话人 {count} 处）", count=plan["hidden"])
            else:
                text += tr("，只在当前列表里")
            if plan["excluded"]:
                text += tr(" · 已排除 {count} 处", count=plan["excluded"])
            if hidden:
                text += tr(" · 隐藏的说话人里 {count} 处不改", count=hidden)
            if elsewhere:
                text += tr(" · 列表以外的 {count} 处不改", count=elsewhere)
            text += tr(" · 点命中可排除 · Enter 替换")
        self.replace_count.setText(text)
        self.replace_count.show()
        self.replace_count.style().unpolish(self.replace_count)
        self.replace_count.style().polish(self.replace_count)
        self._sync_replace_buttons()

    def _replace_enter(self):
        """Enter in the replace box (or 全部替换): replace the planned hits, one step."""
        plan = self.replace_plan()
        old, new = plan["needle"], plan["new"]
        if not old:
            self.search.setFocus()
            self._refresh_replace_count()
            return
        if not plan["hits"] or old == new:
            self._refresh_replace_count()
            return
        if not new and self._delete_confirm != (old, new, plan["scope"]):
            self._delete_confirm = (old, new, plan["scope"])
            # Each hit now shows 删去 under it.
            self.list.find = dict(self.list.find, replace=self._replace_preview())
            self.list._layout_rows()
            self._refresh_replace_count()
            return
        self._delete_confirm = None
        self.list.commit_pending_edit()
        label = (tr("替换「{old}」→「{new}」（{hits} 处）", old=old, new=new, hits=plan["hits"]) if new
                 else tr("删去「{old}」（{hits} 处）", old=old, hits=plan["hits"]))
        sticky = self._sticky
        # The captions just replaced stay listed (now changed) for this search.
        self._sticky = (self._needle(), set(plan["values"]))
        written = self._write(plan["values"], label=label, manual=True, operation="find_replace")
        if not written:
            self._sticky = sticky
            self._refresh_replace_count()
            return
        self._excluded = set()
        self._apply_filter()
        self._set_status(tr("已在 {captions} 条字幕里替换 {hits} 处（{scope}）· {saved} · 可撤销（Ctrl+Z）",
                            captions=written, hits=plan["hits"],
                            scope=tr("整个工程") if plan["scope"] == "project" else tr("当前列表"),
                            saved=self._saved_note()))
        self._refresh_replace_count()

    def eventFilter(self, watched, event):
        from PySide6.QtCore import QEvent
        if watched is getattr(self, "replace_bar", None):
            if event.type() == QEvent.Type.Resize and hasattr(self, "replace_key"):
                self._fit_find_bar()
            return super().eventFilter(watched, event)
        if watched is getattr(self, "replace_input", None) or watched is getattr(self, "search", None):
            if not hasattr(self, "replace_count"):
                return super().eventFilter(watched, event)
            kind = event.type()
            if kind in (QEvent.Type.FocusIn, QEvent.Type.FocusOut):
                # The field frame carries the focus ring of the borderless edit.
                field = self.find_field if watched is self.search else self.replace_field
                field.setProperty("focused", kind == QEvent.Type.FocusIn)
                field.style().unpolish(field)
                field.style().polish(field)
            elif kind == QEvent.Type.InputMethod:
                # Enter while an input method composes (or the same Enter that
                # committed the composition) must never replace anything.
                self._ime_composing = bool(event.preeditString())
                if event.commitString():
                    self._ime_commit_at = time.monotonic()
            elif kind == QEvent.Type.KeyPress:
                key = event.key()
                if key == Qt.Key.Key_Escape:
                    if watched is self.replace_input and self.replace_input.text():
                        self.replace_input.clear()  # back to a plain search
                    elif watched is self.search and self.search.text():
                        self.search.clear()
                    else:
                        self.list.setFocus()
                    return True
                if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                    if self._ime_composing or time.monotonic() - self._ime_commit_at < 0.08:
                        return True
                    if watched is self.replace_input:
                        self._replace_enter()
                        return True
                    if watched is self.search:
                        # Enter / Shift+Enter: the next / previous hit.
                        if self._filter_timer.isActive():
                            self._apply_filter()
                        self._step_hit(-1 if event.modifiers() & Qt.KeyboardModifier.ShiftModifier else 1)
                        return True
                    return False
        return super().eventFilter(watched, event)

    # remembering a correction in a library ---------------------------------
    def _target_name(self):
        identity = self._target_id()
        if not identity:
            return ""
        index = self.target_combo.findData(identity)
        return self.target_combo.itemText(index) if index >= 0 else identity

    def _target_id(self):
        text = self.target_combo.currentText().strip()
        index = self.target_combo.findText(text)
        if index >= 0:
            return str(self.target_combo.itemData(index) or "")
        return text

    def _open_variant_review(self):
        from ..studio.subtitle_text_targets import text_entries
        from ..studio.variant_evidence_ui import VariantEvidenceDialog
        from ..subtitle_rules.variant_unifier import discover, project_evidence, replacements
        self.list.commit_pending_edit()
        project, studio = self._live_project()
        if project is None:
            self._set_status(tr('请先打开一个工程'))
            return
        entries = text_entries(project, mode='original')
        panel = getattr(studio, '_visual_context_panel', None)
        index = panel.index if panel is not None and panel.project is project and panel._valid(panel.evidence_scope) else None
        known = {term.canonical for lib in getattr(self._snapshot, 'libraries', ()) for term in lib.terms}
        groups = discover(entries, project_evidence(project, entries, index), known)
        identity = self._target_id()

        def guard():
            if self._live_project()[0] is not project:
                raise ValueError(tr('工程已切换，请重新打开证据卡'))

        def jump(hit):
            guard()
            if hit.key not in self._by_id:
                return
            self.filter_buttons['all'].click()
            self.list.ensure_visible(hit.key)
            self.list.select_text(hit.key, hit.offset, hit.offset+len(hit.term))
            self._play(hit.key)

        def apply(group, canonical):
            guard()
            current = {entry.key: entry.text for entry in self._text_entries(project) if entry.target.layer == 'original'}
            values = replacements(group, canonical, current)
            count = self._write(values, label=tr('统一同音 / 近形变体'), manual=True, operation='variant_unify')
            if count != len(values):
                raise ValueError(tr('正文已变更或未能写入；请重新核对'))
            return tr('已统一 {count} 句；可以一次撤销。', count=count)

        def remember(group, canonical):
            guard()
            if not identity or self._target_id() != identity:
                raise ValueError(tr('目标词库已变化，请重新选择'))
            saved = sum(bool(self._remember_pair(form, canonical)) for form in group.forms if form != canonical)
            return tr('已向所选词库写入 {count} 条别名；未修改字幕。', count=saved)

        dialog = VariantEvidenceDialog(groups, jump=jump, apply=apply, remember=remember,
                                       library=self._target_name() or identity, parent=self)
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        dialog.setWindowModality(Qt.WindowModality.WindowModal)
        dialog.open()
        return dialog

    def _remember(self, cue_id):
        row = self._by_id.get(cue_id)
        if row is None:
            return
        pair = single_replacement(row["origin"], row["base"])
        if pair is None:
            return
        if self._remember_pair(*pair):
            row["remembered"] = pair
            self.list.refresh_row(cue_id)

    def _remember_pair(self, old, new):
        import subtitle_core as legacy
        identity = self._target_id()
        if not identity:
            self.target_combo.setFocus()
            self._set_status(tr("先在左侧选择要加入的词库，再点「记住」"))
            return False
        prepare = getattr(self._window, "_prepare_glossary_for_task", None)
        if callable(prepare) and not prepare():
            self._set_status(tr("术语库里有尚未提交的编辑，请先保存或放弃后再添加"))
            return False
        category = str(self.category_combo.currentData() or "其他")
        try:
            legacy.add_learned_mapping(identity, new, new, category=category, origin="手动")
            legacy.add_learned_mapping(identity, old, new, category=category, origin="手动")
        except (OSError, ValueError, TypeError) as exc:
            self._set_status(tr("没有加入词库：{reason}", reason=str(exc)[:160]))
            return False
        self._session_added.add((identity, new))
        self._session_added_labels.add(new)
        self._notify_library_changed()
        live, _studio = self._live_project()
        chosen = set(self._selected_ids()) | {identity}
        self._fill_libraries(live, keep=chosen, target=identity)
        self._set_status(tr("已把「{old} → {new}」加入「{library}」（只改词库，没有改字幕）",
                            old=old, new=new, library=self._target_name() or identity))
        self._apply_filter()
        return True

    # conflict choices -------------------------------------------------
    def _choices_key(self, project):
        identity = str(getattr(project, "project_id", "") or self._project_path)
        return "glossary_proofread/conflict_choices/" + re.sub(r"[^0-9A-Za-z_-]", "_", identity)

    def _load_choices(self, project):
        from PySide6.QtCore import QSettings
        try:
            raw = json.loads(str(QSettings("2ByteASR", "2ByteASR").value(self._choices_key(project), "{}") or "{}"))
        except (TypeError, ValueError):
            return {}
        if not isinstance(raw, dict):
            return {}
        return {str(key): (str(value[0]), str(value[1])) for key, value in raw.items()
                if isinstance(value, list) and len(value) == 2}

    def _save_choices(self):
        from PySide6.QtCore import QSettings
        live, _studio = self._live_project()
        QSettings("2ByteASR", "2ByteASR").setValue(
            self._choices_key(live), json.dumps({key: list(value) for key, value in self._conflict_choices.items()},
                                                ensure_ascii=False))

    def _conflict_chosen(self, key, value):
        if value is None:
            self._conflict_choices.pop(key, None)
        else:
            self._conflict_choices[key] = tuple(value)
        self._save_choices()
        self._refresh_library_summary()
        self._run(False)

    def _active_choices(self):
        rows = {row["key"]: row for row in self._conflict_rows}
        return {key: value for key, value in self._conflict_choices.items()
                if key in rows and any(value[1] == option["target"] and value[0] in option["library_ids"]
                                       for option in rows[key]["options"])}

    # speakers (2026-10-23, user: narration could not be screened out) ------
    def _speakers(self):
        """[(speaker id, name, colour, captions)] in order of first appearance."""
        found = {}
        seen = set()
        for row in self._rows:
            if row.get('group_id', row['cue_id']) in seen:
                continue
            seen.add(row.get('group_id', row['cue_id']))
            key = row.get("speaker_id", "")
            if key not in found:
                name, color = row["speaker"]
                found[key] = [key, name or tr("未标说话人"), color, 0]
            found[key][3] += 1
        return [tuple(entry) for entry in found.values()]

    def _speakers_key(self, project):
        identity = str(getattr(project, "project_id", "") or self._project_path)
        return "glossary_proofread/hidden_speakers/" + re.sub(r"[^0-9A-Za-z_-]", "_", identity)

    def _load_hidden_speakers(self, project):
        from PySide6.QtCore import QSettings
        try:
            raw = json.loads(str(QSettings("2ByteASR", "2ByteASR").value(self._speakers_key(project), "[]") or "[]"))
        except (TypeError, ValueError):
            return set()
        return {str(key) for key in raw} if isinstance(raw, list) else set()

    def _save_hidden_speakers(self):
        from PySide6.QtCore import QSettings
        live, _studio = self._live_project()
        QSettings("2ByteASR", "2ByteASR").setValue(self._speakers_key(live),
                                                    json.dumps(sorted(self._hidden_speakers), ensure_ascii=False))

    def _fill_speakers(self):
        """One row per speaker: colour, name, captions, 只看 and an eye."""
        from ..design.themed_icons import install_themed_icon
        while self.speaker_rows.count():
            item = self.speaker_rows.takeAt(0)
            if item.widget() is not None:
                item.widget().hide()  # gone now, not only when the deferred delete runs
                item.widget().deleteLater()
        self._speaker_widgets = {}
        speakers = self._speakers()
        self._hidden_speakers &= {key for key, *_rest in speakers}
        for key, name, color, count in speakers:
            row = QFrame()
            row.setObjectName("proofreadSpeakerRow")
            layout = QHBoxLayout(row)
            layout.setContentsMargins(8, 2, 2, 2)
            layout.setSpacing(8)
            dot = _SpeakerDot(color)
            layout.addWidget(dot)
            label = QLabel(name)
            label.setObjectName("proofreadSpeakerName")
            layout.addWidget(label)
            if key and key != name:
                identity = QLabel(key)
                identity.setObjectName("proofreadSpeakerId")
                identity.setFont(QFont([p.strip().strip("'\"") for p in MONO_FONT_STACK.split(",")]))
                layout.addWidget(identity)
            layout.addStretch(1)
            number = QLabel(tr("{count} 条", count=count))
            number.setObjectName("proofreadSpeakerCount")
            layout.addWidget(number)
            solo = QPushButton(tr("只看"))
            solo.setObjectName("proofreadMini")
            solo.setFixedHeight(28)
            solo.setToolTip(tr("只看「{name}」的字幕；再点一次显示全部", name=name))
            solo.clicked.connect(lambda _=False, k=key: self._solo_speaker(k))
            layout.addWidget(solo)
            eye = QPushButton()
            eye.setObjectName("proofreadEye")
            eye.setCheckable(True)
            eye.setFixedSize(30, 30)
            eye.setChecked(key not in self._hidden_speakers)
            install_themed_icon(eye, "fa5s.eye", "secondary")
            eye.toggled.connect(lambda shown, k=key: self._set_speaker_shown(k, shown))
            layout.addWidget(eye)
            self.speaker_rows.addWidget(row)
            self._speaker_widgets[key] = dict(row=row, dot=dot, label=label, eye=eye, name=name)
        self.speaker_card.setVisible(bool(speakers))
        from ..app.ui_zoom import apply_to
        apply_to(self.speaker_card)
        self._sync_speaker_rows()

    def _sync_speaker_rows(self):
        from ..design.themed_icons import install_themed_icon
        for key, widgets in getattr(self, "_speaker_widgets", {}).items():
            hidden = key in self._hidden_speakers
            eye = widgets["eye"]
            eye.blockSignals(True)
            eye.setChecked(not hidden)
            eye.blockSignals(False)
            install_themed_icon(eye, "fa5s.eye-slash" if hidden else "fa5s.eye", "warning" if hidden else "secondary")
            eye.setToolTip(tr("显示「{name}」的字幕", name=widgets["name"]) if hidden
                           else tr("隐藏「{name}」的字幕（例如旁白）", name=widgets["name"]))
            eye.setAccessibleName(eye.toolTip())
            widgets["dot"].hollow = hidden
            widgets["dot"].update()
            widgets["label"].setProperty("hiddenSpeaker", hidden)
            widgets["label"].style().unpolish(widgets["label"])
            widgets["label"].style().polish(widgets["label"])
        count = len(self._hidden_speakers)
        self.speaker_badge.setText(tr("隐藏 {count} 位", count=count))
        self.speaker_badge.setVisible(bool(count))

    def _sync_hidden_note(self):
        hidden = [row for row in self._rows if self._speaker_hidden(row)]
        names = [widgets["name"] for key, widgets in getattr(self, "_speaker_widgets", {}).items()
                 if key in self._hidden_speakers]
        self.hidden_note.setText(tr("已隐藏 {names} {count} 条", names="、".join(names), count=len(hidden)))
        self.hidden_note.setVisible(bool(hidden))
        self.show_speakers_button.setVisible(bool(hidden))

    def _speakers_changed(self, message):
        self._save_hidden_speakers()
        self._sync_speaker_rows()
        self._apply_filter()
        self._set_status(message)

    def _set_speaker_shown(self, key, shown):
        widgets = self._speaker_widgets.get(key, {})
        name = widgets.get("name", key)
        if shown:
            self._hidden_speakers.discard(key)
            message = tr("已显示「{name}」的字幕", name=name)
        else:
            self._hidden_speakers.add(key)
            count = sum(1 for row in self._rows if row.get("speaker_id", "") == key)
            message = tr("已隐藏「{name}」的 {count} 条字幕：不列出；采用全部、AI 校对和「当前列表」的替换都会跳过",
                         name=name, count=count)
        self._speakers_changed(message)

    def _solo_speaker(self, key):
        others = {other for other, *_rest in self._speakers() if other != key}
        name = self._speaker_widgets.get(key, {}).get("name", key)
        if self._hidden_speakers == others:
            self._hidden_speakers = set()
            message = tr("已显示全部说话人")
        else:
            self._hidden_speakers = others
            message = tr("只看「{name}」的字幕", name=name)
        self._speakers_changed(message)

    def _reveal_speakers(self, keys=None):
        """The band's 显示 (its speakers) or 显示全部 (None)."""
        if keys is None:
            self._hidden_speakers = set()
        else:
            self._hidden_speakers -= set(keys)
        self._speakers_changed(tr("已显示全部说话人") if not self._hidden_speakers else tr("已显示这些说话人的字幕"))

    def _shown_cue_ids(self):
        return [row["cue_id"] for row in self._rows if not self._speaker_hidden(row)]

    # libraries --------------------------------------------------------
    def _store_translation_terms(self, value):
        self._store_term_settings(policy=value)

    def _store_term_settings(self, **kwargs):
        from .translation_terms_ui import TerminologySettingsCommand
        project, studio = self._live_project()
        if project is None: return
        page = studio or self._standalone
        if page is None:
            self._standalone = page = _StandalonePage(project)
            self._bind_stack(page.session.undo_stack)
        writing = self._writing
        self._writing = True
        try:
            page.session.undo_stack.push(TerminologySettingsCommand(project, changed=page._changed, **kwargs))
        finally:
            self._writing = writing
        self._term_setting_refs = (id(project.generation_metadata.get('translation_terminology')),
            tuple(project.glossary_ids), project.generation_metadata.get('source_glossary_enabled', True))
        self._persist_soon(project, studio)
        layers = ({'translation'} if set(kwargs) == {'policy'} else
                  {'original'} if 'policy' not in kwargs and 'translation_terminology' in project.generation_metadata else None)
        self._reset_library_proposals(layers=layers)

    def _source_terms_toggled(self, enabled):
        self._store_term_settings(source_enabled=enabled)

    def _fill_libraries(self, project, keep=None, target=None):
        import subtitle_core as legacy
        chosen = set(keep if keep is not None else (getattr(project, "glossary_ids", ()) or ()))
        from .translation_terms import SOURCE_ENABLED
        self.source_terms_enabled.blockSignals(True)
        self.source_terms_enabled.setChecked(project.generation_metadata.get(SOURCE_ENABLED, True))
        self.source_terms_enabled.blockSignals(False)
        self.translation_term_libraries.refresh()
        self.library_list.blockSignals(True)
        self.library_list.clear()
        catalog = sorted(legacy.glossary_catalog(), key=lambda row: (str(row["id"]) not in chosen, str(row["name"]).casefold()))
        self._catalog = {str(row["id"]): str(row["name"]) for row in catalog}
        for row in catalog:
            item = QListWidgetItem(str(row["name"]))
            item.setData(Qt.ItemDataRole.UserRole, str(row["id"]))
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked if str(row["id"]) in chosen else Qt.CheckState.Unchecked)
            self.library_list.addItem(item)
        self.library_list.blockSignals(False)
        self._fit_library_list()
        QTimer.singleShot(0, self._fit_library_list)  # again once the rows are polished (first opening)
        missing = [identity for identity in chosen if identity not in self._catalog]
        self._missing_libraries = missing
        self._sync_target(prefer=target)
        self._read_snapshot()

    def _sync_target(self, prefer=None):
        """New terms go to the one chosen library; with several, ask which."""
        selected = self._selected_ids()
        previous = prefer or self._target_id()
        self.target_combo.blockSignals(True)
        self.target_combo.clear()
        pool = selected or tuple(self._catalog)
        for identity in pool:
            self.target_combo.addItem(self._catalog.get(identity, identity), identity)
        if previous and previous in pool:
            self.target_combo.setCurrentIndex(self.target_combo.findData(previous))
        elif len(selected) == 1:
            self.target_combo.setCurrentIndex(0)
        else:
            self.target_combo.setCurrentIndex(-1)
            self.target_combo.setEditText("")
        self.target_combo.blockSignals(False)
        self._target_changed()

    def _target_changed(self, *_args):
        selected = self._selected_ids()
        identity = self._target_id()
        if len(selected) > 1 and not identity:
            self.target_note.setText(tr("已勾选 {count} 个词库：请选择新词要加入哪一个", count=len(selected)))
        elif identity and selected and identity not in selected and identity in getattr(self, "_catalog", {}):
            self.target_note.setText(tr("注意：「{name}」不在当前使用的词库中", name=self._target_name()))
        elif identity and identity not in getattr(self, "_catalog", {}):
            self.target_note.setText(tr("将新建词库「{name}」", name=identity))
        else:
            self.target_note.setText(tr("新词会加入「{name}」", name=self._target_name()) if identity else "")
        # The draft keeps one quiet line (加到 … · 分类); the note only shows
        # when it warns about something.
        self.target_note.setVisible(bool(self.target_note.text())
                                    and not self.target_note.text().startswith(tr("新词会加入「{name}」", name="").split("「")[0]))
        self.add_button.setEnabled(bool(identity))
        if not self.target_combo.lineEdit().hasFocus():
            self.target_combo.lineEdit().setCursorPosition(0)  # the name's start, not its clipped end
        self.list.remember_targets = {"name": self._target_name()}
        self.list.update()

    def _selected_ids(self):
        return tuple(str(self.library_list.item(i).data(Qt.ItemDataRole.UserRole))
                     for i in range(self.library_list.count())
                     if self.library_list.item(i).checkState() == Qt.CheckState.Checked)

    def _read_snapshot(self):
        import subtitle_core as legacy
        from .terminology import snapshot_glossaries
        self._search_aliases = {}
        try:
            legacy.load_learned_term_payload(strict=True)
            self._snapshot = snapshot_glossaries(legacy, self._selected_ids() if self.source_terms_enabled.isChecked() else ())
        except (OSError, ValueError) as exc:
            self._snapshot = None
            self._empty_source_notice = ''
            self.scope_banner.hide()
            self._terms = self.list.terms = TermIndex()
            getattr(self.library_summary, "_i18n_bindings", {}).pop("text", None)  # not re-rendered later
            self.library_summary.setText("")
            self._set_library_note(tr('词库读取失败：{reason}', reason=str(exc)[:160]))
            self._fill_terms()
            return
        # Whole names (confirmed spellings and the libraries' skill, spirit,
        # character lists) keep one name together in the proposals.
        script = self._glossary_script()
        self._terms = self.list.terms = TermIndex.from_snapshot(self._snapshot, legacy, script=script)
        from ..subtitle_rules.chinese_script import convert_text
        for library in self._snapshot.libraries:
            for term in library.terms:
                if not term.confirmed or not term.aliases:
                    continue
                name = convert_text(term.canonical, script) if script else term.canonical
                aliases = self._search_aliases.setdefault(name.casefold(), set())
                aliases.update((convert_text(alias, script) if script else alias).casefold()
                               for alias in term.aliases if alias)
        live, _studio = self._live_project()
        texts = [cue.text for cue in getattr(live, "cues", ())]
        self._conflict_rows = spelling_conflicts(self._snapshot, texts, script=script)
        self.conflicts.set_conflicts(self._conflict_rows, self._active_choices(), self._session_added)
        self._fill_terms()
        self._refresh_library_summary()

    def _refresh_library_summary(self):
        if self._snapshot is None:
            return
        summary = self._snapshot.summary()
        actual_count = self.term_list.count()  # one item for each library_terms() record, including references
        selected = self._selected_ids()
        self._empty_source_notice = ''
        if selected and self.source_terms_enabled.isChecked() and not actual_count:
            from .selection_feedback import SelectionFeedback
            import subtitle_core as legacy
            info = SelectionFeedback.from_summary(summary, legacy=legacy)
            self._empty_source_notice = (tr('所选原文词库是空的（0 词），本地匹配不会命中。添加词条后可重新匹配。')
                                         if info.empty == info.selected else info.description())
        self._show_scope_banner(selected, self._inherit_origin)
        if not self._selected_ids():
            bind_text(self.library_summary, '未选择词库')
            bind_text(self.library_summary, '未选择术语库，仍可进行 AI 校对；选择术语库可额外检查专名和固定译法。',
                      property='toolTip')
            self._set_library_note('')  # one explanation in the scope banner
            return
        live, _studio = self._live_project()
        recorded = recorded_revisions(live) if live is not None else {}
        origin, changed = "", []
        if self._inherit_origin == "recognition" and set(self._selected_ids()) == set(recorded):
            changed = [library.name for library in self._snapshot.libraries
                       if recorded.get(library.id) and recorded[library.id] != library.revision]
            origin = (tr(" · 沿用本次识别的词库（识别后已更新：{names}）", names="、".join(changed)) if changed
                      else tr(" · 沿用本次识别的词库"))
        elif self._inherit_origin == "project":
            origin = tr(" · 沿用本工程的词库")
        unresolved = len(self._conflict_rows) - len(self._active_choices())
        missing = getattr(self, "_missing_libraries", ())
        bind_text(self.library_summary, '已选 {count} · {terms} 个真实条目', count=len(self._selected_ids()),
                  terms=actual_count)
        bind_text(self.library_summary, '已选 {count} 个词库 · 有效 {terms} 个规范词{origin}{conflicts}{missing}',
                  count=len(self._selected_ids()), terms=summary['effective_terms'], origin=origin,
                  conflicts=tr(' · {count} 项词条冲突待处理（见右侧）', count=unresolved) if unresolved else '',
                  missing=tr(' · 找不到词库：{names}', names='、'.join(missing)) if missing else '', property='toolTip')
        notes = []
        if changed:
            notes.append(tr("识别后已更新：{names}", names="、".join(changed)))
        if unresolved:
            notes.append(tr("{count} 项词条冲突待处理（见右侧）", count=unresolved))
        if missing:
            notes.append(tr("找不到词库：{names}", names="、".join(missing)))
        self._set_library_note(" · ".join(notes))

    def _set_library_note(self, text):
        self.library_note.setText(text)
        self.library_note.setVisible(bool(text))

    def _fit_library_list(self):
        """Up to six whole rows, never a half-cut one (2026-10-23, user; six
        since the draft of 2026-11-13)."""
        lst = self.library_list
        rows = min(6, lst.count())
        height = (sum(lst.sizeHintForRow(row) + 2 * lst.spacing() for row in range(rows)) if rows
                  else lst.fontMetrics().height() + 12)
        lst.setFixedHeight(height + 2 * lst.frameWidth())
        self._tint_libraries()

    def _tint_libraries(self):
        """The chosen libraries: tinted and bold, as in the draft."""
        lst = self.library_list
        lst.blockSignals(True)
        try:
            for row in range(lst.count()):
                item = lst.item(row)
                chosen = item.checkState() == Qt.CheckState.Checked
                font = item.font()
                font.setBold(chosen)
                item.setFont(font)
        finally:
            lst.blockSignals(False)

    def _libraries_changed(self, *_args):
        self._tint_libraries()
        self._sync_target()
        self._store_term_settings(source_ids=self._selected_ids())

    def _snapshot_names(self):
        snapshot = self._snapshot
        if snapshot is None:
            return set()
        return {name for library in snapshot.libraries
                for name in (*(t.canonical for t in library.terms), *library.reference_terms) if name}

    def _refresh_after_term_edit(self):
        """One term was added, edited or deleted: keep the page's proposals.

        2026-11-22 (user, 1 h stream): deleting one term cleared every
        suggestion (55 → 0) and the whole-transcript rematch took minutes
        to bring 30 back. Only proposals that write a name no longer in the
        library go away; the rest stay while the match reruns in the
        background, and a running AI review keeps going (its result is
        checked against the edited library when it arrives).
        """
        before = self._snapshot_names()
        self.term_conflicts_button.hide()
        self._term_conflicts = []
        ai_running = self._worker is not None and self._worker.isRunning() and self._worker_ai
        if not ai_running:
            self._cancel_worker()
            self._generation += 1
        self._read_snapshot()
        now = self._snapshot_names()
        self._term_edit_gone = (set(getattr(self, '_term_edit_gone', set())) | (before - now)) - now
        if self._search_selected_term:
            from ..subtitle_rules.chinese_script import convert_text
            script = self._glossary_script()
            remaining = {convert_text(name, script) if script else name for name in now}
            if self._search_selected_term not in remaining:
                self.search.clear()
        if ai_running:
            self._term_edited_runs = set(getattr(self, '_term_edited_runs', set())) | {self._generation}
        for row in self._rows:
            row["issues"] = [i for i in row["issues"] if i["checked"] or i.get("application_parts")
                             or not self._writes_gone_name(i)]
        self._apply_filter()
        self._schedule_local_checks()
        self._run(False)

    def _writes_gone_name(self, issue):
        gone = getattr(self, '_term_edit_gone', ())
        replacement = str(issue.get('replacement') or '')
        return bool(replacement) and any(name in replacement for name in gone)

    def _reset_library_proposals(self, *, layers=None):
        # Replacing library scope invalidates its in-flight answers and every
        # unapplied library-dependent proposal, including consistency guesses.
        if layers is None or 'translation' in layers:
            self.term_conflicts_button.hide()
            self._term_conflicts = []
        wanted = None if layers is None else [row['cue_id'] for row in self._rows
            if getattr(row.get('target'), 'layer', 'original') in layers]
        if wanted == []:
            self._read_snapshot()  # Even with no original captions, the selection banner changes.
            return
        self._cancel_worker()
        self._generation += 1
        self._read_snapshot()
        for row in self._rows:
            if layers is not None and getattr(row.get('target'), 'layer', 'original') not in layers:
                continue
            row["issues"] = [i for i in row["issues"] if i["checked"] or i.get("application_parts") or i["kind"] in {"stutter", "merge", "evidence"}]
        self._apply_filter()
        self._schedule_local_checks()
        self._run(False, wanted)

    # ---- first use: scope and next step (2026-10-13) -------------------------
    def _home_library_ids(self):
        import subtitle_core as legacy
        settings = getattr(legacy, "RUNTIME_SETTINGS", {}) or {}
        ids = [str(x) for x in ((settings.get("glossary") or {}).get("enabled_glossary_ids") or ()) if str(x)]
        return tuple(identity for identity in dict.fromkeys(ids) if identity in getattr(self, "_catalog", {}))

    def _show_scope_banner(self, inherited, origin):
        from PySide6.QtCore import QSettings
        seen = QSettings("2ByteASR", "2ByteASR").value("onboarding/proofread_scope_seen", False) in (True, "true")
        names = "、".join(self._catalog.get(identity, identity) for identity in inherited)
        home = self._home_library_ids() if not inherited else ()
        empty = bool(self._empty_source_notice)
        self.scope_add.setVisible(empty)
        self.scope_dismiss.setVisible(not empty)
        self.scope_use_home.setVisible(bool(home) and not empty)
        if self.scope_banner.property('empty') != empty:
            self.scope_banner.setProperty('empty', empty)
            for widget in (self.scope_banner, self.scope_text):
                widget.style().unpolish(widget)
                widget.style().polish(widget)
        if empty:
            text = self._empty_source_notice
        elif inherited and not self.source_terms_enabled.isChecked():
            text = tr('原文词库校对已关闭。')
        elif inherited:
            where = tr("本次识别") if origin == "recognition" else tr("本工程")
            text = tr("正在用{where}的词库检查：{names}", where=where, names=names)
            if not seen:
                text += "　·　" + tr("词库匹配免费；AI 校对可能收费，要你点才会运行")
        elif home:
            text = tr("这个工程没有词库。要用首页的词库（{names}）检查吗？免费",
                      names="、".join(self._catalog.get(identity, identity) for identity in home))
        else:
            text = tr("未选择术语库，仍可进行 AI 校对；选择术语库可额外检查专名和固定译法。")
        bind_text(self.scope_text, text)
        self.scope_banner.setVisible(empty or not getattr(self, '_scope_dismissed', False))

    def _focus_term_input(self):
        self.rail_tabs[0].click()
        if self.left_panel.isHidden():
            QTimer.singleShot(0, self.term_input, self.term_input.setFocus)
            self._open_sidebar()
        else:
            self.term_input.setFocus()
            self.page_scroll.ensureWidgetVisible(self.term_input)

    def _use_home_libraries(self):
        home = self._home_library_ids()
        if not home:
            return
        live, _studio = self._live_project()
        self._inherit_origin = "home"
        self._fill_libraries(live, keep=home)
        self._libraries_changed()
        self.scope_use_home.hide()

    def _dismiss_scope_banner(self):
        from PySide6.QtCore import QSettings
        QSettings("2ByteASR", "2ByteASR").setValue("onboarding/proofread_scope_seen", True)
        self._scope_dismissed = True
        self.scope_banner.hide()

    def _fill_terms(self, *_args):
        snapshot = self._snapshot
        # Filter the existing item model while typing. The snapshot and its
        # canonical/alias records change only when the library scope changes.
        if snapshot is not getattr(self, '_term_list_snapshot', None):
            self._term_list_snapshot = snapshot
            self._rebuild_term_items(snapshot)
        needle = self.term_filter.text().strip().casefold()
        shown = 0
        for item, spellings in getattr(self, '_term_search_items', ()):
            visible = not needle or any(needle in spelling for spelling in spellings)
            hidden = not visible
            if item.isHidden() != hidden:
                item.setHidden(hidden)
            shown += visible
        current = self.term_list.currentItem()
        if current is not None and current.isHidden():
            self.term_list.setCurrentRow(-1)
        if snapshot is None:
            self.term_count.setText("")
        else:
            bind_text(self.term_count, '{shown} / {total} 个', shown=shown, total=self.term_list.count())

    def _rebuild_term_items(self, snapshot):
        from .term_editing import library_terms

        current = self.term_list.currentItem()
        previous = current.data(Qt.ItemDataRole.UserRole + 1) if current is not None else None
        self._term_search_items = []
        self.term_list.clear()
        if snapshot is None:
            return
        for record in library_terms(snapshot):
            canonical, aliases = record.canonical, record.aliases
            fresh = canonical in self._session_added_labels
            item = QListWidgetItem(canonical)
            item.setData(Qt.ItemDataRole.UserRole, canonical)
            item.setData(Qt.ItemDataRole.UserRole + 1, record)
            item.setToolTip(tr("词库：{library}\n规范词：{canonical}\n别名：{aliases}", library=record.library_name,
                               canonical=canonical, aliases="、".join(aliases) or tr("无"))
                            + ("\n" + tr("内置参考") if record.builtin else ""))
            if fresh:
                item.setForeground(QColor(_theme().accent_text))
                font = item.font(); font.setBold(True); item.setFont(font)
            self.term_list.addItem(item)
            self._term_search_items.append((item, tuple(value.casefold() for value in (canonical, *aliases))))
            if previous is not None and (record.library_id, canonical) == (previous.library_id, previous.canonical):
                self.term_list.setCurrentItem(item)

    def _current_term(self):
        item = self.term_list.currentItem()
        if item is None or item.isHidden():
            self._set_status(tr("请先在左侧选择一个词条"))
            return None
        return item.data(Qt.ItemDataRole.UserRole + 1)

    def _edit_current_term(self):
        record = self._current_term()
        if record is not None:
            self._edit_term_record(record)

    def _edit_term_record(self, record):
        from .term_editor import TermEditor
        self._term_editor = TermEditor(record, self)
        self._term_editor.saved.connect(self._term_saved)
        self._term_editor.open()

    def _delete_current_term(self):
        record = self._current_term()
        if record is not None:
            self._delete_term_record(record)

    def _delete_term_record(self, record):
        import subtitle_core as legacy
        from .term_editing import edit_term
        try:
            self._term_saved(edit_term(legacy, record, delete=True))
        except (ValueError, OSError) as exc:
            self._set_status(str(exc))

    def _remove_term_alias(self, record, alias):
        """1-click removal of a single mis-triggering alias right from a caption suggestion."""
        import subtitle_core as legacy
        from .proofread_speed_review import remove_alias_from_term
        try:
            change = remove_alias_from_term(legacy, record, alias)
            self._term_saved(change)
            self._set_status(tr("已删掉误判别名「{alias}」（保留「{name}」），全片误判建议已刷新；可点左侧「撤销修改」恢复。",
                                alias=alias, name=record.canonical))
        except (ValueError, OSError) as exc:
            self._set_status(str(exc))

    def _open_quick_capture(self, *, initial_text: str = ""):
        """Open QuickTermCaptureDialog directly inside AI Glossary Proofread and re-scan on commit."""
        import subtitle_core as legacy
        from .quick_term_dialog import QuickTermCaptureDialog
        from .proofread_speed_review import collect_manual_edit_pairs
        lib_id = self._target_id()
        lib_name = self._target_name() or lib_id or "通用词库"
        pairs = collect_manual_edit_pairs(self._rows, single_replacement)
        settings_getter = getattr(self._window, "_current_ai_settings", None)
        dlg = QuickTermCaptureDialog(
            library_name=lib_name,
            library_id=lib_id,
            legacy=legacy,
            settings_getter=settings_getter if callable(settings_getter) else None,
            project_pairs=pairs,
            parent=self,
        )
        if initial_text:
            dlg.panel.input_box.setPlainText(str(initial_text))

        def _on_committed(res: dict) -> None:
            self._notify_library_changed()
            chosen = set(self._selected_ids())
            if lib_id:
                chosen.add(lib_id)
            live, _studio = self._live_project()
            self._fill_libraries(live, keep=chosen, target=lib_id)
            self._run(False)
            self._set_status(tr("已从随手贴加入 {count} 条词条到「{lib}」，正在重新扫描全片…",
                                count=int(res.get("added", 0)), lib=res.get("library", lib_name)))

        dlg.panel.committed.connect(_on_committed)
        dlg.exec()

    # 4-key speed review handlers (2026-11-25) --------------------------------
    def _visible_cue_ids(self):
        return [self._rows[self.list._primary(i)]["cue_id"] for i in range(len(self.list.slots))]

    def _is_cue_pending(self, cue_id: str) -> bool:
        row = self._by_id.get(cue_id)
        if row is None or row.get("review_dismissed"):
            return False
        _sug, pending, _chg = self._row_state(row)
        return bool(pending)

    def _jump_next_pending(self, reverse: bool = False):
        from .proofread_speed_review import next_pending_cue_id
        nxt = next_pending_cue_id(self._visible_cue_ids(), self.list.current, self._is_cue_pending, reverse=reverse)
        if not nxt:
            self._set_status(tr("✓ 当前列表里的待审建议都处理完了！"))
            return
        self.list.current = nxt
        self.list.ensure_visible(nxt)
        self.list.update()
        if self.auto_play_next.isChecked():
            self._play(nxt)

    def _speed_adopt_and_advance(self, option_slot: int):
        from .proofread_speed_review import pick_adopt_index
        cue_id = self.list.current
        row = self._by_id.get(cue_id)
        if row is None:
            self._jump_next_pending(False)
            return
        idx, hint = pick_adopt_index(self._groups(row), option_slot=None if option_slot < 0 else option_slot)
        if idx is None:
            self._set_status(tr(hint))
            return
        self._toggle_issue(cue_id, idx)
        if not self._is_cue_pending(cue_id):
            self._jump_next_pending(False)

    def _speed_dismiss_and_advance(self):
        cue_id = self.list.current
        row = self._by_id.get(cue_id)
        if row is None:
            self._jump_next_pending(False)
            return
        self._dismiss_group(cue_id, 0)
        self._jump_next_pending(False)

    def _term_saved(self, change):
        self._library_edits.append(change)
        self.term_undo.setEnabled(True)
        self._after_term_change()

    def _undo_term_edit(self):
        if not self._library_edits:
            return
        import subtitle_core as legacy
        try:
            self._library_edits[-1].undo(legacy)
        except (ValueError, OSError) as exc:
            self._set_status(str(exc))
            return
        self._library_edits.pop()
        self.term_undo.setEnabled(bool(self._library_edits))
        self._after_term_change()

    def _after_term_change(self):
        self._refresh_after_term_edit()
        self._notify_library_changed()
        self._set_status(tr("词库已保存，待处理建议已刷新；字幕正文保持原值。可撤销词库修改。"))

    def _term_clicked(self, item):
        value = str(item.data(Qt.ItemDataRole.UserRole) or "")
        script = self._glossary_script()
        if script:
            from ..subtitle_rules.chinese_script import convert_text
            value = convert_text(value, script)  # finds the name in 繁體 captions
        self.search.setText(value)
        self._search_selected_term = value

    # adding terms -----------------------------------------------------
    def _parsed_terms(self):
        return parse_term_input(self.term_input.toPlainText(), self._term_overrides)

    def _preview_terms(self):
        """Show how each typed line will be stored before anything is written."""
        import html
        entries = self._parsed_terms()
        if not entries:
            self.term_preview.hide()
            return
        theme = _theme()
        warn = legible(theme.warning, theme.panel, theme)
        lines = []
        for number, entry in enumerate(entries):
            if number >= 8:
                lines.append(html.escape(tr("…另有 {count} 项", count=len(entries) - 8)))
                break
            source = html.escape(entry["source"])
            key = html.escape(entry["source"], quote=True)
            if entry.get("ambiguous"):
                first, last = entry["pair"]
                lines.append(
                    f'<span style="color:{warn}">⚠</span> {tr("「{text}」当作一个标准写法", text=source)} · '
                    f'<a href="pair:{key}">{html.escape(tr("改为「{old}」→「{new}」", old=first, new=last))}</a>')
            elif entry["alias"]:
                flip = (f' · <a href="name:{key}">{html.escape(tr("改回一个名称"))}</a>' if entry.get("flipped") else "")
                lines.append(f'{html.escape(entry["alias"])} <b>→</b> {html.escape(entry["canonical"])}{flip}')
            else:
                note = tr("标准写法")
                undo = (f' · <a href="pair:{key}">{html.escape(tr("改为左错右对"))}</a>'
                        if entry.get("confirmed") else "")
                lines.append(f'{html.escape(entry["canonical"])} <span style="color:{theme.text_muted}">（{note}）</span>{undo}')
        self.term_preview.setText("<br>".join(lines))
        self.term_preview.show()

    def _flip_term(self, link):
        mode, _sep, source = str(link).partition(":")
        if source:
            self._term_overrides[source] = mode
            self._preview_terms()

    def _add_terms(self):
        import subtitle_core as legacy
        entries = self._parsed_terms()
        if not entries:
            self._show_add_status(tr("请先输入专有名词，每行一个"))
            return
        unresolved = [entry for entry in entries if entry.get("ambiguous")]
        entries = [entry for entry in entries if not entry.get("ambiguous")]
        prepare = getattr(self._window, "_prepare_glossary_for_task", None)
        if callable(prepare) and not prepare():
            self._show_add_status(tr("术语库里有尚未提交的编辑，请先保存或放弃后再添加"))
            return
        identity = self._target_id()
        target = self._target_name() or identity
        if not identity:
            self._show_add_status(tr("请选择或输入要加入的词库"))
            return
        category = str(self.category_combo.currentData() or "其他")
        added, existing, errors = [], [], []
        for entry in entries:
            alias, canonical = entry["alias"], entry["canonical"]
            label = f"{alias} → {canonical}" if alias else canonical
            try:
                new = bool(legacy.add_learned_mapping(identity, canonical, canonical, category=category, origin="手动"))
                if alias:
                    new = bool(legacy.add_learned_mapping(identity, alias, canonical, category=category, origin="手动")) or new
                (added if new else existing).append(label)
            except (OSError, ValueError, TypeError) as exc:
                errors.append(f"{label}：{exc}")
        if entries:
            self._notify_library_changed()
            chosen = set(self._selected_ids())
            catalog = {str(row["name"]): str(row["id"]) for row in legacy.glossary_catalog()}
            library_id = identity if identity in catalog.values() else catalog.get(target, identity)
            chosen.add(library_id)
            for entry in entries:
                self._session_added.add((library_id, entry["canonical"]))
            self._session_added_labels |= {entry["canonical"] for entry in entries}
            live, _studio = self._live_project()
            self._fill_libraries(live, keep=chosen, target=library_id)
        lines = []
        if added:
            lines.append(tr("已加入「{library}」{count} 项：{items}", library=target, count=len(added), items="、".join(added)))
        if existing:
            lines.append(tr("已在词库中，未重复添加：{items}", items="、".join(existing)))
        if errors:
            lines.append(tr("未加入：") + "；".join(errors[:3]))
        if unresolved:
            lines.append(tr("{count} 项需要先确认是一个名称还是“错→对”（见输入框下方），没有加入", count=len(unresolved)))
            self.term_input.setPlainText("\n".join(entry["source"] for entry in unresolved))
        elif not errors:
            self.term_input.clear()
            self._term_overrides = {}
        self._show_add_status("\n".join(lines) or tr("没有新的词条"))
        if entries:
            self._run(False)

    def _show_add_status(self, text):
        self.add_status.setText(str(text))
        self.add_status.setVisible(bool(text))

    def _notify_library_changed(self):
        # Refreshing the term library page and home choices is slow and they
        # are not visible here; do it once when leaving the page.
        self._library_dirty = True

    def _flush_library_changes(self):
        if not self._library_dirty:
            return
        self._library_dirty = False
        library = getattr(getattr(self._window, "term_library_page", None), "library", None)
        notify = getattr(library, "_notify_library_changed", None)
        if callable(notify):
            notify()
        else:
            refresh = getattr(self._window, "_refresh_content_choices", None)
            if callable(refresh):
                refresh()

    # review -----------------------------------------------------------
    def _cancel_worker(self):
        if self._worker is not None and self._worker.isRunning():
            self._generation += 1
            self._queued = None
            self._worker.token.cancel()

    def _defer_match(self, cue_ids):
        pending = getattr(self, "_match_on_show", False)
        if pending is False:
            self._match_on_show = None if cue_ids is None else set(cue_ids)
        elif pending is not None:
            self._match_on_show = None if cue_ids is None else pending | set(cue_ids)

    def _cancel_hidden_checks(self):
        """Stop local CPU work while hidden; an authorized AI request survives."""
        if getattr(self, '_checks_pending', False) or getattr(self, '_stutter_threads', ()) or self._local_check_ids:
            self._local_on_show = True
        self._checks_pending = False
        self._stutter_generation = getattr(self, '_stutter_generation', 0)+1
        for thread in getattr(self, '_stutter_threads', ()):
            thread.requestInterruption()
        if getattr(self, '_local_timer', None) is not None:
            self._local_timer.stop()
        self._rematch_timer.stop()
        if self._rematch_ids:
            self._defer_match(self._rematch_ids)
            self._rematch_ids.clear()
        if self._queued is not None and not self._queued[0]:
            self._defer_match(self._queued[1])
            self._queued = None
        if self._worker is not None and self._worker.isRunning() and not self._worker_ai:
            self._defer_match(None if self._worker_scope_all else self._worker.inputs[1])
            self._cancel_worker()

    def _resume_checks(self):
        if getattr(self, '_page_left', False):
            return
        pending, self._match_on_show = getattr(self, '_match_on_show', False), False
        local, self._local_on_show = getattr(self, '_local_on_show', False), False
        if local:
            self._schedule_local_checks()
        if pending is not False:
            self._run(False, pending)

    def _cancel_run(self):
        if self._worker is not None and self._worker.isRunning():
            self._queued = None
            self._worker.token.cancel()
            self._set_status(tr("正在取消…已有的建议和你的修改都会保留"))

    def _queue(self, use_ai, cue_ids):
        if self._queued is None:
            self._queued = (bool(use_ai), None if cue_ids is None else set(cue_ids))
            return
        queued_ai, queued_ids = self._queued
        ids = None if queued_ids is None or cue_ids is None else queued_ids | set(cue_ids)
        self._queued = (queued_ai or bool(use_ai), ids)

    def _run_ai(self):
        """「AI 校对」: without a key, explain instead of a failed request (2026-10-15).

        The tutorial's offline stand-in needs no key; 按词库匹配 never asks."""
        if self.ai_stand_in is None:
            import subtitle_core as legacy
            from ..providers.llm_config import text_ai_key_missing
            if text_ai_key_missing(copy.deepcopy(getattr(legacy, "RUNTIME_SETTINGS", {}) or {}), "polish"):
                self._set_status(tr("AI 校对没有运行：还没填 API Key"))
                from ..app.api_key_explainer import offer_api_key_help
                offer_api_key_help(self)
                return
        # Hidden speakers (narration…) are not sent to the paid model.
        shown = self._shown_cue_ids() if self._hidden_speakers else None
        if shown == []:
            self._set_status(tr("说话人都已隐藏，没有要校对的字幕"))
            return
        self._restart_review(True, shown)

    def _retry_failed_review(self):
        wanted = set(getattr(self, '_failed_review_targets', ())) & set(self._by_id)
        if wanted:
            self._run(True, wanted)  # retain all successful rows and decisions

    def _local_match_status(self, message):
        if self._ai_status:
            return join_text((message, tr('上次 AI 结果：{result}', result=self._ai_status)), '\n')
        return message

    @staticmethod
    def _has_translation_terms(project, entries):
        """An empty source glossary must not suppress a separate translation glossary."""
        from .translation_terms import effective_policy, freeze, policy_of
        from ..subtitle_rules.subtitle_translation import _translation_language, normalize_glossary
        directions = {(entry.source_language or _translation_language(project), entry.target.language)
                      for entry in entries if entry.target.layer == 'translation' and entry.source_cue_id}
        if not directions:
            return False
        policy = freeze(policy_of(project))
        pairs = normalize_glossary(project.generation_metadata.get('translation_glossary', ()))
        return any(effective_policy(policy, pairs, source, target).index(source, target)[0]
                   for source, target in directions)

    def _restart_review(self, use_ai, cue_ids=None):
        """Only an explicit user request starts a new review round."""
        self.list.commit_pending_edit()
        project, studio = self._live_project()
        if project is None:
            return
        if not use_ai and self._empty_source_notice:
            # A click with no matching rules must not reset decisions or save a new round.
            prepare = getattr(self._window, '_prepare_glossary_for_task', None)
            if callable(prepare) and not prepare():
                self._set_status(tr("术语库里有尚未提交的编辑，请先保存或放弃后再生成建议"))
                return
            self._read_snapshot()
            if self._empty_source_notice and not self._has_translation_terms(project, self._text_entries(project)):
                self._set_status(self._local_match_status(tr('没有可匹配的词条（0 词），已跳过本地匹配。')))
                return
        from .proofread_decisions import StartProofreadRoundCommand
        page = studio or self._standalone
        if page is None:
            self._standalone = page = _StandalonePage(project)
            self._bind_stack(page.session.undo_stack)
        self._writing = True
        try:
            page.session.undo_stack.push(StartProofreadRoundCommand(project, changed=page._changed))
        finally:
            self._writing = False
        for row in self._rows:
            row['origin'] = row['base']
            # Keep anchored proposals while the explicit replacement job is
            # running or cancelled. Successful rows replace their own results.
            for issue in row['issues']:
                if not issue.get('checked'):
                    issue['reviewed'] = False
            row['review_retained'] = row['review_dismissed'] = False
        from .proofread_retention import review_state
        self._review_round_id = review_state(project)['round_id']
        self._filter_context = None
        self._persist_soon(project, studio)
        self._run(use_ai, cue_ids)

    def _run(self, use_ai, cue_ids=None):
        """Match (or AI-review) all captions, or only ``cue_ids``."""
        if not use_ai and getattr(self, "_page_left", False):
            # 2026-10-28: a local match is pure Python for every caption. Run
            # while the user is back in Studio it competed for the interpreter
            # lock with playback and saving; it runs when the page shows again.
            self._defer_match(cue_ids)
            return
        if self._worker is not None and self._worker.isRunning():
            if not use_ai and cue_ids is not None:
                # Let the initial whole-project match finish once; its version
                # fences drop edited rows. Only those rows follow in the queue.
                self._queue(False, cue_ids)
                return
            if self._worker_ai and not use_ai:
                # A running AI review keeps going; local rematch follows it.
                self._queue(False, cue_ids)
                return
            self._queue(use_ai, cue_ids if not self._worker_scope_all else None)
            self._generation += 1
            self._worker.token.cancel()
            return
        import subtitle_core as legacy
        prepare = getattr(self._window, "_prepare_glossary_for_task", None)
        if callable(prepare) and self._selected_ids() and not prepare():
            self._set_status(tr("术语库里有尚未提交的编辑，请先保存或放弃后再生成建议"))
            return
        if cue_ids is None or self._snapshot is None or self._library_ids != self._selected_ids():
            self._read_snapshot()
        live, _studio = self._live_project()
        if live is None:
            return
        from .translation_terms import policy_of
        entries = self._text_entries(live)
        no_source_terms = bool(self._empty_source_notice) or not getattr(self._snapshot, 'libraries', ())
        has_translation_terms = no_source_terms and self._has_translation_terms(live, entries)
        if not use_ai and (self._snapshot is None or (no_source_terms and not has_translation_terms)):
            self._clear_term_issues(cue_ids)
            if self._empty_source_notice:
                self._set_status(self._local_match_status(tr('没有可匹配的词条（0 词），已跳过本地匹配。')))
            else:
                self._set_status(tr('可直接进行 AI 校对'))
            self._apply_filter()
            return
        if self._snapshot is None:
            from .terminology import GlossarySnapshot
            self._snapshot = GlossarySnapshot()
        self._generation += 1
        generation = self._generation
        self._library_ids = self._selected_ids()
        self._snapshot_digest = self._snapshot.digest
        texts_at_run = {entry.key: entry.text for entry in entries}
        from .translation_review import review_context_versions
        context_versions_at_run = review_context_versions(live, entries)
        versions_at_run = dict(self._cue_versions)
        project_identity = (id(live), str(live.project_id))
        term_policy_at_run = copy.deepcopy(policy_of(live))
        scope = None if cue_ids is None else {cue_id for cue_id in cue_ids if cue_id in texts_at_run}
        if scope is not None and not scope:
            return
        wanted = [entry.key for entry in entries if scope is None or entry.key in scope]
        settings = copy.deepcopy(getattr(legacy, "RUNTIME_SETTINGS", {}) or {})
        self._review_choices = self._active_choices()
        review_snapshot = prefer_spellings(self._snapshot, self._review_choices)
        from ..studio.subtitle_text_targets import review_project
        from ..subtitle_rules.subtitle_translation import translation_revisions
        revisions_at_run = dict(translation_revisions(live))
        view = review_project(_review_copy(live), entries)
        view._proofread_edit_policy = self._effective_edit_policy()
        view._frozen_translation_policy = term_policy_at_run
        worker = _ReviewThread(view, wanted, review_snapshot, settings, bool(use_ai), self,
                               stand_in=self.ai_stand_in if use_ai else None)
        self._worker, self._worker_ai, self._worker_scope_all = worker, bool(use_ai), scope is None
        if use_ai:
            self.ai_review_outcome = ''
            self.ai_progress_bar.setRange(0, 0)
        self._set_busy(True)
        ai_source_note = ''
        if use_ai and self._empty_source_notice:
            ai_source_note = (tr('原文建议仅来自 AI 上下文推测，没有原文词库规则命中。') if has_translation_terms
                              else tr('本轮 AI 建议仅来自上下文推测，没有词库规则命中。'))
        local_progress = (tr('正在匹配译文词库…') if self._empty_source_notice and has_translation_terms
                          else tr("正在按词库匹配（本地）…"))

        def ai_status(message):
            return join_text((message, ai_source_note)) if ai_source_note else message

        self._set_status(ai_status(tr("正在请求 AI 校对…")) if use_ai else local_progress)

        def progress(done, total):
            if generation == self._generation and use_ai and total:
                self.ai_progress_bar.setRange(0, total)
                self.ai_progress_bar.setValue(done)
                self._set_status(ai_status(tr("AI 校对中：第 {done}/{total} 批…（可取消；已有建议和修改会保留）",
                                              done=done, total=total)))
            elif generation == self._generation and total and done < total:
                self._set_status(local_progress)

        def partial(result, chunk):
            if generation != self._generation:
                return
            current, _studio_now = self._live_project()
            if current is None or (id(current), str(current.project_id)) != project_identity:
                return
            if (self._selected_ids() != self._library_ids or self._snapshot is None
                    or self._snapshot.digest != self._snapshot_digest):
                return
            chunk_scope = set(chunk) if scope is None else set(chunk) & scope
            self._show_result(result, current, use_ai, texts_at_run, chunk_scope, versions_at_run,
                              revisions_at_run, context_versions_at_run, ai_source_note=ai_source_note)

        def ready(result):
            if generation != self._generation:
                return
            if result is None:  # a chunked local match: every chunk was shown as it arrived
                self._set_status(self._local_match_status(tr("已按词库匹配 {checked} 条字幕（本地，未使用 AI）", checked=len(wanted))))
                return
            current, _studio_now = self._live_project()
            if current is None or (id(current), str(current.project_id)) != project_identity:
                self._set_status(tr("工程已切换，丢弃了旧的校对结果"))
                return
            edited = generation in getattr(self, '_term_edited_runs', ())
            if edited:
                # The library changed by a term edit while this AI review ran;
                # its proposals stand, except those writing a removed name.
                import dataclasses
                if dataclasses.is_dataclass(result):
                    result = dataclasses.replace(result, hits=tuple(hit for hit in result.hits
                        if not self._writes_gone_name(dict(replacement=hit.replacement))))
            if self._selected_ids() != self._library_ids or self._snapshot is None or (
                    self._snapshot.digest != self._snapshot_digest and not edited):
                self._set_status(tr('词库已变更，保留已有建议，旧结果未写入'))
                return
            if policy_of(current) != term_policy_at_run and any(entry.target.layer == 'translation' for entry in entries):
                self._set_status(tr('术语库已修改，旧校对结果未应用；请重新检查'))
                return
            self._show_result(result, current, use_ai, texts_at_run, scope, versions_at_run, revisions_at_run,
                              context_versions_at_run, ai_source_note=ai_source_note)
            if use_ai:
                state = (result.receipt or {}).get('run_state')
                self.ai_review_outcome = state if state in {'partial', 'failed'} else 'complete'

        def failed(message):
            if generation != self._generation:
                return
            if use_ai:
                self.ai_review_outcome = 'cancelled' if message == "cancelled" else 'failed'
            if message == "cancelled":
                self._set_status(tr("已取消 {what}；已有建议和你的修改都保留", what=tr("AI 校对") if use_ai else tr("匹配")))
            else:
                self._set_status(tr("没有生成建议：{reason}", reason=str(message)[:200]))

        def finished():
            responsive_background(False)
            worker.deleteLater()
            if self._worker is not worker:
                return  # a newer job owns the busy state and queued work
            self._worker = None
            self._worker_ai = False
            self._set_busy(False)
            after, self._after_local_match = getattr(self, '_after_local_match', None), None
            if after is not None:
                after()
            if self._queued is not None:
                (queued_ai, queued_ids), self._queued = self._queued, None
                self._run(queued_ai, queued_ids)

        worker.progress.connect(progress)
        worker.partial.connect(partial)
        worker.ready.connect(ready)
        worker.failed.connect(failed)
        worker.finished.connect(finished)
        responsive_background(True)
        worker.start()

    def _set_busy(self, busy):
        for button in (self.local_button, self.ai_button, self.retry_ai_button):
            button.setEnabled(not busy)
        self.cancel_button.setVisible(busy)
        self.ai_progress_bar.setVisible(busy and self._worker_ai)

    def _clear_term_issues(self, cue_ids=None):
        wanted = None if cue_ids is None else set(cue_ids)
        for row in self._rows:
            if wanted is not None and row['cue_id'] not in wanted:
                continue
            row["issues"] = [issue for issue in row["issues"] if issue["kind"] in LOCAL_KINDS
                             or issue.get('recognition_import') or issue.get('ai_generated')
                             or issue["checked"] or issue.get('application_parts')]

    def _show_result(self, result, project, use_ai, texts_at_run, scope=None, versions_at_run=None, revisions_at_run=None,
                     context_versions_at_run=None, *, ai_source_note=''):
        """Merge term/AI proposals; keep answers, written proposals and local rows.

        Late results never touch a caption that changed after the run began
        (a direct edit, Ctrl+H or Studio): its proposals are dropped.
        ``scope``: the captions this run looked at (None = all)."""
        from ..subtitle_rules.stutter_cleanup import plausible_name_span
        self._receipt = result.receipt
        receipt = result.receipt or {}
        failed_targets = {row.get('cue_id') for row in receipt.get('failed_cues', ())}
        if receipt.get('request_errors') and not receipt.get('successful_cues'):
            failed_targets.update(texts_at_run if scope is None else scope)
        decisions = self._decisions()
        targets = self._text_lookup(project)
        current = {key: entry.text for key, entry in targets.items()}
        from .translation_review import review_context_versions
        current_context = review_context_versions(project, targets.values()) if context_versions_at_run is not None else {}
        fresh = {}
        dropped = 0

        def still_valid(cue_id):
            if context_versions_at_run is not None and current_context.get(cue_id) != context_versions_at_run.get(cue_id):
                return False
            target = targets.get(cue_id)
            if target is not None and target.target.storage == 'translation' and revisions_at_run is not None:
                from ..subtitle_rules.subtitle_translation import translation_revisions
                if translation_revisions(project).get(target.target.cue_id, 0) != revisions_at_run.get(target.target.cue_id, 0):
                    return False
            return (current.get(cue_id) is not None and current.get(cue_id) == texts_at_run.get(cue_id)
                    and (versions_at_run is None or self._cue_versions.get(cue_id, 0) == versions_at_run.get(cue_id, 0)))

        kinds = {"local_confirmed": "term", "local_review": "near", "ai_accepted": "ai", "ai_review": "ai_review",
                 "translation_ai": "ai_review"}
        from .proofread_rules import full_word_pair, normalize_occurrence
        from .terminology import prepared_resolver
        resolver = prepared_resolver(prefer_spellings(self._snapshot, self._active_choices()),
                                script=self._glossary_script()) if self._snapshot is not None else None
        language_resolvers={}
        for hit in result.hits:
            from dataclasses import replace
            hit = replace(hit, cue_id=hit.target_key)
            if (not still_valid(hit.cue_id) or self._by_id.get(hit.cue_id) is None
                    or hit.target is not None and hit.target != targets[hit.cue_id].target
                    or hit.context_snapshot is not None and hit.context_snapshot != targets[hit.cue_id]):
                dropped += 1
                continue
            if hit.source != 'translation_ai':
                target_resolver = resolver
                if targets[hit.cue_id].target.layer == 'translation':
                    from .terminology import TermResolver, GlossarySnapshot, GlossaryLibrary, TermEntry
                    language=targets[hit.cue_id].target.language
                    if hit.cue_id not in language_resolvers:
                        rules = next((s.get('target_error_rules', []) for s in receipt.get('segments', ())
                                      if s.get('cue_id') == hit.cue_id), [])
                        target_snapshot = GlossarySnapshot((GlossaryLibrary('target-rules', '译文错误规则', '',
                            tuple(TermEntry(r['target'], (r['source'],)) for r in rules)),))
                        language_resolvers[hit.cue_id] = TermResolver(target_snapshot)
                    target_resolver=language_resolvers[hit.cue_id]
                hit = normalize_occurrence(hit, current[hit.cue_id], target_resolver)
            if hit is None:
                continue
            from .proposal_safety import weak_proposal_reason
            language = targets[hit.cue_id].target.language.split('-')[0]
            if language in {'zh', ''} and weak_proposal_reason(current[hit.cue_id], hit.span, hit.replacement,
                    evidence=hit.content_evidence_verified, confirmed_alias=hit.source == 'local_confirmed'):
                continue
            kind = kinds.get(hit.source, "near")
            reason = hit.reason or ""
            issue = _issue(kind, hit.span, hit.original, hit.replacement, checked=False, reason=reason, hit=hit,
                           evidence="；".join(v for v in (hit.evidence, hit.missing_evidence) if v))
            issue['content_evidence_verified'] = bool(getattr(hit, 'content_evidence_verified', False))
            issue['_allow_punctuation'] = self._effective_edit_policy()['punctuation']
            # A known whole-word alias remains a glossary correction even
            # when its spelling contains a repeated character.
            from ..subtitle_rules.chinese_script import fold
            libraries = [lib for lib in getattr(self._snapshot, "libraries", ()) if any(
                fold(name).casefold() == fold(hit.replacement).casefold() for name in
                (*[t.canonical for t in lib.terms if t.confirmed], *lib.reference_terms))]
            issue['lexical'] = bool(libraries and not whole_repetition(hit.original,hit.replacement))
            issue['cleanup'] = repetition_cleanup(issue, current[hit.cue_id])
            if hit.source == "local_confirmed":
                libraries = [lib for lib in libraries if any(fold(t.canonical).casefold()==fold(hit.replacement).casefold()
                    and any(fold(a).casefold()==fold(hit.original).casefold() for a in (t.canonical,*t.aliases))
                    for t in lib.terms if t.confirmed)]
            origin = "、".join(lib.name for lib in libraries)
            if hit.source in {"ai_accepted", "ai_review"}:
                origin = tr("AI 建议；目标词收录于：{names}", names=origin) if origin else tr("AI 建议，未收录于当前词库")
            issue["provenance"] = {
                "source": origin or tr("所选词库候选，未核验原音"),
                "library_ids": [lib.id for lib in libraries],
                "rule": {"local_confirmed": "已确认别名", "local_review": "近音或近形检索，未核验原音",
                         "ai_accepted": "AI 上下文建议", "ai_review": "AI 待确认"}.get(hit.source, hit.source)}
            issue["default"] = bool(hit.default_selected)
            issue['ai_generated'] = hit.source in {'ai_accepted','ai_review','translation_ai'}
            fresh.setdefault(hit.cue_id, []).append(issue)
        from ..studio.studio_text_tools import TextOccurrence
        for pending in receipt.get("pending_rows", ()):
            if pending.get('state') == 'speech_review':
                cue_id = pending.get('cue_id')
                if still_valid(cue_id) and cue_id in self._by_id:
                    a,b = pending.get('span', (0,0))
                    text = current[cue_id]
                    if type(a) is int and type(b) is int and 0 <= a < b <= len(text) and text[a:b] == pending.get('surface'):
                        issue = _issue('suspect', (a,b), text[a:b], '',
                            checked=False, reason=str(pending.get('reason') or '需要试听确认'))
                        issue['ai_generated'] = True
                        fresh.setdefault(cue_id, []).append(issue)
                continue
            if pending.get("state") != "missing_alias_or_candidate":
                continue
            cue_id = pending.get("cue_id")
            if not still_valid(cue_id) or self._by_id.get(cue_id) is None:
                continue
            start, end = (pending.get("span") or [0, 0])[:2]
            text = current[cue_id]
            surface = text[int(start):int(end)]
            if len(surface) < 2 or not plausible_name_span(text, int(start), int(end)):
                continue  # 刚刚 / 哦 又是 / spans cutting through 话题 are not names
            options = [option for option in pending.get("canonical_options") or []
                       if option and option != surface and full_word_pair(surface, option)]
            from .proposal_safety import review_change_reason, weak_proposal_reason
            options = [option for option in options if not review_change_reason(
                text, (int(start), int(end)), option, snapshot=self._snapshot) and not weak_proposal_reason(
                text, (int(start), int(end)), option)]
            if pending.get("canonical_options") and not options:
                continue
            if options:
                # 2026-10-10 (user): the candidate is recommended; one click adopts it.
                for number, option in enumerate(options[:3]):
                    hit = TextOccurrence(cue_id, project_cue_start(project, cue_id), surface, option,
                                         (int(start), int(end)), reason="疑似专有名词的词库候选",
                                         confidence=.6, default_selected=len(options) == 1,
                                         source="association", evidence=str(pending.get("reason") or ""))
                    issue = _issue("association", hit.span, surface, option, checked=False,
                                   reason=tr("词库候选") + (tr("（另有 {count} 个候选）", count=len(options) - 1) if len(options) > 1 else ""),
                                   hit=hit, options=options)
                    issue["default"] = len(options) == 1 and number == 0
                    fresh.setdefault(cue_id, []).append(issue)
            else:
                row = self._by_id[cue_id]
                if any(issue["kind"] in {"stutter", "merge"} and issue["span"][0] < int(end)
                       and int(start) < issue["span"][1] + len(issue["original"]) for issue in row["issues"]):
                    continue  # already explained as a repeat, not a name
                if any(a <= int(start) and int(end) <= b for a, b, _name in self._terms.occurrences(text)):
                    # 布克 in 布克棱岩: the libraries list the whole name (2026-10-10).
                    continue
                fresh.setdefault(cue_id, []).append(_issue("suspect", (int(start), int(end)), surface, "",
                                                           checked=False, reason=""))
        for row in self._rows:
            if scope is not None and row["cue_id"] not in scope:
                continue
            if row['cue_id'] in failed_targets:
                continue  # a failed request never clears valid prior proposals
            keep = [issue for issue in row["issues"] if issue["kind"] in LOCAL_KINDS
                    or issue.get('recognition_import') or (not use_ai and issue.get('ai_generated'))
                    or issue["checked"] or issue.get('application_parts')]
            if not still_valid(row["cue_id"]):
                # Changed after the run started: keep what still anchors, add nothing.
                row["issues"] = keep + [issue for issue in row["issues"] if issue not in keep]
                continue
            new, seen = [], {issue_key(row["cue_id"], issue) for issue in keep}
            # A near hit that writes the same sentence as a confirmed one
            # (古龙 → 骨龙 next to 古 → 骨) is the same proposal twice.
            results = {adopt_text(row["base"], [issue]) for issue in keep
                       if not issue["checked"] and issue["replacement"]}
            for issue in sorted(fresh.get(row["cue_id"], ()), key=lambda item: PRIORITY.get(item["kind"], 8)):
                key = issue_key(row["cue_id"], issue)
                if key in seen:
                    continue
                seen.add(key)
                if issue["kind"] != "suspect":
                    result = adopt_text(row["base"], [issue])
                    if result != row["base"] and result in results:
                        continue
                    results.add(result)
                issue["context"] = _context(row["base"], *issue["span"])
                new.append(issue)
            new.sort(key=lambda item: (item["span"][0], PRIORITY.get(item["kind"], 8)))
            row["issues"] = new + keep
            self._apply_decisions(row, decisions)
        if use_ai:
            errors = receipt.get("request_errors") or ()
            ok, fallback = receipt.get("successful_cues", 0), receipt.get("fallback_cues", 0)
            failed = {row.get('cue_id') for row in receipt.get('failed_cues', ())} & set(self._by_id)
            if errors and not failed:
                failed = set(texts_at_run) if scope is None else set(scope)
            previous_failures = set(getattr(self, '_failed_review_targets', ()))
            self._failed_review_targets = ((previous_failures-set(scope)) if scope is not None else set()) | failed
            self.retry_ai_button.setVisible(bool(self._failed_review_targets))
            if errors and not ok:
                status = (tr('AI 校对没有成功（{reason}），本轮没有 AI 建议。', reason="；".join(errors)[:160])
                          if ai_source_note else tr("AI 校对没有成功（{reason}）；下面只有本地匹配和口吃整理的结果",
                                                   reason="；".join(errors)[:160]))
            elif fallback:
                status = tr('AI 校对部分完成：{ok} 段文本已核对 · {fallback} 段可局部重试', ok=ok, fallback=fallback)
            else:
                status = tr("AI 校对完成：{ok} 段文本已核对 · {fallback} 段未完成（保留当前文本）", ok=ok, fallback=fallback)
            if scope is not None and self._hidden_speakers:
                status += tr(" · 隐藏的说话人没有送去校对")
            if ai_source_note and not (errors and not ok):
                status = join_text((status, ai_source_note))
            self._ai_status = status
        elif scope is not None:
            status = tr("已重新匹配改过的 {checked} 条字幕（本地，未使用 AI）", checked=receipt.get("checked_cues", 0))
        else:
            status = tr("已按词库匹配 {checked} 条字幕（本地，未使用 AI）", checked=receipt.get("checked_cues", 0))
        if not use_ai:
            status = self._local_match_status(status)
        if dropped:
            status += tr(" · {count} 条结果因字幕已改动而丢弃", count=dropped)
        flash, self._flash = self._flash, ""
        self._set_status(f"{flash}\n{status}" if flash else status)
        failures=[]
        for failure in receipt.get('failed_cues', ()):
            row=self._by_id.get(failure.get('cue_id'))
            if row is not None:
                failures.append(f"{row['time']} · {row['speaker'][0]} · {row.get('layer_label','')}：{failure.get('reason','')}")
        self.status_label.setToolTip('\n'.join(failures))
        previous_conflicts = getattr(self, '_term_conflicts', ()) if getattr(self, '_term_conflicts_project', None) == id(project) else ()
        retained_conflicts = [item for item in previous_conflicts if scope is not None and item['target_id'] not in scope
            and item['target_id'] in targets and targets[item['target_id']].text == item['current']
            and targets[item['target_id']].source_text == item['source_reference']]
        self._term_conflicts = retained_conflicts + [item for item in receipt.get('terminology_conflicts', ())
            if still_valid(item['target_id']) and targets[item['target_id']].source_text == item['source_reference']]
        self._term_conflicts_project = id(project)
        self.term_conflicts_button.setVisible(bool(self._term_conflicts))
        if self._term_conflicts:
            bind_text(self.term_conflicts_button, '查看术语冲突（{count}）…', count=len(self._term_conflicts))
        self._apply_filter(cue_ids=scope)

    def _show_term_conflicts(self):
        from PySide6.QtWidgets import QDialog, QDialogButtonBox
        from ..design.studio_theme import apply_secondary_surface_theme
        project, _ = self._live_project()
        if project is None or id(project) != getattr(self, '_term_conflicts_project', None): return
        dialog = QDialog(self)
        dialog.setObjectName('translationTerminologyConflicts')
        dialog.setWindowTitle(tr('术语冲突 · 保留用户约定'))
        dialog.resize(860, 520)
        layout = QVBoxLayout(dialog)
        note = QLabel(tr('以下是上次校对的冲突候选，尚未写入。当前译文保留；如需采用其他译名，请先修改词库约定。'))
        note.setWordWrap(True); layout.addWidget(note)
        text = QPlainTextEdit(); text.setReadOnly(True)
        speakers = {speaker.id: speaker.name for speaker in project.speakers}
        lines = []
        for item in getattr(self, '_term_conflicts', ()):
            rules = '; '.join(f"{row['source']} → {row['target']}" for row in item['required'])
            lines.append('\n'.join((f"{_time_label(item['start_ms'])} · {speakers.get(item['speaker_id'], item['speaker_id'])}",
                '对应原文：' + item['source_reference'], '当前译文：' + item['current'],
                'AI候选：' + item['candidate'], '用户术语约定：' + rules)))
        text.setPlainText('\n\n'.join(lines)); layout.addWidget(text, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.Close); buttons.rejected.connect(dialog.close); layout.addWidget(buttons)
        apply_secondary_surface_theme(dialog); dialog.exec(); dialog.deleteLater()

    # audio ------------------------------------------------------------
    def _play(self, cue_id):
        row = self._by_id.get(cue_id)
        play_key = row.get('group_fields',(cue_id,))[0] if row else cue_id
        if self._player.cue_id and getattr(self,'_playing_row_key',self._player.cue_id) == play_key:
            if self._player.state == "paused":
                self._player.resume()
                return
            if self._player.state in {"playing", "loading"}:
                self._player.pause()
                return
        live, _studio = self._live_project()
        if live is None:
            self._set_status(tr("工程已关闭或被替换，无法试听"))
            return
        self._playing_row_key = play_key
        self._player.play(live, row.get('audio_cue_id', row['target'].cue_id) if row and row.get('target') else cue_id)

    def _playing_changed(self, cue_id, state):
        owner = next((r for r in self._rows if r.get('audio_cue_id') == cue_id), None)
        if owner is not None:self._playing_row_key = owner.get('group_fields',(owner['cue_id'],))[0]
        self.list.playing = (getattr(self, '_playing_row_key', cue_id), state) if state else ("", "")
        if state in {"loading", "playing", "paused"}:
            self._audio_status_text = tr({"loading": "正在准备这一句的音频…（可点击暂停）",
                                 "playing": "正在试听当前字幕范围（点击暂停）",
                                 "paused": "试听已暂停（点击继续）"}[state])
            self._set_status(self._audio_status_text)
        elif not state and self.status_label.text() == getattr(self, "_audio_status_text", None):
            self._set_status(tr("试听已结束"))
        self.list.update()

    # misc -------------------------------------------------------------
    def _set_status(self, text):
        bind_text(self.status_label, text or "")

    def _back(self):
        self._player.stop()
        self.list.commit_pending_edit()
        self._leave_review()
        if self._save_timer.isActive() and not self._save_error:
            # Let the result page paint before capturing the debounced write.
            # Its controls remain fenced and visibly show the pending save.
            self._save_timer.stop()
            self._save_again = True
        elif self._save_error:
            self._save_timer.stop()
            self._save_now()
        if self._save_thread is not None or self._save_again:
            self._return_save_pending = True
            self._set_status(tr("正在保存最新修改…"))
            if not hasattr(self, '_back_save_timer'):
                self._back_save_timer = QTimer(self)
                self._back_save_timer.setInterval(25)
                self._back_save_timer.timeout.connect(self._continue_back)
            self._back_save_timer.start()
            self._flush_library_changes()
            self.saving_changed.emit(True, str(self._project_path), '')
            self.back_requested.emit()
            return
        self._continue_back()

    def _continue_back(self):
        if self._save_thread is not None:
            return
        if self._save_timer.isActive() or self._save_again:
            self._save_again = False
            self._save_timer.stop()
            self._save_now()
            if self._save_thread is not None:
                return
        if hasattr(self, '_back_save_timer'):
            self._back_save_timer.stop()
        self.back_button.setEnabled(True)
        returned = getattr(self, '_return_save_pending', False)
        self._return_save_pending = False
        if self._save_error:
            self._set_status(tr("修改尚未保存：{reason}。请重试返回。", reason=self._save_error))
            return
        self._flush_library_changes()
        _live, studio_page = self._live_project()
        if studio_page is not None and self.list.current and hasattr(studio_page, "select_cue"):
            try:
                studio_page.select_cue(self.list.current)
            except Exception:  # noqa: BLE001
                pass
        if not returned:
            self.back_requested.emit()

    def showEvent(self, event):
        self._page_left = False
        responsive_visible(True)
        super().showEvent(event)
        project, studio = self._live_project()
        if project is not None:
            owner = studio if studio is not None else self._standalone
            if owner is not None:
                self._bind_stack(owner.session.undo_stack)
                self._sync_from_project()
        QTimer.singleShot(0, self._resume_checks)

    def hideEvent(self, event):
        self._page_left = True
        responsive_visible(False)
        self._leave_review()
        self._player.stop()
        self.list.commit_pending_edit()
        # Leaving through the header (字幕工作台, 设置…) instead of 返回: the
        # file must be written before the next page reads it, or Studio could
        # load the old text and later save over these edits (2026-10-10).
        if not event.spontaneous() and not getattr(self, '_return_save_pending', False):
            self._flush_save()
        self._flush_library_changes()
        super().hideEvent(event)

    def _leave_review(self):
        """Retire only this page's jobs; late results cannot change Studio."""
        self._generation += 1
        self._queued = None
        self._cancel_worker()
        self._cancel_hidden_checks()
        self._set_busy(False)
        self._bind_stack(None)
        from ..diagnostics.event_log import emit
        emit('proofread.leave', module=__name__, generation=self._generation,
             project_id=getattr(self._project, 'project_id', None), result='callbacks_retired')

    def shutdown(self):
        responsive_visible(False)
        self._leave_review()
        self._generation += 1
        self._stutter_generation = getattr(self, "_stutter_generation", 0) + 1
        self._checks_pending = False
        self._rematch_timer.stop()
        self._queued = None
        if getattr(self, "_local_timer", None) is not None:
            self._local_timer.stop()
        self._player.shutdown()
        for thread in list(getattr(self, "_stutter_threads", ())):
            try:
                thread.requestInterruption()
                thread.wait(5000)
            except RuntimeError:
                pass
        self._flush_save()
        if self._worker is not None and self._worker.isRunning():
            self._worker.token.cancel()
            self._worker.wait(3000)


def project_cue_start(project, cue_id):
    return next((cue.start_ms for cue in project.cues if cue.id == cue_id), 0)
