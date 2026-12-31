"""Read captions back that the ASS compiler wrote in pieces, letter by letter or line by line.

No single event holds such a caption, and two events never prove one caption: they may belong to different
ones. The compiler therefore names every piece (``rendering.letter_motion_ass``): which characters of which
caption the events after it show. The text is rebuilt from what those events show, never from the names, so
a piece without events, with other text, or without its name leaves a hole that the source does not have.
"""
from __future__ import annotations

import re

from ..caption_style.glyph_sheet import joined_emoji
from ..rendering.letter_motion_ass import LETTERS_MARK, PIECE_MARK

CUE_MARK = '; CollisionCue='
_LETTERS = re.compile(re.escape(LETTERS_MARK)+r'(\d+)')
_PIECE = re.compile(re.escape(PIECE_MARK)+r'(\d+)-(\d+)')
_BLOCK = re.compile(r'\{([^}]*)\}')
_DRAWING_MODE = re.compile(r'\\p(\d+)')


class Piece:
    def __init__(self, start, end):
        self.start, self.end = start, end
        self.texts, self.drawn = set(), False

    def add(self, content, decode):
        """What one event shows. ``\\p1`` shapes (cursor, dust) decorate, a ``\\p4`` outline stands for text."""
        mode, text = 0, ''
        for index, part in enumerate(_BLOCK.split(content)):
            if index % 2:
                for number in _DRAWING_MODE.findall(part):
                    mode = int(number)
            elif not mode:
                text += part
            elif mode == 4 and part.strip():
                self.drawn = True
        if text:
            self.texts.add(decode(text))


class LetterCaption:
    def __init__(self, length):
        self.length, self.pieces = length, []

    def _shown(self):
        """(what is shown, its place when it is an outline) in reading order; None where two pieces overlap."""
        at = 0
        for piece in sorted(self.pieces, key=lambda item: (item.start, item.end)):
            if piece.start < at:
                yield None, None
            yield '\n'*(piece.start-at), None           # only a line break belongs to no piece
            if piece.drawn and not piece.texts:
                yield '', piece
            elif len(piece.texts) > 1:
                yield None, None
            else:
                # A blank is not written: its place alone keeps it.
                yield next(iter(piece.texts), ' '*(piece.end-piece.start)), None
            at = max(at, piece.end)
        yield '\n'*(self.length-at), None

    def text(self):
        """For the report of a mismatch."""
        return ''.join('?' if text is None else '\ufffc' if piece else text for text, piece in self._shown())

    def shows(self, source):
        """Every character of ``source`` in its order, nothing else but line breaks added by the layout."""
        source, at = _blank(source), 0
        for text, outline in self._shown():
            if text is None:
                return False
            if outline is not None:
                end = at+outline.end-outline.start
                if end > len(source) or not joined_emoji(source[at:end]):
                    return False                        # an outline cannot be read: only an emoji may be one
                at = end
                continue
            for char in _blank(text):
                if at < len(source) and source[at] == char:
                    at += 1
                elif char != '\n':
                    return False
        return at == len(source)


def _blank(text):
    return ''.join(' ' if char.isspace() and char != '\n' else char for char in text)


def read_captions(lines, decode):
    """(events that hold whole captions, captions in pieces by the ID of their cue) of an exported file."""
    whole, letters = [], {}
    cue_id, caption = None, None
    for line in lines:
        if line.startswith(CUE_MARK):
            cue_id, caption = line[len(CUE_MARK):], None
        elif found := _LETTERS.fullmatch(line):
            caption = letters[cue_id] = LetterCaption(int(found[1]))
        elif caption is not None and (found := _PIECE.fullmatch(line)):
            caption.pieces.append(Piece(int(found[1]), int(found[2])))
        elif line.startswith('Dialogue:'):
            if caption is None:
                whole.append(line)
            elif caption.pieces:
                caption.pieces[-1].add(line.split(',', 9)[-1], decode)
    return whole, letters
