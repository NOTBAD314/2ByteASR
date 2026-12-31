"""Replay recording 4b74866a batch 13, its tail-check trigger and a gap receipt.

The rejected thirteenth batch did not produce a valid grouping cache. Replay
the saved preview's boundaries, not a purported original provider response.
"""
import argparse
from collections import defaultdict
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import sys
from types import SimpleNamespace as NS
from unittest.mock import patch

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def run(report_file, cache):
    if not os.environ.get("TWOBYTEASR_TEST_ROOT"):
        raise RuntimeError("Set TWOBYTEASR_TEST_ROOT to a fresh test directory.")
    from replay_recording_foreground import AUDIO, JOB
    import subtitle_core as core
    from twobyteasr.recognition import asr, recording_foreground, recording_corrections
    from twobyteasr.recognition.asr_schema import flatten_segment_tokens, normalize_firered_worker_result
    from twobyteasr.recognition.run_context import RuntimeContext, activate_runtime_context
    from twobyteasr.recognition.pipeline_runtime import finalize_cues
    from twobyteasr.subtitle_rules import grouping
    from twobyteasr.subtitle_rules.language_rules import language_scope
    from twobyteasr.providers.asr_provider_snapshot import resolve_provider_snapshot, validate_grouped_text

    def cached(key):
        payload = json.loads((cache / (key + ".json")).read_bytes())
        assert payload["identity"]["sha256"] == AUDIO
        return payload["data"]

    report = json.loads(report_file.read_bytes())
    assert report["job_id"] == JOB and report["media"]["identity"]["sha256"] == AUDIO
    pcm = np.load(cache / "audio_16k.npy", mmap_mode="r", allow_pickle=False)
    assert len(pcm) == round(report["media"]["audio_seconds"] * 16000)
    events = report["events"]
    recovery, = [x for x in events if x["event"] == "speech_recovery_window"
                 and x["start_sample"] == 1664070 * 16 and x["end_sample"] == 1667800 * 16]
    assert hashlib.sha256(memoryview(pcm[recovery["start_sample"]:recovery["end_sample"]])).hexdigest() == recovery["pcm_sha256"]
    response, = recovery["returned_rows"]
    print("recovery prefix without returned words (ms)", round(response["start"] * 1000), flush=True)

    windows = {}
    for path in (cache / "firered-windows").rglob("*.json"):
        row = json.loads(path.read_bytes())["row"]
        assert row["segment_id"] not in windows
        windows[row["segment_id"]] = row
    jobs = [dict(offset=i*36, duration=min(38, len(pcm)/16000-i*36), segment_id=i+1) for i in range(117)]
    tokens = flatten_segment_tokens(normalize_firered_worker_result(
        {"results": [windows.get(i, {}) for i in range(1, 118)]}, jobs))
    native = {(round(r["start"], 3), round(r["end"], 3)): r for r in cached("primary_api")}
    rows = []
    for r in cached("firered_primary"):
        key = round(r["start"], 3), round(r["end"], 3)
        rows.append(native.get(key, dict(text=r["text"], start=r["start"], end=r["end"],
                         speaker="RECOVERY_"+str(r["segment_id"]), source=r["primary_source"])))
    payload = dict(segments=rows, references=deepcopy(rows))
    settings = report["settings"]
    coverage = next(e for e in events if e["event"] == "speech_coverage")
    ctx = RuntimeContext(requested_language="zh", task_language="zh", asr_settings_snapshot=settings)
    ctx.speech_coverage = {"overlap_fill": coverage.get("overlap_fill", {})}
    legacy = NS(FIRERED_ASR_BACKEND=settings["models"]["firered_asr_backend"],
                USE_FIRERED_BOUNDARY_REFINEMENT=settings["switches"]["enable_firered_boundary_refinement"],
                record_run_event=lambda *a, **k: None, add_review_item=lambda *a, **k: None)
    heard = []
    def no_model(audio, duration, model, **kwargs):
        assert kwargs["local_check"] and duration <= 22
        heard.append([round((audio.ctypes.data - pcm.ctypes.data) / pcm.itemsize / 16000, 3), duration])
        return {"segments": []}

    with language_scope("zh"), activate_runtime_context(ctx, legacy=core):
        recording_corrections.prepare_filetrans(payload)
        with patch.object(asr, "_transcribe_firered_worker", no_model):
            recording_foreground.audit_recording(payload, tokens, pcm, ctx, legacy, single_lane=True, cancel=lambda: None)
        print("automatic tail window (model stub)", heard, flush=True)
        assert len(heard) == 1 and heard[0][0] <= 1046.98 <= sum(heard[0])
        assert any(r["text"].endswith("这个出奇异血脉可") for r in payload["segments"])
        music = {(r["start"], r["end"]) for r in payload["segments"] if r.get("background_music_evidence")}
        assert (2092.82, 2094.66) in music

        packed = core.deserialize_segments(cached("pause_marks"))
        assert [r.segment_id for r in packed] == list(range(1, 1044))
        for row in packed:
            if (row.start, row.end) in music:
                row.caption_arbitration["background_music_evidence"] = True
        batch = packed[480:520]
        source = "".join(s.text for s in batch)
        retry = [e for e in events if e["event"] == "grouping_quality_retry" and e["batch_index"] == 13]
        assert retry and {e["source_text_sha256"] for e in retry} == {hashlib.sha256(source.encode()).hexdigest()}
        preview, = [e["rows"] for e in events if e["event"] == "cloud_batch_preview"
                    and e["stage"] == "grouped" and e["batch_index"] == 13]
        assert core.content_exact(source) == core.content_exact("".join(r["text"] for r in preview))
        cuts = np.cumsum([core.display_length(r["text"]) for r in preview]).tolist()
        calls = []
        def replay(messages, **kwargs):
            body = json.loads(messages[1]["content"])
            calls.append(body)
            if "windows" in body:
                # No invented successful answer on a correction attempt.
                return json.dumps({"windows": [dict(id=w["id"], boundaries=w.get("boundaries", []))
                                               for w in body["windows"]]})
            start = body["segments"][0]["global_content_start"]
            stop = start + body["total_length"]
            return json.dumps({"boundaries": [k-start for k in cuts if start < k < stop] + [stop-start]})
        snapshot = resolve_provider_snapshot({"models": {"ai_service": "custom", "provider_profiles": {
            "custom": {"base_url": "http://127.0.0.1:1/v1", "model": "offline-fixture"}}}})
        with patch.object(grouping, "provider_for_stage", lambda *a, **k: NS(complete=replay)), \
                patch.object(grouping, "GROUPING_API_RETRIES", 1):
            result = grouping.group_subtitles(batch, firered_tokens=tokens, use_ai=True,
                                               provider_snapshot=snapshot, max_workers=1)
        bodies = [q for q in calls if "windows" not in q]
        assert bodies and "".join(b["source_text"] for b in bodies) == source
        assert [s["id"] for b in bodies for s in b["segments"]] == list(range(481, 521))
        print("batch13 projected preview", len(preview), "body calls", len(bodies),
              "retry windows calls", len(calls)-len(bodies), "status", result.result_status,
              "pending", result.pending_ranges, flush=True)
        assert validate_grouped_text(batch, result)
        final = finalize_cues(result, batch, tokens, [], len(pcm)/16000, 60, core)
        assert validate_grouped_text(batch, final)
        restored = defaultdict(str)
        focus = {}
        for cue in final:
            for span in cue.source_spans:
                key = span["source_id"]
                restored[key] += span["raw_text"]
                if key in (514, 515):
                    focus[key] = [round(cue.start*1000), round(cue.end*1000)]
        assert all(core.content_exact(restored[s.segment_id]) == core.content_exact(s.text) for s in batch)
        print("source count", len(restored), "display intervals ms", focus, flush=True)
        assert 514 in focus and 515 in focus and focus[514][1] <= focus[515][0]
        assert all(abs(a-b) < 18 for key, reference in [(514, (2090390, 2092470)), (515, (2092820, 2094660))]
                   for a, b in zip(focus[key], reference))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    parser.add_argument("cache", type=Path)
    args = parser.parse_args()
    run(args.report, args.cache)
