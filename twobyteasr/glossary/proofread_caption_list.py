"""The caption list of the glossary proofread page and what draws it.

``CaptionReviewList`` paints every caption with its proposals in one widget (only the rows
on screen), with the helpers it needs: proposal groups, change marks, readable colours and
line wrapping. Moved out of ``glossary_proofread`` unchanged on 2026-12-08; that module
still exports every name, so imports from there keep working."""

import json
import os
import re
from collections import OrderedDict
from math import ceil
from difflib import SequenceMatcher
from functools import lru_cache
from pathlib import Path
from PySide6.QtCore import QEvent, QPointF, QRect, QRectF, QSignalBlocker, Qt, QTimer, Signal
from PySide6.QtGui import (QColor, QFont, QFontMetricsF, QPainter, QPen, QPixmap, QPolygonF, QTextBlockFormat, QTextCursor,
                           QTextOption)
from PySide6.QtWidgets import QApplication, QScrollBar, QSizePolicy, QTextEdit, QWidget
import bisect
from ..i18n import current_language, tr
from ..design.typography import MONO_FONT_STACK
from ..design.theme_manager import theme_key
from ..design.themed_icons import paint_cached_icon
from ..design.ui_theme import blend_hex as _blend_hex, theme_definition
from .proofread_policy import issue_enabled
from ..design.ui_theme import contrast_ratio

blend_hex = lru_cache(maxsize=1024)(_blend_hex)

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
    def tint(hue, amount):
        # On mid-tone surfaces (taro), even the strongest text cannot reach
        # 4.5 on a bright wash. Reduce just the tint, keeping the theme ink.
        while amount > 0:
            fill = blend_hex(theme.surface, hue, amount)
            if contrast(theme.text, fill) >= 4.5:
                return fill
            amount -= 0.02
        return theme.surface

    error_fill = tint(theme.danger, 0.32)
    fix_fill = tint(theme.success, 0.30)
    applied_fill = tint(theme.success, 0.20)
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


def actionable(issue, stutter=True, text=''):
    return (issue["kind"] != "suspect" and not issue["stale"]
            and issue_enabled(issue, stutter, text))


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


def distinct_proposals(text, issues, indices):
    """Group equivalent overlapping edits without merging separate occurrences."""
    by_result, representatives = {}, {}
    def rank(index):
        issue = issues[index]
        return (not issue.get('application_parts'), bool(issue.get('reviewed')),
                PRIORITY.get(issue['kind'], 8), -len(issue['original']))
    for index in sorted(indices, key=rank):
        issue = issues[index]
        if not issue['checked'] and not issue.get('stale') and issue['kind'] not in {'suspect', 'merge'}:
            target = rewrite_text(text, [issue], adopted=True)
            if target == text:
                continue
            matches = by_result.setdefault(target, [])
            match = next((other for other in matches if issue['span'] == issues[other]['span']
                          or _overlaps(*issue['span'], *issues[other]['span'])), None)
            if match is not None:
                representatives[match].append(index)
                continue
            matches.append(index)
        representatives[index] = [index]
    return dict(sorted(representatives.items()))


