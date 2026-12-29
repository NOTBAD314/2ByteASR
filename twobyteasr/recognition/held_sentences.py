"""Sentences a recognizer returned that have no safe place on the timeline.

A sentence can lie outside the audio that was sent, have no usable time while
its neighbours leave no room, stand only in the reply's full text, or lie where
no voice was found. Such a sentence is neither dropped nor given an invented
time. It is held: the words and times exactly as they were sent, the reason, the
request it came from, and the range in which it can still be found.

This module is the ledger. It never makes, moves or changes a caption; only a
person does (``timeline.held_sentence_commands``). It needs no Qt.

One way through the program: the reader of a reply calls ``Ledger.hold`` ->
``announce`` (out of the cloud worker) -> ``note`` (a review item, so stage
caches, shards, checkpoints and the report keep and replay it) ->
``project_state`` -> ``project.generation_metadata[KEY]`` -> ``view``.
"""
from __future__ import annotations

import copy
import hashlib
import json
import re
import threading
import unicodedata
from contextlib import contextmanager
from contextvars import ContextVar
from functools import lru_cache, wraps

KEY = "held_sentences"
CATEGORY = "识别句没放进字幕"
QUIET_CATEGORY = "无人声处的识别句"
EVENT = "asr_sentences_held"
VERSION = 1

# Why a sentence is not a caption. ``REASONS`` is what the person reads.
OUTSIDE, NO_TIME, NO_ROOM, ONLY_IN_FULL_TEXT, DIFFERENT, ONLY_WORDS, NO_VOICE, LOW_CONFIDENCE, UNSUPPORTED = (
    "outside_audio", "no_time", "no_room", "only_in_full_text", "different_text", "only_words", "no_voice",
    "low_confidence", "unsupported_script")
REASONS = {
    OUTSIDE: "服务给的时间在送出的音频之外",
    NO_TIME: "服务没有给出可用的时间",
    NO_ROOM: "服务没有给出可用的时间，前后两句之间也放不下",
    ONLY_IN_FULL_TEXT: "只出现在整段文字里，逐句结果里没有这一句",
    DIFFERENT: "整段文字和逐句结果写得不一样",
    ONLY_WORDS: "只有逐字时间，逐句结果里没有这一句",
    NO_VOICE: "这个位置没有检测到人声",
    LOW_CONFIDENCE: "服务给的可信度很低",
    UNSUPPORTED: "目前不支持用这种文字做字幕",
}
# How exact the range is in which the sentence can be found.
MEASURED, BETWEEN, AROUND = "measured", "between", "around"
# Quiet notes: the program judged the words not to be speech of this recording.
FILTERED = (NO_VOICE, LOW_CONFIDENCE)

_DENSE = ("CJK", "HIRAGANA", "KATAKANA", "HANGUL", "IDEOGRAPHIC")


def content(text) -> str:
    """Letters, marks and digits of any script, width and case folded."""
    return "".join(char for char, _ in _characters(text))


@lru_cache(20000)
def plain(text) -> str:
    """``content`` in one spelling: 萬 is 万, and 一万二千 is 12000."""
    from ..subtitle_rules.chinese_script import fold
    from .window_seams import split_words
    return "".join(split_words(str(text or ""), content, lambda value: fold(value).casefold())[0])


def _characters(text) -> list[tuple[str, int]]:
    result = []
    for index, original in enumerate(str(text or "")):
        for char in unicodedata.normalize("NFKC", original).casefold():
            if unicodedata.category(char)[0] in "LMN":
                result.append((char, index))
    return result


def shortest_time(text) -> float:
    """No person says the words faster than this many seconds."""
    seconds = sum(1 / 14 if any(name in unicodedata.name(char, "") for name in _DENSE) else 1 / 35 for char in content(text))
    return max(.1, seconds)


def as_sent(value):
    """A value of a reply that can be stored as JSON and still says what was sent."""
    if value is None or isinstance(value, (bool, int, str)):
        return value[:80] if isinstance(value, str) else value
    if isinstance(value, float):
        if value != value:
            return "NaN"
        return ("Infinity" if value > 0 else "-Infinity") if value in (float("inf"), float("-inf")) else value
    return f"{type(value).__name__}: {str(value)[:60]}"


