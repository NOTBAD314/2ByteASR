"""The captions of the proofread page as large words that run on, one sentence one block (2026-12-22).

User (three rounds of drafts, 甲 picked): the old list put one caption on a line with a wide empty column
beside it, so little was seen and the eyes went back and forth. Here the sentences follow each other like
a page of a book. A pause starts a new passage; the passage being read is lit and the others stay quiet.
Only the sentence being looked at shows its remarks, in the bubble the program always had.

``CaptionBlocks`` keeps the rows, the marks, the bubble, the editor and the signals of
``CaptionReviewList``; where things stand, how they are painted and what the mouse does are its own:

- ``V`` picks (drag for words, Ctrl / Shift for several sentences), ``C`` cuts where it is clicked, ``B``
  joins: hold a sentence and slide left or right over its neighbours.
- ``spans`` are the passages (first and last slot), ``heights`` / ``offsets`` their places. Passages out of
  sight are only estimated from the widths of their letters; what is on screen is measured before painting.
"""
from __future__ import annotations

import math
import re
import time
from bisect import bisect_right
from collections import Counter
from dataclasses import dataclass, replace

from PySide6.QtCore import QEasingCurve, QPointF, QRectF, Qt, QTimer, QVariantAnimation, Signal
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QApplication

from ..design.home_colours import Face, home_colours, mix
from ..design.plate_paint import draw_glyph
from ..i18n import tr
from .proofread_caption_list import (CaptionReviewList, _font_advance_cache, _heavy, _theme, blend_hex, legible,
                                     line_units, mark_colors, paint_runs, wrap_units)

PAUSE_MS = 800              # a longer pause starts a new passage, once this one has something in it ...
FULL, FULL_LETTERS = 6, 44  # ... so many sentences, or about a line of letters; until then it is only a wider gap
SILENCE_MS = 8000           # so long a silence always does
LONG, LONG_PAUSE_MS = 16, 300   # a passage of this many sentences ends at the next short pause
LONGEST = 24
THIN = 9                    # so many lone sentences share one passage
STAND = 0.36                # the passage being read stands this far down the page
_TOKEN = re.compile(r"[A-Za-z0-9_]+ *|.", re.S)     # as ``line_units`` cuts plain text

MOVE_LABELS = {"join": "建议合并", "cut": "建议切开", "drop": "建议删除"}


@dataclass(frozen=True)
class PageLook:
    """The page's own colours, from the theme's (``home_colours``)."""
    paper: str
    line: str
    ink: str
    soft: str
    calm: str       # a sentence of another passage
    lit: str        # a sentence of the passage being read
    other: str      # somebody else is speaking
    dim: str        # words of another passage
    chosen: Face    # the sentence being looked at
    tool: Face      # what the merge tool holds, the knife


def page_look() -> PageLook:
    home, theme = home_colours(), _theme()
    paper = mix(home.calm.ground, "#ffffff", 0.6) if home.light else mix(home.window, home.calm.ground, 0.66)
    lit = home.calm.cell
    calm = mix(paper, lit, 0.45)
    other = mix(paper, home.chosen.face, 0.18)
    dim = legible(mix(home.ink, calm, 0.34), calm, theme, 4.6)
    return PageLook(paper, home.calm.line, home.ink, home.calm.soft, calm, lit, other, dim, home.chosen, home.main)


def moves_of(row):
    """The open remarks about a sentence as a whole (proofread_moves)."""
    return [move for move in row.get("moves") or () if not move.get("reviewed")]


def _fit(text, room, advance):
    """``text`` in parts that each fit ``room``: words stay whole when they can."""
    parts, part = [], ""
    for token in _TOKEN.findall(text):
        if part and advance(part + token) > room:
            parts.append(part)
            part = ""
        if len(token) > 1 and advance(token) > room:
            for letter in token:
                if part and advance(part + letter) > room:
                    parts.append(part)
                    part = ""
                part += letter
        else:
            part += token
    return [*parts, part] if part or not parts else parts


def _folded(units, room, advances):
    """A changed run longer than a line (a sentence rewritten as a whole) goes on in the next lines, each with
    its part of the other wording under it; what is left over of that is only told by its length."""
    top, low = advances
    folded = []
    for unit in units:
        if unit["mark"] is None and len(unit["top"]) < 8 or (top(unit["top"]) <= room and low(unit["below"]) <= room):
            folded.append(unit)
            continue
        above, below, start = _fit(unit["top"], room, top), _fit(unit["below"], room, low), unit["start"]
        if len(below) > len(above):
            last = "".join(below[len(above) - 1:])
            while last and low(last + "…") > room:
                last = last[:-1]
            below = [*below[:len(above) - 1], last + "…"]
        for index, part in enumerate(above):
            folded.append(dict(unit, top=part, below=below[index] if index < len(below) else "",
                               start=start, end=start + len(part)))
            start += len(part)
    return folded


class _Fonts:
    """The letters of one line of a block: the caption, or its translation under it."""

    __slots__ = ("top", "top_metrics", "low", "low_metrics", "advances", "line", "below", "pad")

    def __init__(self, base, top_px, low_px, line, below, pad):
        self.top = QFont(base)
        self.top.setPixelSize(top_px)
        self.low = QFont(base)
        self.low.setPixelSize(low_px)
        self.low.setWeight(QFont.Weight.Bold)
        self.top_metrics, self.low_metrics = QFontMetricsF(self.top), QFontMetricsF(self.low)
        self.advances = _font_advance_cache(self.top_metrics), _font_advance_cache(self.low_metrics)
        self.line, self.below, self.pad = line, below, pad


class _Text:
    __slots__ = ("row", "column", "x", "y", "layout")

    def __init__(self, row, column, x, y, layout):
        self.row, self.column, self.x, self.y, self.layout = row, column, x, y, layout


class _Block:
    __slots__ = ("slot", "x", "y", "w", "h", "tag", "tag_w", "texts", "line")

    def __init__(self, slot):
        self.slot, self.x, self.y, self.w, self.h = slot, 0.0, 0.0, 0.0, 0.0
        self.tag, self.tag_w, self.texts, self.line = "", 0.0, [], 0


class _Passage:
    """Where everything of one passage stands, from the passage's own top left corner."""
    __slots__ = ("key", "blocks", "under", "height")


