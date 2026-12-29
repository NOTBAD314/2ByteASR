"""Join what two overlapping recognition windows wrote about the same seconds (2026-12-28).

A long recording is recognized in windows that share 20 s (FireRed: 2 s). Each
window breaks lines in its own places and is a little off in time. Ownership by
the centre of a row, the rule until now, therefore lost a whole line when its
two copies were cut differently and both centres fell into the other window's
half, and kept a line twice in the opposite case. Nothing told the person.

Here the words of both windows are first paired, per speaker, in order and in
time. One cut is then chosen between two paired words, near the middle of the
overlap: the left window keeps everything before it, the right one everything
after it. The cut always falls on a line edge that one of the windows measured,
so a line that has to be shortened takes its new time from the other window's
line edge. No time is ever computed from the number of characters; that estimate
only guides the pairing.

Words that only one window heard on its weaker side are kept when their time was
measured, otherwise only reported. A line repeated right after itself is never
taken from the weaker side: the window that heard the place better knows how
often it was said. All of this is listed for a person (``doubts``), and
``ledger`` says what happened to every row that touches an overlap.

``word_cut`` does the same for windows whose words carry their own times (FireRed).
"""
from __future__ import annotations

from bisect import bisect_left
from dataclasses import dataclass, field
import re

import numpy as np

EDGE_SECONDS = 1.5        # the outermost moments of a window, where words are cut off or invented
REACH_SECONDS = 1.0       # how far the rough times of one word may lie apart
EDGE_DRIFT_SECONDS = .35  # how far two windows may disagree about a measured line edge
WORD_SECONDS = .08        # nobody says a word faster than this
MIN_PIECE_SECONDS = .3
ENDING_SECONDS = 3.       # a decoder that repeats itself does so in the last moments of its window
OPENING = "「『（(《〈【[“‘"


@dataclass(eq=False)
class Piece:
    """The part of one raw row that is still in use: words ``low`` to ``high``.

    A word is one Chinese or Japanese character, or one word of a script with spaces.
    ``places`` are the positions of the words in the raw text.
    """
    window: int
    row: int
    source: dict
    words: tuple
    places: tuple
    start: float
    end: float
    low: int = 0
    high: int = 0
    touched: bool = False

    @property
    def speaker(self):
        return str(self.source.get("speaker") or "S00")

    def times(self):
        """A rough time for every word, for pairing only."""
        sizes = [max(1., len(word) * .35) for word in self.words[self.low:self.high]]
        scale, passed, result = (self.end - self.start) / max(1., sum(sizes)), 0., []
        for size in sizes:
            result.append(self.start + (passed + size / 2) * scale)
            passed += size
        return result

    def edge_of_text(self, index):
        """Where in the raw text word ``index`` begins, with an opening quote."""
        if index >= len(self.places):
            return len(self.source["text"])
        place = self.places[index]
        text = self.source["text"]
        while place and text[place - 1] in OPENING:
            place -= 1
        return place

    def text(self, low=None, high=None):
        low, high = self.low if low is None else low, self.high if high is None else high
        return self.source["text"][self.edge_of_text(low) if low else 0:self.edge_of_text(high)].strip()


@dataclass
class Joined:
    rows: list
    seams: list = field(default_factory=list)


def _spaced(char):
    """Letters and digits of scripts that put spaces between words (Latin, Cyrillic, Greek, Arabic, Hangul)."""
    code = ord(char)
    return char.isalnum() and (code < 0x0900 or 0x1E00 <= code < 0x2000 or 0xAC00 <= code <= 0xD7A3)


def _amounts(text):
    """{first place: (place after it, digits)} of amounts written with 十百千万亿: 一万二千 is the word 12000."""
    from twobyteasr.subtitle_rules.number_fidelity import CN, integer_value
    found = {}
    for match in re.finditer(rf"(?:\d+(?:[,，]\d{{3}})*|[{CN}])+", text):
        said = re.sub("[,，]", "", match[0])
        value = integer_value(said) if re.search("[十百千万亿]", said) and len(said) > 1 else None
        if value:
            found[match.start()] = match.end(), value
    return found