class Ledger:
    """The held sentences of one or more requests; used from several threads."""

    def __init__(self, **source):
        self.source = {key: value for key, value in source.items() if value not in (None, "")}
        self._rows, self._lock = {}, threading.Lock()

    def hold(self, text, reason, start, end, *, exact=BETWEEN, request=None, **evidence):
        text = str(text or "").strip()
        if not content(text):
            return None
        start, end = max(0.0, float(start)), max(0.0, float(end))
        row = dict(text=text, reason=reason, start=round(start, 3), end=round(max(start, end), 3), exact=exact,
                   **self.source, **{key: value for key, value in evidence.items() if value not in (None, "", [])})
        if request is not None:
            row["request"] = [round(float(value), 3) for value in request]
        row["id"] = _identity(row)
        with self._lock:
            self._rows.setdefault(row["id"], row)
        return row

    def add(self, rows) -> None:
        with self._lock:
            for row in rows or ():
                self._rows.setdefault(row["id"], copy.deepcopy(row))

    def rows(self) -> list[dict]:
        with self._lock:
            return sorted(copy.deepcopy(list(self._rows.values())), key=_order)


def _order(row):
    return row["start"], row["end"], row.get("position", 0), row["id"]


def _identity(row) -> str:
    """The same reply read again (a cache, a retry, a second opening) is the same sentence."""
    named = [row["text"], row["reason"], row["start"], row["end"], row.get("sent"), row.get("request"), row.get("position"),
             row.get("speaker")]
    return "held-" + hashlib.sha256(json.dumps(named, ensure_ascii=False, sort_keys=True, default=str).encode()).hexdigest()[:20]


def moved(rows, seconds: float) -> list[dict]:
    """Sentences of a cut-out piece of audio on the clock of the whole recording."""
    result = []
    for row in rows or ():
        row = copy.deepcopy(row)
        row["start"], row["end"] = round(row["start"] + seconds, 3), round(row["end"] + seconds, 3)
        if row.get("request"):
            row["request"] = [round(value + seconds, 3) for value in row["request"]]
        row["id"] = _identity(row)
        result.append(row)
    return result


# --- reading one reply -------------------------------------------------------

def between(spans, index, limit) -> tuple[float, float]:
    """After the last timed sentence before ``index`` and before the first one after it.

    ``spans``: (start, end) of the reply's sentences in the reply's own order, None
    for one that has no place."""
    low = max((span[1] for span in spans[:index] if span), default=0.0)
    high = min((span[0] for span in spans[index + 1:] if span), default=limit)
    return min(low, limit), max(low, min(high, limit))


def search_range(spans, index, limit, text) -> tuple[float, float, str]:
    """Where to listen: the room between the neighbours, or the neighbours too when they leave none."""
    low, high = between(spans, index, limit)
    if high - low >= shortest_time(text):
        return low, high, BETWEEN
    before = next((span for span in reversed(spans[:index]) if span), None)
    after = next((span for span in spans[index + 1:] if span), None)
    return (before[0] if before else 0.0), max(low, after[1] if after else limit), AROUND


def neighbours(texts, index) -> dict:
    """The sentences the reply put before and after this one."""
    return dict(before=str(texts[index - 1] or "")[-60:] if index > 0 else "",
                after=str(texts[index + 1] or "")[:60] if index + 1 < len(texts) else "")


def missing_from_sentences(full, sentences) -> list[dict]:
    """Parts of a reply's full text that no sentence of the reply holds.

    Each part: ``text`` as it was written, ``after`` (number of the sentence it
    follows, -1 at the beginning) and ``instead_of`` (the sentences the reply has at
    this place with other words). Sentences are followed in order first; one that
    stands elsewhere in the text (two channels, sorted by time) is found there."""
    characters = _characters(full)
    whole = "".join(char for char, _ in characters)
    texts = [content(text) for text in sentences]
    if not whole or whole == "".join(texts):
        return []
    place, cursor = {}, 0
    for index, text in enumerate(texts):
        if not text:
            continue
        found = whole.find(text, cursor)
        if found < 0:
            continue
        # A far jump is believed only when the next sentence follows there: 对 is everywhere.
        following = next((other for other in texts[index + 1:] if other), "")
        if found - cursor > 6 * len(text) + 12 and following and not whole.startswith(following, found + len(text)):
            continue
        place[index] = found, found + len(text)
        cursor = found + len(text)
    used = [False] * len(whole)
    for low, high in place.values():
        used[low:high] = [True] * (high - low)
    for index in sorted((i for i, text in enumerate(texts) if text and i not in place), key=lambda i: -len(texts[i])):
        found = whole.find(texts[index])
        while found >= 0 and any(used[found:found + len(texts[index])]):
            found = whole.find(texts[index], found + 1)
        if found >= 0:
            place[index] = found, found + len(texts[index])
            used[found:place[index][1]] = [True] * len(texts[index])
    parts, start = [], None
    for position in range(len(whole) + 1):
        free = position < len(whole) and not used[position]
        if free and start is None:
            start = position
        elif not free and start is not None:
            parts.append((start, position))
            start = None
    result = []
    for low, high in parts:
        after = max((index for index, span in place.items() if span[1] <= low), key=lambda index: place[index][1], default=-1)
        before = min((index for index, span in place.items() if span[0] >= high), key=lambda index: place[index][0],
                     default=len(texts))
        instead = [index for index in range(after + 1, before) if texts[index] and index not in place]
        lost = _not_in(whole[low:high], "".join(texts[index] for index in instead))
        if lost < 2 or instead and lost < max(4, .4 * (high - low)):
            continue                       # one letter, or 他/她 and 12/十二: the same sentence
        first, last = characters[low][1], characters[high - 1][1]
        result.append(dict(text=str(full)[first:last + 1].strip(), after=after, instead_of=instead))
    return result