class CaptionBlocks(CaptionReviewList):
    BODY_PX, BELOW_PX, SMALL_PX, LABEL_PX = 25, 18, 15, 14.5
    CHANGE_PX, CHIP_PX = 17, 14.5
    BUBBLE, CIRCLE, CHIP, WORD_BUTTON, MARK_LINE = 42, 30, 30, 32, 2.5
    OPEN_STATUS = False         # the bubble's colour already says whether it is sure
    ADDED_LABEL = False         # the green ground says it; a label would stand on the next line of sentences

    current_changed = Signal(str)
    tool_changed = Signal(str)
    cut_requested = Signal(str, int)            # cue_id, position in its text
    join_requested = Signal(object)             # cue ids from first to last
    join_blocked = Signal(str)                  # why the merge tool cannot go on
    neighbour_requested = Signal(bool)          # Shift+Q / Shift+W: join with the one before / after
    delete_requested = Signal()
    insert_committed = Signal(str, str)         # preceding sentence, new text
    range_picked = Signal(object)               # cue ids of a run of sentences
    picks_cleared = Signal()
    move_answered = Signal(str, str, bool)      # cue_id, remark id, taken
    places_changed = Signal()                   # what floats over the page has to follow

    def __init__(self, parent=None):
        self._current = ""
        self._inserting = False
        self._draft_size = None
        self._ready = False
        self.spans, self._span_of, self.pool = [], [], None
        self._thin = set()              # passages made of lone sentences: the time stands in the block
        self._main_speaker = None
        self._placed = {}
        self._pictures = {}         # passage -> (what it shows, how it looks, its hit boxes, letters, texts)
        self._plain = {}                # text -> width in the caption's letters
        self.tool = "v"
        self.inset = 0                  # room the find bar takes at the top
        self.slip = None                # a widget under the sentence in place of its remarks
        self._hover_slot = -1
        self._knife = None              # (cue_id, position)
        self._fuse = None               # the merge tool's hold: anchor, end
        self._pulse = None              # (cue_id, when) of the sentence just joined
        self._grounds = {}
        super().__init__(parent)
        self.setMinimumHeight(200)
        self.setAccessibleName(tr("字幕"))
        self._ready = True
        self._walk = QVariantAnimation(self)
        self._walk.setDuration(240)
        self._walk.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._walk.setStartValue(0.0)
        self._walk.setEndValue(1.0)
        self._walk.valueChanged.connect(self._walk_step)
        self._walk_from, self._walk_to = 0, ""
        self._pulse_timer = QTimer(self)
        self._pulse_timer.setInterval(15)
        self._pulse_timer.timeout.connect(self._pulse_step)

    # ---- sizes ----------------------------------------------------------------
    def _metrics(self):
        before = getattr(self, "_metrics_key", None)
        super()._metrics()
        if before == self._metrics_key and hasattr(self, "_fonts"):
            return
        z = self._z
        base = self.font()
        self._fonts = (_Fonts(base, z(25), z(18), z(38), z(34), z(3)),
                       _Fonts(base, z(18), z(15), z(28), z(28), z(3)))
        self._use(0, True)
        self.tag_font = _heavy(QFont(base))
        self.tag_font.setPixelSize(z(14))
        self.tag_metrics = QFontMetricsF(self.tag_font)
        self.time_font = QFont(base)
        self.time_font.setPixelSize(z(15))
        self.ISSUE = z(self.BUBBLE)
        self.DETAIL = int(self.small_metrics.height() + z(6))
        self.ACTION = z(42)
        self.editor.setFont(self._fonts[0].top)
        self._placed.clear()
        self._plain.clear()

    def _z(self, value):
        return max(1, round(value * (self._zoom or 1)))

    def _use(self, column, full):
        """The painting helpers of the old list read these; ``full`` = with the replacements under the words."""
        face = self._fonts[column]
        self.body, self.body_metrics, self.below, self.below_metrics = face.top, face.top_metrics, face.low, face.low_metrics
        self._layout_advances = face.advances
        self.LINE, self.BELOW, self.MARK_PAD = face.line, face.below, face.pad if full else 0

    def _columns(self):
        """(left edge of the times, left edge of the sentences, width of the sentences)"""
        z, wide = self._z, self.width()
        room = wide - z(20)
        gap = z(22) if room >= z(1100) else z(16)
        times = z(70) if room >= z(620) else z(54)
        side = z(20) if room >= z(1100) else z(10)
        column = min(room - 2 * side - times - gap, max(z(1090), 0.66 * wide))
        column = max(z(220), round(column))
        left = max(z(6), round((room - times - gap - column - z(24)) / 2))     # whole pixels: letters stay sharp
        return left, left + times + gap, column

    def _column_width(self):
        return self._columns()[2]

    def column_geometry(self):
        _times, left, wide = self._columns()
        return [(left, wide)]

    def _top(self):
        return self.inset + self._z(30)

    # ---- what is listed ----------------------------------------------------------
    @property
    def current(self):
        return self._current

    @current.setter
    def current(self, cue_id):
        cue_id = str(cue_id or "")
        if cue_id == self._current:
            return
        if not self._ready or not self.spans:
            self._current = cue_id
            return
        anchor = self._anchor(cue_id)
        before = self._span_index(self._current)
        self._current = cue_id
        self._remeasure({before, self._span_index(cue_id)}, anchor)
        self.current_changed.emit(cue_id)

    def _span_index(self, cue_id):
        slot = self.slot_of(cue_id)
        return self._span_of[slot] if 0 <= slot < len(self._span_of) else -1

    @property
    def rows(self):
        return self._rows

    @rows.setter
    def rows(self, rows):
        if getattr(self, "spans", None) and rows is not self._rows:
            self._moved = self.leave_rows()     # what is laid out counts in the old ones
        self._rows = rows

    def set_rows(self, rows, visible=None):
        self._placed.clear()
        self.pool = None
        super().set_rows(rows, visible)

    def set_visible(self, visible, gaps=None, changed_ids=None, pool=None):
        """``visible``: the rows that match; ``pool``: the rows that may stand around them (nobody hidden).
        Whole passages are shown, so a remark is read among the sentences around it."""
        visible, pool = list(visible), None if pool is None else list(pool)
        same_pool = pool == self.pool
        if changed_ids is not None and same_pool and self.visible == visible and self._raw_gaps == dict(gaps or {}):
            if changed_ids:
                self._remeasure({self._span_index(cue_id) for cue_id in changed_ids}, self._anchor())
                self._serial += 1
                self.update()
            return
        self._raw_gaps = dict(gaps or {})
        self.visible, self.pool = visible, pool
        anchor, self._moved = self._anchor() if self.spans else self._moved, None
        _slots, self.gaps = self._make_slots(visible, dict(gaps or {}))
        self.slots = _slots if pool is None or pool == visible else self._make_slots(pool, {})[0]
        self._cut_passages()
        self._slot_by_key = {}
        for slot, members in enumerate(self.slots):
            for index in members:
                if index is not None:
                    self._slot_by_key.setdefault(self.rows[index]["cue_id"], slot)
        self._layout_rows()
        self._restore_anchor(anchor)

    _raw_gaps = _moved = None

    def leave_rows(self):
        """The captions are about to be other ones: what stands where, for ``_restore_anchor``."""
        anchor = self._anchor() if self.spans else None
        self.slots, self.spans, self.visible, self.pool = [], [], [], None
        self._span_of, self._slot_by_key, self._thin = [], {}, set()
        self._placed.clear()
        self._selection = self._fuse = self._knife = self._press = None
        self._layout_cache.clear()
        self._height_cache.clear()
        return anchor

    def _cut_passages(self):
        rows, slots = self.rows, self.slots
        spans, start, last_end, letters = [], 0, None, 0
        for slot, (left, right) in enumerate(slots):
            row = rows[left if left is not None else right]
            begins = row.get("start_ms", 0)
            if last_end is not None:
                pause, size = begins - last_end, slot - start
                full = size >= FULL or letters >= FULL_LETTERS
                if pause > (PAUSE_MS if full else SILENCE_MS) or size >= LONG and pause > LONG_PAUSE_MS or size >= LONGEST:
                    spans.append((start, slot))
                    start, letters = slot, 0
            letters += len(row["base"])
            last_end = max(last_end or 0, row.get("end_ms", begins))
        if slots:
            spans.append((start, len(slots)))
        if self.pool is not None and self.pool != self.visible:
            wanted = set(self.visible)
            kept, order = [], []
            for a, b in spans:
                if any(left in wanted or right in wanted for left, right in slots[a:b]):
                    kept.append((len(order), len(order) + b - a))
                    order.extend(slots[a:b])
            self.slots, spans = order, kept
        self._thin = set()
        if len(spans) > 1:
            joined = []
            for a, b in spans:
                few = b - a < 3
                if few and joined and joined[-1][2] and a - joined[-1][0] < THIN:
                    joined[-1] = (joined[-1][0], b, True)
                else:
                    joined.append((a, b, few))
            spans = [(a, b) for a, b, _few in joined]
            self._thin = {index for index, (_a, _b, few) in enumerate(joined) if few}
        self.spans = spans
        self._span_of = [index for index, (a, b) in enumerate(spans) for _slot in range(a, b)]
        count = Counter(rows[self._primary(slot)].get("speaker_id") for slot in range(len(self.slots)))
        self._main_speaker = count.most_common(1)[0][0] if count else None
        self._placed.clear()

    def adjacent(self, slot):
        """Whether nothing stands between ``slot`` and the next one in the project."""
        if not 0 <= slot < len(self.slots) - 1:
            return False
        ends = [index for index in self.slots[slot] if index is not None]
        begins = [index for index in self.slots[slot + 1] if index is not None]
        groups = {self.rows[index].get("group_id", self.rows[index]["cue_id"]) for index in (*ends, *begins)}
        return all(self.rows[index].get("group_id", self.rows[index]["cue_id"]) in groups
                   for index in range(min(ends), max(begins)))

    # ---- places -----------------------------------------------------------------
    def _width_of(self, text):
        width = self._plain.get(text)
        if width is None:
            advance = self._fonts[0].advances[0]
            width = self._plain[text] = sum(advance(token) for token in _TOKEN.findall(text))
            if len(self._plain) > 60000:
                self._plain.clear()
        return width

    def _tag_of(self, slot):
        row = self.rows[self._primary(slot)]
        name = row.get("speaker", ("", ""))[0] if row.get("speaker_id") != self._main_speaker else ""
        if self._span_of[slot] in self._thin:
            stamp = clock(row.get("start_ms", 0))
            return f"{stamp}  {name}" if name else stamp
        return name

    def _rest_before(self, slot):
        """How much wider the gap before this sentence is when there was a pause."""
        if self._span_of[slot] in self._thin:
            return 0
        pause = self.rows[self._primary(slot)].get("start_ms", 0) - self.rows[self._primary(slot - 1)].get("end_ms", 0)
        return self._z(14) if pause > PAUSE_MS else 0

    def _estimate(self, index, column):
        """The height of a passage nobody has looked at, from its letters alone."""
        z = self._z
        pad, across, down, high = 2 * z(15), z(10), z(12), z(48)
        if self.paired:
            high += self._fonts[1].line
        x = lines = 0
        extra = 0
        a, b = self.spans[index]
        for slot in range(a, b):
            row = self.rows[self._primary(slot)]
            wide = self._width_of(row["base"]) + pad
            if self._main_speaker != row.get("speaker_id") or index in self._thin:
                wide += self.tag_metrics.horizontalAdvance(self._tag_of(slot)) + z(9)
            if wide > column:
                extra += int((wide - pad) // max(1, column - pad)) * self._fonts[0].line
                wide = column
            x += self._rest_before(slot) if x else 0
            if not lines or x + wide > column + .5:
                lines += 1
                x = 0
            x += wide + across
        return lines * high + max(0, lines - 1) * down + extra + z(30)

    def _layout_rows(self, previous=None, changed_ids=None):
        self._pictures.clear()
        self._metrics()
        column = self._column_width()
        self._layout_width = column
        self.heights = [self._estimate(index, column) for index in range(len(self.spans))]
        self._stack()
        self._sync_bar()
        self._measure_viewport_rows()
        self.columns_changed.emit()
        self._serial += 1
        self.update()

    def _stack(self):
        offsets, y = [0], 0
        for height in self.heights:
            y += height
            offsets.append(y)
        self.offsets = offsets

    def _remeasure(self, spans, anchor):
        """These passages have changed (or are lit, or no longer lit); ``anchor`` stays where it was."""
        changed, column, near = False, self._column_width(), set(self._on_screen())
        near.update(self._span_index(cue_id) for cue_id in (anchor and anchor[0], self._current) if cue_id)
        for index in spans:
            if 0 <= index < len(self.spans):
                if index in near:
                    height = self._place(index).height
                else:       # out of sight: laid out when it is scrolled to
                    self._placed.pop(index, None)
                    height = self._estimate(index, column)
                if height != self.heights[index]:
                    self.heights[index], changed = height, True
        if changed:
            self._stack()
        self._sync_bar()
        self._restore_anchor(anchor)
        self._measure_viewport_rows()
        self._serial += 1
        self.update()

    def _measure_viewport_rows(self):
        if not self.spans or getattr(self, "_measuring", False):
            return
        self._measuring = True
        try:
            for _again in range(4):
                anchor, changed = self._anchor(), False
                for index in self._on_screen():
                    height = self._place(index).height
                    if height != self.heights[index]:
                        self.heights[index], changed = height, True
                if not changed:
                    break
                self._stack()
                self._sync_bar()
                self._restore_anchor(anchor)
        finally:
            self._measuring = False

    def _on_screen(self):
        """Indexes of the passages that reach into the page."""
        top = self._offset - self._top()
        first = max(0, bisect_right(self.offsets, top) - 1)
        last = min(len(self.spans), max(first + 1, bisect_right(self.offsets, top + self.height())))
        return range(first, last)

    _sure = None        # the passages already looked at in this repaint: nothing changes under it

    def _place(self, index):
        if self._sure is not None and index in self._sure and index in self._placed:
            return self._placed[index]
        place = self._laid_out(index)
        if self._sure is not None:
            self._sure.add(index)
        return place

    def _laid_out(self, index):
        a, b = self.spans[index]
        current = self.slot_of(self._current)
        lit = a <= current < b
        column = self._column_width()
        key = [column, lit, current if lit else -1, index in self._thin, self._main_speaker,
               self.slip is not None and lit, self._draft_size if lit else None]
        for slot in range(a, b):
            for row, _column in self._members(slot):
                key.append(self._row_key(row, 0))
                if row.get("moves"):
                    key.append(tuple((move["id"], bool(move.get("reviewed"))) for move in row["moves"]))
        if lit and self.slip is not None:
            key.append((self.slip.sizeHint().width(), self.slip.sizeHint().height()))
        known = self._placed.get(index)
        if known is not None and known.key == key:
            return known
        place = _Passage()
        place.key, place.under = key, []
        z = self._z
        across, down = z(10), z(12)
        blocks, line, x, y, number = [], [], 0.0, 0.0, 0

        def close():
            nonlocal y, line, number
            bottom = max(block.y + block.h for block in line)
            mine = next((block for block in line if block.slot == current), None) if lit else None
            if mine is not None:
                place.under, low = self._place_under(mine, line, column)
                bottom = max(bottom, low)
            y = bottom + down
            line, number = [], number + 1

        for slot in range(a, b):
            block = self._block(slot, lit, column)
            x += self._rest_before(slot) if line else 0
            if line and x + block.w > column + .5:
                close()
                x = 0.0
            block.x, block.y, block.line = x, y, number
            x += block.w + across
            line.append(block)
            blocks.append(block)
        if line:
            close()
        place.blocks, place.height = blocks, y - down + z(30)
        self._placed[index] = place
        while len(self._placed) > 200:
            self._placed.pop(next(iter(self._placed)))
        return place

    def _block(self, slot, lit, column):
        z = self._z
        block = _Block(slot)
        block.tag = self._tag_of(slot)
        block.tag_w = self.tag_metrics.horizontalAdvance(block.tag) + z(9) if block.tag else 0.0
        inner = column - 2 * z(15) - block.tag_w
        y, wide = z(5), 0.0
        for row, side in self._members(slot):
            layout = self._words(row, side, lit, inner)
            block.texts.append(_Text(row, side, z(15) + block.tag_w, y, layout))
            y += sum(layout["heights"])
            wide = max(wide, layout["width"])
        block.w = max(z(60), wide + block.tag_w + 2 * z(15))
        block.h = y + z(5)
        return block

    def _words(self, row, side, full, room):
        """The lines of one text; ``full`` = the replacements stand under the marked words."""
        key = (self._row_key(row, int(room)), full, tuple(
            (move["id"], bool(move.get("reviewed")), tuple(move.get("at") or ())) for move in row.get("moves") or ()))
        name = row["cue_id"], side
        known = self._layout_cache.get(name)
        if known is not None and known[0] == key:
            return known[1]
        face = self._fonts[side]
        marks = self._block_marks(row, full)
        room, pad = max(room, 40.0), face.pad if full else 0
        lines = wrap_units(_folded(line_units(row["base"], marks), room - 2 * pad, face.advances), room,
                           face.top_metrics, face.low_metrics, pad, advances=face.advances)
        heights = [face.line + (face.below if full and any(
            unit["mark"] is not None and unit["below"] for unit in line) else 0) for line in lines]
        layout = dict(lines=lines, paint_lines=[paint_runs(line, face.advances[0]) for line in lines],
                      heights=heights, width=max((line[-1]["x"] + line[-1]["w"] for line in lines if line), default=0.0))
        self._layout_cache[name] = key, layout
        while len(self._layout_cache) > 2048:
            self._layout_cache.pop(next(iter(self._layout_cache)))
        return layout

    def _block_marks(self, row, full):
        text = row["base"]
        needle = self.find.get("needle")
        plain = not row["issues"] and row.get("origin", text) == text
        marks = [] if plain and not (needle and needle.casefold() in text.casefold()) else self._marks(row)
        looked_at = row["cue_id"] in self._current_keys()
        marks = [mark for mark in marks if looked_at or not mark["style"].startswith("dismissed")]
        for move in moves_of(row):
            marks.extend(dict(start=at, end=at, below="", style="cutline", ref=None)
                         for at in move.get("at") or () if move["kind"] == "cut" and 0 < at < len(text))
        if not full:
            marks = [dict(mark, below="") for mark in marks]
        return marks

    def _current_keys(self):
        slot = self.slot_of(self._current)
        return {row["cue_id"] for row, _side in self._members(slot)} if slot >= 0 else set()

    # ---- under the sentence being looked at ---------------------------------------
    def _under_entries(self, slot):
        """[(kind, row, value, width, height)] in the order they stand."""
        if self._draft_size is not None:
            return [("draft", None, None, *self._draft_size)]
        if self.slip is not None:
            size = self.slip.sizeHint()
            return [("slip", None, None, size.width(), size.height())]
        z, entries = self._z, []
        theme, colors = self._ground(page_look().paper, page_look().ink)
        for row, _side in self._members(slot):
            for group in self.groups(row):
                if group["state"] == "adopted":
                    continue
                entries.append(("group", row, group, self._bubble_sums(row, group, theme, colors)["natural"], self.ISSUE))
                if self._expansion_key(row, group["parts"][0]) in self.expanded or \
                        (row["cue_id"], group["parts"][0]) in self.expanded:
                    entries.extend(("detail", row, (group, line), self.small_metrics.horizontalAdvance(line["text"]) + z(60),
                                    self.WORD_BUTTON_H if line.get("manual") or line.get("term") else self.DETAIL)
                                   for line in self._detail_lines(row, group))
            for move in moves_of(row):
                entries.append(("move", row, move, self._move_sums(move)["natural"], self.ISSUE))
                if (row["cue_id"], move["id"]) in self.expanded:
                    entries.append(("why", row, move, self.small_metrics.horizontalAdvance(move["why"]) + z(40), self.DETAIL))
            for index, issue in self._visible_issues(row):
                if issue["kind"] == "suspect" and not issue["stale"] and not issue["reviewed"]:
                    entries.append(("suspect", row, index, z(640), self.ISSUE))
            if self.paired and row.get("translation_missing"):
                entries.append(("missing", row, None, z(160), self.DETAIL))
            if self._remember_action(row) is not None:
                entries.append(("remember", row, None, z(420), self.ACTION))
            if self._has_status(row):
                entries.append(("status", row, None, z(560), self.ISSUE))
        return entries

    @property
    def WORD_BUTTON_H(self):  # noqa: N802 - named like the sizes beside it
        return self._z(self.WORD_BUTTON + 6)

    def _place_under(self, block, line, column):
        """The remarks stand under their sentence. They may be wider than it without pushing the next one
        away, and move down only when they would touch a neighbour."""
        entries = self._under_entries(block.slot)
        if not entries:
            return [], block.y + block.h
        z = self._z
        wide = min(column, max(entry[3] for entry in entries))
        left = max(0.0, min(block.x, column - wide))
        top = block.y + block.h + z(8)
        for other in line:
            if other is not block and other.x < left + wide and other.x + other.w > left \
                    and other.y + other.h > top - z(4):
                top = other.y + other.h + z(8)
        places = []
        for kind, row, value, width, height in entries:
            places.append((kind, row, value, QRectF(left, top, min(width, column - left), height)))
            top += height + (z(6) if kind not in {"detail", "why"} else 0)
        return places, top

    def _move_sums(self, move):
        z = self._z
        label = tr(MOVE_LABELS[move["kind"]])
        text = {"join": lambda: tr("和下一句接成一句"), "cut": lambda: tr("分成 {count} 句", count=len(move["at"]) + 1),
                "drop": lambda: tr("删去这一句")}[move["kind"]]()
        chip = self.chip_metrics.horizontalAdvance(label) + z(18)
        words = self.change_metrics.horizontalAdvance(text) + z(6)
        detail = tr("详情")
        detail_w = self.label_metrics.horizontalAdvance(detail) + z(18)
        bubble = z(6) + chip + z(9) + words + z(8) + 2 * (z(self.CIRCLE) + z(6)) + z(2)
        return dict(label=label, text=text, chip=chip, words=words, detail=detail, bubble=bubble,
                    natural=bubble + z(6) + detail_w)

    # ---- scrolling ------------------------------------------------------------------
    def _sync_bar(self):
        self._serial += 1
        z = self._z
        total = self._top() + (self.offsets[-1] if self.offsets else 0) + z(110)
        self.bar.setRange(0, max(0, round(total - self.height())))
        self.bar.setPageStep(max(1, round((self.height() - self.inset) * 0.8)))
        self.bar.setSingleStep(z(60))
        self.bar.setVisible(total > self.height() and bool(self.spans))
        width = max(10, z(10))
        self.bar.setGeometry(self.width() - width - z(6), self.inset + z(22), width, max(0, self.height() - self.inset - z(44)))
        self._offset = self.bar.value()
        self._place_editor()
        self.places_changed.emit()

    def _scrolled(self, value):
        super()._scrolled(value)
        if self._ready:
            self.places_changed.emit()

    def resizeEvent(self, event):
        anchor = self._anchor() if self.spans else None
        if event.oldSize().width() != event.size().width():
            self._placed.clear()
            self._layout_rows()
        else:
            self._sync_bar()
        self._restore_anchor(anchor)

    def wheelEvent(self, event):
        from ..design.smooth_scroll import glide_wheel
        self._walk.stop()
        glide_wheel(self.bar, event, self._z(120))

    def set_inset(self, value):
        if value != self.inset:
            anchor = self._anchor() if self.spans else None
            self.inset = value
            self._sync_bar()
            self._restore_anchor(anchor)
            self.update()

    def _anchor(self, first=""):
        """What stays where it is on the screen: ``first``, else the sentence being looked at, else the topmost one."""
        for cue_id in (first, self._current):
            rect = self.rect_of(cue_id)
            if rect is not None and rect.bottom() > self.inset and rect.top() < self.height():
                return cue_id, rect.top(), ()
        spare = []
        for index in self._on_screen() if self.spans else ():
            place = self._placed.get(index)
            if place is None:
                spare.append((self.rows[self._primary(self.spans[index][0])]["cue_id"],
                              self._top() + self.offsets[index] - self._offset))
                continue
            for block in place.blocks:
                y = self._top() + self.offsets[index] + block.y - self._offset
                if y + block.h > self.inset + self._z(20):
                    spare.append((self.rows[self._primary(block.slot)]["cue_id"], y))
        return (spare[0][0], spare[0][1], tuple(spare[1:40])) if spare else None

    def _top_anchor(self):
        return self._anchor() if self.spans else None

    def _restore_anchor(self, anchor):
        if anchor is None:
            return
        for cue_id, y in ((anchor[0], anchor[1]), *anchor[2]):
            slot = self.slot_of(cue_id)
            if slot < 0:
                continue
            index = self._span_of[slot]
            place = self._place(index)
            if place.height != self.heights[index]:
                self.heights[index] = place.height
                self._stack()
                self._sync_bar()
            block = place.blocks[slot - self.spans[index][0]]
            self.bar.setValue(round(self._top() + self.offsets[index] + block.y - y))
            return

    def _passage_top(self, index):
        # A cached pixmap begins on a physical pixel. Use the same baseline
        # for live painting and hit testing when a sentence is selected.
        ratio = self.devicePixelRatioF()
        top = self._top() + self.offsets[index] - self._offset
        return round(top * ratio) / ratio

    def rect_of(self, cue_id):
        """The sentence's block on the page, or None; also right when it stands out of sight."""
        slot = self.slot_of(cue_id) if cue_id else -1
        if slot < 0 or slot >= len(self._span_of):
            return None
        index = self._span_of[slot]
        place = self._placed.get(index) or self._place(index)
        block = place.blocks[slot - self.spans[index][0]]
        return QRectF(self._columns()[1] + block.x, self._passage_top(index) + block.y,
                      block.w, block.h)

    def under_rect(self):
        """Where the remarks of the sentence being looked at (or the slip in their place) stand."""
        index = self._span_index(self._current)
        place = self._placed.get(index)
        if place is None or not place.under:
            return None
        rect = QRectF(place.under[0][3])
        for entry in place.under[1:]:
            rect = rect.united(entry[3])
        return rect.translated(self._columns()[1], self._passage_top(index))

    def _home_of(self, cue_id):
        """Where the bar stands when the passage of ``cue_id`` is read."""
        slot = self.slot_of(cue_id)
        if slot < 0:
            return self.bar.value()
        index = self._span_of[slot]
        block = self._place(index).blocks[slot - self.spans[index][0]]
        stand = self.inset + STAND * (self.height() - self.inset)
        top = self.offsets[index]
        if block.y + block.h > (self.height() - self.inset) * 0.42:
            top += block.y - self._z(60)        # far down a long passage
        return max(0, min(self.bar.maximum(), round(self._top() + top - stand)))

    def ensure_visible(self, cue_id):
        """Into the readable part of the page; nothing moves when it already stands there."""
        rect = self.rect_of(cue_id)
        if rect is None:
            return
        under = self.under_rect() if cue_id == self._current else None
        low = max(rect.bottom(), under.bottom() if under is not None else 0)
        if rect.top() >= self.inset + self._z(30) and low <= self.height() - self._z(100):
            return
        self._walk.stop()
        self._measure_viewport_rows()
        self.bar.setValue(self._home_of(cue_id))
        self._measure_viewport_rows()
        self.bar.setValue(self._home_of(cue_id))

    def walk_to(self, cue_id):
        """Make it the sentence being looked at and bring its passage to its place, gliding."""
        if self.slot_of(cue_id) < 0:
            return
        self.current = cue_id
        from ..design.ui_motion import reduced_motion
        if reduced_motion() or not self.isVisible() or abs(self._home_of(cue_id) - self.bar.value()) > 3 * self.height():
            self._walk.stop()
            for _twice in range(2):
                self.bar.setValue(self._home_of(cue_id))
                self._measure_viewport_rows()
            return
        self._walk.stop()
        self._walk_from, self._walk_to = self.bar.value(), cue_id
        self._walk.start()

    def _walk_step(self, value):
        if self.slot_of(self._walk_to) < 0:
            self._walk.stop()
            return
        self.bar.setValue(round(self._walk_from + (self._home_of(self._walk_to) - self._walk_from) * float(value)))

    def refresh_row(self, cue_id):
        if not cue_id:
            self._layout_rows()
            return
        self._remeasure({self._span_index(cue_id)}, self._anchor())

    # ---- what stands under a point ------------------------------------------------------
    def _block_at(self, pos, near=False):
        """The slot under ``pos``; ``near`` = the closest one of the same line."""
        top = pos.y() - self._top() + self._offset
        index = bisect_right(self.offsets, top) - 1
        if not 0 <= index < len(self.spans):
            return -1
        x, y = pos.x() - self._columns()[1], top - self.offsets[index]
        best, away = -1, 1e9
        for block in self._place(index).blocks:
            if block.y <= y < block.y + block.h:
                if block.x <= x < block.x + block.w:
                    return block.slot
                distance = min(abs(x - block.x), abs(x - block.x - block.w))
                if distance < away:
                    best, away = block.slot, distance
        return best if near else -1

    def _slot_at(self, y):
        """The first sentence of the line at ``y`` (page coordinates)."""
        top = y - self._top() + self._offset
        index = min(len(self.spans) - 1, max(0, bisect_right(self.offsets, top) - 1)) if self.spans else -1
        if index < 0:
            return -1
        place = self._place(index)
        return next((block.slot for block in place.blocks if block.y + block.h > top - self.offsets[index]),
                    place.blocks[-1].slot)

    def _text_rect(self, slot, row=None):
        cue_id = (self.rows[self._primary(slot)] if row is None else row)["cue_id"]
        rect = self.rect_of(cue_id)
        index = self._span_of[slot]
        block = self._place(index).blocks[slot - self.spans[index][0]]
        text = next((text for text in block.texts if text.row["cue_id"] == cue_id), block.texts[0])
        return QRectF(rect.left() + text.x, rect.top() + text.y, rect.width() - text.x - self._z(15),
                      self._fonts[text.column].line)

    def start_edit(self, cue_id, text, select=None, *, inserting=False):
        if self.slot_of(cue_id) < 0:
            return
        if self._inserting:
            self.commit_pending_edit()
        self._inserting = inserting
        self.editor.setPlaceholderText(tr("在后面插入一句") if inserting else "")
        super().start_edit(cue_id, text, select)
        if inserting:
            self.ensure_visible(cue_id)

    def _commit_edit(self):
        if not self._inserting:
            return super()._commit_edit()
        anchor = self._editing
        text = re.sub(r"[\r\n]+", " ", self.editor.text()).strip()
        self.cancel_edit()
        if anchor and text:
            self.insert_committed.emit(anchor, text)

    def _place_editor(self):
        if not self._editing:
            return
        slot = self.slot_of(self._editing)
        if slot < 0:
            self.cancel_edit()
            return
        z = self._z
        row = self.row_by_id(self._editing)
        rect = self._text_rect(slot, row)
        face = self._fonts[self._row_column(row)]
        self.editor.use_face(face.top, face.line)
        _times, left, column = self._columns()
        # The words stay where they stood; a long sentence goes on over as many lines as it takes.
        edge = z(7) + 2
        if self._inserting:
            # Reserve the same space as a remark so the editor covers neither
            # the preceding sentence's controls nor the next line of captions.
            natural = round(face.top_metrics.horizontalAdvance(self.editor.text())) + 2 * edge + z(12)
            width = min(column, z(300)) if natural <= z(300) else column
            high = self.editor.height_at(width - 2 * edge) + 4
            if self._draft_size != (width, high):
                self._draft_size = width, high
                self.refresh_row(self._editing)
            place = self.under_rect()
            if place is not None:
                self.editor.setGeometry(place.toRect())
            self.editor.raise_()
            return
        x = rect.left() - edge
        wide = max(rect.width() + 2 * edge, face.top_metrics.horizontalAdvance(self.editor.text()) + 2 * edge + z(12), z(240))
        wide = round(min(wide, left + column - x))
        self.editor.setGeometry(round(x), round(rect.top()) - 2, wide, self.editor.height_at(wide - 2 * edge) + 4)
        self.editor.raise_()

    # ---- mouse --------------------------------------------------------------------------
    _answered = False
    TAKES = frozenset({"check", "option", "ignore_group", "ignore", "move_yes", "move_no"})

    def set_tool(self, tool):
        tool = tool if tool in {"v", "c", "b"} else "v"
        self._knife = self._fuse = None
        if tool != self.tool:
            self.tool = tool
            self.clear_selection()
            self.tool_changed.emit(tool)
        self.setCursor(Qt.CursorShape.ArrowCursor)
        self.update()

    def mousePressEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton:
            return
        self._walk.stop()
        pos = event.position()
        target = self._target_at(pos)
        self._press = None
        self._answered = target is not None and target[0] in self.TAKES
        if self.editing() and (target is None or target[0] != "edit"):
            self.setFocus()             # the editor writes when it loses the focus
        if target is None:
            self._press = dict(ground=True, pos=QPointF(pos), dragging=False)
            self.setFocus()
            return
        action, cue_id, index = target
        if action not in self.TEXT_TARGETS and action != "block":
            self._act(action, cue_id, index, event)
            return
        self.setFocus()
        slot = self.slot_of(cue_id)
        if self.tool == "b":
            self._fuse = dict(anchor=slot, end=slot, pos=QPointF(pos), told=False)
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            self.update()
            return
        if self.tool == "c":
            place = self._knife_at(pos)
            if place is not None:
                self._knife = None
                self.cut_requested.emit(*place)
            return
        modifiers = event.modifiers()
        selection = self.selection()
        char = self._char_at(cue_id, pos, clamp=True) if action != "block" else None
        if modifiers & Qt.KeyboardModifier.ControlModifier:
            if not self.selected_rows and self._current and self._current != cue_id:
                self.range_picked.emit([self._current])
            self.row_toggled.emit(self.rows[self._primary(slot)]["cue_id"])
            self.update()
            return
        if modifiers & Qt.KeyboardModifier.ShiftModifier:
            if selection is not None and selection[0] == cue_id and char is not None:
                self._selection = (cue_id, self._selection[1], char)
                self.selection_changed.emit()
                self.update()
                return
            begin = self.slot_of(self._current)
            if begin >= 0:
                a, b = sorted((begin, slot))
                self.range_picked.emit([self.rows[self._primary(one)]["cue_id"] for one in range(a, b + 1)])
                self.update()
            return
        self._press = dict(pos=QPointF(pos), cue_id=cue_id, char=char, target=target, dragging=False,
                           lit=self._span_index(cue_id) == self._span_index(self._current))

    def _act(self, action, cue_id, index, event):
        """A button of the remarks was pressed."""
        row = self.row_by_id(cue_id)
        if action in {"check", "option"}:
            open_before = self._open_count(cue_id)
            self.issue_toggled.emit(cue_id, index)
            self._go_on(cue_id, open_before)
        elif action == "ignore_group":
            open_before = self._open_count(cue_id)
            self.group_ignored.emit(cue_id, index)
            self._go_on(cue_id, open_before)
        elif action == "ignore":
            self.group_dismissed.emit(cue_id, index)
        elif action in {"move_yes", "move_no"}:
            self.move_answered.emit(cue_id, str(index), action == "move_yes")
        elif action in {"detail", "move_why"} and row is not None:
            key = self._expansion_key(row, index) if action == "detail" else (cue_id, str(index))
            self.expanded.symmetric_difference_update({key})
            self.refresh_row(cue_id)
        elif action == "manual":
            self.group_manual.emit(cue_id, index)
            return
        elif action == "term_flag":
            self.term_flag_requested.emit(cue_id, index, event.globalPosition().toPoint())
            return
        elif action == "remember":
            self.remember_requested.emit(cue_id)
        elif action == "revert":
            self.revert_requested.emit(cue_id)
        elif action == "play":
            self.play_requested.emit(cue_id)
        elif action == "kind":
            pass
        if not self.editing():
            self.setFocus()
        self.update()

    def _open_count(self, cue_id):
        slot = self.slot_of(cue_id)
        if slot < 0:
            return 0
        return sum(len(moves_of(row)) + sum(group["state"] == "open" and not group["reviewed"] for group in self.groups(row))
                   for row, _side in self._members(slot))

    def _go_on(self, cue_id, open_before):
        """The last remark of a sentence was answered: the next one that has some is looked at."""
        if open_before and not self._open_count(cue_id):
            self.next_pending_requested.emit(False)

    def mouseMoveEvent(self, event):
        pos = event.position()
        if self._fuse is not None and event.buttons() & Qt.MouseButton.LeftButton:
            self._stretch(pos)
            return
        press = self._press
        if press is not None and event.buttons() & Qt.MouseButton.LeftButton:
            if press.get("ground"):
                return
            if not press["dragging"] and (pos - press["pos"]).manhattanLength() >= QApplication.startDragDistance():
                press["dragging"] = True
            if press["dragging"] and press["char"] is not None:
                caret = self._drag_caret(press["cue_id"], pos)
                if caret is not None:
                    self._selection = (press["cue_id"], press["char"], caret)
                    self.update()
            return
        slot = self._block_at(pos)
        if slot != self._hover_slot:
            self._hover_slot = slot
            self.update()
        target = self._target_at(pos)
        self._hover_target = target
        button = target is not None and target[0] not in self.TEXT_TARGETS and target[0] != "block"
        if self.tool == "c" and not button:
            knife = self._knife_at(pos)
            if knife != self._knife:
                self._knife = knife
                self.update()
            self.setCursor(Qt.CursorShape.BlankCursor if knife is not None else Qt.CursorShape.ArrowCursor)
        elif self.tool == "b" and not button:
            self.setCursor(Qt.CursorShape.OpenHandCursor if slot >= 0 else Qt.CursorShape.ArrowCursor)
        else:
            lit = target is not None and self._span_index(target[1]) == self._span_index(self._current)
            self.setCursor(Qt.CursorShape.PointingHandCursor if button or target is not None and target[0] == "mark" and lit
                           else Qt.CursorShape.ArrowCursor)
        tip = self._tip_for(target)
        if self.toolTip() != tip:
            self.setToolTip(tip)

    def _tip_for(self, target):
        if target is None or target[0] in {"text", "block"} or target[0].startswith("move"):
            return ""
        if target[0] == "mark" and self._span_index(target[1]) != self._span_index(self._current):
            return ""
        return super()._tip_for(target)

    def leaveEvent(self, event):
        self._hover_target, self._hover_slot, self._knife = None, -1, None
        self.update()

    def _knife_at(self, pos):
        """(cue_id, position) where a click with the razor cuts."""
        slot = self._block_at(pos)
        if slot < 0:
            return None
        row = self._members(slot)[0][0]
        place = self._char_at(row["cue_id"], pos, clamp=True)
        return (row["cue_id"], place) if place is not None and 0 < place < len(row["base"]) else None

    def _stretch(self, pos):
        """The merge tool's hold reaches to the sentence under the pointer; past the end of a line the
        sentences go on as if the line did."""
        fuse = self._fuse
        anchor = fuse["anchor"]
        end = self._block_at(pos)
        if end < 0:
            near = self._block_at(QPointF(pos.x(), pos.y()), near=True)
            if near < 0:
                near = fuse["end"]
            rect = self.rect_of(self.rows[self._primary(near)]["cue_id"])
            end, step = near, 0
            if pos.x() > rect.right():
                room, step = pos.x() - rect.right(), 1
            elif pos.x() < rect.left():
                room, step = rect.left() - pos.x(), -1
            while step and 0 <= end + step < len(self.slots):
                wide = self.rect_of(self.rows[self._primary(end + step)]["cue_id"]).width()
                if room < min(wide / 2, self._z(60)):
                    break
                end, room = end + step, room - wide
            if step and self._same_line(near, end) and end != near:
                end = near      # an ordinary gap between two sentences
        step = 1 if end >= anchor else -1
        reached = anchor
        while reached != end:
            between = reached if step > 0 else reached - 1
            if not self.adjacent(between):
                if not fuse["told"]:
                    fuse["told"] = True
                    self.join_blocked.emit(self._between_note(between))
                break
            reached += step
        if reached != fuse["end"]:
            fuse["end"] = reached
            self.update()

    def _same_line(self, a, b):
        first, second = (self.rect_of(self.rows[self._primary(slot)]["cue_id"]) for slot in (a, b))
        return abs(first.top() - second.top()) < 1

    def _between_note(self, slot):
        a = max(index for index in self.slots[slot] if index is not None)
        b = min(index for index in self.slots[slot + 1] if index is not None)
        pool = set(self.pool if self.pool is not None else self.visible)
        if any(index not in pool for index in range(a + 1, b)):
            return tr("中间有别人的话没显示，不能接起来")
        return tr("中间还有没列出来的句子，不能接起来")

    def fused_slots(self):
        if self._fuse is None:
            return range(0)
        a, b = sorted((self._fuse["anchor"], self._fuse["end"]))
        return range(a, b + 1)

    def mouseReleaseEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton:
            return
        if self._fuse is not None:
            run = self.fused_slots()
            self._fuse = None
            self.setCursor(Qt.CursorShape.OpenHandCursor)
            ids = [self.rows[self._primary(slot)]["cue_id"] for slot in run]
            self.update()
            if len(ids) > 1:
                self.join_requested.emit(ids)
            else:
                self.current = ids[0]
            return
        press, self._press = self._press, None
        if press is None:
            return
        if press.get("ground"):
            self.clear_selection()
            if self.selected_rows:
                self.picks_cleared.emit()
            return
        if press["dragging"]:
            if self.selection() is not None:
                self.current = press["cue_id"]
            self.selection_changed.emit()
            return
        self.clear_selection()
        if self.selected_rows:
            self.picks_cleared.emit()
        action, cue_id, index = press["target"]
        if press["lit"] and action == "mark" and isinstance(index, int) and index >= 0:
            self.current = cue_id
            self.issue_toggled.emit(cue_id, index)
        elif action == "find" and isinstance(index, int) and press["lit"]:
            self.current = cue_id
            self.hit_toggled.emit(cue_id, index)
        else:
            self.current = cue_id

    def mouseDoubleClickEvent(self, event):
        if self._answered:      # the first press answered a remark; what slid under the pointer has not been read
            self._answered = False
            return
        target = self._target_at(event.position())
        if event.button() != Qt.MouseButton.LeftButton:
            return
        if self.tool != "v" or target is None or target[0] not in {"text", "block", "kind", "find"}:
            self.mousePressEvent(event)
            return
        cue_id = target[1]
        char = self._char_at(cue_id, event.position())
        self._edit_caret = (cue_id, char) if char is not None else None
        self.edit_requested.emit(cue_id)

    def contextMenuEvent(self, event):
        pos = QPointF(event.pos())
        slot = self._block_at(pos)
        target = self._target_at(pos)
        if slot < 0:
            if target is None or not target[1]:
                return
            cue_id = target[1]
        else:
            cue_id = target[1] if target is not None and target[1] and self.slot_of(target[1]) == slot \
                else self.rows[self._primary(slot)]["cue_id"]
        self._menu_place = self._knife_at(pos)
        selection = self.selection()
        if selection is not None and selection[0] != cue_id:
            self.clear_selection()
        if self.selected_rows and cue_id not in self.selected_rows:
            self.picks_cleared.emit()
        self.current = cue_id
        self.context_requested.emit(cue_id, target if target is None or target[0] != "block" else ("text", cue_id, -1),
                                    event.globalPos())
        event.accept()

    _menu_place = None

    def cut_place(self):
        """(cue_id, position) between the two letters the menu was opened at, or None."""
        return self._menu_place

    def cancel_edit(self):
        anchor = self._editing if self._inserting else ""
        self._inserting = False
        self._draft_size = None
        super().cancel_edit()
        if anchor and self.slot_of(anchor) >= 0:
            self.refresh_row(anchor)

    # ---- keys ---------------------------------------------------------------------------
    def keyPressEvent(self, event):
        if self._editing:
            super().keyPressEvent(event)
            return
        key, mods = event.key(), event.modifiers() & ~Qt.KeyboardModifier.KeypadModifier
        plain = mods == Qt.KeyboardModifier.NoModifier
        tools = {Qt.Key.Key_V: "v", Qt.Key.Key_C: "c", Qt.Key.Key_B: "b"}
        if plain and key in tools:
            self.set_tool(tools[key])
        elif plain and key in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            self.delete_requested.emit()
        elif mods == Qt.KeyboardModifier.ShiftModifier and key in (Qt.Key.Key_Q, Qt.Key.Key_W):
            self.neighbour_requested.emit(key == Qt.Key.Key_Q)
        elif key == Qt.Key.Key_Escape and self._escape():
            pass
        elif plain and key in (Qt.Key.Key_Left, Qt.Key.Key_Right):
            self._step(1 if key == Qt.Key.Key_Right else -1)
        elif plain and key in (Qt.Key.Key_Up, Qt.Key.Key_Down):
            self._step_line(1 if key == Qt.Key.Key_Down else -1)
        elif plain and key in (Qt.Key.Key_Home, Qt.Key.Key_End) and self.slots:
            self.walk_to(self.rows[self._primary(0 if key == Qt.Key.Key_Home else len(self.slots) - 1)]["cue_id"])
        elif plain and key in (Qt.Key.Key_PageUp, Qt.Key.Key_PageDown):
            self.bar.setValue(self.bar.value() + (1 if key == Qt.Key.Key_PageDown else -1) * self.bar.pageStep())
        else:
            super().keyPressEvent(event)
            return
        event.accept()

    def _escape(self):
        """One step back: the hold, the words, the sentences picked, the tool."""
        if self._fuse is not None:
            self._fuse = None
            self.update()
        elif self._selection is not None:
            self.clear_selection()
        elif self.selected_rows:
            self.picks_cleared.emit()
        elif self.tool != "v":
            self.set_tool("v")
        else:
            return False
        return True

    def _step(self, by):
        if not self.slots:
            return
        slot = self.slot_of(self._current)
        slot = max(0, min(len(self.slots) - 1, slot + by if slot >= 0 else 0))
        self.clear_selection()
        self.walk_to(self.rows[self._primary(slot)]["cue_id"])

    def _step_line(self, by):
        """The sentence above or below, nearest to the middle of this one."""
        slot = self.slot_of(self._current)
        rect = self.rect_of(self._current)
        if slot < 0 or rect is None:
            self._step(by)
            return
        middle, line, best = rect.center().x(), None, slot
        away = 1e9
        other = slot + by
        while 0 <= other < len(self.slots):
            place = self.rect_of(self.rows[self._primary(other)]["cue_id"])
            if abs(place.top() - rect.top()) >= 1:
                if line is None:
                    line = place.top()
                if abs(place.top() - line) >= 1:
                    break
                distance = 0 if place.left() <= middle <= place.right() else min(
                    abs(place.left() - middle), abs(place.right() - middle))
                if distance < away:
                    best, away = other, distance
            other += by
        self.clear_selection()
        self.walk_to(self.rows[self._primary(best)]["cue_id"])

    # ---- painting -------------------------------------------------------------------------
    def fuse_done(self, cue_id):
        """The joined sentence settles with one short breath."""
        from ..design.ui_motion import reduced_motion
        if not reduced_motion() and self.isVisible():
            self._pulse = cue_id, time.perf_counter()
            self._pulse_timer.start()

    def _pulse_step(self):
        if self._pulse is None or time.perf_counter() - self._pulse[1] > .26:
            self._pulse = None
            self._pulse_timer.stop()
        self.update()

    def _ground(self, ground, ink, soft=None):
        """The theme and the marks' colours as they read on ``ground``."""
        theme = _theme()
        if self._grounds.get("theme") is not theme:
            self._grounds = {"theme": theme}
        key = ground, ink, soft
        known = self._grounds.get(key)
        if known is None:
            local = replace(theme, surface=ground, surface_elevated=ground, text=ink,
                            text_secondary=soft or mix(ink, ground, 0.2), text_muted=soft or mix(ink, ground, 0.34))
            known = self._grounds[key] = local, mark_colors(local)
        return known

    def paintEvent(self, event):
        self._sure = set()
        try:
            self._measure_viewport_rows()
            self._paint_page()
        finally:
            self._sure = None

    def _paint_page(self):
        look = page_look()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        z = self._z
        frame = QRectF(self.rect()).adjusted(.5, .5, -.5, -.5)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(look.paper))
        painter.drawRoundedRect(frame, z(24), z(24))
        self._hit_boxes = []
        if self._press is None or not self._press.get("dragging"):
            self._chars = {}
        self._painted_serial = self._serial
        if not self.slots:
            painter.setFont(self.small)
            painter.setPen(QColor(look.soft))
            painter.drawText(QRectF(z(40), self.inset + z(90), self.width() - z(80), z(200)),
                             int(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop | Qt.TextFlag.TextWordWrap),
                             self.empty_text)
        else:
            self._paint_passages(painter, look)
            painter.setClipping(False)
            self._paint_fades(painter, look)
        painter.setPen(QPen(QColor(look.line), max(1.0, self._zoom or 1)))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(frame, z(24), z(24))
        painter.end()

    def _paint_passages(self, painter, look):
        times, left, _column = self._columns()
        inside = self.rect().adjusted(1, 1, -1, -1)
        if times < self._z(34):     # a narrow page: the pictures must not square off its round corners
            corners = QPainterPath()
            corners.addRoundedRect(QRectF(inside), self._z(24), self._z(24))
            painter.setClipPath(corners)
        else:
            painter.setClipRect(inside)
        shown = [index for index in self._on_screen()]
        lit = self._span_index(self._current)
        reading = lit in shown
        run = self.fused_slots()
        for index in shown:
            top = self._passage_top(index)
            place = self._place(index)
            if index != lit and not len(run) and not self._touched(index):
                self._show_picture(painter, index, place, times, left, top, reading, look)
                continue
            if index not in self._thin:
                self._paint_time(painter, place, times, left, top, look)
            for block in place.blocks:
                y = top + block.y
                if y > self.height():
                    break
                if y + block.h < self.inset or block.slot in run:
                    continue
                self._paint_block(painter, block, QRectF(left + block.x, y, block.w, block.h), index == lit,
                                  reading, look)
            if len(run):
                self._paint_run(painter, place, left, top, run, look)
        if reading and not len(run):
            place = self._place(lit)
            top = self._passage_top(lit)
            self._use(0, True)
            for kind, row, value, rect in place.under:
                self._paint_under(painter, kind, row, value, rect.translated(left, top), look)
        self._use(0, True)

    def _paint_time(self, painter, place, times, left, top, look):
        z = self._z
        painter.setFont(self.time_font)
        painter.setPen(QColor(look.soft))
        painter.drawText(QRectF(times - z(10), top + z(5), left - times - z(12), z(38)),
                         int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter),
                         clock(self.rows[self._primary(place.blocks[0].slot)].get("start_ms", 0)))

    # A passage nobody is working in is painted once and then only moved: a page is some hundred short texts, and
    # beside a thread that saves or matches each one of them would wait for the interpreter while the page scrolls.
    PICTURES = 8

    def _touched(self, index):
        """Whether something in this passage follows the mouse or is picked (a mere hover is drawn on top)."""
        a, b = self.spans[index]
        selection = self._selection[0] if self._selection is not None else None
        for cue_id in (selection, self._knife and self._knife[0], self._pulse and self._pulse[0]):
            if cue_id and a <= self.slot_of(cue_id) < b:
                return True
        return any(a <= self.slot_of(cue_id) < b for cue_id in self.selected_rows)

    def _show_picture(self, painter, index, place, times, left, top, reading, look):
        z, ratio = self._z, self.devicePixelRatioF()
        origin = round((times - z(10)) * ratio) / ratio
        now = self.find.get("current")
        key = (place, look, _theme(), reading, ratio, times, left, now if now and self._span_index(now[0]) == index else None)
        known = self._pictures.pop(index, None)
        if known is None or known[0] != key:
            known = key, *self._draw_picture(index, place, times, left, reading, look, ratio, origin)
        self._pictures[index] = known
        while len(self._pictures) > self.PICTURES:
            self._pictures.pop(next(iter(self._pictures)))
        _key, picture, hits, chars, texts = known
        painter.drawPixmap(QPointF(origin, top), picture)
        self._hit_boxes.extend((box.translated(0, top), action, cue_id, ref) for box, action, cue_id, ref in hits)
        for cue_id, lines in chars.items():
            self._chars[cue_id] = [(a + top, b + top, low + top, boxes) for a, b, low, boxes in lines]
        for cue_id, box in texts.items():
            self._painted_text[cue_id] = box.translated(0, top)
        for block in place.blocks:
            if block.slot == self._hover_slot:
                self._paint_hover(painter, QRectF(left + block.x, top + block.y, block.w, block.h), look)

    def _draw_picture(self, index, place, times, left, reading, look, ratio, origin):
        """(the passage as a picture, its hit boxes, letters and texts, counted from its top)"""
        picture = QPixmap(math.ceil((left + self._column_width() - origin) * ratio), math.ceil(place.height * ratio))
        picture.setDevicePixelRatio(ratio)
        picture.fill(QColor(look.paper))        # opaque, so the letters look as they do on the page itself
        kept = self._hit_boxes, self._chars, self._painted_text, self._hover_slot
        self._hit_boxes, self._chars, self._painted_text, self._hover_slot = [], {}, {}, -1
        painter = QPainter(picture)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.translate(-origin, 0)
            if index not in self._thin:
                self._paint_time(painter, place, times, left, 0, look)
            for block in place.blocks:
                self._paint_block(painter, block, QRectF(left + block.x, block.y, block.w, block.h), False, reading, look)
            return picture, self._hit_boxes, self._chars, self._painted_text
        finally:
            painter.end()
            self._hit_boxes, self._chars, self._painted_text, self._hover_slot = kept

    def _paint_hover(self, painter, rect, look):
        if self._fuse is not None or self.tool == "c":
            return
        z = self._z
        wide = z(5) / 2 if self.tool == "b" else z(4) / 2
        painter.setPen(QPen(QColor(look.tool.face if self.tool == "b" else look.line), wide))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(rect.adjusted(wide / 2, wide / 2, -wide / 2, -wide / 2), z(14), z(14))

    def _paint_block(self, painter, block, rect, lit, reading, look):
        z = self._z
        row = self.rows[self._primary(block.slot)]
        keys = {text.row["cue_id"] for text in block.texts}
        chosen = self._current in keys or not keys.isdisjoint(self.selected_rows)
        other = row.get("speaker_id") != self._main_speaker
        if chosen:
            fill, ink = look.chosen.face, look.chosen.ink
        else:
            fill = look.other if other else look.lit if lit else look.calm
            ink = look.ink if lit or not reading else look.dim
        theme, colors = self._ground(fill, ink)
        painter.save()
        if self._pulse is not None and self._pulse[0] in keys:
            part = min(1.0, (time.perf_counter() - self._pulse[1]) / .26)
            scale = 1.05 - .065 * part / .6 if part < .6 else .985 + .015 * (part - .6) / .4
            painter.translate(rect.center())
            painter.scale(scale, 1.0)
            painter.translate(-rect.center())
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(fill))
        painter.drawRoundedRect(rect, z(15), z(15))
        self._hit_boxes.insert(0, (QRectF(rect), "block", row["cue_id"], -1))
        if block.slot == self._hover_slot and not chosen:
            self._paint_hover(painter, rect, look)
        if block.tag:
            painter.setFont(self.tag_font)
            painter.setPen(QColor(ink if chosen else legible(look.soft, fill, theme, 4.5)))
            painter.drawText(QRectF(rect.left() + z(15), rect.top() + z(5), block.tag_w, self._fonts[0].line),
                             int(Qt.AlignmentFlag.AlignVCenter), block.tag)
        for text in block.texts:
            self._paint_text(painter, text, rect, lit, chosen, theme, colors)
        painter.restore()

    def _paint_text(self, painter, text, rect, lit, chosen, theme, colors):
        z, row = self._z, text.row
        self._use(text.column, lit)
        advance = self._layout_advances[0]
        selection = self.selection()
        picked = (selection[1], selection[2]) if selection is not None and selection[0] == row["cue_id"] else None
        dropped = any(move["kind"] == "drop" for move in moves_of(row))
        x0, y = rect.left() + text.x, rect.top() + text.y
        if text.column:
            theme = replace(theme, text=theme.text_secondary)
        lines = []
        for line, runs, height in zip(text.layout["lines"], text.layout["paint_lines"], text.layout["heights"]):
            boxes = []
            for unit in runs:
                self._paint_unit(painter, unit, x0 + unit["x"], y, theme, colors, row)
            for unit in line:
                a = b = x0 + unit["x"] + (0.0 if unit["mark"] is None else (unit["w"] - unit["top_w"]) / 2)
                start = a
                for offset in range(len(unit["top"])):
                    a, b = b, start + advance(unit["top"][:offset + 1])
                    boxes.append((a, b, unit["start"] + offset))
            if dropped and boxes:
                painter.setPen(QPen(QColor(legible(theme.warning, theme.surface, theme, 3.0)), max(1.5, 2.5 * (self._zoom or 1))))
                middle = y + self.LINE * .54
                painter.drawLine(QPointF(boxes[0][0], middle), QPointF(boxes[-1][1], middle))
            if picked is not None:
                letters = [(a, b, index) for a, b, index in boxes if picked[0] <= index < picked[1]]
                if letters:
                    face = page_look().tool
                    painter.setPen(Qt.PenStyle.NoPen)
                    painter.setBrush(QColor(face.face))
                    painter.drawRoundedRect(QRectF(letters[0][0] - z(2), y + z(3), letters[-1][1] - letters[0][0] + z(4),
                                                   self.LINE - z(6)), z(5), z(5))
                    painter.setFont(self.body)
                    painter.setPen(QColor(face.ink))
                    for a, b, index in letters:
                        painter.drawText(QRectF(a, y, b - a + z(4), self.LINE),
                                         int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft), row["base"][index])
            lines.append((y, y + self.LINE, y + height, boxes))
            if line:
                self._hit_boxes.insert(1, (QRectF(x0, y, line[-1]["x"] + line[-1]["w"], self.LINE), "text", row["cue_id"], -1))
            y += height
        self._chars[row["cue_id"]] = lines
        self._painted_text[row["cue_id"]] = QRectF(x0, rect.top() + text.y, text.layout["width"], self.LINE)
        if self._knife is not None and self._knife[0] == row["cue_id"] and self.tool == "c":
            self._paint_knife(painter, lines, self._knife[1])
        self._use(0, True)

    def _paint_knife(self, painter, lines, place):
        z, face = self._z, page_look().tool
        for top, bottom, _low, boxes in lines:
            for a, _b, index in boxes:
                if index == place:
                    painter.setPen(Qt.PenStyle.NoPen)
                    painter.setBrush(QColor(face.face))
                    painter.drawRoundedRect(QRectF(a - z(3) / 2, top - z(9), z(3), bottom - top + z(18)), z(2), z(2))
                    chip = QRectF(a - z(13), top - z(33), z(26), z(25))
                    painter.drawRoundedRect(chip, z(8), z(8))
                    draw_glyph(painter, "fa5s.cut", face.ink, chip.center(), z(13))
                    return

    def _paint_unit(self, painter, unit, x, y, theme, colors, row):
        mark = unit["mark"]
        if mark is None or mark["style"] != "cutline":
            super()._paint_unit(painter, unit, x, y, theme, colors, row)
            return
        pen = QPen(QColor(legible(theme.warning, theme.surface, theme, 3.0)), max(1.5, 2.5 * (self._zoom or 1)))
        pen.setStyle(Qt.PenStyle.CustomDashLine)
        pen.setDashPattern([2.2, 1.6])
        painter.setPen(pen)
        middle = x + unit["w"] / 2
        painter.drawLine(QPointF(middle, y + self._z(4)), QPointF(middle, y + self.LINE - self._z(4)))

    def _paint_run(self, painter, place, left, top, run, look):
        """What the merge tool holds: one unbroken bar on every line it reaches."""
        z, mine = self._z, [block for block in place.blocks if block.slot in run]
        rows = {}
        for block in mine:
            rows.setdefault(block.line, []).append(block)
        for blocks in rows.values():
            high = max(block.h for block in blocks)
            rect = QRectF(left + blocks[0].x, top + blocks[0].y, blocks[-1].x + blocks[-1].w - blocks[0].x, high)
            starts, ends = blocks[0].slot == run[0], blocks[-1].slot == run[-1]
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(look.tool.face))
            painter.drawPath(_bar(rect, z(16) if starts else 0, z(16) if ends else 0))
            for block in blocks:
                for text in block.texts:
                    self._use(text.column, False)
                    painter.setFont(self.body)
                    painter.setPen(QColor(look.tool.ink))
                    y = rect.top() + text.y
                    for line, height in zip(text.layout["paint_lines"], text.layout["heights"]):
                        for unit in line:
                            painter.drawText(QRectF(left + block.x + text.x + unit["x"], y, unit["w"] + z(2), self.LINE),
                                             int(Qt.AlignmentFlag.AlignVCenter | (Qt.AlignmentFlag.AlignLeft if unit["mark"] is None
                                                                                  else Qt.AlignmentFlag.AlignHCenter)), unit["top"])
                        y += height
        self._use(0, True)

    def _paint_under(self, painter, kind, row, value, rect, look):
        z = self._z
        theme, colors = self._ground(look.paper, look.ink)
        if kind == "group":
            self._draw_group(painter, row, value, rect, theme, colors)
        elif kind == "detail":
            self._draw_detail(painter, row, value[0], value[1], rect, theme)
        elif kind == "move":
            self._paint_move(painter, row, value, rect, theme, colors)
        elif kind == "why":
            self._draw_detail(painter, row, None, dict(text=value["why"]), rect, theme)
        elif kind == "suspect":
            self._draw_issue(painter, row, value, row["issues"][value], rect, theme, colors)
        elif kind == "missing":
            painter.setFont(self.small)
            painter.setPen(QColor(look.soft))
            painter.drawText(rect, int(Qt.AlignmentFlag.AlignVCenter), tr("暂无对应译文"))
        elif kind == "status":
            self._draw_status(painter, row, rect, theme, colors)
        elif kind == "remember":
            old, new = self._remember_action(row)
            name = self.remember_targets.get("name") or ""
            text = (tr("＋ 记住「{old} → {new}」到「{library}」", old=old, new=new, library=name) if name
                    else tr("＋ 记住「{old} → {new}」到词库…", old=old, new=new))
            box = QRectF(rect.left(), rect.top() + z(4), min(self.label_metrics.horizontalAdvance(text) + z(32), rect.width()),
                         rect.height() - z(8))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(look.lit))
            painter.drawRoundedRect(box, box.height() / 2, box.height() / 2)
            painter.setFont(self.label_font)
            painter.setPen(QColor(look.ink))
            painter.drawText(box, int(Qt.AlignmentFlag.AlignCenter),
                             self.label_metrics.elidedText(text, Qt.TextElideMode.ElideMiddle, box.width() - z(16)))
            self._hit_boxes.append((box, "remember", row["cue_id"], -1))

    def _paint_move(self, painter, row, move, rect, theme, colors):
        """A remark about the whole sentence, in the same bubble as a remark about a word."""
        z, sums = self._z, self._move_sums(move)
        high, circle = z(self.BUBBLE), z(self.CIRCLE)
        bubble = QRectF(rect.left(), rect.top() + (rect.height() - high) / 2, min(sums["bubble"], rect.width()), high)
        fill = blend_hex(theme.surface, theme.accent, 0.15)
        painter.setPen(QPen(QColor(blend_hex(theme.surface, theme.warning, 0.42)), max(1.0, 1.6 * (self._zoom or 1))))
        painter.setBrush(QColor(fill))
        painter.drawRoundedRect(bubble, high / 2, high / 2)
        x = bubble.left() + z(6)
        self._chip(painter, x, QRectF(x, bubble.top(), sums["chip"], high), sums["label"], QColor(theme.accent), theme)
        x += sums["chip"] + z(9)
        painter.setFont(self.change_font)
        painter.setPen(QColor(theme.text))
        painter.drawText(QRectF(x, bubble.top(), sums["words"], high), int(Qt.AlignmentFlag.AlignVCenter), sums["text"])
        x += sums["words"] + z(8)
        middle = bubble.center().y()
        on = getattr(theme, "on_vivid", theme.text_on_accent)
        yes = QRectF(x, middle - circle / 2, circle, circle)
        self._round_button(painter, yes, "check", legible(theme.success, theme.surface, theme, 3.0), on)
        self._hit_boxes.append((yes.adjusted(-3, -3, 3, 3), "move_yes", row["cue_id"], move["id"]))
        no = QRectF(yes.right() + z(6), yes.top(), circle, circle)
        soft = blend_hex(theme.surface, theme.text, 0.13)
        self._round_button(painter, no, "cross", soft, legible(theme.text, soft, theme, 4.5))
        self._hit_boxes.append((no.adjusted(-3, -3, 3, 3), "move_no", row["cue_id"], move["id"]))
        opened = (row["cue_id"], move["id"]) in self.expanded
        self._text_button(painter, bubble.right() + z(6), rect.adjusted(0, 0, z(40), 0), tr("收起") if opened else sums["detail"],
                          "move_why", row, move["id"], theme)

    def _paint_fades(self, painter, look):
        """The words go out at the top and before the tools at the bottom."""
        z, solid = self._z, QColor(look.paper)
        clear = QColor(solid)
        clear.setAlpha(0)
        wide = self.width() - z(18)
        top = QLinearGradient(0, self.inset, 0, self.inset + z(34))
        top.setColorAt(0, solid)
        top.setColorAt(1, clear)
        painter.setPen(Qt.PenStyle.NoPen)
        path = QPainterPath()
        path.addRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), z(23), z(23))
        painter.save()
        painter.setClipPath(path)
        if self._offset > 0 or self.inset:
            painter.fillRect(QRectF(0, self.inset, wide, z(34)), top)
        if self.inset:
            painter.fillRect(QRectF(0, 0, self.width(), self.inset), solid)
        high = self.height()
        low = QLinearGradient(0, high - z(128), 0, high - z(82))
        low.setColorAt(0, clear)
        low.setColorAt(1, solid)
        painter.fillRect(QRectF(0, high - z(128), wide, z(46)), low)
        painter.fillRect(QRectF(0, high - z(82), wide, z(82)), solid)
        painter.restore()


