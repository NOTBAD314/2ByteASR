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
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

from PySide6.QtCore import QEvent, QObject, Qt, QThread, QTimer, Signal
from PySide6.QtGui import QFont, QUndoStack
from PySide6.QtWidgets import (QApplication, QFrame, QGridLayout, QHBoxLayout, QLabel, QListWidgetItem,
                               QPlainTextEdit, QPushButton, QScrollArea, QSizePolicy, QVBoxLayout, QWidget)


from ..i18n import bind_text, join_text, tr
from ..studio.studio_find_replace import PreviewBinding
from ..app.lazy_pages import existing_page
from .proofread_policy import pending_issue, proposal_changes, repetition_cleanup, whole_repetition
from .proofread_actions import PageActions
from .proofread_blocks import moves_of
from .proofread_caption_list import (CaptionReviewList, KIND_LABELS, PRIORITY, TermIndex, _heavy,
                                     _is_translation_row, _theme, actionable, change_summary, contrast,
                                     distinct_proposals, find_spans, group_of, issue_groups, legible, line_units,
                                     mark_colors, proposal_kinds, rewrite_text, suggestion_marks, text_changes,
                                     wrap_units)  # noqa: F401 - also what other modules import from here

# 2026-10-10: no imports inside paint/scroll paths. PySide's import hook
# re-reads the importing module's source for every executed import
# statement; next to a busy review thread each file access waits for the
# interpreter lock, and a scroll could stall for over a second.


class _TextReviewBinding(PreviewBinding):
    @staticmethod
    def _digest_fields(payload):
        # Match the review payload without deep-copying any word evidence.
        from ..studio.studio_find_replace import _dataclass_json
        def media(value):
            fields = dict(value) if isinstance(value, dict) else _dataclass_json(value)
            fields.pop('duration_ms', None)
            return fields
        return dict(payload, media=media(payload['media']),
                    media_pool=[media(item) for item in payload.get('media_pool', ())])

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
# 2026-12-10: what a term deletion / 停用 did, with the proposals it took away at once.
DELETED_MESSAGE = "已从词库删除 {count} 个词条（{names}），相关建议去掉了 {removed} 条；可点「撤销修改」恢复。"
DISABLED_MESSAGE = "已停用 {count} 个词条（{names}）：留在词库里，不再用来纠错；相关建议去掉了 {removed} 条，可点「撤销修改」恢复。"
ENABLED_MESSAGE = "已重新启用 {count} 个词条（{names}），正在重新匹配全片。"
UNDONE_MESSAGE = "已撤销上一次词库修改，正在重新匹配全片。"


def _short_names(names, limit=4):
    names = list(names)
    return "、".join(names[:limit]) + ("…" if len(names) > limit else "")
_SPLIT_ITEMS = re.compile(r"[\n、，,；;]+")
_SPLIT_ALIAS = re.compile(r"\s*(?:→|->|=>|=)\s*")
_REPEAT_HINT = re.compile(r"([一-鿿]{1,4})[ ，,、]?\1")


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


def _reading_stamp(legacy, ids, script, texts):
    """What a reading of the libraries depends on; None when it cannot be told from the files."""
    if getattr(legacy, 'load_learned_term_payload', None) is not getattr(legacy, '_FILE_PAYLOAD_LOADER', object()):
        return None                                        # a replaced loader is not keyed by the file
    files = []
    for path in (legacy.LEARNED_TERMS_PATH, legacy.GAME_PROFILES_PATH):
        try:
            state = os.stat(path)
            files.append((state.st_mtime_ns, state.st_size))
        except OSError:
            files.append(None)
    return tuple(ids), script, tuple(files), hash(tuple(texts))


def _library_names(snapshot):
    """Which libraries list a name, and which confirm a spelling of it:
    ``{name: [library]}``, ``{(name, spelling): [library]}``, names folded (简/繁, case).

    Every proposal used to walk every term of every library for this: 3 s of frozen window per
    batch of results on 11,600 terms (2026-12-07)."""
    from ..subtitle_rules.chinese_script import fold
    names, spellings = {}, {}

    def note(table, key, library):
        rows = table.setdefault(key, [])
        if not rows or rows[-1] is not library:
            rows.append(library)

    for library in getattr(snapshot, 'libraries', ()):
        for term in library.terms:
            if term.confirmed:
                name = fold(term.canonical).casefold()
                note(names, name, library)
                for spelling in (term.canonical, *term.aliases):
                    note(spellings, (name, fold(spelling).casefold()), library)
        for name in library.reference_terms:
            note(names, fold(name).casefold(), library)
    return names, spellings


def _read_libraries(legacy, ids, script, texts):
    """Everything the page shows about the chosen libraries. Touches no widget: opening the page
    runs it on a thread (``_LibraryReader``)."""
    from .terminology import snapshot_glossaries
    from .term_editing import library_terms
    from ..subtitle_rules.chinese_script import convert_text
    legacy.load_learned_term_payload(strict=True)
    snapshot = snapshot_glossaries(legacy, ids)
    aliases = {}
    for library in snapshot.libraries:
        for term in library.terms:
            if not term.confirmed or not term.aliases:
                continue
            name = convert_text(term.canonical, script) if script else term.canonical
            aliases.setdefault(name.casefold(), set()).update(
                (convert_text(alias, script) if script else alias).casefold() for alias in term.aliases if alias)
    # Whole names (confirmed spellings and the libraries' skill, spirit,
    # character lists) keep one name together in the proposals.
    return dict(snapshot=snapshot, terms=TermIndex.from_snapshot(snapshot, legacy, script=script), aliases=aliases,
                conflicts=spelling_conflicts(snapshot, texts, script=script), records=library_terms(snapshot),
                summary=snapshot.summary(), names=_library_names(snapshot))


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


NAME_OPENERS = "可如光"  # ordinary words that also open names: 可莉, 如懿, 光启


def _name_around(text, a, b):
    """``text[a:b]`` with the characters around it that can belong to the same unknown name.

    Word segmentation knows no word in 看芙宁那来, only single characters, so 那 alone would
    stand for 芙宁那 and change 那边 as well. The span takes the single characters and proper
    names on both sides, up to a particle, pronoun, number or common verb."""
    from .glossary_learning import MAX_TERM_LENGTH, _proper_word, _stop_char
    from ..subtitle_rules.stutter_cleanup import HANZI, _tokens, word_tag
    tokens = _tokens(text)
    if any(y - x > 1 for _word, x, y in tokens if x < b and a < y) or not HANZI.search(text[a:b]):
        return a, b
    ending, starting = {y: (word, x) for word, x, y in tokens}, {x: (word, y) for word, x, y in tokens}

    def belongs(word):
        tag = word_tag(word)
        return _proper_word(word, tag) if len(word) > 1 else bool(HANZI.fullmatch(word)) and not _stop_char(word, tag)
    while b - a < MAX_TERM_LENGTH and a in ending and belongs(ending[a][0]):
        a = ending[a][1]
    while b - a < MAX_TERM_LENGTH and b in starting and belongs(starting[b][0]):
        b = starting[b][1]
    if b - a == 1:
        if a in ending and ending[a][0] in NAME_OPENERS:
            a -= 1
        elif b in starting and starting[b][0] in NAME_OPENERS:
            b += 1
    return a, b


def single_replacement(before, after):
    """(old, new) when ``after`` changes exactly one contiguous span, else None.

    The pair is replaced in the whole project and remembered for later recognition, so it is
    a whole word or name. A single character is in too many other words: None."""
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
    from ..subtitle_rules.pronouns import is_pronoun_swap
    if not is_pronoun_swap(before[a:b], after[c:d]):
        wa, wb = _name_around(before, a, b)
        c, d, a, b = c - (a - wa), d + (wb - b), wa, wb  # the text around the change is the same on both sides
    old, new = before[a:b].strip(), after[c:d].strip()
    if len(old) < 2 or not new or len(old) > 16 or len(new) > 24:
        return None
    if changes[0][0] == "delete" and re.fullmatch(r"[一-鿿 ]+", old):
        return None  # removing a repeat (这这次 → 这次) is not a spelling to remember
    return old, new


# --------------------------------------------------------------------------
# Audio of one caption
# --------------------------------------------------------------------------

from ..playback.cue_player import CuePlayer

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


def replace_spans(text, spans, new):
    """``text`` with each [start, end) replaced by ``new`` exactly as typed;
    right to left, so earlier positions never shift."""
    for start, end in sorted(spans, reverse=True):
        text = text[:start] + new + text[end:]
    return text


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
    ai_slice = Signal(object, object, object)
    failed = Signal(str)
    progress = Signal(int, int)
    partial = Signal(object, object)  # result, cue ids of one local chunk
    sentences_ready = Signal(object, object)  # {caption: remarks about the whole sentence}, what went wrong

    # 2026-11-22 (user, 1 h stream: suggestions appeared 3 → 34 → 55 over two
    # minutes): a whole-transcript local match now reports per chunk, from
    # the top, so the first rows fill in while the rest is matched.
    LOCAL_CHUNK = 160
    AI_DISPLAY_CHUNK = 48

    def __init__(self, project, cue_ids, snapshot, settings, use_ai, parent, stand_in=None):
        super().__init__(parent)
        from ..recognition.service import CancellationToken
        self.token = CancellationToken() if use_ai else _polite_token()
        self.inputs = (project, cue_ids, snapshot, settings)
        self.use_ai = use_ai
        self.stand_in = stand_in
        self.lines = ()         # proofread_moves.request_lines: asked about along with the corrections
        self.sentence_only = False
        self.sentences_started = 0
        self.user_cancelled = False
        self.chunked = False
        self._stage_recorded = False

    def finish_ai_stage(self, outcome, **counts):
        """Only the GUI knows whether a queued AI answer was actually delivered."""
        if not self.use_ai or self.stand_in is not None or self._stage_recorded:
            return
        from ..storage.project_stage_history import record_stage
        self._stage_recorded = True
        record_stage(self.inputs[0].project_id, "proofread", outcome, **counts)

    def _deliver(self, result):
        """Bound GUI merge work independently of the provider's batch size.

        The service has already validated the whole answer. One slice at a
        time can be in flight. The next starts after the GUI returns to its
        event loop. Cancellation also breaks the wait during window shutdown.
        """
        from threading import Event
        from .studio_glossary_service import GlossaryReviewPreview
        ids = self.inputs[1]
        size = self.AI_DISPLAY_CHUNK
        if not self.use_ai or len(ids) <= size or result is None:
            self.ready.emit(result)
            return
        hits = {}
        for hit in result.hits:
            hits.setdefault(hit.target_key, []).append(hit)
        for start in range(0, len(ids), size):
            self.token.raise_if_cancelled()
            chunk = ids[start:start + size]
            part = GlossaryReviewPreview(tuple(hit for key in chunk for hit in hits.get(key, ())), result.receipt)
            done = Event()
            self.ai_slice.emit(part, (set(chunk), start + len(chunk)), done)
            while not done.wait(.05):
                self.token.raise_if_cancelled()

    def run(self):
        try:
            if self.stand_in is not None:  # the tutorial's offline stand-in for the AI request
                result = self.stand_in(*self.inputs, cancel_token=self.token)
                self.token.raise_if_cancelled()
                self._deliver(result)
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
            from concurrent.futures import ThreadPoolExecutor
            from .proofread_moves import ask
            def check_sentences():
                from .sentence_review_checkpoint import SentenceRun
                from .proofread_moves import SentenceFailures
                path = getattr(project, '_review_project_path', '')
                progress = SentenceRun(project, path, self.lines)

                def starting(stop):
                    progress.start(stop)
                    if progress.error:
                        raise OSError('无法记录本批状态，整句建议尚未发送。')
                    self.sentences_started = progress.positions[progress.lines[stop-1][0]] + 1

                def received(found, report):
                    progress.settle(report)
                    self.sentences_ready.emit(found, report)

                try:
                    if progress.blocked:
                        held = SentenceFailures()
                        held.uncertain.update(progress.blocked)
                        held.append("其他任务仍在检查或上次受理状态不明，未重复发送。")
                        self.sentences_ready.emit({}, held)
                    if progress.lines:
                        ask(progress.lines, settings, self.token, project_id=project.project_id,
                            project_path=path, on_start=starting, on_batch=received)
                finally:
                    progress.finish()
                    self.sentence_checkpoint_error = progress.error

            if self.sentence_only:
                check_sentences()
                return
            with ThreadPoolExecutor(1, thread_name_prefix='proofread-sentences') as beside:
                asked = beside.submit(check_sentences) if self.use_ai and self.lines else None
                try:
                    result = preview_glossary_correction(*self.inputs, cancel_token=self.token, use_ai=self.use_ai,
                                                         interactive=True,
                                                         progress=lambda done, total: self.progress.emit(done, total))
                finally:
                    if asked is not None and not self.token.is_cancelled:
                        try:
                            asked.result()
                        except Exception as error:      # noqa: BLE001 - the corrections stand without them
                            self.token.raise_if_cancelled()
                            self.sentences_ready.emit({}, [str(error)])
                self.token.raise_if_cancelled()
            if not self.use_ai:
                state = result.receipt.get("run_state")
                outcome = state if state in {"partial", "failed"} else ("suggestion" if result.hits else "unchanged")
                record_stage(getattr(project, "project_id", ""), "proofread", outcome,
                             suggested=len(result.hits), checked=len(cue_ids))
            self._deliver(result)
        except Exception as exc:
            if not self.use_ai and self.stand_in is None:
                from ..storage.project_stage_history import record_stage
                record_stage(getattr(self.inputs[0], "project_id", ""), "proofread",
                             "cancelled" if self.token.is_cancelled else "failed")
            self.failed.emit("cancelled" if self.token.is_cancelled else str(exc))