def split_words(text, content, fold, known=None):
    """(words, places): what ``content`` counts as text, folded; 2,000 and don't are one word each."""
    known = {} if known is None else known
    words, places, last = [], [], None
    plain = [fold(char) for char in text]          # 萬 and 兩 are 万 and 两 here
    amounts, passed = _amounts("".join(one if len(one) == 1 else char for one, char in zip(plain, text))), 0
    for place, char in enumerate(text):
        if place < passed:
            continue
        if place in amounts:                      # one window writes 12,000 and the next one 一万二千
            passed, value = amounts[place]
            words.append(value)
            places.append(place)
            last = None
            continue
        if char not in known:
            known[char] = fold(content(char))
        if not known[char]:
            continue
        if last is not None and _spaced(char) and _spaced(text[last]) and place - last <= 2 and not text[last + 1:place].isspace():
            words[-1] += known[char]
        else:
            words.append(known[char])
            places.append(place)
        last = place
    return tuple(words), tuple(places)


def _pieces(window, rows, content, fold):
    known, result = {}, []
    for number, source in enumerate(rows):
        words, places = split_words(source["text"], content, fold, known)
        result.append(Piece(window, number, source, words, places, float(source["start"]), float(source["end"]), 0, len(words)))
    return result


def pair_in_order(left, right, reach, far=np.inf):
    """Pairs (i, j) of equal words: as many as possible, in order, in runs, close in time.

    ``left`` and ``right`` are (text, seconds, slack, earliest, latest, opening): a rough time,
    how rough it is, the span the measured line edges leave for the word, and whether it opens
    a line (1) or a very short line (2). A run of equal words that starts in the middle of both
    lines has to be three words long to count. A line said twice pairs with itself twice; a
    copy with nothing left to pair with stays single. A pair counts less the further apart
    its times are, up to ``far`` where one of them is rough: a word that shares out a long
    gap with others may be anywhere in it.
    """
    if not left or not right:
        return []
    names = {}
    first = [names.setdefault(item[0], len(names)) for item in left]
    second = np.array([names.setdefault(item[0], len(names)) for item in right])
    times, slack, earliest, latest, opening = np.array([item[1:] for item in right], dtype=float).T
    low = -1e9
    ends, best = np.full(len(right), low), np.zeros(len(right) + 1)
    all_ends, all_best, joined = [], [best], []
    before = left[0][1]
    gaps = np.diff(times, prepend=times[0])
    for name, (_, time, own, begin, end, opens) in zip(first, left):
        away = np.abs(times - time)
        fits = ((second == name) & (away <= reach + np.maximum(slack, own))
                & (earliest <= end + EDGE_DRIFT_SECONDS) & (latest >= begin - EDGE_DRIFT_SECONDS))
        # Neighbours in both windows belong together, unless only one window has a pause there.
        follow = np.concatenate(([low], ends[:-1])) + np.where(np.abs(gaps - (time - before)) < .6, 1.5, 1.)
        both = np.minimum(opening, opens) >= 1
        alone = best[:-1] + np.where(both | (np.maximum(opening, opens) == 2), 1., np.where(np.maximum(opening, opens) == 1, 0., -1.5))
        ends = np.where(fits, np.maximum(follow, alone) - .3 * np.where(np.maximum(slack, own) > 0, np.minimum(away, far), away), low)
        joined.append(follow > alone)
        best = best.copy()
        best[1:] = np.maximum(best[1:], np.maximum.accumulate(ends))
        all_ends.append(ends)
        all_best.append(best)
        before = time
    pairs, i, j = [], len(left) - 1, len(right)
    while i >= 0 and j > 0:
        value = all_best[i + 1][j]
        if value == all_best[i][j]:
            i -= 1
            continue
        if value == all_best[i + 1][j - 1]:
            j -= 1
            continue
        while True:
            pairs.append((i, j - 1))
            run = joined[i][j - 1]
            i, j = i - 1, j - 1
            if not run:
                break
    return pairs[::-1]


