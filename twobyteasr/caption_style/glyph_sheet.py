"""Where one caption may be cut into moving pieces, and where those pieces stand (2026-12-11).

Per-character motion used to cut a caption by graphemes and every renderer then shaped each piece
alone: ``ffi`` fell apart and Arabic became a row of isolated letters. The sheet shapes whole rows once
and says which characters one glyph cluster covers. The word plan is cut along its ``edges``, so the
LIVE preview, ASS and Remotion move the same pieces; LIVE takes the outlines, ASS the places from the
same shaping (``rendering/marked_glyphs``).

Qt is the only source. It is what LIVE draws with (fallback faces, marks and letter spacing included)
and it answers at once on any platform; the kernel's ``layout_text`` gives the same clusters, which
``tests/test_glyph_sheet.py`` checks, but has to load and read font files first and does not exist on
the Mac. Nothing of this is saved in a project.
"""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
import json
import unicodedata

#: Rows are measured at this em, so places do not depend on the size of a preview.
EM = 1000
#: Scripts whose letters join hands: a piece is never smaller than a word.
_JOINED = ((0x0600, 0x077F), (0x07C0, 0x07FF), (0x0840, 0x08FF), (0x1800, 0x18AF), (0xA840, 0xA87F),
           (0xFB50, 0xFDFF), (0xFE70, 0xFEFE), (0x10AC0, 0x10AFF), (0x10B80, 0x10BAF), (0x10D00, 0x10D3F),
           (0x10F00, 0x10FDF), (0x11660, 0x1167F), (0x1E900, 0x1E95F))
_JOINERS = '\u200c\u200d\u180e'


def _joined(char):
    code = ord(char)
    return code >= 0x600 and unicodedata.category(char)[0] in 'LM' and any(a <= code <= b for a, b in _JOINED)


def _inside_word(text, i):
    """The boundary before ``text[i]`` is between two letters of a joined word."""
    before = i-1
    while before > 0 and text[before] in _JOINERS:
        before -= 1
    return _joined(text[i]) and _joined(text[before])


def _regional(char):
    return 0x1F1E6 <= ord(char) <= 0x1F1FF


def cut_points(text, clusters=None):
    """Where ``text`` may be cut: between graphemes, never inside a glyph cluster, a joined word or a flag.

    ``clusters`` are the first characters of the shaped clusters; without them (no font is known yet, or
    no Qt application runs) the rules of the scripts alone decide."""
    from .text_marks import boundaries
    result = []
    for edge in boundaries(text):
        if 0 < edge < len(text) and not text[edge-1].isspace() and not text[edge].isspace():
            if clusters is not None and edge not in clusters or _inside_word(text, edge):
                continue
            if _regional(text[edge]) and _regional(text[edge-1]):
                # Qt 6.9 cuts a flag in two when an emoji sequence stands right before it.
                first = edge-1
                while first and _regional(text[first-1]):
                    first -= 1
                if (edge-first) % 2:
                    continue
        result.append(edge)
    return tuple(result)


@dataclass(frozen=True)
class Row:
    start: int
    end: int
    width: float                        # ems, as every place here
    boxes: tuple                        # ((character, left, right), ...) of every glyph
    ink: tuple | None                   # (left, right) of what is drawn
    rtl: bool                           # something in it runs from right to left


@dataclass(frozen=True)
class GlyphSheet:
    edges: tuple
    rows: tuple = ()                    # empty when nothing was shaped

    def box(self, start, end):
        """(left, right) in ems from the left end of the row that holds these characters, or None."""
        found = [box for row in self.rows if row.start <= start and end <= row.end
                 for box in row.boxes if start <= box[0] < end]
        return (min(box[1] for box in found), max(box[2] for box in found)) if found else None

    def row_of(self, position):
        return next((row for row in self.rows if row.start <= position <= row.end), None)

    def after(self, offset):
        """The sheet of ``text[offset:]`` (a speaker's name stands before the words)."""
        rows = tuple(Row(max(0, row.start-offset), row.end-offset, row.width,
                         tuple((at-offset, a, b) for at, a, b in row.boxes if at >= offset), row.ink, row.rtl)
                     for row in self.rows if row.end >= offset)
        return GlyphSheet((0, *(edge-offset for edge in self.edges if edge > offset)), rows)


def _font(face, style_name, weight, italic, spacing):
    from PySide6.QtGui import QFont
    from .caption_font_faces import qt_family
    from .font_metadata import FontMetadata
    font = QFont(qt_family(FontMetadata(**json.loads(face))))
    font.setPixelSize(EM)
    font.setWeight(QFont.Weight(weight))
    font.setStyleName(style_name)
    font.setItalic(italic)
    font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, spacing*EM)
    return font


