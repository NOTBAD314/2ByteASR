"""Cut a provider "sentence" that is really minutes of one speaker.

MAI returns one segment per speaker turn.  Since a whole recording is sent in
one request (2026-12-12), a turn can last ten minutes.  Every later step takes
a row as one sentence: the comparison with the independent transcript grows
with the cube of its length, proofreading sends it window by window, and line
breaking refuses it because the request would be too large.

A cut is made only between two words the provider timed itself, so no time is
estimated and no character changes.
"""
from __future__ import annotations

from bisect import bisect_right
from difflib import SequenceMatcher

# Longer than this is not a sentence any more; ordinary rows are left alone.
LONG_SECONDS = 30.
LONG_CHARACTERS = 160
# A piece keeps enough speech for the voiceprint and the proofreader.
PIECE_SECONDS = 15.
PIECE_CHARACTERS = 80
SHORTEST_SECONDS = 3.

SENTENCE_END = frozenset("。！？!?….")
CLAUSE_END = frozenset("，、；：,;:")
OPENING = frozenset("“‘「『（《〈【([<\"'")
# With no space around them these join one word or number: don't, 3.5, 12:30.
JOINING = frozenset("'’.,:-/_&@+")


def _word_places(text, pieces):
    """Each word's character span in ``text``.

    ``()`` is a token of punctuation only, None one whose spelling differs.
    """
    from .transcript_fidelity import transcript_spans
    from ..forced_alignment import content_char_map

    exact = transcript_spans(text, pieces)
    if exact is not None:
        return [span or () for span in exact]
    source = content_char_map(text)
    chars, owned = [], []
    for piece in pieces:
        mapped = [c[0] for c in content_char_map(str(piece))]
        owned.append((len(chars), len(chars) + len(mapped)))
        chars.extend(mapped)
    # Equal ends first: in repeated phrases the longest match alone can be a
    # whole phrase off, and only the differing middle is left to compare.
    letters = [c[0] for c in source]
    shorter, head, tail = min(len(chars), len(letters)), 0, 0
    while head < shorter and chars[head] == letters[head]:
        head += 1
    while tail < shorter - head and chars[-1 - tail] == letters[-1 - tail]:
        tail += 1
    place = {n: n for n in range(head)}
    place.update((len(chars) - n, len(letters) - n) for n in range(1, tail + 1))
    middle = letters[head:len(letters) - tail]
    matcher = SequenceMatcher(None, chars[head:len(chars) - tail], middle, autojunk=len(middle) > 4096)
    for a, b, size in matcher.get_matching_blocks():
        place.update((head + a + n, head + b + n) for n in range(size))
    spans = []
    for first, stop in owned:
        hit = [place.get(n) for n in range(first, stop)]
        if not hit:
            spans.append(())
            continue
        contiguous = None not in hit and hit[-1] - hit[0] == len(hit) - 1
        spans.append((source[hit[0]][1], source[hit[-1]][2]) if contiguous else None)
    return spans


def _joined(left, marks, right):
    """True inside one word of a spaced script (native tokens can be subwords)."""
    return all(c in JOINING for c in marks) and not any("\u3040" <= c <= "\u9fff" for c in (left, right))


def _edges(text, words, places):
    """Possible cuts: (text offset, word index, rank, pause, time of the cut)."""
    result, last = [], None
    for index, after in enumerate(places):
        if after == ():
            continue
        previous, last = last, index if after else None
        if previous is None or last is None:
            continue
        before = places[previous]
        between = text[before[1]:after[0]]
        if any(c.isalnum() for c in between) or _joined(text[before[1] - 1], between, text[after[0]]):
            continue
        ended, begins = float(words[previous]["end"]), float(words[index]["start"])
        pause = begins - ended
        if pause < -.05 or begins <= float(words[previous]["start"]):
            continue
        offset = after[0]
        while offset > before[1] and text[offset - 1] in OPENING:
            offset -= 1
        marks = text[before[1]:offset]
        rank = (2 if pause >= .7 or any(c in SENTENCE_END for c in marks) else
                1 if pause >= .3 or any(c in CLAUSE_END for c in marks) else 0)
        result.append((offset, index, rank, max(0., pause), begins))
    return result


def split_long_turn(segment, words, word_text):
    """``[(segment, words), ...]`` in order; the input itself when it is short.

    ``words`` are this segment's own words in request-relative seconds.  With
    no usable word between two sentences the turn stays as the provider sent it.
    """
    text = str(segment.get("text") or "")
    start, end = float(segment["start"]), float(segment["end"])
    if not words or (end - start <= LONG_SECONDS and len(text) <= LONG_CHARACTERS):
        return [(segment, words)]
    edges = _edges(text, words, _word_places(text, [word_text(word) for word in words]))
    offsets = [edge[0] for edge in edges]
    pieces, offset, first, clock = [], 0, 0, start
    while len(text) - offset > PIECE_CHARACTERS or end - clock > PIECE_SECONDS:
        ahead = bisect_right(offsets, offset)
        near = [e for e in edges[ahead:bisect_right(offsets, offset + PIECE_CHARACTERS)]
                if float(words[e[1] - 1]["end"]) - clock <= PIECE_SECONDS]
        # A sliver at either side of the cut helps nobody.
        roomy = [e for e in near if e[4] - clock >= SHORTEST_SECONDS and end - e[4] >= SHORTEST_SECONDS]
        if near:
            cut = max(roomy or near, key=lambda e: (e[2], min(e[3], 1.), e[0]))
        elif ahead < len(edges):
            cut = edges[ahead]
        else:
            break
        pieces.append((offset, cut[0], first, cut[1]))
        offset, first, clock = cut[0], cut[1], cut[4]
    if not pieces:
        return [(segment, words)]
    pieces.append((offset, len(text), first, len(words)))
    result = []
    for number, (left, right, low, high) in enumerate(pieces):
        own = words[low:high]
        part = {key: value for key, value in segment.items() if key != "words"}
        part.update(text=text[left:right].strip(),
                    start=start if number == 0 else float(own[0]["start"]),
                    end=end if number == len(pieces) - 1 else max(float(word["end"]) for word in own))
        result.append((part, own))
    return result