class _Lane:
    """One speaker's words of one window near the overlap."""

    def __init__(self, pieces):
        self.pieces = sorted(pieces, key=lambda piece: (piece.start, piece.end))
        self.words = [(piece, index) for piece in self.pieces for index in range(piece.low, piece.high)]
        self.times = [time for piece in self.pieces for time in piece.times()]

    def __len__(self):
        return len(self.words)

    def text(self, low, high):
        return tuple(piece.words[index] for piece, index in self.words[max(0, low):high])

    def is_edge(self, at):
        """A line of this window ends right before word ``at`` or begins with it."""
        return at in (0, len(self.words)) or self.words[at - 1][0] is not self.words[at][0]

    def before(self, at):
        return self.words[at - 1][0].end if at > 0 else None

    def after(self, at):
        return self.words[at][0].start if at < len(self.words) else None

    def items(self, low, high, cut_off=None):
        """``cut_off``: where the window stops. The first word of the next line may stand at the end of its last row."""
        result = []
        for (piece, index), time in zip(self.words[low:high], self.times[low:high]):
            length = piece.end - piece.start
            least = min(WORD_SECONDS, length / (piece.high - piece.low))
            result.append((piece.words[index], time, min(2., length / 8),
                           piece.start + (index - piece.low) * least, piece.end - (piece.high - 1 - index) * least,
                           (cut_off is not None and piece.end > cut_off - .3 and index >= piece.high - 3) if index > piece.low
                           else 2 if piece.high - piece.low <= 2 else 1))
        return result


def _pair_lanes(left, right, begin, end):
    """Paired words of two lanes; a row that shares only stray words with the other window pairs with none."""
    spans = []
    for lane in (left, right):
        inside = [index for index, time in enumerate(lane.times) if begin - 4 <= time <= end + 4]
        spans.append((inside[0], inside[-1] + 1) if inside else (0, 0))
    pairs = pair_in_order(left.items(*spans[0], cut_off=end), right.items(*spans[1]), REACH_SECONDS)
    pairs = [(i + spans[0][0], j + spans[1][0]) for i, j in pairs]
    runs = []
    for i, j in pairs:
        if runs and (i, j) == (runs[-1][0] + runs[-1][2], runs[-1][1] + runs[-1][2]):
            runs[-1][2] += 1
        else:
            runs.append([i, j, 1])
    # A few equal words between two different sentences are chance, not the same speech.
    while runs:
        bounds = [(0, 0, 0), *runs, (len(left), len(right), 0)]
        worst = None
        for number in range(1, len(bounds) - 1):
            (i0, j0, n0), (i, j, count), (i2, j2, _) = bounds[number - 1:number + 2]
            clash = min(i - i0 - n0, j - j0 - n0) + min(i2 - i - count, j2 - j - count)
            if clash >= count * (3 if count < 3 else 2) and (worst is None or (count, -clash) < worst[:2]):
                worst = count, -clash, number - 1
        if worst is None:
            break
        del runs[worst[2]]
    return [(i + step, j + step) for i, j, count in runs for step in range(count)]


def _single_runs(lane, other, pairs, side, last_words):
    """Runs of words the other window did not write: (low, high, place in the other lane, kind).

    ``one_window``: nothing stands in the other lane. ``differs``: something else does.
    ``repeated``: the window's last words once more, right at its end.
    """
    size, bounds = len(lane), [(-1, -1), *((pair[side], pair[1 - side]) for pair in pairs), (len(lane), len(other))]
    runs = []
    for (p1, q1), (p2, q2) in zip(bounds, bounds[1:]):
        low, high = p1 + 1, p2
        if high == low:
            continue
        length = high - low
        first, last = lane.times[low] - .8, lane.times[high - 1] + .8
        facing = sum(first <= time <= last for time in other.times[q1 + 1:q2])
        repeated = (side == 0 and high == size and lane.words[-1][0] in last_words
                    and low >= length and lane.text(low - length, low) == lane.text(low, high))
        runs.append((low, high, (q1, q2), "repeated" if repeated else "one_window" if facing * 2 < length else "differs"))
    return runs