def _bar(rect, left, right):
    """A rectangle whose left and right ends are round by ``left`` and ``right``."""
    path = QPainterPath()
    path.moveTo(rect.left() + left, rect.top())
    path.lineTo(rect.right() - right, rect.top())
    if right:
        path.arcTo(QRectF(rect.right() - 2 * right, rect.top(), 2 * right, 2 * right), 90, -90)
        path.lineTo(rect.right(), rect.bottom() - right)
        path.arcTo(QRectF(rect.right() - 2 * right, rect.bottom() - 2 * right, 2 * right, 2 * right), 0, -90)
    else:
        path.lineTo(rect.right(), rect.bottom())
    path.lineTo(rect.left() + left, rect.bottom())
    if left:
        path.arcTo(QRectF(rect.left(), rect.bottom() - 2 * left, 2 * left, 2 * left), 270, -90)
        path.lineTo(rect.left(), rect.top() + left)
        path.arcTo(QRectF(rect.left(), rect.top(), 2 * left, 2 * left), 180, -90)
    path.closeSubpath()
    return path


def clock(ms):
    """00:42, 1:02:05: when a passage begins."""
    minutes, seconds = divmod(max(0, int(ms)) // 1000, 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours}:{minutes:02d}:{seconds:02d}" if hours else f"{minutes:02d}:{seconds:02d}"
