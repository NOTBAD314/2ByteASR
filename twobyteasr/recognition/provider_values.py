"""What one value in a cloud or local recognizer's reply really says.

A reply can be valid JSON and still hold a time that is no time (null, true,
NaN, 1e999) or a text that is no text. Such a value is unknown: it is neither
0 seconds nor the edge of the request, and the words beside it are still what
was heard. Nothing here logs transcript contents.
"""
from __future__ import annotations

import math
import re


def seconds(value):
    """A finite time, or None when the reply does not hold one."""
    if value is None or isinstance(value, bool):
        return None
    try:
        value = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return value if math.isfinite(value) else None


def milliseconds(value):
    """A time sent in ms, in seconds; None when there is none."""
    value = seconds(value)
    return None if value is None else value / 1000.0


def from_zero(value):
    """A start that lies a little before the audio is its beginning. An end there is no time at all:
    read as 0 it moved the sentence to the front of the recording."""
    return None if value is None else max(0.0, value)


def spoken(value):
    """Text as it was sent; a dict, list, bool or NaN is never turned into caption text."""
    if isinstance(value, str):
        return value
    return "" if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) else str(value)


def rows_of(value):
    """The rows of a list field; any other type holds none."""
    return value if isinstance(value, (list, tuple)) else ()


def list_or_as_sent(value, rows):
    """``rows`` read from ``value``; a value of a wrong type stays visible to ``readable_transcription``."""
    return rows if value is None or isinstance(value, (list, tuple)) else value


_NUMBERED = re.compile(r"(?:(?:s|spk|spkr|speaker|说话人|說話人)[\s_\-:#]*)?(\d+)(?:\.0+)?", re.IGNORECASE)


def speaker_label(value):
    """int/str speaker -> S00, S01 …; any other label stays itself.

    Reading only the digits made one person of Guest-1 and Host-1, S12 of
    spk_1_2 and S10 of 1.0. A negative number is the providers' "unknown".
    """
    if value is None or isinstance(value, (bool, dict, list, tuple)):
        return None
    if isinstance(value, float) and not math.isfinite(value):
        return None
    text = str(value).strip()
    if not text or re.fullmatch(r"-\d+(?:\.0+)?", text):
        return None
    match = _NUMBERED.fullmatch(text)
    return f"S{int(match[1]):02d}" if match else text


def timed(row):
    start, end = seconds(row.get("start")), seconds(row.get("end"))
    return start is not None and end is not None and end >= max(0.0, start)


def untimed_as_sent(row, start, end, scale=1.0):
    """``{'sent_times': [[start, end]]}`` for a sentence without a usable time, {} for any other.

    The values as the service wrote them (numbers in seconds), so a person can see
    what was wrong with them. ``row`` may already carry them from an earlier reader."""
    if isinstance(row.get("sent_times"), list):
        return {"sent_times": row["sent_times"]}
    if timed({"start": start, "end": end}) and seconds(end) > 0:
        return {}
    from .held_sentences import as_sent
    return {"sent_times": [[as_sent(value) if seconds(value) is None or isinstance(value, str) else round(seconds(value) * scale, 3)
                            for value in (start, end)]]}


def place_untimed(rows, duration=None):
    """Keep a sentence whose time is broken, between the sentences around it.

    Its range is what the reply still proves: after the sentence before it and
    before the one after it (or the request's own edge). A side that was given
    is kept. The row is marked ``timing_precision='request'``: a range the words
    lie in, not when they were said. Rows in a row that share one such range and
    speaker become one, because their order is all that is known. Timed rows are
    returned as they are. Without ``duration`` nothing is placed yet: the end of
    the audio is not known here.
    """
    rows = [dict(row) for row in rows_of(rows) if isinstance(row, dict)]
    limit = seconds(duration)
    given = [timed(row) for row in rows]
    if limit is None or all(given):
        return rows
    # A sentence the reply puts after the end of the audio says nothing about its neighbours.
    known = [(seconds(row["start"]), min(seconds(row["end"]), limit)) if good and seconds(row["start"]) < limit else None
             for row, good in zip(rows, given)]
    placed = []
    for index, row in enumerate(rows):
        if given[index]:
            placed.append(row)
            continue
        low = max((end for _, end in filter(None, known[:index])), default=0.0)
        high = min((start for start, _ in filter(None, known[index + 1:])), default=limit)
        start, end = seconds(row.get("start")), seconds(row.get("end"))
        if start is None or end is None:              # reversed: neither side can be believed
            if start is not None and low <= start <= high:
                low = start
            elif end is not None and low <= end <= high:
                high = end
        row.update(start=low, end=max(low, high), timing_precision="request")
        before = placed[-1] if placed else None
        if (before is not None and before.get("timing_precision") == "request"
                and (before["start"], before["end"]) == (row["start"], row["end"])
                and all(before.get(key) == row.get(key) for key in ("speaker", "channel_id"))):
            from .asr import _join_word_texts
            before["text"] = _join_word_texts([before.get("text"), row.get("text")])
            if row.get("sent_times"):
                before["sent_times"] = [*(before.get("sent_times") or [[None, None]]), *row["sent_times"]]
            continue
        placed.append(row)
    return placed


def join_untimed(units):
    """``(text, start, end)`` words; one without a usable time is joined to a neighbour.

    It was said after the word before it and before the word after it, so the
    joined word reaches from that word to the next one. No other word moves and
    no text is lost. At either end the one side the reply gave is used; nothing
    is guessed. Without any time there is nothing to join to: ``[]``.
    """
    joined, waiting = [], []

    def only_side(place):                  # a start without an end, or an end without a start
        return [value for unit in waiting for value in unit[1:] if None in unit[1:] and value is not None][:place]

    def words():
        return "".join(unit[0] for unit in waiting)

    for unit in units:
        text, start, end = unit
        if start is None or end is None or end <= start:
            waiting.append(unit)
            continue
        if waiting and joined:
            before, first, last = joined[-1]
            joined[-1] = (before + words(), first, max(last, start))
        elif waiting:
            text, start = words() + text, min([start, *only_side(1)])
        waiting = []
        joined.append((text, start, end))
    if waiting and joined:
        before, first, last = joined[-1]
        joined[-1] = (before + words(), first, max([last, *only_side(None)]))
    return joined


def untimed_words_text(payload):
    """The words of a reply that has nothing else, when one of them has no time."""
    words = [word for word in rows_of(payload.get("words")) if isinstance(word, dict)]
    if all(timed(word) for word in words):
        return ""
    from .asr import _join_word_texts
    return _join_word_texts(spoken(word.get("word", word.get("text"))) for word in words)


def readable_transcription(payload):
    """False for a reply that is no transcript object, or whose only fields have an impossible type.

    An object with empty or missing fields is a silent stretch, not a fault."""
    if not isinstance(payload, dict):
        return False
    if spoken(payload.get("text")).strip() or rows_of(payload.get("segments")) or rows_of(payload.get("words")):
        return True
    return all(payload.get(key) in (None, "", [], {}, False) for key in ("text", "segments", "words"))