def _across(pairs, at, side, times, other, moment):
    """The place in the other lane that goes with a line edge before word ``at``, and how unsure it is."""
    count = bisect_left([pair[side] for pair in pairs], at)
    p1, q1 = (pairs[count - 1][side], pairs[count - 1][1 - side]) if count else (-1, -1)
    p2, q2 = (pairs[count][side], pairs[count][1 - side]) if count < len(pairs) else (len(times), len(other))
    before, after, gap = at - 1 - p1, p2 - at, q2 - q1 - 1
    if gap == 0:
        return q2, 0
    # The left window keeps what is before the cut and the right one what is after it, so
    # words between the two paired ones stay with the window that goes on writing there.
    if not before and not after:
        return (q1 + 1 if side == 0 else q2), 0
    if side == 0 and not before or side == 1 and not after and q2 < len(other):
        return (q1 + 1 if side == 0 else q2), 0
    if side == 0 and not after and q2 < len(other):
        return q2, 0
    if side == 1 and not before and q1 >= 0:
        return q1 + 1, 0
    place = q1 + 1
    while place < q2 and other.times[place] < moment:
        place += 1
    return place, min(gap, before + after)


def _choose_cut(left, right, pairs, singles, begin, end):
    middle = (begin + end) / 2
    lost_left, lost_right = np.zeros(len(left) + 1), np.zeros(len(right) + 1)
    for lost, runs in ((lost_left, singles[0]), (lost_right, singles[1])):
        for low, high, _, kind in runs:
            lost[low:high] = kind == "one_window"
    dropped_after = np.concatenate((np.cumsum(lost_left[:-1][::-1])[::-1], [0.]))
    dropped_before = np.concatenate(([0.], np.cumsum(lost_right[:-1])))
    best = None
    for side, lane, other in ((0, left, right), (1, right, left)):
        for at in range(len(lane) + 1):
            if not lane.is_edge(at):
                continue
            before, after = lane.before(at), lane.after(at)
            moments = [moment for moment in (before, after) if moment is not None]
            moment = min(max(middle, min(moments)), max(moments)) if len(moments) == 2 else moments[0]
            place, unsure = _across(pairs, at, side, lane.times, other, moment)
            i, j = (at, place) if side == 0 else (place, at)
            clean = other.is_edge(place)
            weak = moment > end - EDGE_SECONDS or moment < begin + EDGE_SECONDS
            cost = (dropped_after[i] + dropped_before[j] + abs(moment - middle) * .5 + (0 if clean else 1.) + unsure + (4. if weak else 0.))
            choice = (cost, abs(moment - middle), side, i, j, moment, clean, unsure, weak)
            if best is None or choice < best:
                best = choice
    return best


def _shorten(left, right, i, j, pairs):
    """Apply the cut. A row cut in the middle gets the measured line edge of the other window.

    Returns the rows whose new time is only known to lie between two line edges.
    """
    count = bisect_left([pair[0] for pair in pairs], i)
    p1, q1 = pairs[count - 1] if count else (-1, -1)
    p2, q2 = pairs[count] if count < len(pairs) else (len(left), len(right))
    open_rows = []
    for at, lane, other, there in ((i, left, right, j), (j, right, left, i)):
        cut = lane.words[at] if at < len(lane) else (None, 0)
        inside = 0 < at < len(lane) and not lane.is_edge(at)
        passed = False
        for piece in lane.pieces:
            if piece is not cut[0]:
                if passed == (lane is left):
                    piece.high = piece.low
                continue
            passed = True
            if not inside:
                if lane is left:
                    piece.high = piece.low
                continue
            before, after = other.before(there), other.after(there)
            # Words at the cut that the other window did not write lie past its line edge:
            # then only its next line edge is certain.
            beyond = p1 < i - 1 and q1 == j - 1 if lane is left else q2 > j and p2 == i
            moment = before if (lane is left) != beyond else after
            # Each window missed another line here: that edge belongs to a line on the other side of this one.
            if before is not None and after is not None and (before < piece.start + MIN_PIECE_SECONDS if lane is left and not beyond
                                                             else lane is right and not beyond and after > piece.end - MIN_PIECE_SECONDS):
                moment, beyond = after if lane is left else before, True
            if moment is None:
                moment = after if before is None else before
            piece.touched = True
            if lane is left:
                piece.end = min(piece.end, max(piece.start + MIN_PIECE_SECONDS, moment))
                piece.high = cut[1]
            else:
                piece.start = max(piece.start, min(piece.end - MIN_PIECE_SECONDS, moment))
                piece.low = cut[1]
            if beyond and (before is None or after is None or after - before > .5):
                open_rows.append(piece)
    return open_rows


