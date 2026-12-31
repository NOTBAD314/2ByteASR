"""Canonical ASR result contracts shared by isolated workers and the pipeline.

Worker protocols are allowed to be model-specific at their process boundary.
After that boundary, the pipeline only accepts a flat ``segments`` sequence.
The helpers in this module deliberately keep shape diagnostics bounded so a
schema failure cannot dump a transcript into the run report.
"""
from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from typing import Any


# Version 2 makes the wrapper mandatory at model-adapter boundaries.  Stage 5
# receives a separately flattened token sequence, never the worker wrapper.
ASR_RESULT_SCHEMA_VERSION = 2
CANONICAL_SEGMENT_FIELDS = ("start", "end", "text")


class SchemaContractError(TypeError):
    """Raised when a producer sends a value outside its consumer contract."""

    def __init__(
        self,
        *,
        producer: str,
        consumer: str,
        received: Any,
        expected_schema: str,
        sample_shape: Any | None = None,
    ) -> None:
        self.producer = str(producer)
        self.consumer = str(consumer)
        self.received_type = type(received).__name__
        self.expected_schema = str(expected_schema)
        self.sample_shape = schema_shape(received) if sample_shape is None else sample_shape
        super().__init__(
            f"ASR schema contract failed: producer={self.producer}; "
            f"consumer={self.consumer}; received_type={self.received_type}; "
            f"expected_schema={self.expected_schema}; sample_shape={self.sample_shape}"
        )


def schema_shape(value: Any, *, max_items: int = 3) -> dict[str, Any]:
    """Return bounded type/shape information without transcript contents."""
    shape: dict[str, Any] = {"type": type(value).__name__}
    if isinstance(value, Mapping):
        keys = [str(key) for key in value.keys()]
        shape["keys"] = keys[:max_items]
        shape["key_count"] = len(keys)
        if "segments" in value:
            rows = value.get("segments")
            shape["segments_type"] = type(rows).__name__
            if isinstance(rows, Sequence) and not isinstance(rows, (str, bytes, bytearray)):
                shape["segments_len"] = len(rows)
                if rows:
                    shape["first_item"] = _item_shape(rows[0], max_items=max_items)
        if "results" in value:
            rows = value.get("results")
            shape["results_type"] = type(rows).__name__
            if isinstance(rows, Sequence) and not isinstance(rows, (str, bytes, bytearray)):
                shape["results_len"] = len(rows)
                if rows:
                    shape["first_result"] = _item_shape(rows[0], max_items=max_items)
        if "chunks" in value:
            rows = value.get("chunks")
            shape["chunks_type"] = type(rows).__name__
            if isinstance(rows, Sequence) and not isinstance(rows, (str, bytes, bytearray)):
                shape["chunks_len"] = len(rows)
                if rows:
                    shape["first_chunk"] = _item_shape(rows[0], max_items=max_items)
    elif isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray)):
        shape["len"] = len(value)
        if value:
            shape["first_item"] = _item_shape(value[0], max_items=max_items)
    return shape


def _item_shape(value: Any, *, max_items: int = 3) -> dict[str, Any]:
    if isinstance(value, Mapping):
        keys = [str(key) for key in value.keys()]
        return {"type": type(value).__name__, "keys": keys[:max_items], "key_count": len(keys)}
    if isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray)):
        result: dict[str, Any] = {"type": type(value).__name__, "len": len(value)}
        if value:
            result["first_item"] = _item_shape(value[0], max_items=max_items)
        return result
    return {"type": type(value).__name__}


def _raise_contract(producer: str, consumer: str, value: Any, expected: str) -> None:
    raise SchemaContractError(
        producer=producer,
        consumer=consumer,
        received=value,
        expected_schema=expected,
    )


