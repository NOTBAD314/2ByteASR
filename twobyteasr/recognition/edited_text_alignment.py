"""Run a local aligner for text whose prior acoustic mapping became invalid."""

import hashlib
import math

from .transcript_data import WordUnit


def _validate_tokens(segment, segments, tokens, job, worker_row, content_exact):
    if not tokens:
        return "worker_returned_no_usable_tokens"
    if job.get("text", segment.text) != segment.text or worker_row.get("text", segment.text) != segment.text:
        return "worker_text_revision_mismatch"
    if content_exact("".join(row["text"] for row in tokens)) != content_exact(segment.text):
        return "target_text_coverage_mismatch"
    if any(row["start_basis"] != "model" or row["end_basis"] != "model" for row in tokens):
        return "unmeasured_endpoint"
    if any(not math.isfinite(row["start"] + row["end"]) or not 0 < row["end"] - row["start"] <= 3.0
           or (i and tokens[i-1]["end"] > row["start"]) for i, row in enumerate(tokens)):
        return "invalid_or_overlapping_token_intervals"
    start, end = tokens[0]["start"], tokens[-1]["end"]
    if not job["window_start_ms"] <= round(start * 1000) <= round(end * 1000) <= job["window_end_ms"]:
        return "outside_submitted_pcm"
    samples = (worker_row.get("input_processing") or {}).get("absolute_original_pcm_samples")
    if samples and not samples[0] <= round(start * 16000) <= round(end * 16000) <= samples[1]:
        return "outside_actual_pcm"
    low, high = segment.start, segment.end
    extensions = [(a, b) for a, b in ((start, low), (high, end)) if b - a > .001]
    if not extensions:
        return None
    if not samples or segment.timing_locked:
        return "extension_without_verified_pcm_or_unlocked_parent"
    if any(other is not segment and other.start < b and a < other.end
           for a, b in extensions for other in segments):
        return "extension_conflicts_with_neighbor"
    return None


# Timeline backends that are forced aligners the user chose; the word clock of
# such a task comes from the aligner, so edited lines go back to it.
SELECTED_ALIGNERS = frozenset({'qwen_aligner', 'qwen_ultra_aligner', 'qwen_ultra_head',
                               'mfa_aligner', 'mlx_qwen_aligner', 'cohere_aligner', 'cohere_aligner_nano'})


def aligner_available(backend, context=None):
    """True when edited lines may use the aligner without a cold model load for them.

    2026-12-07 (13-minute report): with the FireRed timeline and no aligner
    stage, one edited 0.32 s line started Qwen3-ForcedAligner-Ultra (20.5 s
    load, 37 s in all) and got no tokens back. The aligner now runs for edited
    lines only when it is the task's own timeline backend or its process is
    already loaded in this queue.
    """
    if str(backend) in SELECTED_ALIGNERS:
        return True
    if context is None:
        from .run_context import get_runtime_context
        context = get_runtime_context()
    for session in list(getattr(context, 'aligner_sessions', {}).values()):
        process = getattr(session, 'process', None)
        if process is not None and process.poll() is None:
            return True
    return False


def _carried_words(segment, changes):
    """The words an accepted number or name was written into, still at the times they were said."""
    from ..subtitle_rules.text_rules import content_exact
    if not segment.words or content_exact("".join(word.text for word in segment.words)) != content_exact(segment.text):
        return False
    if len(segment.words) == 1 and len(content_exact(segment.text)) > 4:
        return False                    # one span over the whole line says nothing about its inside
    return any(isinstance(row, dict) and row.get("result") == segment.text for row in changes)