def proposal_kinds(issues, indices):
    return tuple(dict.fromkeys(kind for index in indices for kind in
                               (issues[index]['kind'], *issues[index].get('source_kinds', ()))))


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
                  i.get('source_kinds'),
                  tuple(i.get('application_parts') or ())) for i in row["issues"]))
    cached = row.get("_groups")
    if cached is not None and cached[0] == key:
        return cached[1]
    text = row["base"]
    usable = [index for index, issue in enumerate(row["issues"])
              if actionable(issue, stutter, text)]
    equivalents = distinct_proposals(text, row['issues'], usable)
    usable = list(equivalents)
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
        kinds = proposal_kinds(row['issues'], (part for member in members for part in equivalents[member]))
        result.append(dict(parts=members, kinds=kinds, span=(to_text(start), to_text(end)), name=name_now, formed=name_after,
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


def paint_runs(line, advance):
    """The units of a line as they are painted: adjacent Han characters in one call when the shaped
    run keeps the original advances. Hit testing and selections use the individual units."""
    runs, start = [], 0
    while start < len(line):
        stop = start
        while (stop < len(line) and line[stop]['mark'] is None
               and len(line[stop]['top']) == 1 and '\u4e00' <= line[stop]['top'] <= '\u9fff'):
            stop += 1
        if stop - start > 1:
            text = ''.join(u['top'] for u in line[start:stop])
            run_width = line[stop-1]['x'] + line[stop-1]['w'] - line[start]['x']
            if advance(text) == run_width:
                runs.append(dict(line[start], top=text, w=run_width, top_w=run_width))
            else:
                runs.extend(line[start:stop])
        else:
            runs.append(line[start])
        start = max(stop, start + 1)
    return runs


def _is_translation_row(row):
    return getattr(row.get("target"), "layer", "") == "translation"


class SentenceField(QTextEdit):
    """The sentence being written, over the sentence itself: the same letters, the same lines. It speaks like a
    QLineEdit (``text``, ``setSelection``, ...), but a long sentence takes as many lines as it needs."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._high = 0
        self.composing = False
        self.setProperty("uiZoomOwnSize", True)
        self.setAcceptRichText(False)
        self.setTabChangesFocus(True)
        self.setWordWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.document().setDocumentMargin(0)

    def use_face(self, font, high):
        """These letters, in lines ``high`` pixels apart. The style sheet names them: it would win over setFont."""
        names = ", ".join(f'"{name}"' for name in font.families() or [font.family()])
        wanted = f"font-family: {names}; font-size: {font.pixelSize()}px; font-weight: {int(font.weight())};"
        if self.styleSheet() != wanted:
            self.setStyleSheet(wanted)
        if high != self._high:
            self._high = high
            self._space_lines()

    def _space_lines(self):
        if not self._high:
            return
        blocker = QSignalBlocker(self)
        spaced = QTextBlockFormat()
        spaced.setLineHeight(self._high, QTextBlockFormat.LineHeightTypes.FixedHeight.value)
        self.document().setUndoRedoEnabled(False)
        cursor = QTextCursor(self.document())
        cursor.select(QTextCursor.SelectionType.Document)
        cursor.mergeBlockFormat(spaced)
        self.document().setUndoRedoEnabled(True)
        del blocker

    def height_at(self, width):
        self.document().setTextWidth(width)
        return max(self._high, ceil(self.document().size().height()))

    def text(self):
        return self.toPlainText()

    def setText(self, text):  # noqa: N802 - QLineEdit's name
        blocker = QSignalBlocker(self)
        self.setPlainText(text)
        self._space_lines()
        del blocker
        self.textChanged.emit()

    def selectedText(self):  # noqa: N802 - QLineEdit's name
        return self.textCursor().selectedText()

    def setSelection(self, start, length):  # noqa: N802 - QLineEdit's name
        cursor = self.textCursor()
        cursor.setPosition(start)
        cursor.setPosition(start + length, QTextCursor.MoveMode.KeepAnchor)
        self.setTextCursor(cursor)

    def end(self, _mark=False):
        self.moveCursor(QTextCursor.MoveOperation.End)

    def insertFromMimeData(self, source):  # noqa: N802 - Qt override
        self.insertPlainText(re.sub(r"\s*[\r\n]+\s*", " ", source.text().strip("\r\n")))

    def inputMethodEvent(self, event):  # noqa: N802 - Qt override
        self.composing = bool(event.preeditString())
        super().inputMethodEvent(event)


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
    CHANGE_PX = 13
    CHIP_PX = 11
    # The proposal bubble, its round buttons, its chips and the word buttons beside it.
    BUBBLE = 30
    CIRCLE = 22
    CHIP = 22
    WORD_BUTTON = 26
    MARK_LINE = 2.0     # the line under a marked word
    OPEN_STATUS = True  # an open bubble says 待确认 / 推荐
    ADDED_LABEL = True          # 「新增」 under words that were not there before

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
    term_flag_requested = Signal(str, int, object)  # cue_id, a proposal index, global QPoint (2026-12-10)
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
        # 2026-12-10: library names worth a second look (name -> reasons); their proposals carry 可疑词条.
        self.suspicious_terms = {}
        # Search: needle, replacement preview (None = not replacing) and
        # excluded hits {(cue_id, start)}, rows whose text is locked {cue_id}.
        self.find = dict(needle="", replace=None, excluded=frozenset(), locked=frozenset())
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
        self._bubble_cache = OrderedDict()
        self._bubble_pixels = 0
        self._height_cache = {}
        self._zoom = None
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.bar = QScrollBar(Qt.Orientation.Vertical, self)
        self.bar.valueChanged.connect(self._scrolled)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setMinimumHeight(120)
        self.editor = SentenceField(self)
        self.editor.setObjectName("proofreadInlineEditor")
        self.editor.hide()
        self.editor.textChanged.connect(self._place_editor)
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
        self.change_font = _heavy(QFont(base)); self.change_font.setPixelSize(z(self.CHANGE_PX))
        self.chip_font = _heavy(QFont(base)); self.chip_font.setPixelSize(z(self.CHIP_PX))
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
        self.bar.setValue(round(top + fraction * span))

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
            # Both the match list and its surrounding passage use these slots.
            # They contain no row data. Reuse them until the row count changes,
            # avoiding thousands of short-lived tuples per tab switch.
            size = len(self.rows)
            if len(getattr(self, '_single_slots', ())) != size:
                self._single_slots = [(index, None) for index in range(size)]
            return [self._single_slots[index] for index in visible], gaps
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

    def _marks(self, row, groups=None, visible_issues=None):
        """Inline marks: search hits, changes made here, then proposals by
        priority — one mark per real change of a proposal."""
        text = row["base"]
        marks = []
        replace = self.find.get("replace")
        excluded = self.find.get("excluded") or ()
        for start, end in self._hits(row):
            out = (row["cue_id"], start) in excluded or row["cue_id"] in (self.find.get("locked") or ())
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
        if visible_issues is None:
            visible_issues = self._visible_issues(row)
        ranked = sorted(visible_issues, key=lambda pair: (PRIORITY.get(pair[1]["kind"], 8), pair[0]))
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
                bool(has_hit and row["cue_id"] in (self.find.get("locked") or ())),
                tuple(sorted(str(index) for cue, index in self.expanded if cue == row["cue_id"])),
                row.get('group_first', True), row.get('group_last', True), row.get('translation_missing', False),
                self.paired, row["cue_id"] in getattr(self, "held_ids", ()),
                tuple((i["kind"], i["span"], i["checked"], i["stale"], i["reviewed"], i["replacement"],
                       i.get("default"), i.get("proposal_id"), i.get("original"), i.get("cleanup"),
                       i.get("lexical"), i.get("_allow_punctuation"), i.get("content_evidence_verified"),
                       tuple(i.get("application_parts") or ())) for i in row["issues"]))

    def _row_layout(self, row):
        width = self._row_width(row)
        key = self._row_key(row, width)
        cached = self._layout_cache.get(row["cue_id"])
        if cached is not None and cached[0] == key:
            return cached[1]
        groups = self.groups(row)
        visible_issues = self._visible_issues(row)
        units = line_units(row["base"], self._marks(row, groups, visible_issues))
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
        for index, issue in visible_issues:
            if issue["kind"] == "suspect" and not issue["stale"]:
                entries.append(("suspect", index))
        if row.get('translation_missing') and not self.paired:
            entries.append(('missing', None))
        # Wrap at character boundaries as before. Paint adjacent Han characters
        # in one call when the shaped run preserves the original advances.
        # Hit testing and selections continue to use the individual boxes.
        paint_lines = [paint_runs(line, self._layout_advances[0]) for line in lines]
        layout = dict(lines=lines, paint_lines=paint_lines, heights=heights, edit_newline=edit_newline,
                      last_end=last_end, entries=entries)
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
            # 2026-12-10: a wrong library term is dealt with right here (delete / 停用 / one alias).
            lines.append(dict(text=tr("词条「{name}」有问题？删除或停用…", name=group["name"]), index=None, term=True))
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
                # Never shape an unseen row merely to compare against a missing
                # estimate. The viewport checks its exact key before painting.
                known = cached is not None and (changed_ids is not None and row['cue_id'] not in changed_ids
                    or cached[0] == (self._metrics_key, self._row_key(row, width)))
                height = max(height, cached[1] if known else estimate)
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
        if self.isVisible():
            from ..playback.playback_gc_budget import note_gui_interaction
            note_gui_interaction()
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
        if watched is self.editor:
            if event.type() == QEvent.Type.KeyPress and event.key() == Qt.Key.Key_Escape:
                self.cancel_edit()
                return True
            if event.type() == QEvent.Type.KeyPress and event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                # Consumed here: Enter only commits, it never starts a new line
                # and never reaches the list, whose own Return means "edit this row".
                if not self.editor.composing:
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
        tip = self._tip_for(target)
        if self.toolTip() != tip:
            self.setToolTip(tip)

    def _tip_for(self, target):
        """What the thing under the pointer is, or does when it is pressed."""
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
            tip = (tr('这条字幕或它的轨道已锁定，请先解锁') if row["cue_id"] in (self.find.get("locked") or ()) else
                   tr("已排除：这一处不替换；点一下恢复") if excluded else tr("会被替换；点一下排除这一处"))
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
        elif target and target[0] == "term_flag" and row is not None and 0 <= target[2] < len(row["issues"]):
            group = group_of(row, target[2], self.terms, self.stutter) or {}
            issues = [row["issues"][i] for i in group.get("parts", (target[2],))]
            name = self._flag_name(group, issues)
            tip = (tr("可疑：{reasons}", reasons=self.suspicious_terms[name]) + "\n" if name else "") + \
                tr("点一下：从词库删除、停用这个词条，或只删这个别名（都可撤销）")
        elif target and target[0] == "reveal":
            tip = tr("重新显示这些说话人的字幕")
        if row is not None and row.get('layer_label'):
            tip += '\n' + row['layer_label'] + ' · ' + row.get('track_label', '')
            if row.get('source_text'):
                tip += '\n' + tr('对应原文：{text}', text=row['source_text'])
        return tip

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
            elif action == "term_flag" and isinstance(index, int):
                self.term_flag_requested.emit(cue_id, index, event.globalPosition().toPoint())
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
                painter.fillRect(rect, QColor(blend_hex(theme.surface, theme.text, 0.035) if slot == self._hover
                                        else blend_hex(theme.surface, theme.warning, 0.03)))
            if not current and slot and not band and not (self.current in keys_of(slot - 1)):
                painter.fillRect(QRectF(0, top, right, 1), QColor(blend_hex(theme.surface, theme.text, 0.075)))
            y = top + self.PAD
            line_h = self.LINE
            # meta: select box · number · time, then play · speaker (2026-11-13)
            x = z(14)
            box = self._box(painter, x, QRectF(x, y, self.META_W, line_h),
                    "adopted" if not keys.isdisjoint(self.selected_rows) else "open", theme)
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
        for line, runs, line_height in zip(layout["lines"], layout["paint_lines"], layout["heights"]):
            boxes = []
            for unit in runs:
                self._paint_unit(painter, unit, x0 + unit["x"], line_y, theme, colors, row)
            for unit in line:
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
                pen.setWidthF(max(1.5, self.MARK_LINE * (self._zoom or 1)) if strong or asked else 1.2)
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
        if not old and not self.ADDED_LABEL:
            self._hit_boxes.append((top_box, "mark", row["cue_id"], mark["ref"] if mark.get("ref") is not None else -1))
            return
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
        if style == "find" or not excluded and not unit["below"]:
            return  # plain search, or a sentence away from the one being read: the text stays selectable like any other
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
        chip_h = z(self.CHIP)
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
        high = z(self.WORD_BUTTON)
        box = QRectF(x, rect.top() + (rect.height() - high) / 2, width, high)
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
        """Cache only the static bubble, keeping row tint and hit tests live."""
        dpr = self.devicePixelRatioF()
        width, height = ceil(rect.width() * dpr), ceil(rect.height() * dpr)
        if width <= 0 or height <= 0 or width * height > 512 * 1024:
            return self._paint_bubble(painter, row, group, rect, theme, colors)
        parts = tuple(group["parts"])
        first = parts[0]
        issues = [row["issues"][index] for index in parts]
        opened = self._expansion_key(row, first) in self.expanded or (row["cue_id"], first) in self.expanded
        key = (theme.key, current_language(), self._metrics_key, dpr, rect.width(), rect.height(),
               parts, group["state"], group["reviewed"], group["pending"], group["recommended"],
               group["options"], group["before"], group["after"], tuple(group["span"]), opened,
               bool(self._flag_name(group, issues)),
               tuple((i["kind"], i["original"], i["replacement"], i["checked"]) for i in issues))
        entry = self._bubble_cache.get(key)
        if entry is None:
            image = QPixmap(width, height)
            image.setDevicePixelRatio(dpr)
            image.fill(Qt.GlobalColor.transparent)
            boxes, self._hit_boxes = self._hit_boxes, []
            try:
                with QPainter(image) as layer:
                    layer.setRenderHint(QPainter.RenderHint.Antialiasing)
                    self._paint_bubble(layer, row, group, QRectF(0, 0, rect.width(), rect.height()), theme, colors)
                hits = [(box, action, index) for box, action, _, index in self._hit_boxes]
            finally:
                self._hit_boxes = boxes
            self._bubble_cache[key] = (image, hits)
            self._bubble_pixels += width * height
            while self._bubble_pixels > 4 * 1024 * 1024 or len(self._bubble_cache) > 64:
                old = self._bubble_cache.popitem(last=False)[1][0]
                self._bubble_pixels -= old.width() * old.height()
        else:
            self._bubble_cache.move_to_end(key)
            image, hits = entry
        painter.drawPixmap(rect.topLeft(), image)
        self._hit_boxes.extend((box.translated(rect.topLeft()), action, row["cue_id"], index)
                               for box, action, index in hits)

    def _bubble_sums(self, row, group, theme, colors):
        """What a proposal bubble says and how wide its parts are; ``natural`` is the room it needs in full."""
        z = lambda value: max(1, round(value * (self._zoom or 1)))
        issues = [row["issues"][index] for index in group["parts"]]
        first = group["parts"][0]
        kinds = group['kinds']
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
        elif not self.OPEN_STATUS:
            status, tone = "", theme.text_muted
        elif group["pending"]:
            status, tone = "● " + tr("待确认"), legible(theme.warning, theme.surface, theme)
        elif group["recommended"]:
            status, tone = tr("推荐"), theme.accent_text
        else:
            status, tone = "", theme.text_muted
        circle = z(self.CIRCLE)
        metrics = self.change_metrics
        chip_w = self.chip_metrics.horizontalAdvance(label) + z(18)
        status_w = self.label_metrics.horizontalAdvance(status) + z(8) if status else 0
        can_check = not group["options"]
        can_ignore = not adopted and not reviewed
        buttons_w = (circle + z(5)) * (int(can_check) + int(can_ignore))
        opened = self._expansion_key(row, first) in self.expanded or (row["cue_id"], first) in self.expanded
        detail = tr("收起") if opened else tr("详情")
        detail_w = self.label_metrics.horizontalAdvance(detail) + z(18)
        # 2026-12-10: 可疑词条 beside the bubble when the term it writes may pollute the library.
        flag = tr("可疑词条") if self._flag_name(group, issues) and not adopted else ""
        flag_w = self.label_metrics.horizontalAdvance(flag) + z(16) if flag else 0
        flag_room = flag_w + z(6) if flag else 0
        prefix, texts = "", []
        if group["options"]:
            a, b = group["span"]
            stem = group["before"][a:b] if group["before"][a:b] else issues[0]["original"]
            prefix = f"{stem} →"
            texts = [(row['base'][a:issue['span'][0]] + issue['replacement']
                      + row['base'][issue['span'][1]:b]) or tr('删去') for issue in issues]
            if len(set(texts)) != len(texts):
                texts = [f'{number}. {option}' for number, option in enumerate(texts, 1)]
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
        natural = fixed + main_w + z(6) + flag_room + detail_w
        return dict(issues=issues, first=first, kinds=kinds, label=label, reviewed=reviewed, adopted=adopted,
                    status=status, tone=tone, chip_w=chip_w, status_w=status_w, can_check=can_check,
                    can_ignore=can_ignore, opened=opened, detail=detail, detail_w=detail_w, flag=flag, flag_w=flag_w,
                    flag_room=flag_room, prefix=prefix, texts=texts, text=text, main_w=main_w, fixed=fixed,
                    natural=natural)

    def _paint_bubble(self, painter, row, group, rect, theme, colors):
        """One rounded bubble per decision (2026-11-13, user: design B's
        bubbles in design A): source chip, the real change, its state, ✓
        adopt (again to undo) and ✕ ignore, with 详情 beside the bubble.
        Reasons stay under 详情 (2026-10-10, user)."""
        z = lambda value: max(1, round(value * (self._zoom or 1)))
        sums = self._bubble_sums(row, group, theme, colors)
        (issues, first, kinds, label, reviewed, adopted, status, tone, chip_w, status_w, can_check, can_ignore, opened,
         detail, detail_w, flag, flag_w, flag_room, prefix, texts, text, main_w, fixed) = (sums[key] for key in (
             "issues", "first", "kinds", "label", "reviewed", "adopted", "status", "tone", "chip_w", "status_w",
             "can_check", "can_ignore", "opened", "detail", "detail_w", "flag", "flag_w", "flag_room", "prefix",
             "texts", "text", "main_w", "fixed"))
        success = getattr(theme, "success", theme.accent)
        # The draft (B): a warm sand bubble with a clear edge, 30 px tall,
        # 22 px circles, Heavy text — noticeable at first glance.
        if adopted:
            fill = blend_hex(theme.surface, success, 0.16)
        elif group["pending"] and not reviewed:
            fill = blend_hex(theme.surface, theme.warning, 0.16)
        else:
            fill = blend_hex(theme.surface, theme.accent, 0.15)
        bubble_h = z(self.BUBBLE)
        top = rect.top() + (rect.height() - bubble_h) / 2
        circle = z(self.CIRCLE)
        metrics = self.change_metrics
        room = rect.width() - detail_w - z(6) - fixed - flag_room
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
        bubble = QRectF(rect.left(), top, min(fixed + main_w, rect.width() - detail_w - z(6) - flag_room), bubble_h)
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
            # Only the main column is available for alternatives. The fixed
            # portion also includes the status and actions to their right.
            end = x + main_w
            width = min(main_w, metrics.horizontalAdvance(prefix) + z(8))
            painter.drawText(QRectF(x, top, width, bubble_h), int(Qt.AlignmentFlag.AlignVCenter),
                             metrics.elidedText(prefix, Qt.TextElideMode.ElideRight, width))
            x += width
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
            x = end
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
        after = bubble.right() + z(6)
        if flag:
            pill = QRectF(after, cy - z(self.CHIP + 2) / 2, flag_w, z(self.CHIP + 2))
            warn_fill = blend_hex(theme.surface, theme.warning, 0.24)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(warn_fill))
            painter.drawRoundedRect(pill, pill.height() / 2, pill.height() / 2)
            painter.setFont(self.label_font)
            painter.setPen(QColor(legible(theme.warning, warn_fill, theme, 4.5)))
            painter.drawText(pill, int(Qt.AlignmentFlag.AlignCenter), flag)
            self._hit_boxes.append((pill, "term_flag", row["cue_id"], first))
            after = pill.right() + z(6)
        if compact:
            box = QRectF(after, cy - circle / 2, circle, circle)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(blend_hex(theme.surface, theme.accent, 0.14) if opened
                                    else blend_hex(theme.surface, theme.text, 0.06)))
            painter.drawEllipse(box)
            painter.setFont(self.label_font)
            painter.setPen(QColor(theme.accent_text if opened else theme.text_secondary))
            painter.drawText(box, int(Qt.AlignmentFlag.AlignCenter), "⋯")
            self._hit_boxes.append((box.adjusted(-z(3), -z(3), z(3), z(3)), "detail", row["cue_id"], first))
        else:
            self._text_button(painter, after, rect, detail, "detail", row, first, theme)

    def _flag_name(self, group, issues):
        """The library term behind a group that is marked suspicious, else ''."""
        flagged = self.suspicious_terms
        if not flagged:
            return ""
        for name in (group.get("name"), group.get("formed"), *(issue.get("replacement") for issue in issues)):
            if name and name in flagged:
                return name
        return ""

    def _draw_detail(self, painter, row, group, line, rect, theme):
        z = lambda value: max(1, round(value * (self._zoom or 1)))
        x = rect.left() + z(16)
        width = rect.right() - x
        painter.setFont(self.small)
        if line.get("manual"):
            self._text_button(painter, x - z(7), rect, line["text"], "manual", row, group["parts"][0], theme, accent=True)
            return
        if line.get("term"):
            self._text_button(painter, x - z(7), rect, line["text"], "term_flag", row, group["parts"][0], theme)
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


def _heavy(font):
    """The bundled 思源黑体 Heavy face (2026-11-13, user: emphasis must be
    really heavy, not Medium made bold)."""
    from ..design.typography import TITLE_FONT_FAMILIES
    font.setFamilies(list(TITLE_FONT_FAMILIES))
    font.setWeight(QFont.Weight.Black)
    return font
