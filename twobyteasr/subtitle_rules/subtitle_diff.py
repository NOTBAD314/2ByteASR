"""Comparing a caption track with an external subtitle file (2026-12-09).

``align`` pairs current captions with external rows in time order: every pair
inside a time window is scored by text similarity and time overlap, and the
heaviest chain that keeps both sides in order wins (a weighted longest
increasing subsequence, so an inserted or dropped line does not shift every
pair after it). Pairs are then classified as text-only, time-only, both or
the same; unpaired current captions are "deleted" (the external file does not
have them) and unpaired external rows are "added".

Pure Python; the Studio dialog builds one undoable ``ReplaceCuesCommand``
from the accepted items.
"""
from __future__ import annotations

import bisect
import html
import re
import unicodedata
from dataclasses import dataclass
from difflib import SequenceMatcher
from typing import Iterable, Sequence

TEXT, TIME, BOTH, ADDED, DELETED, SAME = "text", "time", "both", "added", "deleted", "same"
KIND_LABELS = {TEXT: "仅文本", TIME: "仅时间", BOTH: "文本和时间", ADDED: "新增", DELETED: "删除", SAME: "相同"}
WINDOW_MS = 8000
TIME_TOLERANCE_MS = 40
_PUNCT = re.compile(r"[\s\W_]+", re.UNICODE)


@dataclass(frozen=True)
class Line:
    start_ms: int
    end_ms: int
    text: str
    id: str = ""


@dataclass
class DiffItem:
    kind: str
    current: Line | None
    external: Line | None
    similarity: float = 0.0

    @property
    def start_delta(self) -> int:
        return (self.external.start_ms - self.current.start_ms) if self.current and self.external else 0

    @property
    def end_delta(self) -> int:
        return (self.external.end_ms - self.current.end_ms) if self.current and self.external else 0

    @property
    def at_ms(self) -> int:
        line = self.current or self.external
        return line.start_ms if line else 0


def normalized(text: str) -> str:
    return _PUNCT.sub("", unicodedata.normalize("NFKC", str(text or "")).casefold())


def similarity(a: str, b: str) -> float:
    na, nb = normalized(a), normalized(b)
    if not na and not nb:
        return 1.0
    if not na or not nb:
        return 0.0
    if na == nb:
        return 1.0
    matcher = SequenceMatcher(None, na, nb, autojunk=False)
    if matcher.real_quick_ratio() < 0.2 or matcher.quick_ratio() < 0.2:
        return 0.0
    return matcher.ratio()


def overlap(a: Line, b: Line) -> float:
    inter = min(a.end_ms, b.end_ms) - max(a.start_ms, b.start_ms)
    union = max(a.end_ms, b.end_ms) - min(a.start_ms, b.start_ms)
    return max(0.0, inter / union) if union > 0 else 0.0


def _pair_score(a: Line, b: Line) -> float:
    text = similarity(a.text, b.text)
    time = overlap(a, b)
    if text >= 0.6 or time >= 0.5 or (text >= 0.3 and time > 0):
        return 0.65 * text + 0.35 * time + 0.05
    return 0.0


class _MaxTree:
    """Prefix maximum over positions (Fenwick tree) with the argmax kept alongside."""

    def __init__(self, size: int):
        self.size = size
        self.best = [(0.0, -1)] * (size + 1)

    def update(self, position: int, value: tuple[float, int]) -> None:
        position += 1
        while position <= self.size:
            if value[0] > self.best[position][0]:
                self.best[position] = value
            position += position & -position

    def query(self, position: int) -> tuple[float, int]:
        """Max over positions ``< position``."""
        result = (0.0, -1)
        while position > 0:
            if self.best[position][0] > result[0]:
                result = self.best[position]
            position -= position & -position
        return result