def _overlap(a, b):
    return max(0., min(a.end, b.end) - max(a.start, b.start))


def _touches_edge(piece, side, first, last, begin, end):
    """The words stop or begin where the window does, so they may be cut off."""
    return last == piece.high and piece.end > end - .3 if side == 0 else first == piece.low and piece.start < begin + .3


def _doubt(kind, piece, adopted, low=None, high=None, start=None, end=None):
    return dict(kind=kind, adopted=adopted, window=piece.window, row=piece.row, speaker=piece.speaker,
                text=piece.text(low, high), start=round(piece.start if start is None else start, 3),
                end=round(piece.end if end is None else end, 3))


def _said_again(piece, window_rows, others, end):
    """The window's last row is its line before once more, and the other window did not hear it that often.

    A decoder that runs out of speech repeats itself; a person who does is heard by both windows.
    """
    told = piece.words[piece.low:piece.high]
    earlier = [row for row in window_rows if row.speaker == piece.speaker and row.start < piece.start]
    if not told or not earlier:
        return False
    before = max(earlier, key=lambda row: (row.end, row.start))
    if before.words[-len(told):] != told:
        return False

    def times_said(rows):
        lane, at, count = _Lane([row for row in rows if row.speaker == piece.speaker and row.high > row.low]), 0, 0
        while at <= len(lane) - len(told):
            if before.start - 2 <= lane.times[at] <= end and lane.text(at, at + len(told)) == told:
                count, at = count + 1, at + len(told)
            else:
                at += 1
        return count
    return times_said(others) < times_said(window_rows)


def _join_lanes(left, right, begin, end, last_words, doubts, extra):
    """Cut one pair of lanes; returns None when they share no speech."""
    pairs = _pair_lanes(left, right, begin, end)
    if not pairs:
        return None
    paired = [{lane.words[pair[side]][0] for pair in pairs} for side, lane in ((0, left), (1, right))]
    if any(piece not in paired[side] for side, lane in ((0, left), (1, right)) for piece in lane.pieces):
        return paired                             # the caller puts the other rows aside first
    singles = [_single_runs(left, right, pairs, 0, last_words), _single_runs(right, left, pairs, 1, last_words)]
    cost, _, _, i, j, moment, clean, unsure, weak = _choose_cut(left, right, pairs, singles, begin, end)
    # Decide about the words only one window wrote before the cut changes any row.
    found, unlisted = [], False
    for side, lane, other in ((0, left, right), (1, right, left)):
        for low, high, (q1, q2), kind in singles[side]:
            run = low, high
            low, high = (max(low, i), high) if side == 0 else (low, min(high, j))
            while low < high:
                piece, first = lane.words[low]
                stop = low
                while stop < high and lane.words[stop][0] is piece:
                    stop += 1
                last = lane.words[stop - 1][1] + 1
                size = len("".join(piece.words[first:last]))
                if size >= (4 if kind == "differs" else 1):
                    # A line the other window broke off beside these words measured where they begin or end.
                    # Each window may have missed another copy of a line said twice, so words of the other
                    # window may stand in between, as long as they were said at another time.
                    start = piece.start if first == piece.low else other.before(q1 + 1) if low == run[0] and other.is_edge(q1 + 1) else None
                    finish = piece.end if last == piece.high else other.after(q2) if stop == run[1] and other.is_edge(q2) else None
                    if start is not None and finish is not None and any(start < time < finish for time in other.times[q1 + 1:q2]):
                        start = None
                    if (kind == "one_window" and start is not None and finish is not None
                            and finish - start >= MIN_PIECE_SECONDS):
                        kind = "cut_off" if _touches_edge(piece, side, first, last, begin, end) else kind
                        extra.append(Piece(piece.window, piece.row, piece.source, piece.words, piece.places, start, finish,
                                           first, last, True))
                        found.append(_doubt(kind, piece, True, first, last, start, finish))
                    else:
                        found.append(_doubt(kind, piece, False, first, last, lane.times[low], lane.times[stop - 1]))
                else:
                    unlisted = True               # a short difference is only covered by the question about the cut
                low = stop
    # No question about whole lines of one speaker with nothing left out; two people may have said the same words.
    if unsure or weak and (not clean or unlisted or left.pieces[0].speaker != right.pieces[0].speaker):
        piece = left.words[min(i, len(left) - 1)][0]
        found.append(dict(_doubt("cut", piece, True), start=round(moment - 1, 3), end=round(moment + 1, 3)))
    found.extend(_doubt("time", piece, True) for piece in _shorten(left, right, i, j, pairs))
    doubts.extend(found)
    return dict(speaker=left.pieces[0].speaker, other_speaker=right.pieces[0].speaker, at=round(moment, 3), measured_in_both=clean)


