"""Conservative edits to a fresh recording draft. Never edit a provider cache or a saved cue."""
from __future__ import annotations

import re
from .speech_coverage import _content, recovery_speaker

_RANGE = re.compile(r"(?<=[零〇一二两三四五六七八九十百千万亿\d])\s*[~～—]\s*(?=[零〇一二两三四五六七八九十百千万亿\d])")
# These can stand alone, trail off, or attach to either side of a pause.
_PARTICLES = frozenset("啊呀啦吧吗嘛呢哦哎嗯呃诶唉哈喔哪咦哇嘞噢哟嘿哼耶欸呐唄呗嗎喲誒囉咯哩嚕噜嗷吖唔喂"
                       "了的着过就把它他她你我还再又也和是有在到不没给那这零〇一二两三四五六七八九十百千万亿对错好行中能要去来给上下来在是没得个次只块张位克岁天年秒分米元人")


def _native(row):
    return (row.get("source") == "api-primary" and row.get("native_timing_owner")
            and str(row.get("timestamp_source", "")).startswith(("qwen31_native", "qwen3_filetrans_native", "qwen4_native"))
            and not row.get("recovered_speaker") and not recovery_speaker(row.get("speaker")))


def _restore_range(row, source):
    from .transcript_fidelity import clean_transcript, word_tokens
    raw = source.get("raw_sentence_text") or ""
    if not _RANGE.search(raw):
        return row
    current = row["text"]
    fixed = clean_transcript(raw)
    if fixed == current or clean_transcript(_RANGE.sub(lambda m: re.sub(r"[~～—]", "", m[0]), raw)) != current:
        return row
    words = source.get("valid_word_times") or ()
    if (not words or not any(re.search(r"[~～—]", w.get("text", "")) for w in words)
            or not all(row["start"]-.01 <= w["start"] < w["end"] <= row["end"]+.01 for w in words)):
        return row
    tokens = word_tokens(fixed, words)
    if not tokens:
        return row
    return dict(row, text=fixed, tokens=tokens,
                recording_edit=dict(kind="restore_range", before=current, after=fixed))


def prepare_filetrans(payload):
    """Read older normalized cache entries on their own clock, without a new request."""
    for name in ("segments", "references"):
        if not payload.get(name):
            continue
        rows = []
        for row in payload[name]:
            source = row.get("provider_source") or {}
            if _native(row) and source:
                if (row.get("confidence") == .78 and source.get("confidence_source") == "provider_reported"
                        and "provider_confidence_present" not in source):
                    source = dict(source, confidence_available=False, confidence_source="legacy_unverified")
                    row = dict(row, provider_source=source)
                row = _restore_range(row, source)
            rows.append(row)
        payload[name] = rows


def _supported_removal(row, following, finding, tokens):
    text = row["text"]
    suffix = finding["suffix"]
    low, high = finding["start"], finding["end"]
    if (not _native(row) or suffix in _PARTICLES or not text.endswith(suffix)
            or not re.fullmatch(r"[\u3400-\u9fff]", suffix) or text[-2] == suffix
            or finding["acoustic"]["contrast_db"] < 22 or high-low < .24
            or not following or following["start"] - high < 1.0
            or following["start"] - high > 8 or row.get("overlapping_speaker_conflict")
            or _content(following.get("text","")).startswith(suffix)):
        return False
    source = row["provider_source"]
    # Require complete native mapping and a punctuation-isolated final word.
    words = source["valid_word_times"]
    if (_content(source["raw_sentence_text"]) != _content(text)
            or _content("".join(w["text"] for w in words)) != _content(text)
            or abs(words[-2]["end"] - low) > .1
            or not re.search(r"[，,。]\s*" + re.escape(suffix) + r"[。.]?$", source["raw_sentence_text"])
            or not row.get("tokens") or _content(row["tokens"][-1]["text"]) != suffix):
        return False
    # Local absence alone is not evidence. A single validated AED window
    # must align both the preceding phrase and the next utterance across it.
    left, right = [], []
    for w in tokens:
        if w["end"] < low - 3 or w["start"] > following["start"] + 1.4:
            continue
        if w["start"] < high + .15 and w["end"] > low + .08:
            return False
        if w.get("timing_basis") != "firered_ctc_measured" or w.get("source_window_id") is None:
            continue
        if w["end"] <= low + .08:
            left.append(w)
        elif w["start"] >= high + .15:
            right.append(w)
    if len(left) < 4 or not right or abs(left[-1]["end"]-low) > .10:
        return False
    if len({t["source_window_id"] for t in left[-4:] + right[:4]}) != 1:
        return False
    prev = _content("".join(w["text"] for w in left[-4:]))
    after = _content("".join(w["text"] for w in right[:4]))
    next_text = _content(following["text"])
    return (len(prev) >= 4 and _content(text[:-1]).endswith(prev)
            and len(next_text) >= 2 and (after.startswith(next_text[:2])
                or after[:1] in {"啊", "嗯", "哦", "哎"} and after[1:].startswith(next_text[:2]))
            and abs(right[0]["start"] - following["start"]) <= .45)