def _validate_segment(row: Any, *, producer: str, consumer: str) -> dict[str, Any]:
    if type(row) is not dict and not isinstance(row, Mapping):
        _raise_contract(producer, consumer, row, "ASRSegment dict with start/end/text")
    if "start" not in row or "end" not in row or "text" not in row:
        missing = [field for field in CANONICAL_SEGMENT_FIELDS if field not in row]
        _raise_contract(
            producer,
            consumer,
            row,
            "ASRSegment dict with start/end/text (missing " + ",".join(missing) + ")",
        )
    try:
        start = float(row["start"])
        end = float(row["end"])
    except (TypeError, ValueError):
        _raise_contract(producer, consumer, row, "ASRSegment start/end are numeric")
    if (isinstance(row["start"], bool) or isinstance(row["end"], bool)
            or not (math.isfinite(start) and math.isfinite(end) and 0 <= start < end)):
        _raise_contract(producer, consumer, row, "ASRSegment finite 0 <= start < end")
    if not isinstance(row["text"], str):
        _raise_contract(producer, consumer, row, "ASRSegment text is a string")
    text = row["text"].strip()
    if not text:
        _raise_contract(producer, consumer, row, "ASRSegment text is non-empty")
    normalized = dict(row)
    normalized["start"], normalized["end"], normalized["text"] = start, end, text
    return normalized


def validate_flat_segments(
    value: Any,
    *,
    producer: str,
    consumer: str,
    allow_empty: bool = True,
) -> list[dict[str, Any]]:
    """Validate an already-normalized flat segment sequence; never flatten it."""
    if not isinstance(value, Sequence) or isinstance(value, (str, bytes, bytearray)):
        _raise_contract(producer, consumer, value, "Sequence[ASRSegment]")
    if not value and not allow_empty:
        _raise_contract(producer, consumer, value, "non-empty Sequence[ASRSegment]")
    return [
        _validate_segment(row, producer=producer, consumer=consumer)
        for row in value
    ]


def validate_canonical_result(
    value: Any,
    *,
    producer: str,
    consumer: str,
    allow_empty: bool = True,
) -> dict[str, Any]:
    """Validate a canonical ASRResult and return a shallow normalized copy."""
    if not isinstance(value, Mapping):
        _raise_contract(producer, consumer, value, "ASRResult dict with flat segments")
    segments = validate_flat_segments(
        value.get("segments"),
        producer=producer,
        consumer=consumer,
        allow_empty=allow_empty,
    )
    result = dict(value)
    result["segments"] = segments
    result.setdefault("schema_version", ASR_RESULT_SCHEMA_VERSION)
    result.setdefault("result_type", "ASRResult")
    result.setdefault("metadata", {})
    result.setdefault("provenance", {"producer": producer})
    return result