def _not_in(text, other) -> int:
    """Letters of ``text`` that ``other`` does not have in the same order."""
    if not other:
        return len(text)
    from difflib import SequenceMatcher
    return len(text) - sum(block.size for block in SequenceMatcher(None, text, other, autojunk=False).get_matching_blocks())


def runs_of_words(words) -> list[list[dict]]:
    """Timed words, split where nobody speaks for a second or another channel begins."""
    runs = []
    for word in words:
        last = runs[-1][-1] if runs else None
        if (last is None or not -.5 <= float(word["start"]) - float(last["end"]) <= 1.0
                or word.get("channel_id", 0) != last.get("channel_id", 0)):
            runs.append([])
        runs[-1].append(word)
    return runs


class Reply:
    """One reply of a recognizer: which of its sentences have a place, and what is held of the rest.

    ``sentences``: the reply's sentences in its own order after ``place_untimed``;
    times are seconds from the beginning of the audio that was sent."""

    ROUNDING = .25                          # an end this far past the audio is a rounded one

    def __init__(self, ledger, result, sentences, base, limit):
        self.ledger, self.result, self.sentences = ledger, result, list(sentences)
        self.base, self.length = float(base), float(limit) - float(base)
        # A reader that never moves a sentence without a usable time hands it over by its place in the reply.
        aside = {int(row["position"]): row for row in result.get("set_aside") or ()}
        for position in sorted(aside):
            self.sentences.insert(position, aside[position])
        self.texts = [str(row.get("text") or "") for row in self.sentences]
        self.spans, self.reasons = [], []
        for row, text in zip(self.sentences, self.texts):
            if row.get("reason"):
                self.spans.append(None)
                self.reasons.append(row["reason"])
                continue
            start, end, reason = float(row["start"]), float(row["end"]), ""
            room = min(end, self.length) - start
            if row.get("timing_precision") == "request":
                reason = NO_ROOM if room < shortest_time(text) else ""
            elif start >= self.length or end > self.length + self.ROUNDING and room < shortest_time(text):
                reason = OUTSIDE
            self.spans.append(None if reason else (start, min(end, self.length)))
            self.reasons.append(reason)
        self._words = None
        self._late = []                     # runs of words that begin after the audio

    def _hold(self, text, reason, span, exact, **evidence):
        if evidence.get("speaker") is not None:
            evidence["speaker"] = str(evidence["speaker"])
        # The same words said beside it: finding them in a caption there later proves nothing.
        beside = "".join(plain(other) for other, place in zip(self.texts, self.spans)
                         if place and place[0] < span[1] + 1 and span[0] - 1 < place[1])
        return self.ledger.hold(text, reason, self.base + span[0], self.base + span[1], exact=exact,
                                request=(self.base, self.base + self.length), repeated=plain(text) in beside or None, **evidence)

    def _word_text(self, words):
        from .asr import _join_word_texts
        texts = [str(word.get("text") or word.get("word") or "") for word in words]
        return "".join(texts) if str(self.result.get("timestamp_source") or "").startswith("qwen") else _join_word_texts(texts)

    def _free_runs(self) -> list[list[dict]]:
        """Words with a time inside the audio that no sentence with a place covers."""
        if self._words is None:
            from bisect import bisect_right
            from .provider_values import rows_of, timed
            spans = sorted(span for span in self.spans if span)
            starts, reach, furthest = [span[0] for span in spans], [], 0.0
            for span in spans:
                furthest = max(furthest, span[1])
                reach.append(furthest)
            free, late = [], []
            for word in rows_of(self.result.get("words")):
                if not isinstance(word, dict) or not timed(word):
                    continue
                if float(word["start"]) >= self.length:
                    late.append(word)
                    continue
                before = bisect_right(starts, float(word["start"]) + .05)
                if not (before and float(word["start"]) < reach[before - 1] + .05):
                    free.append(word)
            self._words, self._late = runs_of_words(free), runs_of_words(late)
        return self._words

    def _measured(self, text):
        """The reply's own word times for exactly these words, when no other sentence has them."""
        wanted = content(text)
        for run in self._free_runs():
            letters = [content(word.get("text") or word.get("word")) for word in run]
            at = "".join(letters).find(wanted)
            if at < 0:
                continue
            edges = [0]
            for letter in letters:
                edges.append(edges[-1] + len(letter))
            if at not in edges or at + len(wanted) not in edges:
                continue
            first = max(index for index, edge in enumerate(edges[:-1]) if edge == at)
            last = edges.index(at + len(wanted))
            self._words = [part for other in self._words for part in
                           ((run[:first], run[last:]) if other is run else (other,)) if part]
            return float(run[first]["start"]), min(self.length, float(run[last - 1]["end"]))
        return None

    def placeable(self) -> list[dict]:
        """The sentences that can become captions; the others are held."""
        for index, reason in enumerate(self.reasons):
            if not reason:
                continue
            row, text = self.sentences[index], self.texts[index]
            measured = self._measured(text)
            low, high, exact = (*measured, MEASURED) if measured else search_range(self.spans, index, self.length, text)
            self._hold(text, reason, (low, high), exact, position=index + 1, count=len(self.sentences),
                       sent=row.get("sent_times") or [[as_sent(row["start"]), as_sent(row["end"])]] if reason == OUTSIDE
                       else row.get("sent_times"), speaker=row.get("speaker"), **neighbours(self.texts, index))
        return [row for row, reason in zip(self.sentences, self.reasons) if not reason]

    def compare(self) -> None:
        """Hold what the reply says elsewhere but in none of its sentences."""
        if not self.sentences:
            return
        for part in missing_from_sentences(self.result.get("text"), self.texts):
            place, instead = part["after"] + 1, part["instead_of"]
            behind = place + len(instead)
            evidence = dict(position=place + 1, count=len(self.sentences), before=self.texts[place - 1][-60:] if place else "",
                            after=self.texts[behind][:60] if behind < len(self.texts) else "")
            covered = [self.spans[index] for index in instead if self.spans[index]]
            measured = self._measured(part["text"])
            if measured or covered:
                low, high, exact = *(measured or (min(span[0] for span in covered), max(span[1] for span in covered))), MEASURED
            else:
                low, high, exact = search_range([*self.spans[:place], None, *self.spans[behind:]], place, self.length, part["text"])
            self._hold(part["text"], DIFFERENT if instead else ONLY_IN_FULL_TEXT, (low, high), exact,
                       instead_of=[self.texts[index] for index in instead], **evidence)
        for run in self._free_runs():
            text, start, end = self._word_text(run), float(run[0]["start"]), min(self.length, float(run[-1]["end"]))
            near = "".join(content(text) for text, span in zip(self.texts, self.spans)
                           if span is None or span[0] - 3 <= end and start <= span[1] + 3)
            if len(content(text)) < 2 or content(text) in near:
                continue                    # the sentence beside it has these letters; only its edge is short
            self._hold(text, ONLY_WORDS, (start, end), MEASURED, sent=[[start, end]], speaker=run[0].get("speaker"))
        said = "".join(content(text) for text in self.texts)
        for run in self._late:
            text = self._word_text(run)
            if len(content(text)) >= 2 and content(text) not in said:
                low, high, exact = search_range([*self.spans, None], len(self.spans), self.length, text)
                self._hold(text, OUTSIDE, (low, high), exact, sent=[[float(run[0]["start"]), float(run[-1]["end"])]],
                           speaker=run[0].get("speaker"), position=len(self.texts) + 1, count=len(self.texts))

    def unsupported(self, text, start, end, timed=True) -> None:
        """A sentence of a script the captions cannot be split or timed in; ``start`` on the recording's clock.

        ``timed=False``: an answer that is only text, somewhere in the audio."""
        if content(text):
            self._hold(text, UNSUPPORTED, (start - self.base, end - self.base), MEASURED if timed else BETWEEN,
                       sent=[[round(start - self.base, 3), round(end - self.base, 3)]] if timed else None)

    def outside(self, text, start, end, speaker=None) -> None:
        """A part of a sentence, said by another person, that begins after the audio."""
        low, high, exact = search_range([*self.spans, None], len(self.spans), self.length, text)
        self._hold(text, OUTSIDE, (low, high), exact, sent=[[as_sent(start), as_sent(end)]], speaker=speaker)