def correct_tails(payload, findings, independent, conflicts, *, extra=(), protected=()):
    """Apply a unique correction to both working views, keeping the raw evidence intact."""
    rows = sorted(payload["segments"], key=lambda r: r["start"])
    tokens = sorted((w for w in independent if w.get("start") is not None and w.get("end") is not None),
                    key=lambda w: w["start"])
    changes = {}
    for f in findings:
        if f["kind"] != "unsupported_tail":
            continue
        candidates = [(i, r) for i, r in enumerate(rows) if r["text"] == f["text"]
                      and abs(r["end"]-f["end"]) <= .02]
        if len(candidates) != 1:
            continue
        i, row = candidates[0]
        if (i+1 == len(rows) or any(r["start"] < row["end"] and r["end"] > row["start"] for r in conflicts)
                or any(term and _content(row["text"]).endswith(term) for term in protected)
                or any(r is not row and r["start"] < row["end"] and r["end"] > row["start"] for r in rows)):
            continue
        if not _supported_removal(row, rows[i+1], f, tokens):
            if not extra or not _supported_removal(row, rows[i+1], f, extra):
                continue
            # A shorter recheck cannot overrule local words from the main grid.
            if any(w["start"] < f["end"]+.15 and w["end"] > f["start"]+.08 for w in tokens):
                continue
            f["verified_by"] = "local_recheck"
        else:
            f["verified_by"] = "independent_grid"
        key = (row["start"], row["end"], row["text"])
        changes[key] = f
    if not changes:
        return
    replacement = {}
    applied = []
    for name in ("segments", "references"):
        if not payload.get(name):
            continue
        updated = []
        for row in payload[name]:
            f = changes.get((row["start"], row["end"], row["text"]))
            if f and _native(row) and row.get("tokens") and _content(row["tokens"][-1]["text"]) == f["suffix"]:
                applied.append(f)
                edit = dict(kind="remove_verified_tail", before=row["text"], after=f["alternative"],
                            start=f["start"], end=f["end"], acoustic=f["acoustic"])
                row = dict(row, text=f["alternative"], tokens=row["tokens"][:-1], end=f["start"],
                           recording_edit=dict(edit, verified_by=f["verified_by"]))
            updated.append(row)
        replacement[name] = updated
    if payload.get("references"):
        from collections import Counter
        if Counter(map(id, applied)) != Counter({id(f): 2 for f in changes.values()}):
            return
    payload.update(replacement)
    for f in applied:
        f["action"] = "remove_verified_tail"



def local_tail_check(rows, findings, independent, pcm, context, legacy, cancel, *, recognize=None,
                     preferences=None, protected=(), conflicts=()):
    """At most one 22-second AED window, only for a hole in enabled local evidence."""
    if (getattr(legacy, "FIRERED_ASR_BACKEND", "") != "local"
            or not getattr(legacy, "USE_FIRERED_BOUNDARY_REFINEMENT", False)
            or getattr(context, "_tail_window_used", False)
            or getattr(context, "shard_id", None) or getattr(context, "resume", False)
            or not findings):
        return []
    from .asr_schema import flatten_segment_tokens
    import math
    candidates = []
    ordered = sorted(rows, key=lambda r: r["start"])
    windows = {}
    wanted = {item["text"] for item in findings if item["kind"] == "unsupported_tail"}
    for a, b in zip(ordered, ordered[1:]):
        if a.get("text") in wanted and _native(a) and not a.get("overlapping_speaker_conflict"):
            windows.setdefault(a["text"], []).append((a, b))
    for item in findings:
        if (item["kind"] != "unsupported_tail" or item["suffix"] in _PARTICLES
                or item["acoustic"]["contrast_db"] < 24):
            continue
        low, high = item["start"], item["end"]
        if any(w.get("timing_basis") == "firered_ctc_measured" and
               w["end"] >= low-.25 and w["start"] <= high+.15 for w in independent):
            continue
        content = _content(item["text"])
        if (high-low < .24 or content.endswith(2*item["suffix"])
                or any(term and content.endswith(term) for term in protected)):
            continue
        if any(abs(a["end"]-high) < .02 and 1 <= b["start"]-high <= 8
               and not _content(b.get("text", "")).startswith(item["suffix"])
               and not any(c["start"] < a["end"] and c["end"] > a["start"] for c in conflicts)
               for a,b in windows.get(item["text"], ())):
            priority = preferences.priority(item) if preferences else 0
            candidates.append((priority, item["acoustic"]["contrast_db"], low))
    if not candidates:
        return []
    cancel()
    start = max(0, math.floor(max(candidates)[2])-7)
    clip = pcm[start*16000:(start+22)*16000]
    if len(clip) < 6*16000:
        return []
    context._tail_window_used = True
    if recognize is None:
        from .asr import _transcribe_firered_worker
        from ..runtime_paths import resolve_model_dir
        def recognize(samples):
            return _transcribe_firered_worker(samples, len(samples)/16000,
                str(resolve_model_dir("FireRedASR2-AED")), local_check=True)
    result = recognize(clip)
    cancel()
    tokens = [dict(word, start=word["start"]+start, end=word["end"]+start)
              for word in flatten_segment_tokens(result)
              if word.get("timing_basis") == "firered_ctc_measured"
              and 0 <= word["start"] < word["end"] <= len(clip)/16000]
    legacy.record_run_event("tail_local_verification", start=start, seconds=len(clip)/16000,
                            measured_words=len(tokens))
    return tokens
