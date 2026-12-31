"""Cohere Transcribe 2 token times as pipeline rows and aligner receipt rows (2026-12-08).

The model times Japanese per token. ``processor.align_word_timestamps``
returns, for one audio, ``{"text", "chunks": [{"text", "timestamp": (start,
end)}], "unaligned_words", "alignment_error"}`` on the clock of that audio.
What the real model gives for Japanese (Nano and 2B, tried 2026-12-08):

* times sit on 80 ms steps (the CTC head's frames). The 10 ms boundary head
  moves word edges in spaced languages; for Japanese, Chinese and Korean the
  repository's own samples and our runs stay on the 80 ms grid;
* a token is one or a few characters (``モ``, ``スト``, ``です``); punctuation is
  never a token; full-width Latin comes back half-width (``ＯＫ`` → ``O``, ``K``);
* a kanji the timing vocabulary lacks has no token at all (``磁気`` → ``気``,
  ``宗教`` → ``教``), with ``unaligned_words`` still empty. Such characters get
  an interpolated unit here and no boundary of their own;
* forced alignment of a text that was not spoken still returns times and no
  error: there is no confidence to read.

This module turns that into

* ``transcription_rows``: the primary / review rows of one decoded window,
  one row per sentence, each with the model's own token times;
* ``align_row``: one receipt row of the 字幕时间轴 aligner protocol, the same
  shape ``qwen_aligner_worker.py`` and ``mfa_aligner_worker.py`` write.

Nothing here invents a time: a token the text does not contain is skipped,
and text no token covers gets an interpolated unit that never offers a
boundary. Pure Python (no torch), so the worker and the tests share it.
"""
from __future__ import annotations

import unicodedata

from .. import forced_alignment as fa

UNIT_POLICY = "cohere-tokens-v1"
EDGE_MS = 10
# A token is looked for within this many content characters of where the last one ended.
LOOKAHEAD = 8
SENTENCE_END = frozenset("。！？!?")
# Closing marks that stay with the sentence they end.
_CLOSERS = frozenset("」』）)】］]〕〉》”’\"'")


def _clean(label) -> str:
    return "".join(c for c in unicodedata.normalize("NFKC", str(label)).lower() if fa.kept_char(c))


def normalise_chunks(chunks) -> list[tuple[str, float, float]]:
    """``[(text, start_s, end_s)]`` from the processor's dicts or from the worker's JSON triples."""
    out = []
    for chunk in chunks or ():
        if isinstance(chunk, dict):
            text, (start, end) = chunk.get("text"), chunk.get("timestamp") or (None, None)
        else:
            text, start, end = chunk
        if text is None or start is None or end is None:
            continue
        out.append((str(text), float(start), float(end)))
    return out


def match_tokens(text: str, chunks) -> list[tuple[int, int, int]]:
    """``[(chunk index, first content index, last content index)]`` for tokens found in order in ``text``.

    Content characters are the letters and digits of ``text`` (NFKC, lower
    case), as in ``forced_alignment.content_char_map``. Punctuation tokens
    have no content and are left out.
    """
    content = [c.lower() for c, _a, _b in fa.content_char_map(text)]
    position, out = 0, []
    for index, (label, _start, _end) in enumerate(chunks):
        cleaned = _clean(label)
        if not cleaned:
            continue
        for first in range(position, min(len(content), position + LOOKAHEAD)):
            if "".join(content[first:first + len(cleaned)]) == cleaned:
                out.append((index, first, first + len(cleaned) - 1))
                position = first + len(cleaned)
                break
    return out


def _kind(chars: str) -> str:
    return "number" if chars.isdigit() else "latin" if chars.isascii() and chars.isalpha() else "word"