def _join_pair(left, right, begin, end, left_window):
    """Join two neighbouring windows in place; returns extra pieces and the record of this seam."""
    middle = (begin + end) / 2
    # The same line may end a little before the overlap in one window and a little inside it in the other.
    near = [[piece for piece in left if piece.high > piece.low and piece.end > begin - EDGE_DRIFT_SECONDS],
            [piece for piece in right if piece.high > piece.low and piece.start < end + EDGE_DRIFT_SECONDS]]
    doubts, extra, cuts = [], [], []
    alone = [[], []]
    last = {}
    for piece in near[0]:
        if piece.end > end - ENDING_SECONDS and piece.end >= last.get(piece.speaker, piece).end:
            last[piece.speaker] = piece
    for piece in last.values():
        if _said_again(piece, left_window, near[1], end):
            doubts.append(_doubt("repeated", piece, False))
            piece.high = piece.low
    near[0] = [piece for piece in near[0] if piece.high > piece.low]
    last_words = set(last.values())
    speakers = sorted({piece.speaker for side in near for piece in side})
    groups = [[[piece for piece in side if piece.speaker == speaker] for side in near] for speaker in speakers]
    # Last comes the speech whose speaker the two windows disagree about: it, too, counts once.
    for group in [*groups, None]:
        lanes = group or alone
        pooled = group is None
        if pooled:
            alone = [[], []]
        while lanes[0] and lanes[1]:
            outcome = _join_lanes(_Lane(lanes[0]), _Lane(lanes[1]), begin, end, last_words, doubts, extra)
            if outcome is None:
                break
            if isinstance(outcome, dict):
                cuts.append(dict(outcome, speakers_differ=True) if pooled else outcome)
                lanes = [[], []]
                break
            for side in (0, 1):
                alone[side].extend(piece for piece in lanes[side] if piece not in outcome[side])
            lanes = [[piece for piece in lanes[side] if piece in outcome[side]] for side in (0, 1)]
        for side in (0, 1):
            alone[side].extend(lanes[side])
    for side, rows, others in ((0, left, right), (1, right, left)):
        for piece in alone[side]:
            centre = (piece.start + piece.end) / 2
            if (centre < middle) == (side == 0):
                continue                          # heard by the window that knows this half better
            told = piece.words
            taken = sum(_overlap(piece, row) for row in others if row.high > row.low and row.speaker == piece.speaker)
            if taken >= .5 * (piece.end - piece.start):
                if len("".join(told)) >= 4:
                    doubts.append(_doubt("differs", piece, False))
                piece.high = piece.low            # the window that knows this half wrote something else
            else:
                doubts.append(_doubt("cut_off" if _touches_edge(piece, side, piece.low, piece.high, begin, end) else "one_window",
                                     piece, True))
    return extra, dict(start=round(begin, 3), end=round(end, 3), cuts=cuts, doubts=sorted(doubts, key=lambda row: row["start"]),
                       touched=[(piece.window, piece.row) for side in near for piece in side])