class _LibraryReader(QThread):
    """Reads the chosen libraries while the page opens (2026-12-07): 0.4 s for 11,600 terms that
    the window used to spend frozen, twice."""
    done = Signal(object, object)                           # the stamp it read for; the reading or the error

    def __init__(self, legacy, ids, script, texts, stamp, parent):
        super().__init__(parent)
        self.inputs, self.stamp = (legacy, ids, script, texts), stamp

    def run(self):
        try:
            reading = _read_libraries(*self.inputs)
        except (OSError, ValueError) as exc:
            reading = exc
        self.done.emit(self.stamp, reading)


_RESPONSIVE = {"count": 0, "visible": True}

# 2026-12-07: a local check is pure Python and shares the interpreter lock with the window.
# Next to it every Qt call of a repaint waits for the lock, so one scrolled frame took 93 ms
# (11,600 terms) however short the switch interval. While the user scrolls, types, clicks or
# drags, the check waits between two captions; it goes on 0.25 s after the last input.
# 2026-12-08: the same holds for the window's own work. Freezing 12,000 small records, as a
# save does, took 1,478 ms next to a check and 56 ms alone (the user's report: 5.6 s). A timer
# of the window's thread notes the time every 15 ms while a check runs; when it falls 60 ms
# behind, the window is busy and the check waits (5 s at most, in case that thread waits for it).
_USER_INPUT = {"until": 0.0, "token": None, "beat": None, "timer": None}


def _user_input(_watched, event):
    if event.type() != QEvent.Type.MouseMove or event.buttons():
        if _RESPONSIVE["count"]:
            _USER_INPUT["until"] = time.monotonic() + 0.25
        if _RESPONSIVE["visible"]:
            from ..playback.playback_gc_budget import note_gui_interaction
            note_gui_interaction()
    return False


def _beat():
    _USER_INPUT["beat"] = time.monotonic()


def _step_aside(stopped):
    """Where a check waits for the window: after the user's input and while its thread is busy."""
    while not stopped():
        now = time.monotonic()
        beat = _USER_INPUT["beat"]
        if now >= _USER_INPUT["until"] and (beat is None or not 0.06 < now - beat < 5.0):
            return
        time.sleep(0.01)


def _polite_token():
    """A cancellation token whose check is also where a local check steps aside for the window."""
    if _USER_INPUT["token"] is None:
        from ..recognition.service import CancellationToken

        class PoliteToken(CancellationToken):
            def raise_if_cancelled(self):
                check = super().raise_if_cancelled
                check()
                _step_aside(check)

        _USER_INPUT["token"] = PoliteToken
    return _USER_INPUT["token"]()


def _window_first(handler):
    """A handler of results on the window's thread: the checks wait while it runs.

    2026-12-08: with a check still running next to it, showing one batch of results froze
    the window for 0.3-0.9 s (11,600 terms) - the same work takes a few ms alone."""
    def run(*args, **kwargs):
        if _RESPONSIVE["visible"]:
            from ..playback.playback_gc_budget import note_gui_interaction
            note_gui_interaction()
        _USER_INPUT["until"] = max(_USER_INPUT["until"], time.monotonic() + 5.0)
        try:
            return handler(*args, **kwargs)
        finally:
            _USER_INPUT["until"] = time.monotonic() + 0.02
    return run


def _sync_responsive():
    # 2026-10-28: only while the page is on screen. Its check may run on after
    # the user goes back to Studio; at 0.3 ms there every filter click took
    # 1.4 s and Ctrl+S 7.6 s (Studio asks for 1 ms itself).
    from ..studio.gui_thread_handoff import release_switch_interval, request_switch_interval
    timer = _USER_INPUT["timer"]
    if _RESPONSIVE["count"] > 0 and timer is None and QApplication.instance() is not None:
        timer = _USER_INPUT["timer"] = QTimer(QApplication.instance())
        timer.timeout.connect(_beat)
        _beat()
        timer.start(15)
    elif _RESPONSIVE["count"] <= 0 and timer is not None:
        _USER_INPUT["timer"] = _USER_INPUT["beat"] = None
        try:
            timer.stop()
            timer.deleteLater()
        except RuntimeError:  # the application went first
            pass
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

    def _interrupted(self):
        """Asked between captions: stopped? Also where the check steps aside for the window."""
        _step_aside(self.isInterruptionRequested)
        return self.isInterruptionRequested()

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
            result["evidence"] = project_evidence(self.project, self.protected, cancel_check=self._interrupted)
        except Exception:
            pass
        try:
            if self.isInterruptionRequested():
                return
            if self.cleanup:
                result["stutter"] = compute_stutter(self.project, None, self.protected, cancel_check=self._interrupted)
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
                                                            cancel_check=self._interrupted)
        except Exception:
            pass
        if not self.isInterruptionRequested():
            self.ready.emit(result)


class _StudioSave(QObject):
    """Let the normal Studio queue own saves while the result page waits."""
    finished = Signal()

    def __init__(self, studio, project, path, parent):
        super().__init__(parent)
        self.studio, self.project, self.path = studio, project, path
        self.running = False
        self.error = ""

    def isRunning(self):
        return self.running

    def start(self):
        from ..projects.project_disk import path_key
        from ..projects.studio_save import request_formal_save
        from ..projects.studio_project import save_project
        self.running = True
        session = self.studio.session
        if (session.project is self.project and session.project_path
                and path_key(session.project_path) == path_key(self.path)):
            request = request_formal_save(self.studio.project_controller, save_project_fn=save_project,
                                          message_box_fn=None, interactive=False, on_finished=self.complete)
            if request is not None or not self.running:
                return
        self.complete(None, RuntimeError("无法保存到当前工程，请返回工作台检查保存状态。"))

    def complete(self, path, error):
        self.error = (str(error) or type(error).__name__) if error is not None else ""
        self.running = False
        self.finished.emit()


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
        from ..projects.edit_journal import set_aside
        payload = _private_project_payload(project, write_history=False)
        # The packed undo history never changes: the writer writes it out, not the input thread.
        payload['studio_state'], self.history = set_aside(payload['studio_state'])
        try:
            frozen = marshal.dumps(payload, 2)
        except (ValueError, TypeError):
            # Legacy/imported JSON-compatible Mapping subclasses cannot be
            # marshalled. Keep the old deepcopy compatibility on that rare
            # path; never pass their live references to the writer.
            frozen = copy.deepcopy(payload)
        super().__init__(parent)
        self.payload, self.path = frozen, path
        self.base = getattr(project, '_studio_disk_version', None)
        self.disk_version = None
        self.error = ''

    def _materialize_snapshot(self):
        import marshal
        from ..projects.studio_project import SubtitleProject
        from ..projects.edit_journal import KEY
        payload = marshal.loads(self.payload) if isinstance(self.payload, bytes) else self.payload
        if self.history is not None:
            payload['studio_state'][KEY] = self.history
        return SubtitleProject.from_dict(payload, owned=True)

    def run(self):
        try:
            from ..projects.studio_project import save_project
            from ..projects.project_disk import writing
            project = self._materialize_snapshot()
            with writing(self.path, self.base) as ticket:
                save_project(project, self.path, compact=True, owned=True)
                self.disk_version = ticket.receipt()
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

    def __del__(self):
        # Commands retain this page. Let Qt release the owned commands
        # before Python clears the wrappers in the same cycle.
        session = getattr(self, 'session', None)
        if session is not None:
            from ..design.widget_teardown import delete_tree_before_collection
            delete_tree_before_collection(session.undo_stack)


