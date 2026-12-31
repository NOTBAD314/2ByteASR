"""Use recorded PCM to check the end of an AED word before assigning it to VAD."""
from __future__ import annotations

from bisect import bisect_right
from itertools import groupby

from .word_timing_provenance import ACOUSTIC_TIME


def _speech_end(audio, rate, token):
    """Only remove a sustained digital silence after a voiced part of this token."""
    import numpy as np
    if (token.get("timing_basis") != "firered_ctc_measured" or token.get("source_window_id") is None
            or token["end"] - token["start"] < .51 or getattr(audio, "ndim", None) != 1):
        return None
    a, b = round(rate * token["start"]), round(rate * token["end"])
    if not 0 <= a < b <= len(audio):
        return None
    # Do not use a relative noise gate here. Low-level speech, a truncated
    # input and an entirely silent word are all reasons to keep the receipt.
    floor = 1 / 32768
    stop = b
    while stop > a:
        start = max(a, stop - 2 * rate)
        part = np.abs(np.asarray(audio[start:stop], dtype=np.float32))
        if not np.isfinite(part).all():
            return None
        active = np.flatnonzero(part > floor)
        if active.size:
            edge = start + int(active[-1]) + 1
            if edge - a < .06 * rate or b - edge < .45 * rate:
                return None
            voice = np.asarray(audio[max(a, edge - round(rate*.12)):edge], dtype=np.float32)
            if np.count_nonzero(np.abs(voice) > .002) < .01 * rate:
                return None
            return edge / rate
        stop = start
    return None


def primary_clock(references):
    """A reused primary window is not a second model's timing measurement."""
    return [dict(t, primary_timing_only=True)
            for row in references if not (row.get("firered_pause") or {}).get("unverified_words")
            for t in row.get("tokens", ()) if t.get("timing_basis") == "firered_ctc_measured"
            and t.get("source_window_id") is not None]


def _check_seams(words, pending, candidates):
    """Retain actual repeats. A conflicting simultaneous word stays available for listening."""
    from collections import defaultdict
    by_window = defaultdict(list)
    consumed = set()
    for word in words:
        by_window[word.get("source_window_id")].append(word)
    for candidate in candidates:
        word = dict(candidate)
        owner, surface = word.pop("owner"), word.pop("surface")
        a, b = word["start"], word["end"]
        nearby = [t for t in by_window[owner] if a < t["end"] and t["start"] < b]
        exact = [t for t in nearby if t["text"] == word["text"] and id(t) not in consumed
                 and t.get("timing_basis") == "firered_ctc_measured"
                 and min(t["end"], b) - max(t["start"], a) >= .5 * min(b-a, t["end"]-t["start"])]
        if len(exact) == 1:
            consumed.add(id(exact[0]))
        elif nearby:
            pending.append(dict(text=surface.strip(), start=a, end=b, segment_id=word["source_window_id"],
                                conflicting_words=[word]))
        else:
            word.update(_window=word["source_window_id"], _surface=surface, overlap_owner=owner)
            words.append(word)
            # Both observations can have moved across the same midpoint in
            # opposite directions. Make the first one visible to the second.
            by_window[word["source_window_id"]].append(word)


def _words_by_window(result):
    from .asr_schema import flatten_segment_tokens, validate_canonical_result
    from .transcript_fidelity import transcript_spans

    canonical = validate_canonical_result(result, producer="firered_adapter", consumer="firered_primary_reference")
    words, pending = [], []
    for index, window in enumerate(canonical["segments"]):
        tokens = flatten_segment_tokens({"segments": [window]}, producer="firered_adapter",
                                        consumer="firered_primary_reference")
        if window.get("unmapped_window"):
            pending.append(dict(window, **window["unmapped_window"], tokens=[], conflicting_words=tokens))
            continue
        text = window["text"]
        spans = transcript_spans(text, [word["text"] for word in tokens]) if tokens else None
        if (not spans or not any(spans) or any(a["start"] > b["start"] for a, b in zip(tokens, tokens[1:]))):
            # An ASR transcript with no one-to-one lexical mapping cannot be
            # replaced by the aligner's omissions, repeats or foreign text.
            if window.get("transcription_status", "success") == "success":
                pending.append(dict(window, tokens=[], conflicting_words=tokens))
            continue
        previous = 0
        for word, span in zip(tokens, spans):
            word["_window"] = word.get("source_window_id", ("legacy", index))
            if span:
                word["_surface"] = text[previous:span[1]]
                previous = span[1]
                words.append(word)
        words[-1]["_surface"] += text[previous:]
    _check_seams(words, pending, (canonical.get("metadata") or {}).get("overlap_words", ()))
    words.sort(key=lambda w: (w["start"], w["end"]))
    return words, pending


