"""What an exported ASS file really shows, for the check before it is published."""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from .studio_subtitle_export import _ass_visible_text

_CAPTION = "; CollisionCue="


@dataclass
class AssText:
    rows: list = field(default_factory=list)        # visible text of the rows that hold a whole caption
    parts: dict = field(default_factory=dict)       # {caption id: [Part]} of the captions written in pieces


@dataclass
class Part:
    start: int
    end: int
    texts: set = field(default_factory=set)         # what its rows show; glows and cut halves repeat it
    picture: bool = False                           # drawn as an outline instead


def read_ass_text(lines) -> AssText:
    """The lines of a file, split into whole captions and those an animation takes apart.

    The compiler names the caption before its rows, and each piece (``letter_motion_ass.PART``) before
    the rows of that piece. Rows after such a note never count for another caption."""
    from ..rendering.letter_motion_ass import PART, PICTURE
    found = AssText()
    caption = part = None
    for line in lines:
        if line.startswith(_CAPTION):
            caption, part = line[len(_CAPTION):], None
        elif line.startswith(PART):
            part = Part(*map(int, line[len(PART):].split("-")))
            found.parts.setdefault(caption, []).append(part)
        elif line.startswith("Dialogue:"):
            text = line.split(",", 9)[-1]
            if part is None:
                found.rows.append(_ass_visible_text(text))
            elif PICTURE in text:
                part.picture = True
            elif not re.search(r"\\p[1-9]", text):          # a cursor, sparks: no text
                part.texts.add(_ass_visible_text(text).strip())
    return found


def spelled_out(source: str, parts) -> bool:
    """Whether the pieces of one caption are its whole text, each character once and in its order.

    Only the blanks and line breaks between two pieces have no row of their own: they are the
    distance between them. A piece without a row, or with other letters, is a caption that lost some."""
    at = 0
    for part in sorted(parts, key=lambda item: item.start):
        while source[at:at + 1].isspace():
            at += 1
        length = part.end - part.start
        expected = source[at:at + length]
        if part.texts != {expected}:
            # A joined emoji is drawn, and with it the letters of the same piece.
            if part.texts or not part.picture or "\u200d" not in expected:
                return False
        at += length
    return not source[at:].strip()


__all__ = ["AssText", "Part", "read_ass_text", "spelled_out"]