def align(current: Sequence[Line], external: Sequence[Line], *, window_ms: int = WINDOW_MS,
          tolerance_ms: int = TIME_TOLERANCE_MS) -> list[DiffItem]:
    current = sorted(current, key=lambda line: (line.start_ms, line.end_ms))
    external = sorted(external, key=lambda line: (line.start_ms, line.end_ms))
    starts = [line.start_ms for line in external]
    pairs: list[tuple[int, int, float]] = []
    for i, line in enumerate(current):
        lo = bisect.bisect_left(starts, line.start_ms - window_ms)
        hi = bisect.bisect_right(starts, line.end_ms + window_ms)
        for j in range(lo, hi):
            score = _pair_score(line, external[j])
            if score > 0:
                pairs.append((i, j, score))
    # Heaviest chain with strictly increasing i and j. Process pairs by i, and within
    # one i by descending j so two pairs of the same current line never chain.
    pairs.sort(key=lambda row: (row[0], -row[1]))
    tree = _MaxTree(len(external))
    chain_score: list[float] = []
    parent: list[int] = []
    for index, (i, j, score) in enumerate(pairs):
        before, link = tree.query(j)
        chain_score.append(before + score)
        parent.append(link)
        tree.update(j, (before + score, index))
    chosen: dict[int, tuple[int, float]] = {}
    if pairs:
        _total, link = tree.query(len(external))
        while link >= 0:
            i, j, _score = pairs[link]
            chosen[i] = (j, similarity(current[i].text, external[j].text))
            link = parent[link]
    used = {j for j, _sim in chosen.values()}
    items: list[DiffItem] = []
    for i, line in enumerate(current):
        if i not in chosen:
            items.append(DiffItem(DELETED, line, None))
            continue
        j, sim = chosen[i]
        other = external[j]
        text_changed = line.text.strip() != other.text.strip()
        time_changed = (abs(other.start_ms - line.start_ms) > tolerance_ms
                        or abs(other.end_ms - line.end_ms) > tolerance_ms)
        kind = BOTH if text_changed and time_changed else TEXT if text_changed else TIME if time_changed else SAME
        items.append(DiffItem(kind, line, other, sim))
    for j, other in enumerate(external):
        if j not in used:
            items.append(DiffItem(ADDED, None, other))
    items.sort(key=lambda item: (item.at_ms, 0 if item.current else 1))
    return items


def counts(items: Iterable[DiffItem]) -> dict[str, int]:
    out = {kind: 0 for kind in KIND_LABELS}
    for item in items:
        out[item.kind] += 1
    return out


def char_diff_html(old: str, new: str, *, removed: str = "#e5484d", inserted: str = "#30a46c") -> tuple[str, str]:
    """(old with deletions marked, new with insertions marked) as HTML fragments."""
    matcher = SequenceMatcher(None, old or "", new or "", autojunk=False)
    left, right = [], []
    for op, a1, a2, b1, b2 in matcher.get_opcodes():
        a, b = html.escape(old[a1:a2]), html.escape(new[b1:b2])
        if op == "equal":
            left.append(a)
            right.append(b)
            continue
        if a:
            left.append(f'<span style="color:{removed};text-decoration:line-through">{a}</span>')
        if b:
            right.append(f'<span style="color:{inserted};font-weight:600">{b}</span>')
    return "".join(left).replace("\n", "<br>"), "".join(right).replace("\n", "<br>")


def seconds_delta(ms: int) -> str:
    if not ms:
        return "0"
    return f"{'+' if ms > 0 else '−'}{abs(ms) / 1000:.3f} s"


def accepted_cues(cues: Sequence, items: Iterable[DiffItem], *, track_id: str, new_id) -> list:
    """The project's cue list with the accepted items applied (cue objects are copied, never mutated)."""
    import copy

    from ..projects.studio_project import StudioCue
    changes: dict[str, DiffItem] = {}
    deleted: set[str] = set()
    added: list = []
    for item in items:
        if item.kind in (TEXT, TIME, BOTH) and item.current is not None:
            changes[item.current.id] = item
        elif item.kind == DELETED and item.current is not None:
            deleted.add(item.current.id)
        elif item.kind == ADDED and item.external is not None:
            line = item.external
            cue = StudioCue(new_id(), int(line.start_ms), max(int(line.start_ms) + 1, int(line.end_ms)),
                            line.text, speaker_id=track_id, original_text=line.text)
            cue.validate()
            added.append(cue)
    out = []
    for cue in cues:
        if cue.id in deleted:
            continue
        item = changes.get(cue.id)
        if item is None:
            out.append(cue)
            continue
        row = copy.deepcopy(cue)
        if item.kind in (TEXT, BOTH):
            row.text = item.external.text
        if item.kind in (TIME, BOTH):
            row.start_ms = int(item.external.start_ms)
            row.end_ms = max(row.start_ms + 1, int(item.external.end_ms))
        row.validate()
        out.append(row)
    if added:
        out.extend(added)
    return out