def join_windows(windows, *, content, fold=str.casefold):
    """``windows``: (start s, end s, rows) in order, rows with absolute times and final speaker labels.

    Returns the rows of the whole recording. A row that no seam changed is passed on
    as it came in. ``seams`` tells for every row near an overlap which part was used.
    """
    pieces = [_pieces(number, rows, content, fold) for number, (_, _, rows) in enumerate(windows)]
    extras, seams, so_far = [], [], list(pieces[0]) if pieces else []
    for number in range(1, len(windows)):
        begin, end = float(windows[number][0]), float(windows[number - 1][1])
        # Short windows can share a moment three times, so the left side is everything kept so far.
        so_far = [piece for piece in so_far if piece.end > begin - EDGE_DRIFT_SECONDS]
        if end > begin:
            extra, seam = _join_pair(so_far, pieces[number], begin, end, pieces[number - 1])
            extras.extend(extra)
            so_far.extend(extra)
            seams.append(dict(seam, left=number - 1, right=number))
        so_far.extend(pieces[number])
    used = {}
    rows = []
    for piece in [*(piece for window in pieces for piece in window), *extras]:
        if piece.high <= piece.low:
            continue
        used.setdefault((piece.window, piece.row), []).append((piece.low, piece.high))
        if piece.touched:
            rows.append(dict(piece.source, start=piece.start, end=piece.end, text=piece.text()))
        else:
            rows.append(piece.source)
    for seam in seams:
        # [window, row, words in the row, [[from, to], ...] words in use]; the rest is a copy or a doubt.
        seam["ledger"] = [[window, row, len(pieces[window][row].words), [list(part) for part in used.get((window, row), ())]]
                          for window, row in seam.pop("touched")]
    return Joined(rows, seams)


def word_cut(left, right, begin, end, *, reach=.3, fold=str.casefold):
    """Where two windows of timed words meet: (left words kept, first right word kept), or None.

    ``left`` and ``right`` are (text, start s, end s, slack s) in order; ``slack`` is 0 for a
    measured time. The same word is a few hundredths of a second off between two windows. A
    border in time alone therefore keeps a word that lies on it twice, or loses it; a border
    between two paired words does neither. A word without a measured time is not parted from
    the word before it, is only a copy of a word that is no copy of another one, and gives way
    to its measured copy where a pause makes its own place unsure.
    """
    near = [[number for number, (_, start, stop, slack) in enumerate(words)
             if begin - reach - slack <= (start + stop) / 2 <= end + reach + slack] for words in (left, right)]
    lanes = [[(fold(text), (start + stop) / 2, slack, start - slack, stop + slack, 1)
              for text, start, stop, slack in (words[number] for number in numbers)] for words, numbers in zip((left, right), near)]
    pairs = pair_in_order(*lanes, reach, far=1.)
    if not pairs:
        return None
    middle, best = (begin + end) / 2, None
    times = [[word[1] for word in lane] for lane in lanes]
    paired = [{pair[side] for pair in pairs} for side in (0, 1)]
    bounds = [(-1, -1), *pairs, (len(times[0]), len(times[1]))]
    slacks = [(lanes[0][p][2], lanes[1][q][2]) for p, q in pairs]
    unsure = sum(min(1., max(0., right_slack - left_slack)) for left_slack, right_slack in slacks)
    for (p1, q1), (p2, q2) in zip(bounds, bounds[1:]):
        if p1 >= 0:                               # the pair before this place is now taken from the left window
            left_slack, right_slack = slacks.pop(0)
            unsure += min(1., max(0., left_slack - right_slack)) - min(1., max(0., right_slack - left_slack))
        for i in range(p1 + 1, p2 + 1):
            last = times[0][i - 1] if i else begin
            j = q1 + 1
            while j < q2 and times[1][j] <= last + .04 and (i > p1 + 1 or not lanes[1][j][2]):
                j += 1
            first = times[1][j] if j < len(times[1]) else end
            kept = [*times[0][:i], *times[1][j:]]
            single = ([times[1][number] for number in range(j, len(times[1])) if number not in paired[1]],
                      [times[0][number] for number in range(i) if number not in paired[0]])
            dropped = ([(*lanes[0][number][1:3], single[0]) for number in range(i, len(times[0])) if number not in paired[0]]
                       + [(*lanes[1][number][1:3], single[1]) for number in range(j) if number not in paired[1]])
            lost = sum(all(abs(time - other) > .1 + slack for other in (alone if slack else kept)) for time, slack, alone in dropped)
            lost += unsure + (j < len(times[1]) and near[1][j] > 0 and lanes[1][j][2] > 0)
            away = abs(min(max(middle, last), max(last, first)) - middle)
            if best is None or (lost + away, i, j) < best:
                best = lost + away, i, j
    _, i, j = best
    return (near[0][i] if i < len(near[0]) else near[0][-1] + 1), (near[1][j] if j < len(near[1]) else near[1][-1] + 1)