def failed_windows(rows):
    """Publish uncovered ranges to the existing completion and local retry path."""
    for row in rows:
        for item in (row.get("firered_pause") or {}).get("unmatched_windows", ()):
            yield dict(start=item["start"], end=item["end"], index=item.get("segment_id"),
                       complete=False, error_category="firered_unplaced_transcript",
                       truncation_reasons=["firered_unplaced_transcript"])


def _unplaced(rows, windows):
    """An untimed transcript can own its own window, never a neighbour's overlapping words."""
    from ..subtitle_rules.text_rules import content_only
    ordered = sorted(rows + windows, key=lambda r: (r["start"], not bool(r.get("tokens"))))
    placed = []
    following = [r["start"] for r in rows]
    for row in ordered:
        if row.get("tokens"):
            placed.append(row)
            continue
        if not content_only(row["text"]):
            continue
        index = bisect_right(following, row["start"])
        neighbour = None
        if placed and placed[-1]["end"] > row["start"]:
            neighbour = placed[-1]
        elif index < len(rows) and following[index] < row["end"]:
            neighbour = rows[index]
        receipt = {k: row[k] for k in ("start", "end", "text", "segment_id", "alignment_status",
                                        "timestamp_reliability", "timestamp_source") if k in row}
        if row.get("conflicting_words"):
            receipt["conflicting_words"] = row["conflicting_words"]
        if neighbour is not None:
            pause = neighbour.setdefault("firered_pause", {})
            pause.setdefault("unmatched_windows", []).append(receipt)
        else:
            placed.append(dict(text=row["text"], start=row["start"], end=row["end"], tokens=[],
                               source="firered-primary", timestamp_source="request_bounds_coarse",
                               firered_pause=dict(estimated_window=receipt)))
    return placed


def primary_rows(audio, rate, result, regions):
    from .asr import _join_word_texts, _raise_if_queue_cancelled, clean_subtitle_text, tokens_to_reference_chunks

    # The schema returns validated copies. The original worker result and its
    # overlapping window ownership must never be modified by display repairs.
    words, pending = _words_by_window(result)
    for i, word in enumerate(words):
        if not i % 256:
            _raise_if_queue_cancelled()
        if ((i and words[i-1]["end"] > word["start"])
                or (i+1 < len(words) and words[i+1]["start"] < word["end"])):
            continue
        edge = _speech_end(audio, rate, word)
        if edge is not None:
            word.update(_ctc_end=word["end"], end=edge, end_basis=ACOUSTIC_TIME)

    rows = []
    for row in tokens_to_reference_chunks(words, regions, source="firered-primary"):
        tokens = row["tokens"]
        first = 0
        for i, word in enumerate(tokens, 1):
            if i < len(tokens) and not (
                    ("_ctc_end" in word and tokens[i]["start"] - word["end"] >= 1.)
                    or ((pending or bool(word.get("timing_basis")) != bool(tokens[i].get("timing_basis")))
                        and word["_window"] != tokens[i]["_window"])):
                continue
            part = tokens[first:i]
            text = _join_word_texts("".join(w.pop("_surface") for w in group)
                                    for _, group in groupby(part, lambda w: w["_window"]))
            for t in part:
                del t["_window"]
            chunk = dict(row, start=part[0]["start"], end=max(t["end"] for t in part),
                         text=clean_subtitle_text(text), tokens=part)
            if any("_ctc_end" in t for t in part):
                raw = []
                for token in part:
                    entry = dict(token)
                    if "_ctc_end" in token:
                        entry["end"] = token.pop("_ctc_end")
                        del entry["_ctc_end"], entry["end_basis"]
                    raw.append(entry)
                chunk["firered_pause"] = dict(original_ctc=raw)
            if not all(t.get("timing_basis") == "firered_ctc_measured" for t in part):
                chunk.setdefault("firered_pause", {})["unverified_words"] = [dict(t) for t in part]
                for token in part:
                    token["timing_basis"] = "firered_unverified"
            rows.append(chunk)
            first = i
    return _unplaced(rows, pending) if pending else rows
