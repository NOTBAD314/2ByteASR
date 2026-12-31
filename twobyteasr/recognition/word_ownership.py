"""Assign acoustic tokens once, independently of the displayed character grid."""
from __future__ import annotations

from collections import defaultdict
from hashlib import sha256

ESTIMATED_SOURCES = frozenset({"whisper-timeline", "paraformer-distributed"})


def local_clock_signature(backend):
    """Share the local clock generation between full recognition and its gap cache."""
    if backend == "firered":
        from .firered_silence_recheck import VERSION
        return {"firered_silence_recheck": VERSION, "firered_primary_clock": 2}
    if backend == "paraformer":
        return {"paraformer_pause_clock": 2}
    if backend in {"sensevoice", "funasr_nano", "whisper_turbo", "qwen_local"}:
        return {"local_pause_windows": 3}
    return {}


def alignment_index(tokens):
    result = defaultdict(list)
    for token in tokens:
        if token.get("source") == "qwen-forced-aligner":
            result[str(token.get("alignment_key") or "")].append(token)
    return result


def aligned_tokens(index, key, text):
    """A time/speaker key can own multiple transcripts. A job cannot."""
    candidates = index.get(key, ())
    if not candidates:
        return []
    digest = sha256(text.encode("utf-8")).hexdigest()
    if any(t.get("alignment_text_sha256") for t in candidates):
        candidates = [t for t in candidates if t.get("alignment_text_sha256") == digest]
    elif len({t.get("alignment_job") for t in candidates}) != 1:
        return []
    if not candidates:
        return []
    # Identical repeated inputs can have several receipts; use one whole result.
    job = candidates[0].get("alignment_job")
    return [t for t in candidates if t.get("alignment_job") == job]


