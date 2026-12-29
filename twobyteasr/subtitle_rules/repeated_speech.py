"""Pair timed words with a text that says the same thing several times.

``SequenceMatcher`` takes the longest equal run first. In 往左往左往左往左 with one
character untimed, the longest run fits one repetition too early or too late, so
every line cut from the text moved by a whole repetition (0.5-1.1 s in the long
recording replay, 2026-12-28). Here an untimed character is placed where
the timed words leave room for it.

The same happens when two people talk at once: their timed words alternate, no run
is longer than a word or two, and the longest one may be the other person's. The
line's own words are all there in order, so the pairing that uses more of them wins.
Every other text keeps the plain matcher's answer.
"""
from __future__ import annotations

from collections import Counter
from difflib import Match, SequenceMatcher
from functools import lru_cache

LONGEST_PHRASE = 12
SMALLEST_RUN = 4                    # characters in the repeated run: 走走走走, 往左往左
LARGEST_TABLE = 40_000
ROOM_SECONDS = .08                  # one character needs at least this long
BROKEN_RUN, UNPAIRED_TIME = .2, .1  # what a new run and a timed word without a character cost
LETTER_RUN = 2.                     # a new run of Latin letters: one or two letters are in anybody's words
WITH_ROOM, WITHOUT_ROOM = .1, .6    # what a character without a time costs
OUTSIDE = .5                        # a word outside the line may belong to someone else
CLEARLY_BETTER = .25
UNUSED_WORDS, MUCH_BETTER = 2, 1.   # when nothing repeats: words of the line the plain answer left lying, and the gain


def says_it_again(keys):
    """Whether a phrase follows itself at once."""
    for size in range(1, min(LONGEST_PHRASE, len(keys) // 2) + 1):
        same = 0
        for left, right in zip(keys, keys[size:]):
            same = same + 1 if left == right else 0
            if same >= size and same + size >= SMALLEST_RUN:
                return True
    return False


def _new_run(key):
    return LETTER_RUN if len(key) == 1 and key.isascii() and key.isalpha() else BROKEN_RUN


def _worth(blocks, heard, text, room, outside):
    """The score of any pairing, by the rules ``_best`` uses."""
    total = i = j = 0
    for a, b, size in blocks:
        total -= sum(0 if outside[k] else UNPAIRED_TIME for k in range(i, a))
        # Unpaired characters stand at the widest silence around these words.
        total -= (b - j) * min((WITH_ROOM if room[k] else WITHOUT_ROOM for k in range(i, a + 1)), default=WITHOUT_ROOM)
        if size:
            total += sum(OUTSIDE if outside[k] else 1. for k in range(a, a + size)) - _new_run(heard[a])
        i, j = a + size, b + size
    return total


@lru_cache(maxsize=1024)
def _best(heard, text, room, outside):
    rows, columns = len(heard), len(text)
    lost = float("-inf")
    best = [[0.] * (columns + 1) for _ in range(rows + 1)]
    paired = [[lost] * (columns + 1) for _ in range(rows + 1)]
    for i in range(rows + 1):
        skip = WITH_ROOM if room[i] else WITHOUT_ROOM
        unheard = 0 if i and outside[i - 1] else UNPAIRED_TIME
        for j in range(columns + 1):
            if not i and not j:
                continue
            value = lost
            if i and j and heard[i - 1] == text[j - 1]:
                value = paired[i][j] = ((OUTSIDE if outside[i - 1] else 1.)
                                        + max(paired[i - 1][j - 1], best[i - 1][j - 1] - _new_run(heard[i - 1])))
            if i:
                value = max(value, best[i - 1][j] - unheard)
            if j:
                value = max(value, best[i][j - 1] - skip)
            best[i][j] = value
    pairs, i, j, inside = [], rows, columns, False
    while i or j:
        if i and j and paired[i][j] > lost and (inside or paired[i][j] == best[i][j]):
            inside = paired[i - 1][j - 1] >= best[i - 1][j - 1] - _new_run(heard[i - 1])
            i, j = i - 1, j - 1
            pairs.append((i, j))
        elif j and best[i][j] == best[i][j - 1] - (WITH_ROOM if room[i] else WITHOUT_ROOM):
            j -= 1
        else:
            i -= 1
    blocks = []
    for i, j in reversed(pairs):
        if blocks and blocks[-1][0] + blocks[-1][2] == i and blocks[-1][1] + blocks[-1][2] == j:
            blocks[-1][2] += 1
        else:
            blocks.append([i, j, 1])
    return tuple(Match(*block) for block in (*blocks, (rows, columns, 0)))


class _Paired(SequenceMatcher):
    """A matcher whose equal runs are already known."""

    def __init__(self, heard, text, blocks):
        self.known = list(blocks)
        super().__init__(None, heard, text, autojunk=False)

    def get_matching_blocks(self):
        return self.known


def timed_blocks(heard, times, text, start, end, plain):
    """Equal runs of ``heard`` and ``text`` that agree with the clock, or None where ``plain`` is as good.

    ``heard``: one key per timed character, ``times`` its (start s, end s); ``text``: the keys
    of the line; ``start`` and ``end``: the line's own edges.
    """
    if not heard or len(heard) * len(text) > LARGEST_TABLE or list(heard) == list(text):
        return None
    gain = CLEARLY_BETTER
    if not (says_it_again(text) or says_it_again(heard)):
        gain = MUCH_BETTER
        if sum((Counter(heard) & Counter(text)).values()) < sum(size for _, _, size in plain) + UNUSED_WORDS:
            return None
    edges = [start, *(stop for _, stop in times)], [*(begin for begin, _ in times), end]
    room = tuple(right - left >= ROOM_SECONDS for left, right in zip(*edges))
    outside = tuple(not start - .1 <= (begin + stop) / 2 <= end + .1 for begin, stop in times)
    question = tuple(heard), tuple(text), room, outside
    blocks = _best(*question)
    return blocks if _worth(blocks, *question) >= _worth(plain, *question) + gain else None


def timed_matcher(heard, times, text, start, end):
    """``SequenceMatcher`` of heard characters and a line's text, with repeated phrases paired by the clock."""
    plain = SequenceMatcher(None, heard, text, autojunk=False)
    blocks = timed_blocks(heard, times, text, start, end, plain.get_matching_blocks())
    return _Paired(heard, text, blocks) if blocks else plain


def text_blocks(text, heard, times, start, end):
    """The same pairing seen from the text: equal runs as (place in ``text``, place in ``heard``, size)."""
    blocks = SequenceMatcher(None, text, heard, autojunk=False).get_matching_blocks()
    better = timed_blocks(heard, times, text, start, end, [Match(b, a, size) for a, b, size in blocks])
    return [Match(b, a, size) for a, b, size in better] if better else blocks