def _face_of(caption):
    style = caption.style
    return (caption.font_face_json, style.font_style_name,
            int(max(1, min(1000, style.font_weight or (700 if style.bold else 400)))), bool(style.italic),
            float(style.spacing)/max(1., float(style.font_size)))


@lru_cache(maxsize=4096)
def _shaped(text, face, marks):
    from ..rendering.marked_glyphs import row_glyphs
    font = _font(*face)
    rows, clusters, start = [], set(), 0
    for line in text.split('\n'):
        width, glyphs = row_glyphs(text, line, start, font, json.loads(marks))
        boxes = tuple((at, left/EM, right/EM) for at, left, right, *_ in glyphs)
        ink = [glyph[3:5] for glyph in glyphs if glyph[3] is not None]
        rows.append(Row(start, start+len(line), width/EM, boxes,
                        (min(a for a, _ in ink)/EM, max(b for _, b in ink)/EM) if ink else None,
                        any(glyph[-1] for glyph in glyphs)))
        clusters.update(box[0] for box in boxes)
        start += len(line)+1
    return GlyphSheet(cut_points(text, clusters), tuple(rows))


def caption_sheet(caption, marks=None):
    """The sheet of a resolved caption as it is displayed; ``marks`` are those of ``caption.text``."""
    from PySide6.QtGui import QGuiApplication
    if QGuiApplication.instance() is None:              # without it Qt has no fonts: nothing can be drawn either
        return GlyphSheet(cut_points(caption.text))
    return _shaped(caption.text, _face_of(caption), json.dumps(marks or [], sort_keys=True))


def joined_emoji(part):
    """An emoji joined from several (a family) stands in these characters."""
    return '\u200d' in part and any(unicodedata.category(char) == 'So' for char in part)


def emoji_outline(caption, start, end):
    """The outline of an emoji joined from several (a family), else None: libass draws its members side by side.
    In ``EM`` units, from the row's left end on the baseline."""
    from PySide6.QtGui import QGuiApplication
    if not joined_emoji(caption.text[start:end]) or QGuiApplication.instance() is None:
        return None                                     # asked for a font without an application, Qt ends the process
    from PySide6.QtGui import QPainterPath
    from ..rendering.marked_glyphs import shape_rows
    whole = QPainterPath()
    for row in shape_rows(caption.text, _font(*_face_of(caption))):
        for path, at in row:
            if start <= at < end:
                whole.addPath(path)
    return None if whole.isEmpty() else whole


def _spoken(char):
    return unicodedata.category(char)[0] in 'LMN' or char in _JOINERS


def in_visual_order(plan, sheet):
    """Units of a row with right-to-left words, listed from left to right as they are seen.

    The browser puts one inline box after another, so there the list is the order on screen. The space or
    punctuation at the end of a word becomes a unit of its own: it stands on the other side of the word."""
    units = plan.get('units')
    if not units or sheet is None or not any(row.rtl for row in sheet.rows):
        return plan
    text, pieces = plan['text'], []
    for unit in units:
        a, b = unit['char_start'], unit['char_end']
        if '\n' in text[a:b].strip():
            return plan                                 # one piece over several rows keeps its own layout
        if unit.get('static_display'):
            pieces.append(unit)
            continue
        first, last = a, b
        while last > a and not _spoken(text[last-1]):
            last -= 1
        while first < last and not _spoken(text[first]):
            first += 1
        cuts = [a, *(edge for edge in sheet.edges if a < edge < b and not first < edge < last), b]
        for start, end in zip(cuts, cuts[1:]):
            piece = {**unit, 'char_start': start, 'char_end': end}
            if b-a > end-start and not text[start:end].strip():
                piece = _still(piece, plan)
            pieces.append(piece)
    placed = []
    for number, piece in enumerate(pieces):
        row = sheet.row_of(piece['char_start'])
        box = sheet.box(piece['char_start'], piece['char_end'])
        if row is None:
            return plan
        placed.append((row.start, box is None, box[0] if box else 0., number, piece))
    return {**plan, 'units': [item[-1] for item in sorted(placed, key=lambda item: item[:4])]}


def _still(unit, plan):
    from .motion_catalog import REST
    rest = {**REST, 'opacity': 1, 'scale': 1, 'sy': 1, 'ink': 1, 'reveal': 1}
    return {**{key: value for key, value in unit.items() if key not in ('loop', 'shards')},
            'frames': [[0, *(rest.get(channel, 0) for channel in plan.get('channels', ()))]]}