def _time_label(ms):
    seconds, millis = divmod(max(0, int(ms)), 1000)
    minutes, seconds = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours}:{minutes:02d}:{seconds:02d}" if hours else f"{minutes:02d}:{seconds:02d}.{millis // 100}"


# --------------------------------------------------------------------------
# Page
# --------------------------------------------------------------------------

FILTERS = (("all", "全部字幕"), ("suggested", "有修改建议"), ("pending", "待确认"), ("changed", "已修改"))
FILTER_SHORT = {"all": "全部", "suggested": "只看要改的"}


def _zoomed(value):
    from ..app.ui_zoom import zoom_factor
    return max(1, round(value * zoom_factor()))


def _ui_font(widget, px, weight):
    font = QFont(widget.font())
    font.setPixelSize(_zoomed(px))
    font.setWeight(weight)
    if weight >= QFont.Weight.Bold:
        _heavy(font)
    return font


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
    issues[:] = [issue for issue in issues if issue['stale'] or proposal_changes(issue, new_text)]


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
    every 古 in the project. None for deletions, and for a lone character no
    name can be found around."""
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
    own = issue["original"], issue["replacement"]
    if pair is None or issue["kind"] in ("term", "near") and pair[0] in own[0]:
        pair = own if len(own[0]) > 1 else None  # what the glossary found is the whole name already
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


class GlossaryProofreadPage(PageActions, QWidget):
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
        self._queued_project_id = ''
        self._queued_local = None
        self._queued_owner = None
        self._pending_sentences = {}
        self._uncertain_sentences = set()
        self._sentence_remarks = 0
        self._conflict_choices = {}
        self._conflict_rows = []
        self._review_choices = {}
        self._session_added = set()
        self._session_added_labels = set()
        from ..design.app_events import listen
        listen(self, (QEvent.Type.Wheel, QEvent.Type.KeyPress, QEvent.Type.MouseButtonPress, QEvent.Type.MouseMove),
               _user_input)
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
        self._batch_auto = set()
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
        # StudioReadiness already schedules dictionary preparation at idle.
        # A second, unconditional start here competes for the interpreter
        # during first paint. Standalone pages load it in their local checks.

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
    def _build(self):
        from .proofread_frame import build_page
        build_page(self)
        self.list.insert_committed.connect(self._finish_inserted)

    def refresh_theme_palette(self):
        from .proofread_frame import frame_qss
        self.setStyleSheet(frame_qss())
        self.list.changeEvent(QEvent(QEvent.Type.PaletteChange))
        self.list.update()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit()

    def apply_ui_zoom(self, _factor):
        self._fit()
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
        # Turning cleanup off withdraws suggestions, not a human's selection.
        # Keep selected rows in this round until the filter changes or they are dismissed.
        if not enabled and self._batch_selected:
            context = self._hold_context()
            if context[0] in ('suggested', 'pending'):
                previous, held = self._held
                visible = {self._rows[i]['cue_id'] for i in self.list.visible}
                keep = self._batch_selected.intersection(visible)
                self._held = (context, (held if previous == context else set()) | keep)
        self.list.stutter = bool(enabled)
        self._edit_policy_changed(preference_only=True)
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

    def _edit_policy_changed(self, *_args, preference_only=False):
        self._generation += 1
        self._cancel_worker()
        self._filter_context = None
        # A display preference must not replace saved review evidence or write decisions.
        self._apply_filter(committed_rows=self._by_id if preference_only else ())

    # task -------------------------------------------------------------
    def open_task(self, project_path, project=None, hint="", *, studio=None):
        """Show every caption of ``project_path``; match locally right away."""
        if studio is not None and project is not studio.session.project:
            raise ValueError('Proofreading must bind the open Studio document')
        if not self.settle_writes():
            return False  # the user keeps the unsaved edits of the open project
        self._save_to_result = studio is None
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
        # Release the controls on rebind while the old thread finishes in the background.
        self._set_busy(False)
        self._generation += 1
        self._stutter_generation = getattr(self, "_stutter_generation", 0) + 1
        self._clear_frame()
        self._studio_project = project if studio is not None else None
        self._project_path = str(project_path or "")
        self._project = project
        self._standalone = None
        self._receipt = None
        self._ai_status = ""
        self._failed_review_targets = set()
        self._clear_sentence_retry()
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
        self._reader = None
        self._empty_source_notice = ''
        self._fill_libraries(live, keep=inherited, read=False)
        self.term_input.clear()
        self.add_status.hide()
        self._build_rows(live, start_checks=False, populate=False)
        self.filter_buttons["all"].setChecked(True)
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
        # 2026-12-07: the libraries are read on a thread meanwhile (0.6 s of this call on 11,600
        # terms); the terms, the conflicts and the summary fill in when it is done.
        generation = self._generation
        self._checks_pending = True

        def read_then_check():
            if generation == self._generation:
                self._read_snapshot_later(lambda: self._start_checks(generation))

        def restore_pending():
            if generation == self._generation and self._live_project()[0] is live:
                self._restore_sentence_retry()

        QTimer.singleShot(0, restore_pending)
        QTimer.singleShot(150, read_then_check)
        if self._empty_source_notice:
            self._set_status(tr('已载入 {count} 条字幕', count=len(self._rows)), quiet=True)
        elif self._selected_ids():
            self._set_status(tr("已显示保存的校对结果 · 正在后台检查 {count} 条字幕（本地）…", count=len(self._rows)), quiet=True)
        else:
            self._set_status(tr("未选择术语库，仍可进行 AI 校对；选择术语库可额外检查专名和固定译法。"), quiet=True)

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
        previous = self._live_stack()
        if previous is stack:
            self._update_undo_buttons()
            return
        if previous is not None:
            for signal, slot in ((getattr(previous, 'captionsIndexChanged', previous.indexChanged),
                                  self._stack_changed),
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
        project = project or self._live_project()[0]
        return self.text_targets.entries(project)

    def _text_lookup(self, project=None, *, scope=None):
        if scope is not None:
            # UI keys may name a translation record rather than a project cue.
            # Preserve the selected track / independent-import interpretation.
            from ..studio.subtitle_text_targets import text_entries
            ids = {self._by_id[key]['target'].cue_id for key in scope if key in self._by_id}
            return {entry.key: entry for entry in text_entries(
                project, mode=self.text_targets.mode_value(), tracks=self.text_targets.tracks(), cue_ids=ids)
                if entry.key in scope}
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
        delivered = {}
        if project is not None:
            from .recognition_review_import import existing_review
            imported = existing_review(project, entries)
            self._recognition_review_receipt = imported.receipt
            delivered = imported.receipt.get('delivered', {})
            for hit in imported.hits:
                row = self._by_id.get(hit.target_key)
                if row is not None and not any(i['span']==hit.span and i['replacement']==hit.replacement for i in row['issues']):
                    issue = _issue('ai_review', hit.span, hit.original, hit.replacement, checked=False,
                                   reason=hit.reason, hit=hit, evidence=hit.evidence)
                    issue['recognition_import'] = True
                    if hit.proposal_id:
                        issue['proposal_id'] = hit.proposal_id
                    # A name from the glossary may add a single ー; a free AI edit may not.
                    issue['lexical'] = hit.proposal_id in imported.receipt.get('glossary_names', ())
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
            if previous is False and row['origin'] == row['base'] and delivered.get(row['cue_id']):
                # Names recognition wrote from confirmed aliases: the row starts as
                # changed, so 还原 brings back what was heard (2026-12-11).
                heard = row['base']
                for name in sorted(delivered[row['cue_id']], key=lambda item: item['span'], reverse=True):
                    heard = heard[:name['span'][0]] + name['source'] + heard[name['span'][1]:]
                row['origin'] = heard
                row['remembered'] = single_replacement(heard, row['base'])  # already in the glossary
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
        from .proofread_moves import look_over
        look_over(self)
        # 原文＋译文: each translation beside its caption (2026-11-13).
        self.list.set_paired(self.text_targets.mode_value() == "both" and any(_is_translation_row(r) for r in rows))
        if populate:
            self.list.set_rows(self._rows)
        else:
            self.list.rows = self._rows
        if self._player.cue_id:
            self._playing_changed(self._player.cue_id,self._player.state)
        self._fill_speakers()
        self._batch_selected.intersection_update(self._by_id)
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

        thread.ready.connect(_window_first(ready))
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
        from .proofread_moves import record_of, restored
        from .proofread_retention import review_state
        saved = review_state(project)['rows'].get(row['cue_id'])
        if saved is not None:
            row['review_retained'] = bool(saved.get('retained'))
            row['review_dismissed'] = bool(saved.get('dismissed'))
            if saved.get('moves') or record_of(row):
                kept = {move['id']: move for move in restored(saved.get('moves'))}
                row['moves'] = [*(move for move in row.get('moves') or () if not move['ai'] and move['id'] not in kept),
                                *kept.values()]
                for move in row['moves']:
                    move['reviewed'] = move['reviewed'] and move['id'] in kept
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
            # A local recheck can arrive after a save captured this row.
            # Reuse only a matching local reading, never an AI or stale one.
            previous = {issue_key(row["cue_id"], i): i for i in row["issues"]
                        if i["kind"] == "evidence" and not i.get("ai_generated")
                        and not i.get("stale") and not i.get("reviewed") and not i.get("ignored")}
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
                issue["ai_generated"] = False
                old = previous.pop(issue_key(row["cue_id"], issue), None)
                if old and old.get("proposal_id") and all(old.get(k) == issue[k] for k in ("context", "reason", "default")):
                    issue["proposal_id"] = old["proposal_id"]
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
        moves = bool(moves_of(row))
        suggested = bool(current) and not row.get('review_dismissed') or moves
        pending = moves or any(group["state"] != "adopted" and not group["reviewed"] for group in groups) or any(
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
        return key, self._needle()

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
        project, _studio = self._live_project()
        project_hidden = project.hidden_speaker_ids() if project is not None else frozenset()
        held_context, held = getattr(self, "_held", (None, set()))
        if held_context != (key, raw):
            held = set()
            self._held = ((key, raw), held)
        context = (key, self.stutter_toggle.isChecked(), frozenset(self._hidden_speakers), project_hidden)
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
        from .proofread_moves import record_of, settle
        saved_rows = review_state(project)['rows']
        for index in indices:
            row = self._rows[index]
            row['_edit_policy'] = edit_policy
            for issue in row['issues']:
                issue['_allow_punctuation'] = edit_policy['punctuation']
                if 'proposal_id' not in issue:
                    issue['proposal_id'] = uuid4().hex
            # An adopted proposal displaced by a manual edit must not hand
            # its old button index to the next proposal. Stale anchors can
            # be restored on undo but are never actionable.
            row['issues'][:] = [issue for issue in row['issues']
                               if (issue.get('stale') and issue.get('application_parts'))
                               or issue_allowed(issue, row['base'], edit_policy)
                               or not edit_policy['cleanup'] and repetition_cleanup(issue, row['base'])]
            identity = row["cue_id"]
            if incremental:
                _old_suggested, _old_pending, _old_changed = self._row_states.get(identity, (False,False,False))
                for label, value in zip(('all', 'suggested', 'pending', 'changed'), (1, _old_suggested, _old_pending, _old_changed)):
                    counts[label] -= value * self._filter_included.get(identity, False)
                for label, value in self._row_summaries.get(identity, {}).items():
                    if label in totals:
                        totals[label] -= value
                members.discard(index)
                held_only.discard(index)
            if row.get('moves'):
                settle(self, row)
            groups = self._groups(row)
            self._row_states[identity] = self._row_state(row, groups)
            self._search_documents[identity] = (row["base"] + " " + row["origin"] + " " + " ".join(
                f"{issue['original']} {issue['replacement']}" for issue in row["issues"] if not issue["stale"])).casefold()
            if identity not in committed_rows and (row.get('review_retained') or row.get('review_dismissed') or identity in saved_rows
                                                   or record_of(row)):
                record = row_record(row)
                if record != saved_rows.get(identity):
                    records[identity] = record
            summary = dict(proposals=len(groups), adopted=sum(g['state'] == 'adopted' for g in groups),
                remaining=sum(g['state']!='adopted' and not g['reviewed'] for g in groups),
                asked=sum(g['pending'] and g['state'] != 'adopted' and not g['reviewed'] for g in groups),
                suspects=sum(i['kind'] == 'suspect' and not i['stale'] for i in row['issues']),
                changed=int(row['base'] != row['origin']), ignored=int(bool(row.get('review_dismissed')) or any(i.get('ignored') for i in row['issues'])))
            for label, value in summary.items():
                totals[label] += value
            self._row_summaries[identity] = dict(summary, sure=0 if row.get('review_dismissed') else sum(
                group['state'] != 'adopted' and not group['reviewed'] and not group['options'] and not group['pending']
                and all(row['issues'][part]['kind'] != 'merge' for part in group['parts']) for group in groups))
            suggested, pending, changed = self._row_states[identity]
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
        if len(self._group_indices) != len(self._rows):
            # Only linked bilingual rows need de-duplication. For one text
            # per caption the incremental counters above are already exact.
            counted = {'all': set(), 'suggested': set(), 'pending': set(), 'changed': set()}
            for row in self._rows:
                identity = row['cue_id']
                group = row.get('group_id', identity)
                if self._filter_included.get(identity, False):
                    counted['all'].add(group)
                    for label, flag in zip(('suggested','pending','changed'), self._row_states.get(identity,(False,False,False))):
                        if flag: counted[label].add(group)
            counts = {label: len(values) for label, values in counted.items()}
            totals['changed'] = len({r.get('group_id',r['cue_id']) for r in self._rows if r['base'] != r['origin']})
            totals['ignored'] = len({r.get('group_id',r['cue_id']) for r in self._rows if self._row_summaries.get(r['cue_id'],{}).get('ignored')})
        totals['captions'] = len(self._group_indices)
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
            button.set_parts(tr(FILTER_SHORT.get(filter_key, label)), None if filter_key == "all" else shown_counts[filter_key])
            button.setVisible(filter_key in FILTER_SHORT or button.isChecked())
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
        self._schedule_suspicious()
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
                if identity not in held and identity != self.list.editing():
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
            self.list.empty_text = tr("这里的字幕都是藏起来的人说的；点上面的说话人按钮，再点「显示所有人」")
        else:
            self.list.empty_text = tr("没有符合搜索条件的字幕") if needle else empty.get(key, "")
        anchor = self.list._top_anchor() if self.list.visible else None
        self.list.find = dict(needle=raw, replace=self._replace_preview(), current=self.list.find.get("current"),
                              excluded=frozenset(getattr(self, "_excluded", ())), locked=self._locked_hits())
        # What matches is read among the sentences around it.
        pool = None if key == "all" and not needle else sorted(
            index for group in {self._rows[i].get('group_id', self._rows[i]['cue_id']) for i in range(len(self._rows))
                                if self._filter_included.get(self._rows[i]['cue_id'], False)}
            for index in self._group_indices.get(group, ()))
        self.list.set_visible(shown, gaps, changed_ids=changed_ids, pool=pool)
        self.list._restore_anchor(anchor)
        if self._batch_selected:
            self._batch_selected.intersection_update(self._pickable_ids())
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
        self._sync_main_button()
        self.list.remember_targets = {"name": self._target_name()}
        self._batch_update()
        self.list.update()

    def _unresolved(self, row):
        return [i for i in row["issues"] if pending_issue(i, self.stutter_toggle.isChecked(), row['base'])]

    def _target_locks(self):
        """``target -> bool``: the caption, its track or, for a generated translation, the
        translation lane is locked. Reads the locks once; call it before a loop over rows."""
        project, studio = self._live_project()
        if project is None:
            return lambda target: True
        from ..projects.document_read import read_records_only
        from ..studio.studio_text_tools import cue_locked, locked_caption_ids, locked_tracks
        timeline = getattr(studio, 'timeline', None)
        ids = locked_caption_ids(project, timeline)
        locked = {cue.id for cue in read_records_only(project) if cue_locked(cue, ids)}
        translations_locked = "translation" in locked_tracks(project, timeline)
        return lambda target: target.cue_id in locked or translations_locked and target.storage == 'translation'

    def _refuse_locked(self, row):
        """True, and says so, when the row's text is locked."""
        if not self._target_locks()(row['target']):
            return False
        self._set_status(tr('这条字幕或它的轨道已锁定，请先解锁'))
        return True

    def _locked_hits(self):
        """The rows whose search hits no replacement will touch: {row id}."""
        if not self._needle():
            return frozenset()
        locked = self._target_locks()
        return frozenset(row["cue_id"] for row in self._rows if locked(row["target"]))

    def _batch_eligible_ids(self):
        project, _ = self._live_project()
        if project is None:
            return set()
        from ..projects.document_read import read_records_only
        present, locked = {cue.id for cue in read_records_only(project)}, self._target_locks()
        return {self._rows[n]["cue_id"] for n in self.list.visible if (self._unresolved(self._rows[n])
                or self._rows[n].get('review_retained') and not self._rows[n].get('review_dismissed'))
                and self._rows[n]['target'].cue_id in present and not locked(self._rows[n]['target'])}

    def _batch_choices(self, row):
        unresolved = self._unresolved(row)
        chosen, confirm = [], False
        for group in self._groups(row) if unresolved else ():
            issues = [row['issues'][index] for index in group['parts']]
            pending = [issue for issue in issues if issue in unresolved]
            if not pending:
                continue
            if (group['options'] or group['after'] in (None, row['base'])
                    or any(issue['kind'] == 'merge' for issue in issues)
                    or group['pending'] and row['cue_id'] in self._batch_auto):
                confirm = True
            else:
                chosen.extend(pending)
        return chosen, confirm or bool(unresolved and not chosen)

    def _batch_update(self):
        from .proofread_groups import subtitle_count
        selected = [self._by_id[key] for key in self._batch_selected if key in self._by_id]
        ready, confirm = [], []
        for row in selected:
            chosen, needs_confirmation = self._batch_choices(row)
            if chosen:
                ready.append(row)
            if needs_confirmation:
                confirm.append(row)
        self.batch_count.setText(tr('已选 {rows} · 可采用 {ready} · 需行内确认 {confirm}', rows=subtitle_count(selected),
                                    ready=subtitle_count(ready), confirm=subtitle_count(confirm)) if ready or confirm
                                 else tr('选了 {count} 句', count=subtitle_count(selected)))
        self.batch_count.setToolTip('')
        self.batch_adopt.setEnabled(bool(ready or confirm))
        self.batch_ignore.setEnabled(bool(self._batch_selected))
        chosen = bool(self._batch_selected)
        for widget in (self.batch_adopt, self.batch_ignore):
            widget.setVisible(bool(ready or confirm))
        moved = self.batch_group.isHidden() == chosen
        self.batch_group.setVisible(chosen)
        if subtitle_count(selected) > 1:
            self.dock.delete.say("删除 {count} 句", count=subtitle_count(selected))
        else:
            self.dock.delete.say("删除")
        if moved or chosen:
            self.stage.lay_out()
        self.list.selected_rows = self._batch_selected
        self.list.update()

    def _pick_all(self):
        """Ctrl+A: every sentence listed."""
        self._batch_selected = self._pickable_ids()
        self._batch_auto = self._batch_selected.copy()
        self._batch_update()

    def _batch_select_all(self):
        self._batch_selected = self._batch_eligible_ids()
        self._batch_auto = self._batch_selected.copy()
        self._batch_update()

    def _batch_clear(self):
        self._batch_selected.clear()
        self._batch_auto.clear()
        self._batch_update()

    def _batch_toggle_row(self, cue_id):
        row = self._by_id.get(cue_id)
        members = set(row.get('group_fields',(cue_id,))) & self._pickable_ids() if row else set()
        if not members:
            return
        self._batch_auto.difference_update(members)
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
            self._batch_selected.difference_update(decisions)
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
            chosen, confirm = self._batch_choices(row)
            if confirm:
                skipped.append(row['number'] + '（需行内确认）')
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
        if skipped:
            self.batch_count.setText(tr('有 {count} 项需行内选择候选或确认合并', count=len(skipped)))
            self.stage.lay_out()
            self.batch_count.setToolTip(suffix)
        if written or not values:
            self._set_status(tr("已采用 {count} 行建议 · 可一次撤销", count=written) + suffix)

    # writing ------------------------------------------------------------
    def _write(self, values, *, label, kinds=None, manual=False, operation="edit", focus=None, adopted=None, operation_id=None):
        """Write {cue_id: text} into the current project as one undo step.

        The single path for a direct edit, an adopted (or reverted) proposal,
        a batch replace and Ctrl+H: Studio, previews, exports, undo/redo and
        save all see the same document. Nothing is written when one of them is
        locked; a batch leaves its locked captions out before it comes here."""
        values = {cue_id: str(text) for cue_id, text in values.items()
                  if cue_id in self._by_id and str(text) != self._by_id[cue_id]["base"]}
        if not values:
            return 0
        project, studio = self._live_project()
        if project is None:
            self._set_status(tr("工程已关闭或被替换；本次没有修改字幕"))
            return 0
        targets = self._text_lookup(project, scope=values)
        current = {key: entry.text for key, entry in targets.items()}
        stale = [cue_id for cue_id in values if current.get(cue_id) != self._by_id[cue_id]["base"]
                 or targets[cue_id].target != self._by_id[cue_id]['target']]
        if stale:
            self._sync_from_project()
            self._set_status(tr("{count} 条字幕已在别处改变，已按工程里的文字刷新；本次没有修改", count=len(stale)))
            return 0
        if operation == 'find_replace':
            from ..studio.replace_targets import replacement_locks
            blocked = replacement_locks(project, studio)
            if any(blocked(targets[key].target) for key in values):
                self._set_status(tr('字幕已锁定，请重新查找'))
                return 0
        locked = self._target_locks()
        if any(locked(self._by_id[cue_id]['target']) for cue_id in values):
            self._set_status(tr('这条字幕或它的轨道已锁定，请先解锁'))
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
             row_text_matches=all(
                 self._by_id[key]['base'] == values[key] if key in self._by_id else values[key] == ''
                 for key in changed),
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
                # Undo/redo of a whole round can leave every cue unchanged.
                # Invalidate queued signals even if the worker has just exited.
                self._generation += 1
                self._stutter_generation = getattr(self, '_stutter_generation', 0) + 1
                self._cancel_queued_ai()
                self._queued = None
                if self._worker is not None:
                    self._worker.token.cancel()
                    if self._worker_ai:
                        self.ai_review_outcome = 'cancelled'
                # The row cache includes uncommitted display data from all
                # languages. Only the restored round owns these proposals.
                self._text_row_cache = {}
                self._by_id = {}
                self._receipt = None
                self._failed_review_targets = set()
                self._clear_sentence_retry()
                self.retry_ai_button.hide()
                self._term_conflicts = []
                self.term_conflicts_button.hide()
                self._build_rows(project, start_checks=False)
            self._sync_from_project(refresh_unchanged=True)
            project, studio = self._live_project()
            if project is not None:
                # Studio already scheduled the edit from its document delta.
                # This panel signal can arrive after a manual save captured it.
                if (studio is not None and not getattr(self, '_save_to_result', False)
                        and getattr(studio, 'undo_stack', None) is self._live_stack()
                        and hasattr(studio.undo_stack, 'captionsIndexChanged')):
                    self.applied.emit(self._project_path)
                else:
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
        # Only our own verified text-only command guarantees stable membership.
        # External changes and undo must still detect added/removed subtitles.
        scoped = bool(prepared) and cue_ids is not None and not refresh_unchanged
        targets = self._text_lookup(project, scope=cue_ids if scoped else None)
        if scoped and set(targets) != set(cue_ids):
            scoped = False
            targets = self._text_lookup(project)
        texts = {key: entry.text for key, entry in targets.items()}
        if not scoped and set(texts) != set(self._by_id):
            # Captions were added or removed (Studio): rebuild, keep answers.
            decisions, origins = self._decisions(), {row["cue_id"]: row["origin"] for row in self._rows}
            self._build_rows(project)
            from .proofread_retention import review_state
            saved_rows = review_state(project)['rows']
            for row in self._rows:
                if row["cue_id"] not in saved_rows:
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
        # A track locked in Studio since: which search hits stay as they are.
        relocked = self.list.find.get("locked", frozenset()) != self._locked_hits()
        if not changed:
            if refresh_unchanged or relocked:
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
        self._apply_filter(cue_ids=None if relocked or refresh_unchanged and len(changed) < len(targets) else changed,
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
        if self._save_thread is not None:
            self._save_again = True
            return
        try:
            thread = (_StudioSave(studio, project, self._project_path, self) if studio is not None
                      else _SaveThread(project, self._project_path, self))
        except Exception as exc:
            self._save_error = str(exc) or type(exc).__name__
            self._set_status(tr("修改还在本页，但没有保存到工程文件：{reason}。可以再试一次保存（离开本页时也会再试）",
                                reason=self._save_error[:200]))
            self.saving_changed.emit(False, str(self._project_path), self._save_error)
            return
        self._save_thread = thread
        saved_path = str(self._project_path)
        self.saving_changed.emit(True, saved_path, '')

        def done(error):
            if self._save_thread is thread:
                self._save_thread = None
            self._save_error = error or ""
            if (not error and studio is None and getattr(thread, 'disk_version', None)
                    and getattr(project, '_studio_disk_version', None) == thread.base):
                project._studio_disk_version = thread.disk_version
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
            what, at = stack.undoText(), stack.index()
            stack.undo()
            self._set_status(tr("已撤销：{what}", what=what) if stack.index() != at else self._refusal())

    def _redo(self):
        stack = self._live_stack()
        if stack is not None and stack.canRedo():
            what, at = stack.redoText(), stack.index()
            stack.redo()
            self._set_status(tr("已重做：{what}", what=what) if stack.index() != at else self._refusal())

    def _refusal(self):
        state = getattr(self._live_project()[1], 'save_state', None)
        reason = state.text() if state is not None else ''
        return tr('没有写入修改：{reason}', reason=reason or tr('历史位置未改变'))

    def _saved_note(self):
        return (tr("工作台已更新；自动恢复点另行保存，Ctrl+S 正式保存") if self._live_project()[1] is not None
                else tr("工程已更新（自动保存中）"))

    # proposals ----------------------------------------------------------
    def _set_all(self, adopt, indices=None):
        """Adopt each eligible group, or explicitly dismiss the visible rows.

        Groups that need a decision (several readings, or a change that
        would replace a name the library already knows) are never adopted
        in bulk: they stay listed as 待确认. Locked captions keep their text
        and are counted in the message."""
        if not adopt:
            previous=set(self._batch_selected)
            self._batch_selected=self._batch_eligible_ids()
            self._batch_ignore()
            self._batch_selected=previous & self._batch_eligible_ids()
            self._batch_update()
            return
        values, kinds, skipped, adopted, kept = {}, {}, 0, {}, 0
        locked = self._target_locks()
        for index in self.list.visible if indices is None else indices:
            row = self._rows[index]
            if locked(row['target']):
                kept += bool(self._unresolved(row))
                continue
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
        left += tr("；锁定的 {count} 条文本没有改", count=kept) if kept else ""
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
        if self._refuse_locked(row):
            return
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
        if group is None or self._refuse_locked(row):
            return
        self.list.start_edit(cue_id, row["base"], select=group["span"])
        self._set_status(tr("直接输入完整写法，按 Enter 写回；Esc 取消"))

    def _toggle_hit(self, cue_id, start):
        """Exclude one search hit from the replacement, or bring it back."""
        row = self._by_id.get(cue_id)
        if row is not None and self._refuse_locked(row):
            return
        key = (cue_id, int(start))
        self._excluded.symmetric_difference_update({key})
        self.list.find = dict(self.list.find, excluded=frozenset(self._excluded))
        self.list.refresh_row(cue_id)
        self._refresh_replace_count()

    # editing ----------------------------------------------------------
    def _edit(self, cue_id, select=None):
        row = self._by_id.get(cue_id)
        if row is None or self._refuse_locked(row):
            return
        self.picture.put_away()
        selection = self.list.selection()
        if select is None and selection is not None and selection[0] == cue_id:
            select = (selection[1], selection[2])
        self.list.start_edit(cue_id, row["base"], select=select)

    def _edit_committed(self, cue_id, text):
        row = self._by_id.get(cue_id)
        if row is None:
            return
        text = re.sub(r"[\r\n]+", " ", str(text)).strip()
        if not text:            # nothing left to say: the sentence goes, and 撤销 brings it back
            self._delete_keys([cue_id])
            return
        if text == row["base"]:
            return
        self._hold_row(cue_id)
        if self._write({cue_id: text}, label=tr("修改字幕 {number}", number=row["number"]), manual=True,
                       operation="manual_edit", focus=cue_id):
            self._set_status(tr("已改成「{text}」", text=text if len(text) <= 16 else text[:15] + "…"))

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
        (literal, letters in any case, the same rule as the replacement);
        locked captions are not replaced, so they do not count."""
        project, _studio = self._live_project()
        if project is None or not old:
            return 0, 0
        hits = captions = 0
        locked = self._target_locks()
        for entry in self._text_entries(project):
            count = len(find_spans(entry.text, old))
            if count and not locked(entry.target):
                hits += count
                captions += 1
        return hits, captions

    def replace_everywhere(self, old, new, *, operation="batch_replace"):
        """Replace every ``old`` with ``new`` in every caption of the project
        that is not locked (not just the visible rows), as one undo step."""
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
        hits = kept = 0
        locked = self._target_locks()
        for entry in self._text_entries(project):
            spans = find_spans(entry.text, old)
            if spans and locked(entry.target):
                kept += len(spans)
            elif spans:
                values[entry.key] = replace_spans(entry.text, spans, new)
                hits += len(spans)
        if not values:
            self._set_status(tr("锁定的字幕里还有 {count} 处「{word}」，没有改。", count=kept, word=old) if kept else
                             tr("本工程没有「{old}」，没有修改", old=old))
            return 0
        label = (tr("替换「{old}」→「{new}」", old=old, new=new) if new else tr("删去「{old}」", old=old))
        written = self._write(values, label=label, manual=True, operation=operation)
        if written:
            self._set_status(tr("已在本工程 {captions} 条字幕里把「{old}」{action}（{hits} 处）· {saved} · 可撤销（Ctrl+Z）",
                                captions=written, old=old, hits=hits,
                                action=tr("替换为「{new}」", new=new) if new else tr("删去"),
                                saved=self._saved_note()) + self._locked_note(kept))
        return written

    @staticmethod
    def _locked_note(count):
        return tr(" · 锁定的字幕里 {count} 处不改", count=count) if count else ""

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
        from ..studio.replace_targets import replacement_locks, stored_replacement
        studio = self._studio_page()
        project = studio.session.project if studio is not None else self._project
        blocked = replacement_locks(project, studio)
        locked = 0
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
                target = row['target']
                if blocked(target):
                    locked += len(keep)
                    continue
                value = stored_replacement(target, replace_spans(row["base"], keep, new))
                if value == row["base"] and needle != new:
                    continue
                values[row["cue_id"]] = value
                hits += len(keep)
                captions += 1
        return dict(values=values, hits=hits, captions=captions, excluded=excluded, outside=outside, hidden=hidden, locked=locked,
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
        self._apply_filter()
        self.show_find(True, focus=False)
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
        from .quality_review import add_entry
        add_entry(menu, self)
        selection = self.list.selection()
        if selection is not None and selection[0] == cue_id:
            _cue, start, end, chosen = selection
            hits, captions = self.replace_counts(chosen)
            batch = menu.addAction(tr("批量替换相同文字「{text}」…（{hits} 处，{captions} 条字幕）", text=chosen,
                                      hits=hits, captions=captions))
            batch.triggered.connect(lambda _=False, t=chosen: self.start_batch_replace(t))
            single = menu.addAction(tr("只改这一处…"))
            single.triggered.connect(lambda _=False, c=cue_id, s=(start, end): self._edit(c, s))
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
                if not matched_record.builtin:
                    off = menu.addAction(tr("停用词条「{name}」（留在词库，不再纠错，可撤销）", name=matched_record.canonical))
                    off.triggered.connect(lambda _=False, rec=matched_record: self._set_terms_enabled([rec], False))
            copy_action = menu.addAction(tr("复制『{new}』", new=new))
            copy_action.triggered.connect(lambda _=False, n=new: QApplication.clipboard().setText(n))
            menu.addSeparator()
        self._caption_actions(menu, cue_id, target)
        from ..app.ui_zoom import apply_to
        apply_to(menu)
        self._show_menu(menu, global_pos)

    def _show_menu(self, menu, global_pos):
        menu.exec(global_pos)

    # find / replace bar ------------------------------------------------------
    def _focus_find(self):
        selection = self.list.selection()
        self.show_find(True, selection[3].strip() if selection is not None else None, focus=False)
        self.search.setFocus()
        self.search.selectAll()

    def _open_replace(self):
        """Ctrl+H: the selected characters (in the list or the inline editor)
        become the search; otherwise the cursor goes to 换成."""
        selection = self.list.selection()
        chosen = selection[3] if selection is not None else (
            self.list.editor.selectedText() if self.list.editing() else "")
        if chosen:
            self.start_batch_replace(chosen)
            return
        self.show_find(True, focus=False)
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

    def _replace_input_changed(self):
        self._delete_confirm = None
        self._count_timer.start()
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
            if matched is not None and self.text_targets.mode_value() == "both":
                text += ' · ' + matched.get('layer_label', '')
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
        locked = self._locked_hits()
        if current not in keys or current in self._excluded or current[0] in locked:
            following = keys[keys.index(current) + 1:] + keys if current in keys else keys
            target = next((key for key in following if key not in self._excluded and key[0] not in locked), None)
            if target is not None:
                self._set_current_hit(target)
            if current in keys and current[0] in locked or target is None and any(key[0] in locked for key in keys):
                self._set_status(tr('这条字幕或它的轨道已锁定，请先解锁'))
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
        target = next((key for key in following + [(c, s) for c, s, _e in self._hits]
                       if key not in self._excluded and key[0] not in locked), None)
        self._set_current_hit(target)
        self._set_status(tr("已替换 {number} 的 1 处 · {saved} · 可撤销（Ctrl+Z）", number=row["number"],
                            saved=self._saved_note()))

    def _refresh_replace_count(self):
        self._count_timer.stop()
        # Which sentences are replaced is only a question while some are not to be seen.
        button = self.filter_group.checkedButton()
        partly = bool(self._hidden_speakers) or button is not self.filter_buttons["all"]
        if not partly and self.replace_scope.currentIndex():
            self.replace_scope.blockSignals(True)
            self.replace_scope.setCurrentIndex(0)
            self.replace_scope.blockSignals(False)
        self.replace_scope.setVisible(partly)
        self.replace_count.setProperty("warn", False)
        old, new = self._needle(), self.replace_input.text()
        if not old:
            self.replace_go.setEnabled(False)
            bind_text(self.replace_go, "全换")
            self.replace_count.setText("")
            self.replace_count.hide()
            self._sync_replace_buttons()
            self.stage.lay_out()
            return
        plan = self.replace_plan()
        listed_all = (self.filter_group.checkedButton() is self.filter_buttons["all"]
                      and not plan["outside"])
        self.replace_go.setEnabled(bool(plan["hits"]) and old != new)
        if plan["hits"] and new and old != new:
            bind_text(self.replace_go, "{hits} 处全换", hits=plan["hits"])
        else:
            bind_text(self.replace_go, "全换")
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
            text += self._locked_note(plan["locked"])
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
                text += tr("，即全部字幕里的「{old}」", old=old) if not plan["excluded"] and not plan["locked"] else ""
                if plan["scope"] == "project" and plan["hidden"]:
                    text += tr("（含隐藏的说话人 {count} 处）", count=plan["hidden"])
            else:
                text += tr("，只在当前列表里")
            if plan["excluded"]:
                text += tr(" · 已排除 {count} 处", count=plan["excluded"])
            text += self._locked_note(plan["locked"])
            if hidden:
                text += tr(" · 隐藏的说话人里 {count} 处不改", count=hidden)
            if elsewhere:
                text += tr(" · 列表以外的 {count} 处不改", count=elsewhere)
            text += tr(" · 点命中可排除 · Enter 替换")
        if plan['locked']:
            text += tr(' · 锁定字幕中 {count} 处未选入', count=plan['locked'])
        self._replace_targets = frozenset(plan['values'])
        self.replace_count.setText(text)
        # The line under the fields is for what the buttons do not say already.
        self.replace_count.setVisible(bool(self.replace_count.property("warn") or old == new and old or hidden or elsewhere
                                           or plan["excluded"] or plan["locked"] or plan["scope"] == "project"))
        self.replace_count.style().unpolish(self.replace_count)
        self.replace_count.style().polish(self.replace_count)
        self._sync_replace_buttons()
        self.stage.lay_out()

    def _replace_enter(self):
        """Enter in the replace box (or 全部替换): replace the planned hits, one step."""
        plan = self.replace_plan()
        old, new = plan["needle"], plan["new"]
        if not old:
            self.search.setFocus()
            self._refresh_replace_count()
            return
        if getattr(self, '_replace_targets', None) not in (None, frozenset(plan['values'])):
            self._delete_confirm = None
            self._refresh_replace_count()
            self._set_status(tr('替换范围已改变，请重新确认'))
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
                            saved=self._saved_note()) + self._locked_note(plan["locked"]))
        self._refresh_replace_count()

    def eventFilter(self, watched, event):
        from PySide6.QtCore import QEvent
        if watched is getattr(self, "replace_input", None) or watched is getattr(self, "search", None):
            if not hasattr(self, "replace_count"):
                return super().eventFilter(watched, event)
            kind = event.type()
            if kind in (QEvent.Type.FocusIn, QEvent.Type.FocusOut):
                # The field frame carries the focus ring of the borderless edit.
                field = self.find_field if watched is self.search else self.replace_field
                field.ring = kind == QEvent.Type.FocusIn
                field.update()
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
                    else:
                        self.show_find(False)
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
            originals = {entry.key: entry for entry in self._text_entries(project) if entry.target.layer == 'original'}
            values = replacements(group, canonical, {key: entry.text for key, entry in originals.items()})
            locked = self._target_locks()
            kept = [key for key in values if locked(originals[key].target)]
            for key in kept:
                del values[key]
            if kept and not values:
                raise ValueError(tr('这些字幕都已锁定，没有修改；请先解锁'))
            count = self._write(values, label=tr('统一同音 / 近形变体'), manual=True, operation='variant_unify')
            if count != len(values):
                raise ValueError(tr('正文已变更或未能写入；请重新核对'))
            return (tr('已统一 {count} 句，锁定的 {kept} 句没有改；可以一次撤销。', count=count, kept=len(kept)) if kept else
                    tr('已统一 {count} 句；可以一次撤销。', count=count))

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
        """One row per speaker: the name (press it to see only them) and an eye."""
        from .glossary_plates import PlateButton
        from .proofread_parts import SpeakerName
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
            layout.setContentsMargins(0, 0, 4, 0)
            layout.setSpacing(4)
            label = SpeakerName(name, count, color)
            label.setToolTip(tr("只看「{name}」的字幕；再点一次显示全部", name=name))
            label.clicked.connect(lambda _=False, k=key: self._solo_speaker(k))
            layout.addWidget(label, 1)
            eye = PlateButton("", "fa5s.eye", role="quiet", height=34, size=15, radius=11, depth=0, pad=9)
            eye.setCheckable(True)
            eye.setChecked(key not in self._hidden_speakers)
            eye.toggled.connect(lambda shown, k=key: self._set_speaker_shown(k, shown))
            layout.addWidget(eye)
            self.speaker_rows.addWidget(row)
            self._speaker_widgets[key] = dict(row=row, label=label, eye=eye, name=name)
        self.speaker_card.setVisible(bool(speakers))
        self._sync_speaker_rows()

    def _sync_speaker_rows(self):
        from ..design.themed_icons import install_themed_icon
        for key, widgets in getattr(self, "_speaker_widgets", {}).items():
            hidden = key in self._hidden_speakers
            eye = widgets["eye"]
            eye.blockSignals(True)
            eye.setChecked(not hidden)
            eye.blockSignals(False)
            install_themed_icon(eye, "fa5s.eye-slash" if hidden else "fa5s.eye")
            eye.setToolTip(tr("显示「{name}」的字幕", name=widgets["name"]) if hidden
                           else tr("隐藏「{name}」的字幕（例如旁白）", name=widgets["name"]))
            eye.setAccessibleName(eye.toolTip())
            widgets["label"].hollow = hidden
            widgets["label"].update()
        self._sync_speaker_button()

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
    def _store_translation_terms(self, value, _source_ids=None):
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

    def _fill_libraries(self, project, keep=None, target=None, *, read=True):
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
        self._sync_library_choice()
        QTimer.singleShot(0, self._fit_library_list)  # again once the rows are polished (first opening)
        missing = [identity for identity in chosen if identity not in self._catalog]
        self._missing_libraries = missing
        self._sync_target(prefer=target)
        if read:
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

    def _snapshot_inputs(self):
        import subtitle_core as legacy
        live, _studio = self._live_project()
        texts = [cue.text for cue in getattr(live, "cues", ())]
        script = self._glossary_script()
        ids = self._selected_ids() if self.source_terms_enabled.isChecked() else ()
        return legacy, ids, script, texts, _reading_stamp(legacy, ids, script, texts)

    def _read_snapshot(self, reading=None):
        """Show the chosen libraries; ``reading`` is one a thread has prepared for this state."""
        legacy, ids, script, texts, stamp = self._snapshot_inputs()
        # Opening the page read the libraries twice, 150 ms apart (once to list them, once to
        # start the match): 0.35 s each on 11,600 terms. Same files, same choice, same
        # captions: the reading in hand is the answer.
        if stamp is None or self._snapshot is None or stamp != getattr(self, '_snapshot_stamp', None):
            self._snapshot_stamp = None
            if reading is None:
                try:
                    reading = _read_libraries(legacy, ids, script, texts)
                except (OSError, ValueError) as exc:
                    reading = exc
            if isinstance(reading, Exception):
                self._snapshot = None
                self._search_aliases = {}
                self._empty_source_notice = ''
                self.scope_banner.hide()
                self._terms = self.list.terms = TermIndex()
                getattr(self.library_summary, "_i18n_bindings", {}).pop("text", None)  # not re-rendered later
                self.library_summary.setText("")
                self._set_library_note(tr('词库读取失败：{reason}', reason=str(reading)[:160]))
                self._fill_terms()
                return
            self._snapshot, self._search_aliases = reading['snapshot'], reading['aliases']
            self._terms = self.list.terms = reading['terms']
            self._conflict_rows = reading['conflicts']
            self._term_records = (self._snapshot, reading['records'])
            self._summary_of = (self._snapshot, reading['summary'])
            self._name_index = (self._snapshot, *reading['names'])
            self._snapshot_stamp = stamp
        self.conflicts.set_conflicts(self._conflict_rows, self._active_choices(), self._session_added)
        self._fill_terms()
        self._refresh_library_summary()

    def _read_snapshot_later(self, then):
        """Read the libraries on a thread, show them, then go on with ``then()``."""
        legacy, ids, script, texts, stamp = self._snapshot_inputs()
        if stamp is None:                                   # cannot tell whether the files change meanwhile
            self._read_snapshot()
            then()
            return
        reader = self._reader = _LibraryReader(legacy, ids, script, texts, stamp, self)

        def done(read_for, reading):
            if self._reader is not reader:
                return                                      # another project was opened meanwhile
            self._reader = None
            if self._snapshot_inputs()[4] == read_for:      # else the choice changed: ``then`` reads again
                self._read_snapshot(reading)
            then()

        reader.done.connect(done)
        reader.finished.connect(reader.deleteLater)
        reader.start()

    def _refresh_library_summary(self):
        if self._snapshot is None:
            return
        held = getattr(self, '_summary_of', None)
        if held is None or held[0] is not self._snapshot:
            held = self._summary_of = (self._snapshot, self._snapshot.summary())
        summary = held[1]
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
                  conflicts=tr(' · {count} 项词条冲突待处理（在字幕上面选）', count=unresolved) if unresolved else '',
                  missing=tr(' · 找不到词库：{names}', names='、'.join(missing)) if missing else '', property='toolTip')
        notes = []
        if changed:
            notes.append(tr("识别后已更新：{names}", names="、".join(changed)))
        if unresolved:
            notes.append(tr("{count} 项词条冲突待处理（在字幕上面选）", count=unresolved))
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
        self._sync_library_choice()
        self._sync_target()
        self._store_term_settings(source_ids=self._selected_ids())

    def _snapshot_names(self):
        """Names the libraries may write: a 停用 term no longer does (2026-12-10)."""
        snapshot = self._snapshot
        if snapshot is None:
            return set()
        return {name for library in snapshot.libraries
                for name in (*(t.canonical for t in library.terms if t.correction_enabled), *library.reference_terms)
                if name}

    def _snapshot_pairs(self):
        """(alias, canonical) pairs of the libraries' enabled terms, case-folded."""
        snapshot = self._snapshot
        if snapshot is None:
            return set()
        return {(alias.casefold(), term.canonical) for library in snapshot.libraries for term in library.terms
                if term.correction_enabled for alias in term.aliases if alias}

    def _refresh_after_term_edit(self):
        """One term was added, edited or deleted: keep the page's proposals.

        2026-11-22 (user, 1 h stream): deleting one term cleared every
        suggestion (55 → 0) and the whole-transcript rematch took minutes
        to bring 30 back. Only proposals that write a name no longer in the
        library go away; the rest stay while the match reruns in the
        background, and a running AI review keeps going (its result is
        checked against the edited library when it arrives).

        2026-12-10: a 停用 term counts as gone, and so does a removed alias for the proposals
        that changed it. Returns how many proposals went.
        """
        before, pairs_before = self._snapshot_names(), self._snapshot_pairs()
        self.term_conflicts_button.hide()
        self._term_conflicts = []
        ai_running = self._worker is not None and self._worker.isRunning() and self._worker_ai
        if not ai_running:
            self._cancel_worker()
            self._generation += 1
        self._read_snapshot()
        now, pairs_now = self._snapshot_names(), self._snapshot_pairs()
        self._term_edit_gone = (set(getattr(self, '_term_edit_gone', set())) | (before - now)) - now
        self._term_edit_gone_pairs = (set(getattr(self, '_term_edit_gone_pairs', set()))
                                      | (pairs_before - pairs_now)) - pairs_now
        if self._search_selected_term:
            from ..subtitle_rules.chinese_script import convert_text
            script = self._glossary_script()
            remaining = {convert_text(name, script) if script else name for name in now}
            if self._search_selected_term not in remaining:
                self.search.clear()
        if ai_running:
            self._term_edited_runs = set(getattr(self, '_term_edited_runs', set())) | {self._generation}
        removed = 0
        for row in self._rows:
            kept = [i for i in row["issues"] if i["checked"] or i.get("application_parts")
                    or not self._writes_gone_name(i)]
            removed += len(row["issues"]) - len(kept)
            row["issues"] = kept
        self._apply_filter()
        self._schedule_local_checks()
        self._run(False)
        return removed

    def _writes_gone_name(self, issue):
        gone = getattr(self, '_term_edit_gone', ())
        replacement = str(issue.get('replacement') or '')
        if not replacement:
            return False
        if (str(issue.get('original') or '').casefold(), replacement) in getattr(self, '_term_edit_gone_pairs', ()):
            return True
        return any(name in replacement for name in gone)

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
        # Only what needs doing is worth a line over the sentences; which libraries are used stands in their panel.
        self.scope_banner.setVisible(empty or bool(home) and not getattr(self, '_scope_dismissed', False))

    def _focus_term_input(self):
        self.show_library(True)
        self.rail_tabs[0].click()
        self.term_input.setFocus()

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
        # Typing filters the terms already listed. They change only with the library scope.
        if snapshot is not getattr(self, '_term_list_snapshot', None):
            self._term_list_snapshot = snapshot
            self._rebuild_term_items(snapshot)
        shown = self.term_list.filter(self.term_filter.text().strip().casefold())
        if snapshot is None:
            self.term_count.setText("")
        else:
            bind_text(self.term_count, '{shown} / {total} 个', shown=shown, total=self.term_list.count())

    def _rebuild_term_items(self, snapshot):
        from .term_editing import library_terms
        held = getattr(self, '_term_records', (None, ()))
        records = () if snapshot is None else held[1] if held[0] is snapshot else library_terms(snapshot)
        self.term_list.set_terms(records, self._session_added_labels)
        self.term_list.lead(getattr(self, '_term_hits', {}))
        self._schedule_suspicious()
        self._sync_term_actions()

    def _current_term(self):
        item = self.term_list.currentItem()
        if item is None or item.isHidden():
            self._set_status(tr("请先选一个词条"))
            return None
        return item.data(Qt.ItemDataRole.UserRole + 1)

    def _selected_term_records(self, *, quiet=False):
        """The selected terms (several with Ctrl / Shift), else the current one."""
        records = [item.record for item in self.term_list.selected_items()]
        if records:
            return records
        item = self.term_list.currentItem()
        if item is None or item.isHidden():
            if not quiet:
                self._set_status(tr("请先选一个词条"))
            return []
        return [item.record]

    def _sync_term_actions(self):
        """删除 / 停用 name how many terms they act on; 停用 becomes 启用 for disabled terms."""
        if not hasattr(self, 'term_toggle'):
            return
        records = self._selected_term_records(quiet=True)
        count = len(records)
        enable = bool(records) and all(not getattr(r, 'enabled', True) for r in records if not r.builtin)
        if count > 1:
            bind_text(self.term_delete, '删除 {count}', count=count)
            bind_text(self.term_toggle, '启用 {count}' if enable else '停用 {count}', count=count)
        else:
            bind_text(self.term_delete, '删除')
            bind_text(self.term_toggle, '启用' if enable else '停用')
        self.term_toggle.setEnabled(any(not r.builtin for r in records) if records else True)
        self.term_edit.setEnabled(count <= 1)
        for button in (self.term_find, self.term_edit, self.term_toggle, self.term_delete):
            button.setVisible(count == 1 or count > 1 and button in (self.term_toggle, self.term_delete))
        self.term_undo.setVisible(bool(self._library_edits))
        self.term_actions.setVisible(bool(records or self._library_edits))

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
        records = self._selected_term_records()
        if len(records) == 1:
            self._delete_term_record(records[0])
        elif records:
            self._delete_term_records(records)

    def _delete_term_record(self, record):
        import subtitle_core as legacy
        from .term_editing import edit_term
        try:
            self._term_saved(edit_term(legacy, record, delete=True), DELETED_MESSAGE, count=1, names=record.canonical)
        except (ValueError, OSError) as exc:
            self._set_status(str(exc))

    def _delete_term_records(self, records):
        """Several terms (2026-12-10): one write, one 撤销修改."""
        import subtitle_core as legacy
        from .term_batch import delete_terms
        try:
            edit = delete_terms(legacy, records)
        except (ValueError, OSError) as exc:
            self._set_status(str(exc))
            return
        if not edit:
            self._set_status(tr("所选词条已不在词库里，请刷新后再看"))
            return
        self._term_saved(edit, DELETED_MESSAGE, count=edit.count, names=_short_names(edit.names))

    def _toggle_current_terms(self):
        records = [r for r in self._selected_term_records() if not r.builtin]
        if records:   # 启用 only when every one of them is disabled
            self._set_terms_enabled(records, all(not getattr(r, 'enabled', True) for r in records))

    def _set_terms_enabled(self, records, enabled):
        """停用 / 启用 terms (``correction_enabled``): kept in the library; one 撤销修改."""
        import subtitle_core as legacy
        from .term_batch import set_terms_enabled
        try:
            edit = set_terms_enabled(legacy, records, enabled)
        except (ValueError, OSError) as exc:
            self._set_status(str(exc))
            return
        if not edit:
            self._set_status(tr("所选词条已经是这个状态"))
            return
        self._term_saved(edit, ENABLED_MESSAGE if enabled else DISABLED_MESSAGE, count=edit.count,
                         names=_short_names(edit.names))

    # suspicious terms (2026-12-10) ------------------------------------------
    def _show_suspicious_only(self, only):
        shown = self.term_list.show_marked_only(only)
        self._fill_terms()
        if only:
            self._set_status(tr("只显示 {count} 个可疑词条；可多选后点「删除」或「停用」", count=shown))

    def _schedule_suspicious(self):
        timer = getattr(self, '_suspicious_timer', None)
        if timer is None:
            timer = self._suspicious_timer = QTimer(self)
            timer.setSingleShot(True)
            timer.setInterval(150)
            timer.timeout.connect(self._refresh_suspicious)
        timer.start()

    def _refresh_suspicious(self):
        """Mark the terms worth a second look: in the term list (可疑) and on their proposals."""
        from .term_batch import lexicon_ready, reason_texts, rejection_counts, suspicious_terms, term_word_reasons
        from .proofread_rules import DECISIONS_KEY
        snapshot = self._snapshot
        records = [self.term_list.item(i).record for i in range(self.term_list.count())]
        # lexicon_ready() also *starts* dictionary loading. An empty list
        # never needs it. Keep this auxiliary check out of scrolling and
        # the page transition without delaying any proofreading results.
        if records and self.isVisible():
            from ..playback.playback_gc_budget import recent_gui_interaction
            from ..design.transitions import motion_playing
            if recent_gui_interaction(.35) or motion_playing():
                self._schedule_suspicious()
                return
        ready = bool(records) and lexicon_ready()
        held = getattr(self, '_suspicious_words', None)
        if held is None or held[0] is not snapshot or held[1] != ready:
            words = {(r.library_id, r.canonical): term_word_reasons(r.canonical, r.aliases)
                     for r in records if not r.builtin and getattr(r, 'enabled', True)}
            held = self._suspicious_words = (snapshot, ready, {k: v for k, v in words.items() if v})
        live, _studio = self._live_project()
        decisions = (getattr(live, 'studio_state', None) or {}).get(DECISIONS_KEY) if live is not None else None
        found = suspicious_terms([r for r in records if getattr(r, 'enabled', True)],
                                 hits=getattr(self, '_term_hits', {}), rejections=rejection_counts(decisions),
                                 captions=len(self._rows), words=held[2])
        texts = {key: reason_texts(reasons) for key, reasons in found.items()}
        count = self.term_list.set_marked(texts)
        self.term_suspicious.setText(tr("可疑 {count}", count=count))
        self.term_suspicious.setVisible(bool(count) or self.term_suspicious.isChecked())
        flags = {name: "；".join(reasons) for (_library, name), reasons in texts.items()}
        if flags != getattr(self.list, 'suspicious_terms', {}):
            self.list.suspicious_terms = flags
            self.list.update()
        if self.term_list.marked_only():
            self._fill_terms()

    def _term_flag_menu(self, cue_id, index, global_pos):
        """可疑词条 on a proposal, or 词条「X」… under its 详情: what to do with the term."""
        from .proofread_speed_review import find_term_record_for_issue
        row = self._by_id.get(cue_id)
        if row is None or not 0 <= index < len(row["issues"]):
            return
        issue = row["issues"][index]
        group = group_of(row, index, self._terms, self.stutter_toggle.isChecked()) or {}
        record = None
        for name in (group.get("name"), group.get("formed"), issue.get("replacement")):
            if name:
                record = find_term_record_for_issue(self._snapshot, name, issue.get("original", ""))
                if record is not None and record.canonical == name:
                    break
        if record is None:
            self._set_status(tr("这条建议不是来自所选词库里的词条"))
            return
        self._show_term_menu(record, issue.get("original", ""), global_pos)

    def _show_term_menu(self, record, alias, global_pos):
        from PySide6.QtWidgets import QMenu
        menu = QMenu(self)
        menu.setObjectName("proofreadMenu")
        reasons = self.term_list.reasons.get((record.library_id, record.canonical), ())
        head = tr("词条「{name}」", name=record.canonical) + (
            "：" + "、".join(record.aliases) if record.aliases else "")
        title = menu.addAction(head)
        title.setEnabled(False)
        for reason in reasons:
            note = menu.addAction("⚠ " + reason)
            note.setEnabled(False)
        menu.addSeparator()
        delete = menu.addAction(tr("从词库删除「{name}」（可撤销）", name=record.canonical))
        delete.triggered.connect(lambda _=False, rec=record: self._delete_term_record(rec))
        if not record.builtin:
            off = menu.addAction(tr("停用「{name}」：留在词库，不再纠错（可撤销）", name=record.canonical))
            off.triggered.connect(lambda _=False, rec=record: self._set_terms_enabled([rec], False))
        if alias and any(a.casefold() == alias.casefold() for a in record.aliases):
            drop = menu.addAction(tr("只删别名「{alias}」，保留「{name}」", alias=alias, name=record.canonical))
            drop.triggered.connect(lambda _=False, rec=record, a=alias: self._remove_term_alias(rec, a))
        edit = menu.addAction(tr("编辑词条…"))
        edit.triggered.connect(lambda _=False, rec=record: self._edit_term_record(rec))
        find = menu.addAction(tr("在词库里找到它"))
        find.triggered.connect(lambda _=False, rec=record: self._reveal_term(rec))
        from ..app.ui_zoom import apply_to
        apply_to(menu)
        self._show_menu(menu, global_pos)

    def _reveal_term(self, record):
        if self.term_list.marked_only() and (record.library_id, record.canonical) not in self.term_list.reasons:
            self.term_suspicious.setChecked(False)
        self.term_filter.setText(record.canonical)
        item = next((self.term_list.item(i) for i in range(self.term_list.count())
                     if self.term_list.item(i).key() == (record.library_id, record.canonical)), None)
        if item is not None:
            self.term_list.setCurrentItem(item)
            self.term_list.scrollTo(self.term_list.currentIndex())
        self._focus_term_list()

    def _focus_term_list(self):
        self.show_library(True)
        self.rail_tabs[0].click()
        self.term_list.setFocus()

    def _remove_term_alias(self, record, alias):
        """1-click removal of a single mis-triggering alias right from a caption suggestion."""
        import subtitle_core as legacy
        from .proofread_speed_review import remove_alias_from_term
        try:
            change = remove_alias_from_term(legacy, record, alias)
            self._term_saved(change)
            self._set_status(tr("已删掉误判别名「{alias}」（保留「{name}」），全片误判建议已刷新",
                                alias=alias, name=record.canonical), undo=self._undo_term_edit)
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
            if not self.toast.isVisible():      # what was just done keeps its 撤销
                self._set_status(tr("没有要改的了"))
            return
        self.list.walk_to(nxt)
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
        if idx is None and option_slot < 0 and (moves := moves_of(row)):
            self._move_answered(cue_id, moves[0]["id"], True)
            return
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
        if not self._unresolved(row) and (moves := moves_of(row)):
            self._move_answered(cue_id, moves[0]["id"], False)
            return
        self._dismiss_group(cue_id, 0)
        self._jump_next_pending(False)

    def _term_saved(self, change, message=None, **params):
        self._library_edits.append(change)
        self.term_undo.setEnabled(True)
        self._after_term_change(message, **params)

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
        self._sync_term_actions()
        self._after_term_change(UNDONE_MESSAGE)

    def _after_term_change(self, message=None, **params):
        removed = self._refresh_after_term_edit()
        self._notify_library_changed()
        self._set_status(tr(message, removed=removed, **params) if message else
                         tr("词库已保存，待处理建议已刷新；字幕正文保持原值。可撤销词库修改。"),
                         undo=self._undo_term_edit if self._library_edits and message != UNDONE_MESSAGE else None)

    def _term_clicked(self, item):
        if item is None or QApplication.keyboardModifiers() & (Qt.KeyboardModifier.ControlModifier
                                                               | Qt.KeyboardModifier.ShiftModifier):
            return      # picking several terms to delete or 停用: the caption search stays
        value = str(item.data(Qt.ItemDataRole.UserRole) or "")
        script = self._glossary_script()
        if script:
            from ..subtitle_rules.chinese_script import convert_text
            value = convert_text(value, script)  # finds the name in 繁體 captions
        if self.replace_bar.isHidden():
            self.show_find(True, focus=False)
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
        # The worker still owns queued GUI deliveries until finished() drops it.
        if self._worker is not None:
            self._generation += 1
            self._cancel_queued_ai()
            self._queued = None
            self._worker.token.cancel()
            if self._worker_ai:
                self._worker.finish_ai_stage('cancelled')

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

    def _cancel_queued_ai(self):
        if self._queued is None or not self._queued[0]:
            return False
        self._queued = self._queued_local
        self._queued_local = None
        self._queued_owner = None
        self.ai_review_outcome = 'cancelled'
        self._set_busy(False)
        project_id, self._queued_project_id = self._queued_project_id, ''
        if project_id:
            from ..storage.project_stage_history import record_stage
            record_stage(project_id, 'proofread', 'cancelled')
        return True

    def _cancel_run(self):
        if self._cancel_queued_ai():
            self._set_status(tr("已取消 {what}；已有建议和你的修改都保留", what=tr("AI 校对")))
            return
        if self._worker is not None:
            self._worker.user_cancelled = True
            self._cancel_worker()
            if self._worker_ai:
                self.ai_review_outcome = 'cancelled'
            self._set_status(tr("已取消 {what}；已有建议和你的修改都保留", what=tr("AI 校对") if self._worker_ai else tr("匹配")))

    def _queue(self, use_ai, cue_ids):
        if self._queued is None:
            self._queued = (bool(use_ai), None if cue_ids is None else set(cue_ids))
            return
        # A local rematch must never widen an already authorised AI request.
        if self._queued[0] and not use_ai:
            local = self._queued_local
            ids = set() if local is None else local[1]
            self._queued_local = (False, None if ids is None or cue_ids is None else ids | set(cue_ids))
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
        if getattr(self, '_pending_sentences', None):
            self._choose_failed_review(wanted)
            return
        if wanted:
            self._run(True, wanted, retry_failed=True)

    def _clear_sentence_retry(self):
        self._pending_sentences.clear()
        self._uncertain_sentences.clear()
        self._sentence_remarks = 0

    def _restore_sentence_retry(self):
        from .sentence_review_checkpoint import restore
        from .proofread_moves import request_lines
        project, _ = self._live_project()
        if project is None or self.ai_stand_in is not None:
            return
        # On a project switch the previous thread may still be draining.
        # It owns no part of the newly opened document.
        if self._worker is not None and self._worker_ai and not self._worker.token.is_cancelled:
            return
        # Avoid materializing a long list (including lock checks) on a cold
        # project with no incomplete review. The cache holds only hashes.
        def eligible():
            yield from request_lines(self, self._by_id)

        pending, unknown = restore(project, self._project_path, eligible())
        if not pending and not unknown:
            return
        for row in request_lines(self, pending) if pending else ():
            self._pending_sentences[row[0]] = (row, self._cue_versions.get(row[0], 0))
        self._uncertain_sentences.update(unknown)
        self.retry_ai_button.setVisible(bool(self._pending_sentences or self._failed_review_targets))
        self._set_status(tr("已恢复上次的整句检查范围，未发送新请求") + self._sentence_status())

    def _sentence_retry_lines(self, wanted, texts):
        from .proofread_moves import request_lines
        project, _ = self._live_project()
        if project is None:
            return []
        positions = {cue.id: (cue.speaker_id or '', cue.start_ms, cue.end_ms) for cue in project.cues}
        visible = set(self._shown_cue_ids()) if self._hidden_speakers else set(wanted)
        return [row for row in request_lines(self, visible.intersection(wanted))
                if row[1:4] == positions.get(row[0]) and row[-1] == texts.get(row[0]) and
                self._pending_sentences.get(row[0]) == (row, self._cue_versions.get(row[0], 0))]

    def _choose_failed_review(self, words):
        """A word retry must not authorise another sentence pass, or vice versa."""
        from PySide6.QtWidgets import QMenu
        self.list.commit_pending_edit()
        live, _ = self._live_project()
        if live is None or self.ai_stand_in is not None:
            return
        generation = self._generation
        texts = {entry.key: entry.text for entry in self._text_entries(live)}
        sentences = {row[0] for row in self._sentence_retry_lines(self._pending_sentences, texts)}
        if not sentences and not words:
            self._set_status(tr("待重试的整句已更改、隐藏或锁定，没有发送请求"))
            return

        def retry(keys, mode):
            if generation == self._generation and self._live_project()[0] is live:
                self._run(True, keys, retry_failed=mode)

        menu = QMenu(self)
        if sentences:
            label = tr("只重试整句建议（{count} 句，可能收费）", count=len(sentences))
            menu.addAction(label, lambda: retry(sentences, 'sentences'))
        if words:
            label = tr("只重试逐字校对（{count} 条，可能收费）", count=len(words))
            menu.addAction(label, lambda: retry(words, True))
        button = self.retry_ai_button
        self._show_menu(menu, button.mapToGlobal(button.rect().bottomLeft()))
        menu.deleteLater()

    def _sentence_status(self):
        pieces = []
        if self._sentence_remarks:
            pieces.append(tr("建议合并、切开或删除 {count} 句", count=self._sentence_remarks))
        if self._pending_sentences:
            pieces.append(tr("整句建议 {count} 句未完成，可单独重试", count=len(self._pending_sentences)))
        if self._uncertain_sentences:
            pieces.append(tr("整句建议 {count} 句受理情况不明，未重发", count=len(self._uncertain_sentences)))
        return ''.join(' · ' + piece for piece in pieces)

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
            for move in row.get('moves') or ():
                move['reviewed'] = False
            row['review_retained'] = row['review_dismissed'] = False
        from .proofread_retention import review_state
        self._review_round_id = review_state(project)['round_id']
        self._clear_sentence_retry()
        self._filter_context = None
        self._persist_soon(project, studio)
        self._run(use_ai, cue_ids)

    def _run(self, use_ai, cue_ids=None, *, retry_failed=False):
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
            if use_ai:
                # The runtime admits one review at a time. Bind the waiting action now,
                # including its own scope, without borrowing the older worker's project.
                project, _ = self._live_project()
                if project is None:
                    return
                self._queued_project_id = project.project_id if self.ai_stand_in is None else ''
                if not self._queued or not self._queued[0]:
                    self._queued_local = self._queued
                self._queued_owner = (id(project), str(project.project_id))
                self._queued_retry = retry_failed
                self._queued = (True, None if cue_ids is None else set(cue_ids))
                self._checks_pending = False
                self.ai_review_outcome = ''
                self.ai_progress_bar.setRange(0, 0)
                self._set_busy(True)
                self._set_status(join_text((tr("AI 校对"), tr("排队中"))))
            else:
                self._queue(False, cue_ids if not self._worker_scope_all else None)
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
        from .proofread_retention import review_state
        round_at_run = review_state(live)['round_id']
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
        view._review_project_path = self._project_path
        worker = _ReviewThread(view, wanted, review_snapshot, settings, bool(use_ai), self,
                               stand_in=self.ai_stand_in if use_ai else None)
        # The two receipts never confer authority to repeat the other request.
        if use_ai and not retry_failed:
            from .proofread_moves import request_lines
            worker.lines = request_lines(self, wanted)
        elif use_ai and retry_failed == 'sentences':
            worker.sentence_only = True
            worker.lines = self._sentence_retry_lines(wanted, texts_at_run)
            if not worker.lines or self.ai_stand_in is not None:
                worker.deleteLater()
                self._set_status(tr("待重试的整句已更改、隐藏或锁定，没有发送请求"))
                return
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
            if generation != self._generation or worker.token.is_cancelled:
                return
            current, _studio_now = self._live_project()
            if current is None or (id(current), str(current.project_id)) != project_identity:
                return
            if round_at_run and review_state(current)['round_id'] != round_at_run:
                return
            if (self._selected_ids() != self._library_ids or self._snapshot is None
                    or self._snapshot.digest != self._snapshot_digest):
                return
            chunk_scope = set(chunk) if scope is None else set(chunk) & scope
            self._show_result(result, current, use_ai, texts_at_run, chunk_scope, versions_at_run,
                              revisions_at_run, context_versions_at_run, ai_source_note=ai_source_note)

        delivered_hits = 0

        def ready(result, chunk=None):
            nonlocal delivered_hits
            if generation != self._generation or worker.token.is_cancelled:
                return
            if result is None:  # a chunked local match: every chunk was shown as it arrived
                self._set_status(self._local_match_status(tr("已按词库匹配 {checked} 条字幕（本地，未使用 AI）", checked=len(wanted))))
                return
            current, _studio_now = self._live_project()
            if current is None or (id(current), str(current.project_id)) != project_identity:
                self._set_status(tr("工程已切换，丢弃了旧的校对结果"))
                return
            if round_at_run and review_state(current)['round_id'] != round_at_run:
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
            applicable = scope if chunk is None else chunk[0]
            shown = self._show_result(result, current, use_ai, texts_at_run, applicable, versions_at_run, revisions_at_run,
                                      context_versions_at_run, ai_source_note=ai_source_note)
            if generation != self._generation or worker.token.is_cancelled:
                return
            # The offline tutorial does not publish an AI stage or a billable count.
            if use_ai and worker.stand_in is None:
                delivered_hits += shown
            if chunk is not None and chunk[1] < len(wanted):
                self._set_status(tr("正在显示校对建议（{done}/{total}）…", done=chunk[1], total=len(wanted)))
                return
            if use_ai:
                state = (result.receipt or {}).get('run_state')
                if (getattr(self, '_pending_sentences', ()) or getattr(self, '_uncertain_sentences', ())) and state != 'failed':
                    state = 'partial'
                self.ai_review_outcome = state if state in {'partial', 'failed'} else 'complete'
                total_suggestions = delivered_hits + sentence_count
                outcome = state if state in {'partial', 'failed'} else ('suggestion' if total_suggestions else 'unchanged')
                worker.finish_ai_stage(outcome, suggested=total_suggestions, checked=len(wanted))

        def show_slice(result, chunk, acknowledged):
            try:
                if not worker.token.is_cancelled:
                    ready(result, chunk)
            finally:
                # Give pending paint/input a turn before another result.
                QTimer.singleShot(0, acknowledged.set)

        def failed(message):
            if generation != self._generation:
                return
            if use_ai:
                self.ai_review_outcome = 'cancelled' if message == "cancelled" else 'failed'
                worker.finish_ai_stage(self.ai_review_outcome)
            if message == "cancelled":
                self._set_status(tr("已取消 {what}；已有建议和你的修改都保留", what=tr("AI 校对") if use_ai else tr("匹配")))
            else:
                self._set_status(tr("没有生成建议：{reason}", reason=str(message)[:200]))

        def retire_unfinished():
            if (worker.user_cancelled and self._worker is worker and self._generation == generation + 1
                    and self._live_project()[0] is live
                    and (not round_at_run or review_state(live)['round_id'] == round_at_run)):
                # Only the unsubmitted suffix is known to be safe. A response
                # still on its way at cancellation need not have been free.
                for i, row in enumerate(worker.lines):
                    key = row[0]
                    if key in settled_sentences:
                        continue
                    if i < worker.sentences_started:
                        self._pending_sentences.pop(key, None)
                        self._uncertain_sentences.add(key)
                    else:
                        self._pending_sentences[key] = (row, versions_at_run.get(key, 0))
                self.retry_ai_button.setVisible(bool(self._pending_sentences or getattr(self, '_failed_review_targets', ())))
                self._set_status(tr("已取消，保留已完成的建议") + self._sentence_status())

        def finished():
            responsive_background(False)
            # A rejected generation never reached the final GUI callback.
            worker.finish_ai_stage('cancelled')
            worker.deleteLater()
            if self._worker is not worker:
                return  # a newer job owns the busy state and queued work
            self._worker = None
            self._worker_ai = False
            self._set_busy(False)
            if getattr(worker, 'sentence_checkpoint_error', False):
                self._set_status(tr("整句检查进度未能保存。请先核对已收到的建议，再决定是否重试。"))
            after, self._after_local_match = getattr(self, '_after_local_match', None), None
            if after is not None:
                after()
            if self._queued is not None:
                (queued_ai, queued_ids), self._queued = self._queued, None
                self._queued_project_id = ''
                if not queued_ai:
                    self._run(False, queued_ids)
                    return
                owner, self._queued_owner = self._queued_owner, None
                local, self._queued_local = self._queued_local, None
                current, _ = self._live_project()
                if current is None or owner != (id(current), str(current.project_id)):
                    return
                self._run(True, queued_ids, retry_failed=self._queued_retry)
                if local is not None:
                    self._run(False, local[1])

        sentence_rows = {row[0]: row for row in worker.lines}
        settled_sentences = set()
        sentence_checked = sentence_count = 0

        def about_sentences(found, failures):
            nonlocal sentence_checked, sentence_count
            current, _studio_now = self._live_project()
            if (generation != self._generation or worker.token.is_cancelled or current is None
                    or (id(current), str(current.project_id)) != project_identity
                    or (round_at_run and review_state(current)['round_id'] != round_at_run)):
                return
            from .proofread_moves import show
            done = getattr(failures, 'completed', set())
            retryable = getattr(failures, 'retryable', set())
            keys = done | retryable | getattr(failures, 'uncertain', set())
            if not keys and failures:
                keys = set(sentence_rows) - settled_sentences
            settled_sentences.update(keys)
            self._uncertain_sentences.difference_update(keys)
            self._uncertain_sentences.update(keys - done - retryable)
            for key in keys:
                self._pending_sentences.pop(key, None)
                if key in retryable:
                    self._pending_sentences[key] = (sentence_rows[key], versions_at_run.get(key, 0))
            count = show(self, found, texts_at_run, done, versions=versions_at_run, inputs=worker.lines) if done else 0
            self._sentence_remarks += count
            sentence_count += count
            sentence_checked += len(done)
            word_failures = getattr(self, '_failed_review_targets', ())
            self.retry_ai_button.setVisible(bool(self._pending_sentences or word_failures))
            if worker.sentence_only and len(settled_sentences) == len(sentence_rows):
                incomplete = bool(self._pending_sentences or self._uncertain_sentences)
                state = 'partial' if incomplete and sentence_checked else 'failed' if incomplete else 'complete'
                self.ai_review_outcome = 'partial' if word_failures and state == 'complete' else state
                worker.finish_ai_stage(state if incomplete else ('suggestion' if sentence_count else 'unchanged'),
                                       suggested=sentence_count, checked=sentence_checked)
                self._ai_status = tr("整句建议已核对 {count} 句", count=sentence_checked) + self._sentence_status()
                if word_failures:
                    self._ai_status += tr(" · 逐字校对仍有 {count} 条未完成", count=len(word_failures))
                self._set_status(self._ai_status)

        if use_ai and not retry_failed:
            self._sentence_remarks = 0
        worker.sentences_ready.connect(about_sentences)
        worker.progress.connect(progress)
        worker.partial.connect(_window_first(partial))
        worker.ai_slice.connect(_window_first(show_slice))
        worker.ready.connect(_window_first(ready))
        worker.failed.connect(failed)
        if worker.lines:
            worker.finished.connect(retire_unfinished)
        worker.finished.connect(finished)
        responsive_background(True)
        worker.start()

    def _set_busy(self, busy):
        for button in (self.local_button, self.ai_button, self.retry_ai_button):
            button.setEnabled(not busy)
        paid = busy and (self._worker_ai or bool(self._queued and self._queued[0]))
        moved = self.ai_button.isHidden() != paid
        self.cancel_button.setVisible(paid)
        self.ai_button.setVisible(not paid)
        self.ai_progress_bar.setVisible(paid)
        if moved:
            self._fit_soon()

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
        conflict_keys = {item['target_id'] for item in getattr(self, '_term_conflicts', ())}
        targets = self._text_lookup(project, scope=None if scope is None else set(scope) | conflict_keys)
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
        edit_policy = self._effective_edit_policy()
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
            if not proposal_changes(issue, current[hit.cue_id]):
                continue
            issue['content_evidence_verified'] = bool(getattr(hit, 'content_evidence_verified', False))
            issue['_allow_punctuation'] = edit_policy['punctuation']
            # A known whole-word alias remains a glossary correction even
            # when its spelling contains a repeated character.
            from ..subtitle_rules.chinese_script import fold
            held = getattr(self, '_name_index', None)
            if held is None or held[0] is not self._snapshot:
                held = self._name_index = (self._snapshot, *_library_names(self._snapshot))
            written = fold(hit.replacement).casefold()
            libraries = list(held[1].get(written, ()))
            issue['lexical'] = bool(libraries and not whole_repetition(hit.original,hit.replacement))
            issue['cleanup'] = repetition_cleanup(issue, current[hit.cue_id])
            if hit.source == "local_confirmed":
                libraries = list(held[2].get((written, fold(hit.original).casefold()), ()))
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
        # Stage counts cover current corrections, not discarded edits or diagnostic rows.
        shown_hits = sum(len(items) for key, items in fresh.items() if key not in failed_targets)
        from ..studio.studio_text_tools import TextOccurrence
        for pending in receipt.get("pending_rows", ()):
            if scope is not None and pending.get('cue_id') not in scope:
                continue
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
            new = []
            seen = {issue_key(row['cue_id'], issue) for issue in keep if issue['checked'] or issue.get('application_parts')}
            for issue in sorted(fresh.get(row["cue_id"], ()), key=lambda item: PRIORITY.get(item["kind"], 8)):
                key = issue_key(row["cue_id"], issue)
                if key in seen:
                    continue
                if issue['kind'] in {'suspect', 'merge'}:
                    seen.add(key)
                issue["context"] = _context(row["base"], *issue["span"])
                new.append(issue)
            new.sort(key=lambda item: (item["span"][0], PRIORITY.get(item["kind"], 8)))
            candidates = [issue for issue in new + keep if issue['stale'] or proposal_changes(issue, row['base'])]
            row['issues'] = []
            for index, parts in distinct_proposals(row['base'], candidates, range(len(candidates))).items():
                issue = candidates[index]
                if len(parts) > 1:
                    issue['source_kinds'] = proposal_kinds(candidates, parts)
                    sources = []
                    for part in parts:
                        provenance = dict(candidates[part].get('provenance') or {})
                        for source in provenance.pop('sources', []) + [provenance]:
                            if source and source not in sources:
                                sources.append(source)
                    issue['provenance'] = dict(issue.get('provenance') or {}, sources=sources)
                row['issues'].append(issue)
            self._apply_decisions(row, decisions)
        if use_ai:
            errors = receipt.get("request_errors") or ()
            ok, fallback = receipt.get("successful_cues", 0), receipt.get("fallback_cues", 0)
            failed = {row.get('cue_id') for row in receipt.get('failed_cues', ())} & set(self._by_id)
            if errors and not failed:
                failed = set(texts_at_run) if scope is None else set(scope)
            previous_failures = set(getattr(self, '_failed_review_targets', ()))
            self._failed_review_targets = ((previous_failures-set(scope)) if scope is not None else set()) | failed
            self.retry_ai_button.setVisible(bool(self._failed_review_targets or self._pending_sentences))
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
            status += self._sentence_status()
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
        # The words just changed were looked up again by themselves: nobody asked, so nothing is said about it.
        self._set_status(f"{flash}\n{status}" if flash else status,
                         quiet=not use_ai and scope is not None and not flash and not dropped)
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
            if (scope is None or item['target_id'] in scope) and still_valid(item['target_id'])
            and targets[item['target_id']].source_text == item['source_reference']]
        self._term_conflicts_project = id(project)
        self.term_conflicts_button.setVisible(bool(self._term_conflicts))
        if self._term_conflicts:
            bind_text(self.term_conflicts_button, '查看术语冲突（{count}）…', count=len(self._term_conflicts))
        # An updated suggestion can leave the active filter. Keep an inline
        # draft mounted until the user commits or cancels it.
        if self.list.editing():
            self._hold_row(self.list.editing())
        self._apply_filter(cue_ids=scope)
        return shown_hits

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
        key = getattr(self, '_playing_row_key', cue_id)
        self.list.playing = (key, state) if state else ("", "")
        self.dock.listen.say("停" if state in {"loading", "playing"} else "听")
        self.dock.listen.icon_name = "fa5s.pause" if state in {"loading", "playing"} else "fa5s.play"
        self.picture.follow_player(state, key, self._player.last_plan)
        self.list.update()

    # misc -------------------------------------------------------------
    def _set_status(self, text, *, undo=None, quiet=False):
        """What just happened, over the tools. ``undo`` takes it back when that is not the page's own 撤销;
        ``quiet``: work of the page's own, which never covers the answer to something the user did."""
        stack = self._live_stack()
        step = stack.index() if stack is not None else 0
        told = getattr(self, "_told_step", None)
        edited = told is not None and step > told and stack.canUndo()
        if quiet and self.toast.isVisible():
            return
        self._told_step = step
        self._toast_undo = undo
        bind_text(self.status_label, text or "")
        if quiet:
            self.toast.hide()
            return
        self.toast.say(undo=bool(undo or edited), stay=self._worker is not None and self._worker_ai)
        self.stage.lay_out()

    def _take_back(self):
        (getattr(self, "_toast_undo", None) or self._undo)()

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
        self._cancel_worker()
        self._queued = None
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
        self.picture.shutdown()
        reader, self._reader = getattr(self, '_reader', None), None
        for thread in [*getattr(self, "_stutter_threads", ()), *((reader,) if reader is not None else ())]:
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
