"""How tall every block of the home page is, for the height the window gives it (2026-12-20).

The page was drawn at 1640 x 912. A lower window takes the spaces first and then the blocks; a taller one
gives the cards, the fields and the drop zone more room together, so nothing stays as a strip of nothing at
the bottom (user, round 6: "这空白空间还是太多"). All numbers are 100% px; the caller scales them.
"""
from __future__ import annotations

from dataclasses import astuple, dataclass, replace

ROOMIEST = 2.0      # past this the blocks stop growing; the model cards take what is left


@dataclass(frozen=True)
class Rhythm:
    drop: float         # the drop zone
    gap: float          # between the frames
    strip: float        # the row above the model cards
    card: float         # the model cards
    pad: float          # inside a frame, under and beside its parts
    ai: float
    head: float         # the title row of 内容与术语
    tile: float
    row: float          # the two rows of 字幕语言与输出
    row_gap: float
    row_pad: float

    @property
    def plan(self) -> float:
        return self.strip + self.card + self.pad

    @property
    def content(self) -> float:
        return self.head + self.tile + self.pad

    @property
    def language(self) -> float:
        return 2 * self.row + self.row_gap + 2 * self.row_pad

    @property
    def studio(self) -> float:
        """The title row of 字幕工作台: the tallest one, its name is the largest on the page (2026-12-21)."""
        return self.strip + 10

    @property
    def words(self) -> float:
        """How much the words outside the model cards grow with the rows, so a big window is not a lot of
        frame around small words. The model cards and the AI block measure themselves."""
        return 1 + 0.11 * max(0.0, (self.row - DRAWN.row) / (ROOMY.row - DRAWN.row))

    @property
    def total(self) -> float:
        return self.drop + self.plan + self.ai + self.content + self.language + 4 * self.gap


# 2026-12-21 (user: the row 本批字幕 can go): its 44 px went to the spaces and the blocks under it.
SNUG = Rhythm(56, 8, 42, 112, 10, 62, 36, 44, 35, 6, 9)
DRAWN = Rhythm(76, 14, 52, 162, 12, 112, 46, 56, 42, 10, 12)
ROOMY = Rhythm(104, 18, 60, 244, 14, 146, 58, 74, 54, 14, 16)


def _between(low: Rhythm, high: Rhythm, part: float) -> Rhythm:
    return Rhythm(*(a + (b - a) * part for a, b in zip(astuple(low), astuple(high))))


def rhythm_for(height: float) -> Rhythm:
    """The measures that fill ``height`` (100% px). Lower than ``SNUG`` the page scrolls."""
    if height <= SNUG.total:
        return SNUG
    if height <= DRAWN.total:
        return _between(SNUG, DRAWN, (height - SNUG.total) / (DRAWN.total - SNUG.total))
    part = min(ROOMIEST, (height - DRAWN.total) / (ROOMY.total - DRAWN.total))
    roomy = _between(DRAWN, ROOMY, part)
    spare = max(0.0, height - roomy.total)
    return replace(roomy, card=roomy.card + spare)


__all__ = ["DRAWN", "ROOMY", "Rhythm", "SNUG", "rhythm_for"]