def canonical_result_from_segments(
    value: Any,
    *,
    producer: str,
    consumer: str,
    backend: str,
    language: str = "zh",
    allow_empty: bool = False,
    provenance: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Wrap an already-flat adapter result in the one pipeline ASR schema."""
    segments = validate_flat_segments(
        value,
        producer=producer,
        consumer=consumer,
        allow_empty=allow_empty,
    )
    return {
        "schema_version": ASR_RESULT_SCHEMA_VERSION,
        "result_type": "ASRResult",
        "segments": segments,
        "language": str(language or "zh"),
        "metadata": {"backend": str(backend), "segment_count": len(segments)},
        "provenance": {
            "producer": producer,
            "normalization": "flat_segments_to_asr_result",
            **(dict(provenance) if isinstance(provenance, Mapping) else {}),
        },
    }


def normalize_moss_result(
    value: Any,
    *,
    producer: str = "moss_worker",
    consumer: str = "moss_pipeline",
) -> dict[str, Any]:
    """Normalize a merged MOSS payload once, after chunk merging is complete."""
    if not isinstance(value, Mapping):
        _raise_contract(producer, consumer, value, "MOSS ASRResult dict with flat segments")
    result = dict(value)
    result["segments"] = validate_flat_segments(
        result.get("segments"),
        producer=producer,
        consumer=consumer,
        allow_empty=False,
    )
    result.update(
        {
            "schema_version": ASR_RESULT_SCHEMA_VERSION,
            "result_type": "ASRResult",
            "metadata": {
                **(result.get("metadata") if isinstance(result.get("metadata"), Mapping) else {}),
                "backend": "moss",
                "segment_count": len(result["segments"]),
            },
            "provenance": {
                **(result.get("provenance") if isinstance(result.get("provenance"), Mapping) else {}),
                "producer": producer,
                "normalization": "merged_chunks_to_flat_segments",
            },
        }
    )
    return result


def firered_text(text):
    """These two literals are stripped by FireRedAsr2.transcribe itself."""
    return str(text or "").replace("<sil>", "").replace("<blank>", "").strip()


def funasr_single_row(value):
    """One audio input has one explicit transcript. An empty string can mean silence."""
    if isinstance(value, list) and len(value) == 1:
        value = value[0]
    if not isinstance(value, Mapping) or not isinstance(value.get("text"), str):
        raise ValueError("FunASR expected one transcript with a text field for this window")
    return value


def worker_windows(rows, jobs, producer, *, prefix=False, require_ids=False):
    """Bind native rows to jobs before attaching text, times, or acoustic evidence.

    A live FireRed prefix uses the full plan for overlap ownership. It may
    omit a suffix, never an interior row. Older all-positional answers have
    no IDs. Do not silently switch to positional matching for a mixed batch.
    """
    def reject():
        _raise_contract(producer, "worker_windows", rows, "one result per requested window, with unambiguous IDs and bounds")

    if not isinstance(rows, (list, tuple)) or any(not isinstance(r, Mapping) for r in rows):
        reject()
    if len(rows) > len(jobs) or (not prefix and len(rows) != len(jobs)):
        reject()
    expected = jobs[:len(rows)]
    if require_ids or any("segment_id" in r for r in rows):
        keys = [j.get("segment_id", i) for i, j in enumerate(expected, 1)]
        if any(type(r.get("segment_id")) is not int for r in rows):
            reject()
        by_id = {r["segment_id"]: r for r in rows}
        if len(by_id) != len(rows) or set(by_id) != set(keys):
            reject()
        rows = [by_id[k] for k in keys]
    for row, job in zip(rows, expected):
        if "start" in job and ("start" in row or "end" in row):
            for key in ("start", "end"):
                if type(row.get(key)) not in (int, float) or row[key] != job[key]:
                    reject()
    return rows


def _window_words(row, job):
    """The timed words of one FireRed window as (position, text, start s, end s), before any window owns them."""
    if (not isinstance(row, Mapping) or row.get('transcription_status') == 'rejected_degenerate'
            or row.get('decode_stop') == 'degenerate' or not firered_text(row.get("text"))
            or row.get('timestamp_reliability') in {'estimated', 'unknown'}
            or row.get('alignment_status') in {'failed_or_unavailable', 'failed', 'unknown'}):
        return []
    offset, words = float(job.get("offset", 0.0) or 0.0), []
    stamps = row.get('timestamp') or ()
    if not isinstance(stamps, (list, tuple)):
        return []
    for position, stamp in enumerate(stamps):
        try:
            text, start, end = ((stamp.get("text", ""), stamp.get("start", 0.0), stamp.get("end", 0.0))
                                if isinstance(stamp, Mapping) else stamp[:3])
            text, start, end = firered_text(text), float(start), float(end)
        except (TypeError, ValueError):
            return []                             # the caller reports a broken row
        if end <= start or not text:
            continue
        if len(text) > 64 and len(text) / max(.01, end - start) > 12:
            return []
        words.append((position, text, offset + start, offset + end))
    return words


def _firered_seams(rows, jobs):
    """({window: first word it owns}, {window: first word it no longer owns}) where neighbours wrote the same words."""
    from twobyteasr.recognition.window_seams import word_cut
    from twobyteasr.subtitle_rules.chinese_script import fold
    first_owned, first_passed_on, before = {}, {}, None
    for index, (row, job) in enumerate(zip(rows, jobs)):
        words = _window_words(row, job)
        start = float(job.get("offset", 0.0) or 0.0)
        cut = before and before[1] > start and word_cut(
            [word[1:] for word in before[0]], [word[1:] for word in words], start, before[1], fold=lambda text: fold(text).casefold())
        if cut:
            passed_on, owned = before[0][cut[0]:], words[cut[1]:]
            first_passed_on[index - 1] = passed_on[0][0] if passed_on else float("inf")
            first_owned[index] = owned[0][0] if owned else float("inf")
        before = words, start + float(job.get("duration", 0.0) or 0.0)
    return first_owned, first_passed_on


def _word_owner(rows, jobs):
    """Which window keeps a word: the seam where both wrote the same words, the overlap's middle elsewhere."""
    first_owned, first_passed_on = _firered_seams(rows, jobs)

    def owns(index, position, centre, owned_start, owned_end):
        return ((position >= first_owned[index] if index in first_owned else owned_start <= centre)
                and (position < first_passed_on[index] if index in first_passed_on else centre < owned_end))
    return owns


def owned_window_tokens(windows):
    """Every timed word of overlapping windows once, in time order.

    ``windows``: (job, result) pairs; a job has ``offset``, ``duration`` and the ``owned_start``
    and ``owned_end`` that hold where the neighbour wrote none of the same words.
    """
    jobs, rows = [job for job, _ in windows], [row for _, row in windows]
    owns, tokens = _word_owner(rows, jobs), []
    for index, (job, row) in enumerate(windows):
        for position, stamp in enumerate(row.get("timestamp") or []):
            text = firered_text(stamp[0])
            start, end = float(job["offset"]) + float(stamp[1]), float(job["offset"]) + float(stamp[2])
            if text and owns(index, position, (start + end) / 2, job["owned_start"], job["owned_end"]):
                tokens.append({"text": str(text), "start": start, "end": end,
                               "confidence": float(row.get("confidence", 0.75))})
    return tokens


def normalize_firered_worker_result(
    value: Any,
    jobs: Sequence[Mapping[str, Any]],
    *,
    producer: str = "firered_aed_worker",
    consumer: str = "firered_adapter",
) -> dict[str, Any]:
    """Convert FireRed's per-job ``results`` wrapper to flat timed segments."""
    if not isinstance(value, Mapping):
        _raise_contract(producer, consumer, value, "FireRed worker dict with results list")
    rows = value.get("results")
    if not isinstance(rows, Sequence) or isinstance(rows, (str, bytes, bytearray)):
        _raise_contract(producer, consumer, value, "FireRed worker results: list[dict]")
    segments: list[dict[str, Any]] = []
    rows = worker_windows(rows, jobs, producer, prefix=True)
    # The scores of the whole window, also of one whose words are not used (sound_evidence.py).
    sound = [dict(row["sound_frames"], offset=float(job.get("offset") or 0.), duration=float(job.get("duration") or 0.))
             for row, job in zip(rows, jobs) if isinstance(row, Mapping) and isinstance(row.get("sound_frames"), Mapping)]

    excluded, overlap_words = [], []
    owns = _word_owner(rows, jobs)
    def window(position):
        job = jobs[position] if 0 <= position < len(jobs) else None
        if not job:
            return None
        start = float(job.get("offset", 0.0) or 0.0)
        return start, start + float(job.get("duration", 0.0) or 0.0)

    for index, row in enumerate(rows):
        if not isinstance(row, Mapping):
            _raise_contract(producer, consumer, row, "FireRed result dict")
        job = jobs[index] if index < len(jobs) else {}
        # 2026-10-10: windows overlap (38 s every 36 s). Each overlap belongs
        # to exactly one window, split at its midpoint by token centre — the
        # same ownership the in-process path applies. Without it every seam
        # kept both decodes, duplicating up to 2 s of timed words.
        own, previous, following = window(index), window(index - 1), window(index + 1)
        owned_start = (previous[1] + own[0]) / 2 if own and previous and previous[1] > own[0] else float("-inf")
        owned_end = (own[1] + following[0]) / 2 if own and following and own[1] > following[0] else float("inf")
        dropped = 0
        if row.get('transcription_status') == 'rejected_degenerate' or row.get('decode_stop') == 'degenerate':
            excluded.append(dict({k: v for k, v in row.items() if k != 'sound_frames'},
                                 offset=job.get('offset'), duration=job.get('duration'), reason='degenerate_decoder'))
            continue
        if not isinstance(row.get("text"), str):
            _raise_contract(producer, consumer, row, "FireRed text must be a string")
        text = firered_text(row["text"])
        if not text:
            excluded.append(dict(segment_id=row.get('segment_id'), reason='empty_transcript',
                                 offset=job.get('offset'), duration=job.get('duration')))
            continue
        timestamps = row.get("timestamp") or []
        estimated = (row.get('timestamp_reliability') in {'estimated','unknown'}
                     or row.get('alignment_status') in {'failed_or_unavailable','failed','unknown'})
        if estimated:
            timestamps = []  # Keep the transcript and its window, not fake word anchors.
        starts: list[float] = []
        ends: list[float] = []
        token_rows: list[dict[str, Any]] = []
        invalid_token = False
        pieces, retained, outside = [], [], []
        observed_ctc = (row.get("timestamp_reliability") == "measured"
                        and row.get("timestamp_geometry") == "validated"
                        and row.get("timestamp_source") == "ctc_forced_alignment")
        for position, timestamp in enumerate(timestamps):
            if isinstance(timestamp, Mapping):
                token = timestamp.get("text", "")
                start = timestamp.get("start", 0.0)
                end = timestamp.get("end", 0.0)
            elif isinstance(timestamp, Sequence) and not isinstance(timestamp, (str, bytes, bytearray)) and len(timestamp) >= 3:
                token, start, end = timestamp[0], timestamp[1], timestamp[2]
            else:
                _raise_contract(producer, consumer, timestamp, "FireRed timestamp dict or [text,start,end]")
            try:
                local_start = float(start)
                local_end = float(end)
            except (TypeError, ValueError):
                _raise_contract(producer, consumer, timestamp, "FireRed timestamp numeric bounds")
            token = firered_text(token)
            if local_end <= local_start or not token:
                continue
            if len(token) > 64 and len(token) / max(.01, local_end-local_start) > 12:
                excluded.append(dict(segment_id=row.get('segment_id'), reason='oversized_acoustic_token',
                    raw_text=row.get('text'), raw_timestamp=row.get('timestamp'),
                    offset=job.get('offset'), duration=job.get('duration')))
                invalid_token = True
                break
            offset = float(job.get("offset", 0.0) or 0.0)
            global_start = offset + local_start
            global_end = offset + local_end
            pieces.append(token)
            midpoint = (global_start + global_end) / 2
            if not owns(index, position, midpoint, owned_start, owned_end):
                neighbour = index - 1 if midpoint < owned_start else index + 1
                if (observed_ctc and row.get("segment_id") is not None and 0 <= neighbour < len(rows)
                        and rows[neighbour].get("segment_id") is not None
                        and 0 <= global_start < global_end <= own[1] + .001):
                    outside.append((len(pieces)-1, dict(text=token, start=global_start, end=global_end,
                        source_window_id=row["segment_id"], timing_basis="firered_ctc_measured",
                        owner=rows[neighbour]["segment_id"], confidence=float(row.get("confidence") or 0.))))
                dropped += 1
                continue
            retained.append(len(pieces)-1)
            starts.append(global_start)
            ends.append(global_end)
            token_row = {"text": str(token), "start": global_start, "end": global_end}
            if observed_ctc:
                token_row.update(timing_basis="firered_ctc_measured",
                                 source_window_id=row.get("segment_id"))
            token_rows.append(token_row)
        if invalid_token:
            continue
        unmapped = None
        if dropped:
            # Preserve literal separators inside a contiguous owned run. If
            # the timing pieces did not cover the transcript, keep the entire
            # reading as separate evidence, never silently lose its extra words.
            from .transcript_fidelity import transcript_spans
            spans = transcript_spans(text, pieces)
            if spans:
                # The nominal owner may actually have returned silence. Keep
                # these separate from the canonical, non-duplicated time axis.
                for ordinal, item in outside:
                    span = spans[ordinal]
                    if span:
                        previous_end = spans[ordinal-1][1] if ordinal and spans[ordinal-1] else span[0]
                        overlap_words.append(dict(item, surface=text[previous_end:span[1]]))
                if not retained:
                    continue
            if (spans and spans[retained[0]] and spans[retained[-1]]
                    and retained[-1] - retained[0] + 1 == len(retained)):
                text = text[spans[retained[0]][0]:spans[retained[-1]][1]]
            else:
                unmapped = text
                if token_rows:
                    text = "".join(item["text"] for item in token_rows).strip()
        if not text:
            _raise_contract(
                producer,
                consumer,
                row,
                "FireRed result contains non-empty text or timestamp tokens",
            )
        offset = float(job.get("offset", 0.0) or 0.0)
        fallback_start = offset
        fallback_end = offset + float(job.get("duration", 0.01) or 0.01)
        segment = {
            "segment_id": int(row.get("segment_id", job.get("segment_id", index + 1))),
            "start": min(starts) if starts else fallback_start,
            "end": max(ends) if ends else max(fallback_start + 0.01, fallback_end),
            "text": text,
            "confidence": float(row.get("confidence", 0.0) or 0.0),
        }
        for field in ('evidence_version','transcription_status','alignment_status',
                      'timestamp_source','timestamp_reliability','timestamp_geometry','raw_ctc'):
            if field in row:
                segment[field]=row[field]
        if unmapped:
            segment["unmapped_window"] = dict(text=unmapped, start=fallback_start, end=fallback_end)
        segment["tokens"] = token_rows
        segments.append(_validate_segment(segment, producer=producer, consumer=consumer))
    if not segments and not rows:
        _raise_contract(producer, consumer, value, "FireRed result windows")
    return {
        "schema_version": ASR_RESULT_SCHEMA_VERSION,
        "result_type": "ASRResult",
        "segments": segments,
        "language": "zh",
        "metadata": {"backend": "firered", "segment_count": len(segments), "excluded_windows": excluded,
                     **({"overlap_words": overlap_words} if overlap_words else {}),
                     **({"sound_frames": sound} if sound else {})},
        "provenance": {
            "producer": producer,
            "normalization": "results_wrapper_to_flat_segments",
        },
    }


def flatten_segment_tokens(
    result: Mapping[str, Any],
    *,
    producer: str = "firered_adapter",
    consumer: str = "firered_timeline",
) -> list[dict[str, Any]]:
    """Expose the optional token timing nested in canonical FireRed segments."""
    canonical = validate_canonical_result(
        result,
        producer=producer,
        consumer=consumer,
        allow_empty=True,
    )
    tokens: list[dict[str, Any]] = []
    for segment in canonical["segments"]:
        if segment.get('timestamp_reliability') in {'estimated','unknown'}:
            continue
        nested = segment.get("tokens")
        rows = nested if isinstance(nested, Sequence) and not isinstance(nested, (str, bytes, bytearray)) else [segment]
        for row in rows:
            token = _validate_segment(row, producer=producer, consumer=consumer)
            if "confidence" not in token and "confidence" in segment:
                token["confidence"] = segment["confidence"]
                token["confidence_source"] = "segment_fallback"
                token["confidence_available"] = False
            tokens.append(token)
    return tokens
