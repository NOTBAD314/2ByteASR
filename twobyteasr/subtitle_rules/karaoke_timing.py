"""K-axis (karaoke) timing for one caption: split, measure, check and ASS tags (2026-12-09).

A caption's karaoke timing lives in ``cue.transform["karaoke"]`` (an optional
key; projects without it are unchanged)::

    {"version": 1, "split": "char" | "kana" | "syllable", "source": "words" | "lyrics" | "even" | "manual",
     "text": <caption text when timed>, "duration_ms": <caption length when timed>,
     "spans": [[char_start, char_end], ...],      # cover the text in order
     "marks": [t0, t1, ..., tn]}                   # ms from the caption start; unit i is marks[i]..marks[i+1]

``marks[0]`` is the silence before the first unit. Spaces and punctuation ride
with the unit before them (or the first unit), so every unit holds a letter.

Timing comes from measured word times (recognition words through
``cue_word_alignment.cue_words``, or the words a lyrics alignment stored for
the caption), spread inside each word by letter count; captions without
measured words are spread evenly by letter count and say so (``source`` =
``even``).  The text or the length of a caption may change after timing:
``status`` reports that, and ``realign`` measures again.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Iterable, Mapping, Sequence

KEY = "karaoke"
VERSION = 1
SPLIT_MODES = ("char", "kana", "syllable")
SPLIT_LABELS = {"char": "按字", "kana": "按假名", "syllable": "按音节"}
ASS_TAGS = ("k", "kf", "ko")
MIN_UNIT_MS = 10           # one ASS centisecond

_SMALL_KANA = set("ゃゅょぁぃぅぇぉゎャュョァィゥェォヮㇰㇱㇲㇳㇴㇵㇶㇷㇸㇹㇺㇻㇼㇽㇾㇿ")
_LATIN_WORD = re.compile(r"[^\W\d_](?:[^\W_]|['’-](?=[^\W_]))*|\d+(?:[.,:]\d+)*", re.UNICODE)
_VOWELS = set("aeiouyAEIOUYàáâãäåèéêëìíîïòóôõöùúûüýÿæœ")


def _script(char: str) -> str:
    if char.isspace():
        return "space"
    if not char.isalnum():
        return "mark"          # 、。！ and other punctuation ride with a neighbour
    name = unicodedata.name(char, "")
    if "HIRAGANA" in name or "KATAKANA" in name or char == "ー":
        return "kana"
    if "CJK" in name or "IDEOGRAPH" in name or "HANGUL" in name or "BOPOMOFO" in name:
        return "cjk"
    if char.isalnum():
        return "latin"
    return "mark"


def _latin_syllables(word: str) -> list[tuple[int, int]]:
    """Vowel-group syllables of one Latin word: each vowel group starts a syllable after its consonants.

    "karaoke" → ka·ra·o·ke, "singing" → sin·ging; a word with one vowel group stays whole.
    """
    groups = [m.span() for m in re.finditer(r"[%s]+" % "".join(_VOWELS), word)]
    if len(groups) <= 1 or not word.isalpha():
        return [(0, len(word))]
    cuts = []
    for (_, end), (next_start, _) in zip(groups, groups[1:]):
        consonants = next_start - end
        # One consonant goes with the next vowel (ka·ra); two or more split (sin·ging).
        cuts.append(end + (0 if consonants <= 1 else consonants - 1))
    if word[-1] in "eE" and groups[-1] == (len(word) - 1, len(word)) and len(groups) == 2:
        cuts.pop()             # a silent final e: "love", "time" stay one syllable
    edges = [0, *[c for c in cuts if 0 < c < len(word)], len(word)]
    return [(a, b) for a, b in zip(edges, edges[1:]) if b > a]


def split_units(text: str, mode: str = "char") -> list[tuple[int, int]]:
    """Unit spans that cover ``text``; spaces and marks join the unit before them.

    * char: each CJK / kana character, each Latin word or number;
    * kana: like char, but a small kana (ゃ ゅ ょ ァ …) joins the kana before it (one mora);
    * syllable: like kana, and Latin words split into vowel-group syllables.
    """
    if mode not in SPLIT_MODES:
        raise ValueError(f"unknown split mode: {mode}")
    cores: list[tuple[int, int]] = []
    index = 0
    while index < len(text):
        char = text[index]
        script = _script(char)
        if script in {"cjk", "kana"}:
            if (mode != "char" and char in _SMALL_KANA and cores and cores[-1][1] == index
                    and _script(text[cores[-1][0]]) == "kana"):
                cores[-1] = (cores[-1][0], index + 1)
            else:
                cores.append((index, index + 1))
            index += 1
            continue
        if script == "latin":
            match = _LATIN_WORD.match(text, index)
            end = match.end() if match and match.end() > index else index + 1
            word = text[index:end]
            if mode == "syllable":
                cores.extend((index + a, index + b) for a, b in _latin_syllables(word))
            else:
                cores.append((index, end))
            index = end
            continue
        index += 1
    if not cores:
        return [(0, len(text))] if text else []
    spans = []
    for number, (start, end) in enumerate(cores):
        begin = 0 if number == 0 else start
        finish = cores[number + 1][0] if number + 1 < len(cores) else len(text)
        spans.append((begin, finish))
    return spans


def _letters(text: str) -> int:
    return max(1, sum(1 for char in text if char.isalnum()))


@dataclass(frozen=True)
class WordTime:
    char_start: int
    char_end: int
    start_ms: int          # from the caption start
    end_ms: int


def _even_marks(text: str, spans: Sequence[tuple[int, int]], duration: int, start: int = 0) -> list[int]:
    weights = [_letters(text[a:b]) for a, b in spans]
    total = sum(weights) or 1
    marks, used = [start], 0
    for weight in weights:
        used += weight
        marks.append(start + round((duration - start) * used / total))
    return marks


def measure(text: str, spans: Sequence[tuple[int, int]], duration_ms: int,
            words: Sequence[WordTime] = ()) -> tuple[list[int], str]:
    """(marks, source): unit boundaries from measured words, or even spread when none apply."""
    duration = max(len(spans) * MIN_UNIT_MS, int(duration_ms))
    usable = sorted((w for w in words if w.char_end > w.char_start and w.end_ms > w.start_ms),
                    key=lambda w: w.char_start)
    if not spans:
        return [0], "even"
    if not usable:
        return _even_marks(text, spans, duration), "even"
    # Each unit's core (its first letter) falls inside one word, or between words.
    starts: list[float | None] = []
    ends: list[float | None] = []
    for a, b in spans:
        core = next((i for i in range(a, b) if text[i].isalnum()), a)
        word = next((w for w in usable if w.char_start <= core < w.char_end), None)
        if word is None:
            starts.append(None)
            ends.append(None)
            continue
        inside = [(x, y) for x, y in spans
                  if word.char_start <= next((i for i in range(x, y) if text[i].isalnum()), x) < word.char_end]
        weights = [_letters(text[max(x, word.char_start):min(y, word.char_end)]) for x, y in inside]
        position = inside.index((a, b))
        total = sum(weights) or 1
        span_ms = word.end_ms - word.start_ms
        before = sum(weights[:position])
        starts.append(word.start_ms + span_ms * before / total)
        ends.append(word.start_ms + span_ms * (before + weights[position]) / total)
    known = [i for i, value in enumerate(starts) if value is not None]
    if not known:
        return _even_marks(text, spans, duration), "even"
    # Units without a word share the time between their measured neighbours.
    for i in range(len(spans)):
        if starts[i] is not None:
            continue
        left = max((k for k in known if k < i), default=None)
        right = min((k for k in known if k > i), default=None)
        lo = ends[left] if left is not None else 0
        hi = starts[right] if right is not None else duration
        run = [j for j in range(left + 1 if left is not None else 0, right if right is not None else len(spans))]
        step = (hi - lo) / max(1, len(run))
        for n, j in enumerate(run):
            starts[j], ends[j] = lo + step * n, lo + step * (n + 1)
        known = sorted(set(known) | set(run))
    marks = [max(0, round(starts[0]))]
    for i in range(1, len(spans)):
        # A pause between two units belongs to the earlier one (it keeps holding).
        marks.append(round(starts[i]))
    marks.append(round(max(ends[-1], marks[-1] + MIN_UNIT_MS)))
    return _clean(marks, duration), "words"


def _clean(marks: Sequence[float], duration: int) -> list[int]:
    """Monotone, at least MIN_UNIT_MS per unit, inside the caption."""
    count = len(marks) - 1
    result = [int(round(value)) for value in marks]
    result[0] = max(0, min(result[0], duration - count * MIN_UNIT_MS))
    for i in range(1, len(result)):
        result[i] = max(result[i], result[i - 1] + MIN_UNIT_MS)
    overflow = result[-1] - duration
    if overflow > 0:
        for i in range(len(result) - 1, 0, -1):
            result[i] = min(result[i], duration - (len(result) - 1 - i) * MIN_UNIT_MS)
            result[i - 1] = min(result[i - 1], result[i] - MIN_UNIT_MS)
        result[0] = max(0, result[0])
    return result


def timing_of(cue) -> dict | None:
    transform = getattr(cue, "transform", None) or {}
    if not isinstance(transform, dict):
        from ..projects.studio_revisions import thaw_json      # immutable render revisions
        transform = thaw_json(transform) or {}
    value = transform.get(KEY) if hasattr(transform, "get") else None
    if value is not None and not isinstance(value, dict):
        from ..projects.studio_revisions import thaw_json
        value = thaw_json(value)
    if not isinstance(value, dict) or value.get("version") != VERSION:
        return None
    spans, marks = value.get("spans"), value.get("marks")
    if (not isinstance(spans, (list, tuple)) or not isinstance(marks, (list, tuple))
            or len(marks) != len(spans) + 1 or not spans):
        return None
    text = str(value.get("text", ""))
    if spans[0][0] != 0 or spans[-1][1] != len(text) or any(a[1] != b[0] for a, b in zip(spans, spans[1:])):
        return None
    if any(b < a + MIN_UNIT_MS for a, b in zip(marks, marks[1:])) or marks[0] < 0:
        return None
    return {**value, "spans": [list(span) for span in spans], "marks": list(marks)}


def make_timing(text: str, duration_ms: int, split: str, spans, marks, source: str) -> dict:
    return {"version": VERSION, "split": split, "source": source, "text": text, "duration_ms": int(duration_ms),
            "spans": [[int(a), int(b)] for a, b in spans], "marks": [int(m) for m in marks]}


def on_shown_text(timing: dict, styled) -> dict:
    """The same timing on the caption as its punctuation style shows it.

    ``styled`` is the ``punctuation_style.StyledText`` of ``timing["text"]``. The style changes no
    letter, so units and times stay; a mark or space it adds rides with the unit before it, as in
    ``split_units``. Units of one converted formula (``$x^2$`` → x²) have no text of their own any
    more: they become one unit that lasts as long as they did together.
    """
    starts, marks = [0], [timing["marks"][0]]
    for (a, b), mark in zip(timing["spans"][1:], timing["marks"][1:]):
        place = styled.shown_range(a, b)
        if place is not None and place[0] > starts[-1]:
            starts.append(place[0])
            marks.append(mark)
    return {**timing, "text": styled.text, "marks": [*marks, timing["marks"][-1]],
            "spans": [[a, b] for a, b in zip(starts, [*starts[1:], len(styled.text)])]}


def status(cue) -> str:
    """"none", "ok", "text_changed" or "duration_changed".

    A display copy with the speaker's name in front is judged by its caption text alone.
    """
    timing = timing_of(cue)
    if timing is None:
        return "none"
    if timing.get("text") != getattr(cue, "_speaker_name_body", cue.text):
        return "text_changed"
    if int(timing.get("duration_ms", -1)) != cue.end_ms - cue.start_ms or timing["marks"][-1] > cue.end_ms - cue.start_ms:
        return "duration_changed"
    return "ok"


STATUS_MESSAGES = {
    "text_changed": "字幕文字在打 K 轴之后改过，K 轴和字幕不匹配，请重新对齐",
    "duration_changed": "字幕时长在打 K 轴之后改过，K 轴和字幕不匹配，请重新对齐或按比例缩放",
}


def rescale(timing: dict, duration_ms: int) -> dict:
    """Same units, boundaries scaled to a new caption length."""
    old = max(1, int(timing["duration_ms"]))
    marks = _clean([m * duration_ms / old for m in timing["marks"]], int(duration_ms))
    return {**timing, "duration_ms": int(duration_ms), "marks": marks}


def cut_tail(timing: dict, duration_ms: int) -> dict:
    """The same units on a caption shown only for its first ``duration_ms``; earlier boundaries stay where they are."""
    return {**timing, "duration_ms": int(duration_ms), "marks": _clean(timing["marks"], int(duration_ms))}


def drag(marks: Sequence[int], index: int, value: int, duration_ms: int) -> list[int]:
    """Move boundary ``index`` (0 = start of the first unit) and keep every unit at least MIN_UNIT_MS."""
    result = list(marks)
    lo = result[index - 1] + MIN_UNIT_MS if index > 0 else 0
    hi = result[index + 1] - MIN_UNIT_MS if index + 1 < len(result) else int(duration_ms)
    result[index] = max(lo, min(hi, int(value)))
    return result


# ---------------------------------------------------------------------------
# Word sources


def recognition_words(project, cue) -> list[WordTime]:
    try:
        from ..recognition.cue_word_alignment import cue_words
        words, _reason = cue_words(project, cue, allow_realign=True)
    except Exception:       # noqa: BLE001 - measured words are optional evidence
        return []
    return [WordTime(w.char_start, w.char_end, w.start_ms - cue.start_ms, w.end_ms - cue.start_ms) for w in words]


_TERMS = re.compile(r"[^\W_]+(?:'[^\W_]+)*")


def _lyrics_moved(project, cue, words) -> int | None:
    """How far the caption has moved since its lyrics were aligned; None when nobody can say.

    Its receipt keeps count (``evidence_clock_offset_ms``). Lyrics added by 1.1.5 to 1.2.1 have no
    such count: there a caption of the same length was only moved, and one with an edge in its old
    place, or with all its words still inside, was only made longer or shorter.
    """
    from ..timeline.studio_caption_timeline import CLOCK, KEY as RECEIPTS, cut_through
    receipt = ((project.studio_state.get(RECEIPTS) or {}).get("instances") or {}).get(cue.id) or {}
    if CLOCK in receipt:
        return int(receipt[CLOCK])
    if cut_through(receipt):
        return None
    start, end = cue.start_ms - int(words[0]["start_ms"]), cue.end_ms - int(words[-1]["end_ms"])
    if start == end:
        return start
    return 0 if not start or not end or start < 0 < end else None


def lyrics_words(project, cue) -> list[WordTime]:
    """Word times a lyrics alignment stored for this caption (one per term of its text).

    They are stored as measured, on the project clock of that moment, and follow the caption here.
    """
    from ..projects.subtitle_import import IMPORT_KEY
    source = ((project.generation_metadata.get(IMPORT_KEY) or {}).get("cues") or {}).get(cue.id) or {}
    if now := _sung_at_this_speed(project, cue):
        return now
    words = source.get("words") or ()
    if source.get("role") != "lyrics" or not words:
        return []
    terms = list(_TERMS.finditer(cue.text.replace("’", "'")))
    if len(terms) != len(words):
        return []
    moved = _lyrics_moved(project, cue, words)
    if moved is None:
        return []
    begin = cue.start_ms - moved
    return [WordTime(t.start(), t.end(), int(w["start_ms"]) - begin, int(w["end_ms"]) - begin)
            for t, w in zip(terms, words)]


def _sung_at_this_speed(project, cue) -> list[WordTime]:
    """Lyrics on a clip at another speed are sung at other times than they were measured at. ``clip_speed`` notes them."""
    receipt = ((project.studio_state.get("caption_timeline") or {}).get("instances") or {}).get(cue.id) or {}
    times, terms = receipt.get("lyrics_word_times") or (), list(_TERMS.finditer(cue.text.replace("’", "'")))
    begin = cue.start_ms - int(receipt.get("word_clock_offset_ms") or 0)
    return [WordTime(t.start(), t.end(), a - begin, b - begin) for t, (a, b) in zip(terms, times)] if len(terms) == len(times) else []


def measured_words(project, cue) -> tuple[list[WordTime], str]:
    words = lyrics_words(project, cue)
    if words:
        return words, "lyrics"
    words = recognition_words(project, cue)
    return words, "words"


def realign(project, cue, split: str | None = None, words: Sequence[WordTime] | None = None,
            source: str = "words") -> dict:
    """Fresh timing for the caption as it is now (``words`` given: from that ``source``)."""
    old = timing_of(cue)
    split = split or (old or {}).get("split") or "char"
    spans = split_units(cue.text, split)
    if words is None:
        words, source = measured_words(project, cue)
    marks, how = measure(cue.text, spans, cue.end_ms - cue.start_ms, words)
    return make_timing(cue.text, cue.end_ms - cue.start_ms, split, spans, marks, source if how == "words" else "even")


# ---------------------------------------------------------------------------
# ASS


def _one_kind_of_break(text: str) -> str:
    from ..caption_style.caption_text_layout import normalized_caption_text
    return normalized_caption_text(text)


def _escape_piece(text: str) -> str:
    # A literal backslash must not escape the next karaoke unit's opening brace.
    return (text.replace("\\", "\\\u2060").replace("{", "｛").replace("}", "｝").replace("\r\n", "\n")
            .replace("\n", "\\N"))


def karaoke_pieces(timing: dict) -> list[tuple[str, int]]:
    """(text, centiseconds) per unit, lead silence first as an empty piece; sums match the marks."""
    text = timing["text"]
    marks = timing["marks"]
    stops = [round(m / 10) for m in marks]
    pieces = []
    if stops[0] > 0:
        pieces.append(("", stops[0]))
    for (a, b), start, end in zip(timing["spans"], stops, stops[1:]):
        pieces.append((text[a:b], max(1, end - start)))
    return pieces


def _shares(tag: str, centiseconds: int, pieces: Sequence[str]) -> list[int]:
    """The time of one unit, shared by its ``pieces``: a unit whose look changes inside it.

    A renderer fills a unit only up to such a change, and the rest when its time is over. So every piece
    gets a tag. ``\\kf`` goes on through them by letter count; the other two light the whole unit at once,
    as near as whole centiseconds allow (libass lights ``\\k0`` too early).
    """
    if tag != "kf":
        return [1] * (len(pieces) - 1) + [max(1, centiseconds - len(pieces) + 1)]
    weights = [_letters(piece) for piece in pieces]
    stops = [round(centiseconds * sum(weights[:n]) / sum(weights)) for n in range(len(weights) + 1)]
    return [max(1, b - a) for a, b in zip(stops, stops[1:])]


def karaoke_ass_text(timing: dict, tag: str = "kf", shown_text: str | None = None, prefix: str = "",
                     *, opening: str = "", looks: Mapping[int, str] | None = None) -> str | None:
    """Caption text with ``\\k``/``\\kf``/``\\ko`` tags, or None when ``shown_text`` cannot carry the units.

    ``shown_text`` is the caption as the ASS export draws it: the timed text
    plus automatic line breaks or spaces, after an optional speaker ``prefix``.
    ``opening`` is a tag block for the sung part, written after the prefix, which is not sung.
    ``looks`` (``marked_glyphs.karaoke_looks``) are the tag blocks of marked words, by the
    position in ``shown_text`` they start at.
    """
    if tag not in ASS_TAGS:
        raise ValueError(f"unknown karaoke tag: {tag}")
    text = timing["text"]
    # The layout writes every kind of line break as one \n.
    shown = _one_kind_of_break(text if shown_text is None else shown_text)
    head = len(prefix) if prefix and shown.startswith(prefix) else 0
    units = [(char, number) for number, (a, b) in enumerate(timing["spans"])
             for char in _one_kind_of_break(text[a:b])]
    # Walk the shown text against the timed text; extra characters may only be breaks/spaces.
    ends = [head] * len(timing["spans"])
    source = 0
    current = 0
    for position in range(head, len(shown)):
        char = shown[position]
        if source < len(units) and char == units[source][0]:
            current = units[source][1]
            source += 1
        elif char not in " \n\xa0\u3000":
            return None
        ends[current] = position + 1
    if source != len(units):
        return None
    looks = looks or {}

    def parts(start: int, end: int) -> list[tuple[str, str]]:
        """(tag block, text) of ``shown[start:end]``, cut where another look begins."""
        cuts = [start, *sorted(at for at in looks if start < at < end), end]
        return [(looks.get(a, ""), shown[a:b]) for a, b in zip(cuts, cuts[1:])]

    out = [look + _escape_piece(piece) for look, piece in parts(0, head)] if head else []
    out.append(opening)
    stops = [round(m / 10) for m in timing["marks"]]
    if stops[0] > 0:
        out.append("{\\%s%d}" % (tag, stops[0]) if tag == "k" else "{\\k%d}" % stops[0])
    start = head
    for number, end in enumerate(ends):
        end = max(start, end)
        pieces = parts(start, end)
        times = _shares(tag, max(1, stops[number + 1] - stops[number]), [piece for _look, piece in pieces])
        # The look before the tag, so that a tag is followed by its letters.
        out.extend("%s{\\%s%d}%s" % (look, tag, time, _escape_piece(piece)) for (look, piece), time in zip(pieces, times))
        start = end
    return "".join(out)


def ass_karaoke_units(line_text: str) -> list[tuple[str, int, str]]:
    """Parse ``{\\kN}text`` pieces back: (tag, centiseconds, text) — for read-back and tests."""
    pieces = []
    for match in re.finditer(r"\{\\(kf|ko|k|K)(\d+)\}([^{]*)", line_text):
        pieces.append((match.group(1), int(match.group(2)), match.group(3)))
    return pieces


def timed_cues(cues: Iterable) -> list:
    return [cue for cue in cues if status(cue) == "ok"]