_NATIVE_ROW = re.compile(r"\[(\d+(?:\.\d+)?)\]\s*\[(S\d+)\](.*?)\[(\d+(?:\.\d+)?)\](?=\s*(?:\[|$))", re.S)


def _heard_there(wanted, cut_off, first, voices) -> int:
    """How often a sentence stands in the rows of a window that breaks its lines and spells its words in its own way.

    A single character or a word like "go" is in many a line, so it has to be a line of its own, or
    the beginning (``first``: the end) of the line the edge of the other window cut through (``cut_off``)."""
    if len(wanted) < (4 if wanted.isascii() else 2):
        return sum(line == wanted or cut_off and (line.endswith(wanted) if first else line.startswith(wanted))
                   for lines in voices for line in lines)
    return (sum("".join(lines).count(wanted) for lines in voices)
            or sum(_other_spelling(wanted, line) for lines in voices for line in lines))


def _other_spelling(wanted, line) -> bool:
    """他的伤害 and 他得伤害: the same length, one letter in eight written differently, and no number."""
    from difflib import SequenceMatcher
    blocks = [block for block in SequenceMatcher(None, wanted, line, autojunk=False).get_matching_blocks() if block.size]
    if len(wanted) < 6 or not blocks:
        return False
    first, last = blocks[0], blocks[-1]
    other = [char for low, high in zip(blocks, blocks[1:]) for char in wanted[low.a + low.size:high.a] + line[low.b + low.size:high.b]]
    return (first.a == 0 and last.a + last.size == len(wanted) == last.b + last.size - first.b
            and len(other) <= 2 * max(1, len(wanted) // 8) and not any(char.isdigit() for char in other))


def from_native_windows(chunks, joined=None, engine="moss") -> list[dict]:
    """What the local MOSS worker left out of its windows because the time is none of the window.

    The worker keeps its model's own output (``raw_text``) beside the rows it could
    use; a sentence that listening again brought back is not held. ``joined``: the
    recording the windows were joined to. Two windows hear the seconds they share, so a
    sentence whose time only one of them got wrong is in the recording already: it is
    there once more than the window's own usable rows account for. One that both got
    wrong is held once, as the earlier window wrote it."""
    ledger, chunks, joined = Ledger(provider=engine), list(chunks or ()), joined or {}
    passed_on = []                                # (sentence, from, to) of the window before, on the recording's clock
    people = (joined.get("metadata") or {}).get("raw_speaker_to_internal_speaker_id") or {}
    for number, chunk in enumerate(chunks):
        length, offset = float(chunk.get("duration") or 0), float(chunk.get("offset") or 0)
        kept = chunk.get("segments") or []
        sentences, aside = [], []
        for start, speaker, text, end in _NATIVE_ROW.findall(str(chunk.get("raw_text") or "")):
            start, end, text = float(start), float(end), text.strip()
            if not content(text):
                continue
            if len(chunks) > 1:                   # each window counts its people anew
                speaker = people.get(f"W{chunk.get('chunk_id', number + 1)}:{speaker}")
            if start < end <= length + 1:
                sentences.append(dict(start=start, end=end, text=text, speaker=speaker))
            else:
                aside.append(dict(place=len(sentences), text=text, speaker=speaker,
                                  reason=OUTSIDE if start >= length or end > length else NO_TIME, sent_times=[[start, end]]))
        before, passed_on = passed_on, []
        if not aside or length <= 0:
            continue
        # (from, to, rows accounted for, rows found there, first seconds of this window); None: the window itself.
        places = [(0., length, sentences, 0., kept, 0., None)]
        for other in (number - 1, number + 1):
            if 0 <= other < len(chunks):
                begin = float(chunks[other].get("offset") or 0) - offset
                places.append((max(0., begin), min(length, begin + float(chunks[other].get("duration") or 0)),
                               kept, 0., joined.get("segments") or (), offset, other < number))
        used, left_out = {}, []
        for row in aside:
            place, wanted = row.pop("place"), plain(row["text"])
            earliest = max((other["start"] for other in sentences[:place]), default=0.) - 1
            latest = min((other["end"] for other in sentences[place:]), default=length) + 1
            for low, high, known, known_from, found, found_from, first in places:
                low, high = max(low - 1, earliest), min(high + 1, latest)
                if low >= high:
                    continue
                times = []
                for rows, begin in ((known, known_from), (found, found_from)):
                    voices = {}
                    for other in sorted(rows, key=lambda other: (float(other["start"]), float(other["end"]))):
                        if float(other["end"]) - begin > low and float(other["start"]) - begin < high:
                            voices.setdefault(other.get("speaker"), []).append(plain(other.get("text")))
                    times.append("".join(map("".join, voices.values())).count(wanted) if first is None else
                                 _heard_there(wanted, place == (0 if first else len(sentences)), first, voices.values()))
                if times[1] - times[0] > used.get((first, wanted), 0):
                    used[first, wanted] = used.get((first, wanted), 0) + 1
                    break
            else:
                span = offset + earliest, offset + latest
                same = next((other for other in before if (other[0] == wanted or _other_spelling(wanted, other[0]))
                             and max(offset - 1, span[0], other[1]) < min(span[1], other[2])), None)
                if same:
                    before.remove(same)
                    continue
                left_out.append(dict(row, position=place + len(left_out)))
                passed_on.append((wanted, *span))
        if left_out:
            Reply(ledger, dict(set_aside=left_out), sentences, offset, offset + length).placeable()
    return ledger.rows()


# --- through the program -----------------------------------------------------

_COLLECTING: ContextVar = ContextVar("held_sentences", default=None)


@contextmanager
def collecting():
    """The sentences held by a primary transcription inside this block, on that call's own clock."""
    ledger = Ledger()
    token = _COLLECTING.set(ledger)
    try:
        yield ledger
    finally:
        _COLLECTING.reset(token)


def deliver(rows) -> None:
    """To the transcription this one belongs to, or, from the outermost one, to the task's review items."""
    outer = _COLLECTING.get()
    if outer is not None:
        outer.add(rows)
    else:
        note(rows)


def primary(function):
    """For a function that returns a primary transcript: what got no row is delivered beside it.

    A failed transcript has no project to list them in; its exception carries them (``of_failure``)."""
    @wraps(function)
    def call(*args, **kwargs):
        with collecting() as ledger:
            try:
                result = function(*args, **kwargs)
            except RuntimeError as exc:
                failure = exc
            else:
                failure = None
        rows = ledger.rows()
        if failure is None or _COLLECTING.get() is not None:
            deliver(rows)
        if failure is None:
            return result
        if rows and type(failure).__name__ == "NoRecognizedTextError":
            failure, cause = type(failure)(explain(rows)), failure
            failure.__cause__ = cause
        if rows:
            failure.held_sentences = rows
        raise failure
    return call


def of_failure(error) -> list[dict]:
    """The sentences a failed transcript did come back with; errors raised from its error are followed."""
    seen = []
    while error is not None and error not in seen:
        rows = getattr(error, "held_sentences", None)
        if rows:
            return copy.deepcopy(list(rows))
        seen.append(error)
        error = error.__cause__ or error.__context__
    return []


def review_items(rows) -> list[dict]:
    """The items ``note`` makes, for a report of their own."""
    from subtitle_core import capture_review_items
    with capture_review_items() as items:
        note(rows)
    return items


def report_lines(items) -> list[str]:
    """For the text report of a task without captions: every sentence, why, and where to look for it."""
    rows = noted(items)
    if not rows:
        return []
    lines = ["", f"识别服务返回过、没放进字幕的话（{len(rows)} 句；没有替它们编造时间）："]
    for row in rows:
        sent = "；".join(" 到 ".join("没有给" if value is None else str(value) for value in pair)
                        for pair in row.get("sent") or () if any(value is not None for value in pair))
        lines.append(f"- {_clock(row['start'])} – {_clock(row['end'])} 之间：「{row['text']}」。{REASONS.get(row['reason'], row['reason'])}"
                     + (f"；服务给的时间（秒，从送出的音频开头算起）是 {sent}" if sent else "")
                     + (f"；送出的音频是整段录音的 {_clock(row['request'][0])} – {_clock(row['request'][1])}" if row.get("request") else ""))
    return lines


def _clock(seconds) -> str:
    whole = int(seconds)
    return f"{whole // 3600:02d}:{whole // 60 % 60:02d}:{seconds - whole // 60 * 60:06.3f}"


def unsupported(text, chunk, engine) -> None:
    """A local engine's text for one piece of audio, in a script that cannot become captions."""
    ledger = _COLLECTING.get()
    if ledger is not None:
        start, end = float(chunk["start"]), float(chunk["end"])
        ledger.hold(text, UNSUPPORTED, start, end, exact=BETWEEN, request=(start, end), provider=engine)


def from_worker(rows) -> None:
    """What ``unsupported`` held in the process of its own that a local engine has in the packaged app."""
    ledger = _COLLECTING.get()
    if ledger is not None:
        ledger.add(row for row in rows or () if isinstance(row, dict) and row.get("id"))


def remember(path, rows) -> list[dict]:
    """Beside a store of finished pieces that keeps only their rows: the sentences of all pieces so far."""
    from pathlib import Path

    from .cache import atomic_write_json
    ledger = Ledger()
    try:
        ledger.add(row for row in json.loads(Path(path).read_text("utf-8")) if row.get("id") and row.get("text"))
    except (OSError, ValueError, TypeError, AttributeError):
        pass
    if rows:
        ledger.add(rows)
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        atomic_write_json(path, ledger.rows())
    return ledger.rows()


def explain(rows) -> str:
    """For a recording none of whose sentences could become a caption."""
    first = rows[0]
    more = f"（共 {len(rows)} 句）" if len(rows) > 1 else ""
    return (f"识别服务有返回文字，但没有一句能放进字幕{more}：{REASONS.get(first['reason'], first['reason'])}。"
            f"第一句是「{first['text'][:60]}」。没有替它们编造时间；每一句的原因和位置范围都写在任务报告里。请换一个识别模型再试。")


def announce(rows) -> None:
    """Hand the sentences to the process that owns the task (the cloud worker forwards events)."""
    if rows:
        from .cache import record_run_event
        record_run_event(EVENT, sentences=rows)


def counted(rows) -> dict:
    """What the task's log says about held sentences: how many and why, never the words."""
    from collections import Counter
    return dict(count=len(rows), reasons=dict(Counter(row["reason"] for row in rows)))


def note(rows) -> None:
    """One review item per sentence: caches, shards and checkpoints keep and replay review items."""
    if not rows:
        return
    from subtitle_core import add_review_item
    for row in rows:
        add_review_item(row["start"], CATEGORY, REASONS.get(row["reason"], row["reason"]), row["text"], priority=2,
                        severity="info" if row["reason"] in FILTERED else "review", held_sentence=copy.deepcopy(row))


def noted(review_items) -> list[dict]:
    rows = {}
    for item in review_items or ():
        row = item.get("held_sentence") if isinstance(item, dict) else None
        if isinstance(row, dict) and row.get("id") and row.get("text"):
            rows.setdefault(row["id"], copy.deepcopy(row))
    return sorted(rows.values(), key=_order)


def project_state(context, duration) -> dict:
    """What a new project stores under ``KEY``; {} when every sentence became a caption."""
    rows = noted(context.review_items)
    if not rows:
        return {}
    snapshot = context.recognition_snapshot or {}
    offset = int((snapshot.get("range_ms") or (0,))[0])
    for row in rows:
        # One project can hold several runs (a stretch recognized again), each on its own clock.
        row["id"] = "held-" + hashlib.sha256(f"{offset}:{round(float(duration), 2)}:{row['id']}".encode()).hexdigest()[:20]
    run = dict(clock="task_pcm_zero", duration=float(duration), input_offset_ms=offset,
               input_sequence=copy.deepcopy(snapshot.get("sequence")), sentences=rows)
    track = (snapshot.get("audio_source") or {}).get("source_key")
    if track:
        run["audio_track"] = track
    return {KEY: dict(version=VERSION, decisions={}, runs=[run])}


# --- in a project ------------------------------------------------------------

OPEN, PLACED, DISMISSED, CAPTIONED, CUT = "open", "placed", "dismissed", "captioned", "cut"


def _state(project) -> dict:
    state = (getattr(project, "generation_metadata", None) or {}).get(KEY)
    return state if isinstance(state, dict) and isinstance(state.get("runs"), list) else {}


def add_runs(metadata, other) -> None:
    """The sentences of another recognition of the same project join it; a decision already taken stays."""
    if not isinstance(other, dict) or not other.get("runs"):
        return
    state = copy.deepcopy(metadata.get(KEY) or dict(version=VERSION, decisions={}, runs=[]))
    state["runs"].extend(copy.deepcopy(run) for run in other["runs"] if run not in state["runs"])
    state["decisions"] = {**copy.deepcopy(other.get("decisions") or {}), **(state.get("decisions") or {})}
    metadata[KEY] = state


def of_tracks(state, wanted) -> dict:
    """The runs whose audio track (None for a recording with one) is ``wanted``."""
    if not isinstance(state, dict) or not isinstance(state.get("runs"), list):
        return {}
    return dict(state, runs=[run for run in state["runs"] if isinstance(run, dict) and wanted(run.get("audio_track"))])


def keep_decisions(metadata, before) -> None:
    """The recording was recognized again: what a person decided about the very same sentence stays decided."""
    state, old = metadata.get(KEY), (before or {}).get(KEY)
    if isinstance(state, dict) and isinstance(old, dict):
        known = {row.get("id") for run in state.get("runs") or () for row in run.get("sentences") or ()}
        state["decisions"] = {**{key: copy.deepcopy(value) for key, value in (old.get("decisions") or {}).items()
                                 if key in known and value.get("status") == DISMISSED}, **(state.get("decisions") or {})}


class _Captions:
    """The captions as they are shown, found by time without looking at each of them."""

    def __init__(self, project):
        from ..timeline.studio_edit_sequence import projected_cues
        self.cues = sorted(projected_cues(project), key=lambda cue: (cue.start_ms, cue.end_ms, cue.id))
        self.starts, self.reach, furthest = [cue.start_ms for cue in self.cues], [], 0
        for cue in self.cues:
            furthest = max(furthest, cue.end_ms)
            self.reach.append(furthest)

    def at(self, start, end) -> list:
        from bisect import bisect_left, bisect_right
        return [cue for cue in self.cues[bisect_right(self.reach, start):bisect_left(self.starts, end)] if cue.end_ms > start]

    def has(self, text, start, end) -> bool:
        wanted, cues = plain(text), self.at(start, end)
        if not wanted:
            return False
        if any(plain(cue.text) == wanted for cue in cues):
            return True
        speakers = {cue.speaker_id for cue in cues}
        return len(wanted) >= 4 and any(wanted in "".join(plain(cue.text) for cue in cues if cue.speaker_id == speaker)
                                        for speaker in speakers)


def view(project) -> list[dict]:
    """Every held sentence of a project as it stands now, in timeline order.

    ``status`` is worked out from the project each time, never stored: undoing or
    deleting the caption a person made of it opens the sentence again, and a
    caption that has its words closes it. ``start_ms``/``end_ms`` are on the
    timeline as it is cut now (None when that part was cut out)."""
    state = _state(project)
    if not state:
        return []
    from .speech_recovery_project import input_to_project
    decisions, captions = state.get("decisions") or {}, None
    known = {str(cue.id) for cue in project.cues}
    result, seen = [], set()
    for run in state["runs"]:
        if not isinstance(run, dict):
            continue
        for row in run.get("sentences") or ():
            if not isinstance(row, dict) or not row.get("id") or row["id"] in seen or not row.get("text"):
                continue
            seen.add(row["id"])
            low, high = float(row["start"]), float(row["end"])
            pieces = sorted(input_to_project(project, run, low, max(high, low + .001)))
            start_ms, end_ms = pieces[0] if pieces else (None, None)
            for low, high in pieces[1:]:
                if low > end_ms + 1:
                    break
                end_ms = max(end_ms, high)
            decision = decisions.get(row["id"]) or {}
            if decision.get("status") == PLACED and str(decision.get("cue_id")) in known:
                status = PLACED
            elif decision.get("status") == DISMISSED:
                status = DISMISSED
            elif not pieces:
                status = CUT
            else:
                captions = captions or _Captions(project)
                status = CAPTIONED if not row.get("repeated") and captions.has(row["text"], start_ms, end_ms) else OPEN
            result.append(dict(copy.deepcopy(row), status=status, start_ms=start_ms, end_ms=end_ms,
                               cue_id=str(decision.get("cue_id") or "") if status == PLACED else ""))
    return sorted(result, key=lambda row: (row["start_ms"] is None, row["start_ms"] or 0, row["end_ms"] or 0,
                                           row.get("position") or 0, row["id"]))


def outstanding(project) -> list[dict]:
    """The sentences nobody has dealt with yet."""
    return [row for row in view(project) if row["status"] == OPEN]


def measured_range(row):
    """(start, end) on the timeline when the service itself measured these words there, else None."""
    if row.get("exact") == MEASURED and row.get("reason") != DIFFERENT and row.get("start_ms") is not None:
        return row["start_ms"], row["end_ms"]
    return None
