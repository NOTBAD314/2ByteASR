"""Read the recorded clocks. None of these checks places or edits a caption."""
from __future__ import annotations

from collections.abc import Mapping
from math import isfinite

from .word_timing_provenance import (
    ACOUSTIC_TIME, ALIGNED_TIME, ESTIMATED_TIME, MODEL_TIME, UNVERIFIED_TIME,
    WEBSITE_ONSET, estimated_word_timing, with_alignment_edges, word_clock,
)


def interval_ms(word):
    """Reject mixed or invalid units instead of navigating to a guessed position."""
    if not isinstance(word, Mapping):
        return None
    bounds = []
    for left, right, scale in (("start_ms", "end_ms", 1), ("start", "end", 1000)):
        if left not in word and right not in word:
            continue
        a, b = word.get(left), word.get(right)
        if (not all(type(n) in (int, float) and 0 <= n < 10**11 for n in (a, b))
                or not (isfinite(a) and isfinite(b) and 0 <= a < b < 10**11 / scale)
                or round(a*scale) >= round(b*scale)):
            return None
        bounds.append((round(a*scale), round(b*scale)))
    if bounds and all(pair == bounds[0] for pair in bounds):
        return bounds[0]


def recorded_words(row):
    """One consistent lane only. Do not turn the bounds of a display grid into measurements."""
    arb = row.get("caption_arbitration") or {}
    timing = arb.get("word_timing") or {}
    original = (arb.get("provider_source") or {}).get("valid_word_times")
    aligned = timing.get("basis") == "aligner_words" or bool(row.get("cue_alignment"))
    if original and not aligned:
        return original, MODEL_TIME
    own = timing.get("measured_words") or row.get("words") or ()
    if timing.get("basis") == "unavailable":
        return own, UNVERIFIED_TIME
    if estimated_word_timing(row):
        return own, ESTIMATED_TIME
    if aligned:
        return with_alignment_edges(row, own), ALIGNED_TIME
    if timing.get("aligned_edges"):
        own = with_alignment_edges(row, own)
    return own, word_clock(row).start


def acoustic_label(kind):
    return {
        MODEL_TIME: "原始实测词时",
        ALIGNED_TIME: "重新对齐",
        ACOUSTIC_TIME: "声学边界微调",
        ESTIMATED_TIME: "句内推算 · 不能作为实测字时",
        WEBSITE_ONSET: "网站记录的起点",
    }.get(kind, "时间来源无法核实")


def clock_shift(row, text, start_ms, end_ms):
    """Only flag like-for-like evidence of an entire sentence on the source clock."""
    if not text or row.get("text") != text:
        return
    words, kind = recorded_words(row)
    if (kind not in (MODEL_TIME, ALIGNED_TIME, ACOUSTIC_TIME) or not words
            or not isinstance(words, (list, tuple))):
        return
    first, last = interval_ms(words[0]), interval_ms(words[-1])
    if not first or not last or first[0] >= last[1]:
        return
    from .word_ownership import inferred_edge
    if inferred_edge(words[0], "start") or inferred_edge(words[-1], "end"):
        return
    begin, finish = start_ms - first[0], end_ms - last[1]
    # A long display tail or leading punctuation alone is not a displaced cue.
    if min(begin, finish) < 750 and max(begin, finish) > -750:
        return
    from .cue_word_alignment import normalized_content
    spans = [interval_ms(w) for w in words]
    if not all(spans):
        return
    if any(a[0] > b[0] or a[1] > b[1] for a, b in zip(spans, spans[1:])):
        return
    surface = "".join(str(w.get("text") or w.get("word") or "") for w in words)
    if not normalized_content(text, fold=False) or normalized_content(surface, fold=False) != normalized_content(text, fold=False):
        return
    return dict(word_span_ms=[first[0], last[1]], start_delta_ms=begin, end_delta_ms=finish,
                timing_kind=kind)


def unmatched_windows(arb):
    """Only locally verified positions can locate a possible omission."""
    fire = arb.get("firered_pause")
    missed = fire.get("unmatched_windows") if isinstance(fire, Mapping) else None
    for row in missed if isinstance(missed, (list, tuple)) else ():
        bounds = interval_ms(row)
        if bounds and isinstance(row.get("text"), str) and row["text"].strip():
            yield bounds[0], bounds[1], row["text"].strip()
    pause = arb.get("paraformer_pause")
    windows = pause.get("unmatched_windows") if isinstance(pause, Mapping) else None
    for item in windows if isinstance(windows, (list, tuple)) else ():
        span = item.get("active_samples") if isinstance(item, Mapping) else None
        if (isinstance(span, (list, tuple)) and len(span) == 2
                and all(type(i) is int for i in span) and 0 <= span[0] < span[1] < 16 * 10**11
                and isinstance(item.get("local_text"), str) and item["local_text"].strip()):
            yield round(span[0]/16), round(span[1]/16), item["local_text"].strip()