def partly_timed_words(text, measured, start, end):
    """``[(start, end, character)]`` of a line whose provider timed only some of its words, or None.

    One word without a usable time (missing, or of no length) used to cost the whole line its
    times: it was spread evenly from the first word to the last, over every silence between
    them (2026-12-31). The measured words stay where they were heard. The others stand beside
    the neighbour they are spoken with, on their side of a comma or full stop, never in the
    middle of a silence. Such a line is still an estimate and is labelled as one.
    """
    from statistics import median
    from ..subtitle_rules.repeated_speech import timed_matcher
    from ..subtitle_rules.text_rules import content_only

    target, pause_before = [], []
    mark = False
    for char in text:
        kept = content_only(char)
        if not kept:
            mark = mark or not char.isspace()
            continue
        for index, value in enumerate(kept):
            target.append(value)
            pause_before.append(mark and not index)
        mark = False
    units = []
    for word in sorted(measured, key=lambda word: (float(word["start"]), float(word["end"]))):
        a, b = max(start, float(word["start"])), min(end, float(word["end"]))
        chars = content_only(str(word.get("text") or ""))
        if b < a or not chars:
            continue
        units.extend((a + (b - a) * index / len(chars), a + (b - a) * (index + 1) / len(chars), char)
                     for index, char in enumerate(chars))
    if not target or "".join(target) != content_only(text):
        return None
    blocks = timed_matcher([unit[2].casefold() for unit in units], [unit[:2] for unit in units],
                           [char.casefold() for char in target], start, end).get_matching_blocks()
    # The share of a line that has to agree before FireRed times are used for it.
    if sum(block.size for block in blocks) < max(2, -(-len(target) * 55 // 100)):
        return None
    placed = [None] * len(target)
    for block in blocks:
        for offset in range(block.size):
            # A word of no length is no time, but it tells which of two equal words this one is.
            a, b, _ = units[block.a + offset]
            placed[block.b + offset] = (a, b) if b > a else None
    if not any(placed):
        return None
    step = median(b - a for a, b in filter(None, placed))
    index = 0
    while index < len(target):
        if placed[index] is not None:
            index += 1
            continue
        stop = index
        while stop < len(target) and placed[stop] is None:
            stop += 1
        low = placed[index - 1][1] if index else start
        high = placed[stop][0] if stop < len(target) else end
        # With the word before, up to a pause mark; without one, all of them stay with it.
        turn = next((at for at in range(index, min(stop + 1, len(target))) if pause_before[at]), stop)
        left, right = turn - index, stop - turn
        if high - low >= (left + right) * step:
            for offset in range(left):
                placed[index + offset] = (low + offset * step, low + (offset + 1) * step)
            for offset in range(right):
                placed[turn + offset] = (high - (right - offset) * step, high - (right - offset - 1) * step)
        else:
            if high - low < .001 * (left + right):
                # No room at all: they share the time of the word they were spoken with.
                index = index - 1 if index else index
                stop = stop if index < stop - (left + right) or stop == len(target) else stop + 1
                low, high = (placed[index] or (low, high))[0], (placed[stop - 1] or (low, high))[1]
            share = max(high - low, .001 * (stop - index)) / (stop - index)
            for offset in range(stop - index):
                placed[index + offset] = (low + offset * share, low + (offset + 1) * share)
        index = stop
    return [(a, b, char) for (a, b), char in zip(placed, target)]


def alignment_window(key, tokens):
    window = dict(start=min(float(t["start"]) for t in tokens),
                  end=max(float(t["end"]) for t in tokens),
                  job=key, token_count=len(tokens), kind="forced_alignment_span")
    # Preserve the original lookup key for existing readers. The job may be
    # suffixed (#2, #3, ...) even for the same voice and exact interval.
    if tokens[0].get("alignment_job"):
        window["receipt"] = tokens[0]["alignment_job"]
    if tokens[0].get("alignment_text_sha256"):
        window["text_sha256"] = tokens[0]["alignment_text_sha256"]
    return window


def owns_token(segment, token):
    """Unknown speaker support must not displace a concurrent voice."""
    source = token.get("source")
    if source in ESTIMATED_SOURCES or token.get('timing_basis') == 'firered_unverified':
        return False
    if source == "qwen-forced-aligner" or token.get("alignment_key"):
        window = (getattr(segment, "caption_arbitration", None) or {}).get("forced_alignment_window") or {}
        key = window.get("job")
        if not key or token.get("alignment_key") != key:
            return False
        if "receipt" in window and token.get("alignment_job") != window["receipt"]:
            return False
        if "text_sha256" in window and token.get("alignment_text_sha256") != window["text_sha256"]:
            return False
        return True
    if getattr(segment, "overlapping_speaker_conflict", False):
        return bool(token.get("speaker")) and token["speaker"] == getattr(segment, "speaker", None)
    return True


def acoustic_observations(segment, tokens, model):
    observations = []
    for token in tokens:
        if (not token.get("text") or token.get("primary_timing_only")
                or token["end"] <= segment.start or token["start"] >= segment.end
                or not owns_token(segment, token)):
            continue
        start, end = round(float(token["start"]) * 1000), round(float(token["end"]) * 1000)
        if start >= end:
            continue
        item = dict(text=str(token["text"]), start_ms=start, end_ms=end, model=model)
        if token.get("source") == "qwen-forced-aligner":
            item.update(model="qwen3_forced_aligner", granularity=token.get("granularity"),
                        start_basis=token.get("start_basis"), end_basis=token.get("end_basis"))
        elif token.get("end_basis") == "acoustic_refinement":
            item["end_basis"] = token["end_basis"]
        observations.append(item)
    return observations


def alignment_edges(words, tokens):
    """Record the origin of each aligned edge before the word list is serialized."""
    if not words:
        return []
    edges = []
    pos = 0
    for word in words:
        while pos < len(tokens) and not str(tokens[pos].get("text") or "").strip():
            pos += 1
        # Match by the original time interval. Blank/punctuation-only
        # aligner pieces may have been filtered from the lexical units.
        while pos < len(tokens) and round(tokens[pos]["end"] * 1000) <= word["start_ms"]:
            pos += 1
        token = tokens[pos] if pos < len(tokens) else {}
        for side in ("start", "end"):
            name = side + "_basis"
            if side not in token or round(token[side] * 1000) != word[side + "_ms"]:
                word[name] = "input_edge_fallback"
            elif token.get(name):
                word[name] = token[name]
        edges.append([word.get("start_basis"), word.get("end_basis")])
        pos += 1
    return edges if any(a or b for a, b in edges) else []


def inferred_edge(word, side):
    return word.get(side + "_basis") in (
        "nearest", "interpolated", "unanchored", "input_edge_fallback",
        "cue_edge", "estimated", "proportional", "unavailable")