def realign_edited_segments(segments, audio, legacy, *, enabled, language, evidence_dir, previous_text=None,
                            aligner_loaded=True):
    import time
    from .asr import aligner_tokens, run_qwen_aligner_worker
    from .service import CancelledError
    from .timing_evidence import save_aligner_payload
    from .word_timing_provenance import suspicious_numeric_word
    from ..subtitle_rules.text_rules import content_exact

    pending = {}
    kept = {}
    jobs = []
    mapped = []
    started = time.perf_counter()
    previous_text = previous_text or {}
    for segment in segments:
        arbitration = segment.caption_arbitration
        changes = [*arbitration.get("terminology_normalization", ()), *arbitration.get("numeric_formatting", ())]
        suspect_words = [word for word in segment.words if suspicious_numeric_word(word.text, word.start, word.end)]
        before = previous_text.get(str(segment.segment_id), segment.text)
        text_changed = content_exact(before).casefold() != content_exact(segment.text).casefold()
        if not text_changed and not suspect_words and not any(
                isinstance(row, dict) and row.get("requires_acoustic_alignment") for row in changes):
            continue
        if not suspect_words:
            from ..subtitle_rules.grouping_acoustics import _measured_source_words
            measured = _measured_source_words(segment)
            if measured and all(segment.start*1000-1 <= w['start_ms'] < w['end_ms'] <= segment.end*1000+1
                                and not suspicious_numeric_word(w['text'],w['start_ms']/1000,w['end_ms']/1000)
                                for w in measured):
                segment.words = [WordUnit(w['start_ms']/1000,w['end_ms']/1000,w['text'],segment.confidence)
                                 for w in measured]
                arbitration['edited_text_alignment'] = dict(status='aligned',reason='existing_exact_measured_words',
                    text_sha256=hashlib.sha256(segment.text.encode('utf8')).hexdigest(),
                    measured_range_ms=[measured[0]['start_ms'],measured[-1]['end_ms']])
                continue
        carried = not suspect_words and _carried_words(segment, changes)
        if not suspect_words and segment.words and (enabled and not aligner_loaded or not enabled and carried):
            # No aligner is loaded (or none is used at all): the words mapped from the
            # existing word times when the text was edited stay, marked as mapped.
            arbitration['edited_text_alignment'] = dict(status='mapped',
                reason='aligner_not_loaded_existing_word_times_kept' if enabled
                    else 'no_aligner_selected_existing_word_times_kept',
                text_sha256=hashlib.sha256(segment.text.encode('utf8')).hexdigest(),
                word_range_ms=[round(segment.words[0].start*1000), round(segment.words[-1].end*1000)])
            mapped.append(segment.segment_id)
            continue
        key = f"edited:{segment.segment_id}"
        start = round(segment.start * 1000)
        end = round(segment.end * 1000)
        receipt = {"status": "pending", "reason": "selected_alignment_unavailable",
                   "text_sha256": hashlib.sha256(segment.text.encode("utf-8")).hexdigest(),
                   "source_pcm_range_ms": [start, end], "language": language}
        if text_changed:
            receipt["previous_text_sha256"] = hashlib.sha256(before.encode("utf-8")).hexdigest()
            receipt["trigger"] = "accepted_text_revision"
        if suspect_words:
            receipt["suspect_numeric_words"] = [{"text": word.text, "start": word.start, "end": word.end}
                                                for word in suspect_words]
        arbitration["edited_text_alignment"] = receipt
        if carried:
            kept[key] = (segment.words, arbitration.get("word_timing"), arbitration.get("acoustic_words"))
        arbitration["word_timing"] = {"basis": "unavailable", "reason": "edited_text_alignment_pending"}
        arbitration.pop("acoustic_words", None)
        segment.words = []
        pending[key] = segment
        if enabled and aligner_loaded and language and end - start >= 180 and content_exact(segment.text):
            jobs.append({"id": key, "window_start_ms": max(0, start - 100),
                         "window_end_ms": end + 100, "text": segment.text, "language": language,
                         "speaker": segment.speaker, "parent_ids": [str(segment.segment_id)],
                         "parent_pcm_range_ms": [start, end], "source_clock_verified": True,
                         "material_contiguous": True})
    if not pending:
        if mapped:
            legacy.record_run_event("edited_text_alignment", aligned=[], pending=[], mapped=mapped,
                submitted_windows=0, worker_completed=0, applied_windows=0, evidence=None,
                aligner_started=False, elapsed_seconds=round(time.perf_counter()-started, 3))
        return
    payload = {}
    if jobs:
        progress = dict(work_id="edited-text-alignment", label="改稿后词级对齐",
                        phase="edited_text_alignment", total=len(jobs))
        legacy.record_run_event("pipeline_work_progress", **progress, state="running", done=0)
        try:
            payload = run_qwen_aligner_worker(audio, jobs)
        except CancelledError:
            legacy.record_run_event("pipeline_work_progress", **progress, state="cancelled", done=0)
            raise
        except Exception as exc:
            legacy.record_run_event("edited_text_alignment_failed", reason=type(exc).__name__, jobs=len(jobs))

    batches = {}
    for token in aligner_tokens(payload):
        batches.setdefault(token["alignment_job"], []).append(token)
    evidence = save_aligner_payload(evidence_dir, "edited_segments", language, payload) if payload else None
    jobs_by_id = {job["id"]: job for job in jobs}
    results = {str(row.get("id")): row for row in payload.get("results") or ()}
    aligned = []
    for key, segment in pending.items():
        tokens = batches.get(key, [])
        receipt = segment.caption_arbitration["edited_text_alignment"]
        job = jobs_by_id.get(key)
        worker_row = results.get(key, {})
        if job is not None:
            receipt.update(submitted_pcm_range_ms=[job["window_start_ms"], job["window_end_ms"]],
                           worker_status=worker_row.get("status"), evidence=evidence,
                           returned_token_count=len(tokens))
            receipt["reason"] = _validate_tokens(segment, segments, tokens, job, worker_row, content_exact)
        if receipt["reason"] is None:
            low, high = segment.start, segment.end
            segment.start, segment.end = min(low, tokens[0]["start"]), max(high, tokens[-1]["end"])
            if segment.final_start == low:
                segment.final_start = segment.start
            if segment.final_end == high:
                segment.final_end = segment.end
            segment.words = [WordUnit(row["start"], row["end"], row["text"], row.get("confidence", 0.0)) for row in tokens]
            measured = [{"id": f"{key}:{index}", "text": row["text"],
                         "start_ms": round(row["start"] * 1000), "end_ms": round(row["end"] * 1000),
                         "model": row.get("model"), "language": language, "speaker": segment.speaker,
                         "confidence": row.get("confidence"), "start_basis": "model", "end_basis": "model"}
                        for index, row in enumerate(tokens)]
            arbitration = segment.caption_arbitration
            arbitration["word_timing"] = {"basis": "aligner_words", "measured_words": measured}
            arbitration["acoustic_words"] = measured
            receipt.update(status="aligned", reason="complete_model_word_boundaries",
                           model=tokens[0].get("model"),
                           measured_range_ms=[measured[0]["start_ms"], measured[-1]["end_ms"]],
                           parent_after_ms=[round(segment.start * 1000), round(segment.end * 1000)])
            aligned.append(segment.segment_id)
            continue

        if key in kept:
            # The aligner gave nothing usable. The line keeps the times it had before,
            # instead of being spread evenly over its speech and its silences.
            arbitration = segment.caption_arbitration
            for name, value in zip(("word_timing", "acoustic_words"), kept[key][1:]):
                if value is None:
                    arbitration.pop(name, None)
                else:
                    arbitration[name] = value
            segment.words = kept[key][0]
            receipt["existing_word_times_kept"] = True
        legacy.add_review_item(segment.start, "词级时间待对齐",
            "保留当前文字和段级时间，词级起止等待本地对齐。", segment.text,
            severity="review", segment_id=segment.segment_id, alignment_receipt=receipt)
    legacy.record_run_event("edited_text_alignment", aligned=aligned,
        pending=[segment.segment_id for segment in pending.values() if segment.segment_id not in aligned],
        submitted_windows=len(jobs),
        worker_completed=sum(row.get("status") == "aligned" for row in results.values()),
        applied_windows=len(aligned), evidence=evidence, mapped=mapped, aligner_started=bool(jobs),
        elapsed_seconds=round(time.perf_counter()-started, 3))
    if jobs:
        legacy.record_run_event("pipeline_work_progress", **progress,
            state="completed" if payload else "failed", done=len(jobs), applied=len(aligned),
            review_required=len(aligned) < len(pending),
            elapsed_seconds=round(time.perf_counter()-started, 3))