def align_row(row: dict, result: dict | None, *, window_ms: int) -> dict:
    """Fill ``row`` (id, text, language, window_*) from one ``align_word_timestamps`` result."""
    text = row["text"]
    content = fa.content_char_map(text)
    chunks = normalise_chunks((result or {}).get("chunks"))
    if result is None or not chunks:
        row["status"] = "not_aligned"
        if result and result.get("alignment_error"):
            row["failure_reason"] = str(result["alignment_error"])[:300]
        return row
    matched = match_tokens(text, chunks)
    row["mapping"] = "cohere_tokens"
    row["tokenizer_words"] = [label for label, _s, _e in chunks]
    # The model's own output in window milliseconds, before anything is mapped or merged.
    row["cohere_raw"] = {"chunks": [[round(s * 1000), round(e * 1000), label] for label, s, e in chunks],
                         "unaligned_words": (result or {}).get("unaligned_words") or [],
                         "alignment_error": (result or {}).get("alignment_error")}
    if not matched:
        row["status"] = "not_aligned"
        row["failure_reason"] = "model tokens do not match the text"
        return row
    offset = int(row["window_start_ms"])

    def basis(ms):
        return "window_edge" if ms <= EDGE_MS or ms >= window_ms - EDGE_MS else "model"

    # Tokens that split one Latin word or one number are one unit: no boundary inside it.
    spans = []  # [first content index, last content index, start_ms, end_ms] or interpolated (times None)
    for index, first, last in matched:
        _label, start, end = chunks[index]
        a, b = round(start * 1000), round(end * 1000)
        chars = "".join(c for c, _a, _b in content[first:last + 1])
        previous = spans[-1] if spans else None
        if (previous is not None and previous[2] is not None and previous[1] + 1 == first
                and content[previous[1]][2] == content[first][1]
                and _kind(chars) == _kind("".join(c for c, _a, _b in content[previous[0]:previous[1] + 1])) != "word"):
            previous[1], previous[3] = last, max(previous[3], b)
            continue
        if (previous[1] + 1 if previous else 0) < first:
            spans.append([(previous[1] + 1 if previous else 0), first - 1, None, None])
        spans.append([first, last, a, b])
    if spans[-1][1] + 1 < len(content):
        spans.append([spans[-1][1] + 1, len(content) - 1, None, None])
    timed = []
    for index, (first, last, a, b) in enumerate(spans):
        piece = content[first:last + 1]
        chars = "".join(c for c, _a, _b in piece)
        if a is None:  # between its neighbours: never a measured boundary
            before = next((s for s in reversed(spans[:index]) if s[2] is not None), None)
            after = next((s for s in spans[index + 1:] if s[2] is not None), None)
            a = before[3] if before else 0
            b = max(a, after[2] if after else window_ms)
            start_basis = end_basis = "interpolated"
        else:
            start_basis, end_basis = basis(a), basis(b)
        timed.append(fa.TimedUnit(chars, piece[0][1], piece[-1][2], _kind(chars), index, a, b,
                                  a + offset, b + offset, start_basis, end_basis, 1.0, 1.0, 1.0, 1.0))
    segments, stats = fa.reliable_segments(timed, None)
    stats["cohere_tokens"] = len(chunks)
    stats["cohere_tokens_unmatched"] = sum(1 for label, _s, _e in chunks if _clean(label)) - len(matched)
    stats["interpolated_units"] = sum(1 for span in spans if span[2] is None)
    row["status"] = "aligned"
    row["word_units"] = fa.unit_rows(timed)
    row["char_units"] = None
    row["segments"] = fa.unit_rows(fa.cover_display_span(text, segments))
    row["stats"] = stats
    return row


def _sentence_spans(text: str) -> list[tuple[int, int]]:
    """``[start, end)`` of each sentence of ``text``; closing quotes stay with the sentence they end."""
    spans, start, index = [], 0, 0
    while index < len(text):
        if text[index] in SENTENCE_END:
            index += 1
            while index < len(text) and (text[index] in SENTENCE_END or text[index] in _CLOSERS):
                index += 1
            spans.append((start, index))
            start = index
        else:
            index += 1
    if text[start:].strip():
        spans.append((start, len(text)))
    return spans


def transcription_rows(text: str, chunks, *, start: float, end: float, source: str) -> list[dict]:
    """Rows of one decoded window (``start``..``end`` seconds of the task audio).

    One row per sentence, timed from its first to its last token. A window
    without usable token times is one row over the whole window, marked
    ``timing_precision='segment'``.
    """
    if not isinstance(text, str):
        raise ValueError("Cohere: missing transcript text")
    text = text.strip()
    if not text:
        return []
    chunks = normalise_chunks(chunks)
    content = fa.content_char_map(text)
    duration = max(0.0, float(end) - float(start))
    placed = []  # (text position, token)
    for index, first, _last in match_tokens(text, chunks):
        label, a, b = chunks[index]
        a, b = min(max(a, 0.0), duration), min(max(b, 0.0), duration)
        if b > a:
            placed.append((content[first][1], dict(text=label, start=float(start) + a, end=float(start) + b,
                                                   source="cohere_native_token", start_basis="model",
                                                   end_basis="model")))
    whole = dict(start=float(start), end=float(end), text=text, tokens=[], source=source,
                 timestamp_source="cohere_native", timing_precision="segment")
    if not placed:
        return [whole]
    rows = []
    for span_start, span_end in _sentence_spans(text):
        tokens = [token for position, token in placed if span_start <= position < span_end]
        piece = text[span_start:span_end].strip()
        if not tokens:  # nothing timed in it: it stays with the sentence before (or after) it
            if rows:
                rows[-1]["text"] += piece
            else:
                rows.append(dict(whole, text=piece, pending=True))
            continue
        if rows and rows[-1].pop("pending", False):
            piece = rows.pop()["text"] + piece
        rows.append(dict(start=tokens[0]["start"], end=max(token["end"] for token in tokens), text=piece,
                         tokens=tokens, source=source, timestamp_source="cohere_native", timing_precision="token"))
    for row in rows:
        row.pop("pending", None)
    return rows
