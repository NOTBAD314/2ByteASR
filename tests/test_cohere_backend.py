"""Cohere Transcribe 2 for Japanese: 主力转写, 文字复核 and 字幕时间轴 (2026-12-08).

The token lists below are what the real models returned on this machine
(Nano and 2B, Transformers 5.27), copied from the worker's receipts.
"""

from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[1]

# 「モルドバの主な宗教は正統派キリスト教です。」 as the Nano model timed it: no token for 宗, none for 。
MOLDOVA = [["モ", 1.52, 1.76], ["ル", 1.76, 1.84], ["ド", 1.84, 2.0], ["バ", 2.0, 2.08], ["の", 2.08, 2.16],
           ["主", 2.16, 2.32], ["な", 2.32, 2.4], ["教", 2.4, 2.8], ["は", 2.8, 3.04], ["正", 3.04, 3.28],
           ["統", 3.28, 3.44], ["派", 3.44, 3.68], ["キ", 3.68, 3.76], ["リ", 3.76, 3.92], ["スト", 3.92, 4.0],
           ["教", 4.0, 4.16], ["です", 4.16, 4.4]]


def _row(text, start=10_000, end=16_720):
    return {"id": "S01@10000-16720", "text": text, "language": "Japanese", "window_start_ms": start,
            "window_end_ms": end}


def _aligned(text, chunks, **extra):
    from twobyteasr.recognition import cohere_units
    return cohere_units.align_row(_row(text), {"text": text, "chunks": chunks, "unaligned_words": [],
                                               "alignment_error": None, **extra}, window_ms=6720)


def test_tokens_become_units_and_a_character_without_a_token_offers_no_boundary():
    text = "モルドバの主な宗教は正統派キリスト教です。"
    row = _aligned(text, MOLDOVA)
    assert row["status"] == "aligned" and row["mapping"] == "cohere_tokens" and row["char_units"] is None
    units = {u["text"]: u for u in row["word_units"]}
    assert (units["モ"]["start_ms"], units["モ"]["end_ms"]) == (11_520, 11_760)   # window clock + 10 s
    assert (units["スト"]["start_ms"], units["スト"]["end_ms"]) == (13_920, 14_000)
    # 宗 has no token: it sits between its neighbours and is never a measured edge.
    assert (units["宗"]["start_basis"], units["宗"]["end_basis"]) == ("interpolated", "interpolated")
    assert units["宗"]["start_ms"] == units["宗"]["end_ms"] == 12_400
    pieces = [text[s["char_start"]:s["char_end"]] for s in row["segments"]]
    assert "な宗教" in pieces and "宗" not in pieces and "教" not in pieces[:8]
    assert all(s["start_basis"] == "model" and s["end_basis"] == "model" for s in row["segments"])
    # Segments tile every spoken character; the closing 。 is left to the caption rules, as with Qwen3.
    assert row["segments"][0]["char_start"] == 0 and row["segments"][-1]["char_end"] == len(text) - 1
    assert row["stats"]["cohere_tokens"] == 17 and row["stats"]["interpolated_units"] == 1
    assert row["stats"]["cohere_tokens_unmatched"] == 0
    # The model's own output stays in the receipt, on the window clock.
    assert row["cohere_raw"]["chunks"][0] == [1520, 1760, "モ"] and row["tokenizer_words"][-1] == "です"


def test_full_width_latin_and_split_numbers_are_one_unit_each():
    # The model returns ＯＫ as "O", "K" and 2024 as "202", "4".
    chunks = [["です", 4.16, 4.24], ["O", 4.24, 4.31], ["K", 4.31, 4.4], ["202", 4.4, 4.48], ["4", 4.48, 4.56],
              ["年", 4.56, 4.79]]
    row = _aligned("です！ＯＫ 2024年★", chunks)
    assert [(u["text"], u["start_ms"], u["end_ms"]) for u in row["word_units"]] == [
        ("です", 14_160, 14_240), ("OK", 14_240, 14_400), ("2024", 14_400, 14_560), ("年", 14_560, 14_790)]
    assert row["stats"]["cohere_tokens_unmatched"] == 0


def test_tokens_the_text_does_not_contain_are_skipped_and_empty_answers_are_not_aligned():
    from twobyteasr.recognition import cohere_units
    row = _aligned("こんにちは", [["こん", 0.5, 0.8], ["ばん", 0.8, 1.0], ["は", 1.0, 1.2]])
    assert row["status"] == "aligned" and row["stats"]["cohere_tokens_unmatched"] == 1
    assert [u["text"] for u in row["word_units"]] == ["こん", "にち", "は"]
    assert row["word_units"][1]["start_basis"] == "interpolated"
    wrong = _aligned("こんにちは", [["さ", 0.5, 0.8]])
    assert wrong["status"] == "not_aligned" and "do not match" in wrong["failure_reason"]
    # 400 characters in 10 s: the processor returns no chunk and says why.
    crowded = cohere_units.align_row(_row("あ" * 400), {"text": "", "chunks": [], "unaligned_words": [],
                                                        "alignment_error": "126 frames are too few"}, window_ms=6720)
    assert crowded["status"] == "not_aligned" and crowded["failure_reason"] == "126 frames are too few"
    assert cohere_units.align_row(_row("あ"), None, window_ms=6720)["status"] == "not_aligned"


def test_edges_of_the_window_are_not_offered_as_measured():
    row = _aligned("はい", [["は", 0.0, 0.32], ["い", 0.32, 6.72]])
    assert row["word_units"][0]["start_basis"] == "window_edge"
    assert row["word_units"][-1]["end_basis"] == "window_edge"
    assert row["word_units"][0]["end_basis"] == "model"


def test_transcription_rows_are_one_per_sentence_with_the_models_token_times():
    from twobyteasr.recognition import cohere_units
    text = "モルドバの主な宗教は正統派キリスト教です。はい！"
    chunks = MOLDOVA + [["はい", 5.2, 5.6]]
    rows = cohere_units.transcription_rows(text, chunks, start=30.0, end=36.72, source="cohere_transcribe_nano")
    assert [r["text"] for r in rows] == ["モルドバの主な宗教は正統派キリスト教です。", "はい！"]
    first, second = rows
    assert (round(first["start"], 2), round(first["end"], 2)) == (31.52, 34.4)
    assert (round(second["start"], 2), round(second["end"], 2)) == (35.2, 35.6)
    assert first["timing_precision"] == "token" and first["timestamp_source"] == "cohere_native"
    assert first["source"] == "cohere_transcribe_nano" and len(first["tokens"]) == 17
    assert first["tokens"][0] == {"text": "モ", "start": 31.52, "end": 31.76, "source": "cohere_native_token",
                                  "start_basis": "model", "end_basis": "model"}
    # No usable token time: one row over the whole window, marked as such.
    whole = cohere_units.transcription_rows("はい。", [], start=30.0, end=36.72, source="cohere_transcribe")
    assert [(r["start"], r["end"], r["timing_precision"]) for r in whole] == [(30.0, 36.72, "segment")]
    assert cohere_units.transcription_rows("  ", MOLDOVA, start=0, end=1, source="x") == []
    # A sentence with no timed token joins its neighbour instead of getting an invented time.
    joined = cohere_units.transcription_rows("えっ？はい。", [["はい", 1.0, 1.4]], start=0.0, end=3.0, source="x")
    assert [(r["text"], r["start"], r["end"]) for r in joined] == [("えっ？はい。", 1.0, 1.4)]


def test_worker_batches_stay_under_the_window_and_duration_limits():
    spec = importlib.util.spec_from_file_location("cohere_asr_worker_under_test", ROOT / "cohere_asr_worker.py")
    worker = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(worker)
    groups = worker.batches(list(range(20)), lambda _item: 29.0)
    assert [len(g) for g in groups] == [8, 8, 4] and sum(groups, []) == list(range(20))
    assert [len(g) for g in worker.batches([200.0, 100.0, 30.0], lambda seconds: seconds)] == [1, 2]
    assert worker.LANGUAGE_CODES == {"Japanese": "ja"} and set(worker.REPOSITORIES) == {
        "cohere_transcribe", "cohere_transcribe_nano"}
    assert worker._json_result({"text": "あ", "chunks": [{"text": "あ", "timestamp": (0.08, 0.16)}],
                                "unaligned_words": [{"text": "x", "index": 1}], "alignment_error": None}) == {
        "text": "あ", "chunks": [["あ", 0.08, 0.16]], "unaligned_words": [{"text": "x", "index": 1}],
        "alignment_error": None}


def test_selected_cohere_aligner_takes_japanese_jobs_only(monkeypatch):
    from twobyteasr.recognition import asr, cohere_backend
    from twobyteasr.recognition.run_context import get_runtime_context
    calls = []
    monkeypatch.setattr(cohere_backend, "run_aligner",
                        lambda audio, jobs, **kw: calls.append((kw["backend"], jobs)) or {"results": []})
    audio = np.zeros(16000, np.float32)
    job = {"id": "a", "window_start_ms": 0, "window_end_ms": 1000, "text": "はい"}
    for backend in ("cohere_aligner", "cohere_aligner_nano"):
        monkeypatch.setattr(get_runtime_context(), "asr_settings_snapshot",
                            {"models": {"firered_asr_backend": backend}}, raising=False)
        assert asr.run_qwen_aligner_worker(audio, [dict(job, language="Japanese")]) == {"results": []}
    assert [backend for backend, _jobs in calls] == ["cohere_aligner", "cohere_aligner_nano"]
    # Chinese, or a mix, stays with Qwen3: here that means the Qwen model lookup, not Cohere.
    monkeypatch.setattr(asr, "resolve_qwen_aligner_local_source", lambda: None)
    for jobs in ([dict(job, language="Chinese", text="你好")],
                 [dict(job, language="Japanese"), dict(job, id="b", language="English", text="hello")]):
        with pytest.raises(asr.AlignerUnavailableError, match="Qwen3 对齐模型未安装"):
            asr.run_qwen_aligner_worker(audio, jobs)
    # The second opinion asked of Qwen3 never comes back to Cohere.
    with pytest.raises(asr.AlignerUnavailableError, match="Qwen3 对齐模型未安装"):
        asr.run_qwen_aligner_worker(audio, [dict(job, language="Japanese")], engine="qwen3")
    assert len(calls) == 2


def test_missing_runtime_or_model_is_aligner_unavailable(monkeypatch):
    from twobyteasr.recognition import asr, cohere_backend
    from twobyteasr.recognition.run_context import get_runtime_context
    monkeypatch.setattr(get_runtime_context(), "asr_settings_snapshot",
                        {"models": {"firered_asr_backend": "cohere_aligner"}}, raising=False)
    monkeypatch.setattr(cohere_backend, "runtime_python", lambda: None)
    monkeypatch.setattr(cohere_backend, "model_dir", lambda key: None)
    with pytest.raises(asr.AlignerUnavailableError, match="Cohere Transcribe 2 未安装完整：缺少独立运行环境、模型文件"):
        asr.run_qwen_aligner_worker(np.zeros(16000, np.float32), [
            {"id": "a", "window_start_ms": 0, "window_end_ms": 1000, "text": "はい", "language": "Japanese"}])
    assert cohere_backend.ALIGNERS == {"cohere_aligner": "cohere_transcribe",
                                       "cohere_aligner_nano": "cohere_transcribe_nano"}


def test_transcribe_sends_windows_under_thirty_seconds_and_refuses_other_languages(monkeypatch):
    from twobyteasr.recognition import cohere_backend
    seen = {}

    def fake_worker(task, key, audio, jobs, on_event=None):
        seen.update(task=task, key=key, jobs=jobs)
        return {"device": "cuda", "results": [
            dict(job, status="transcribed", text="はい。", chunks=[["はい", 0.4, 0.8]]) for job in jobs[:-1]
        ] + [dict(jobs[-1], status="failed", failure_reason="RuntimeError: x")]}

    monkeypatch.setattr(cohere_backend, "_run_worker", fake_worker)
    events = []
    monkeypatch.setattr("twobyteasr.recognition.cache.record_run_event", lambda name, **kw: events.append((name, kw)))
    audio = np.zeros(16000 * 70, np.float32)
    regions = [{"start": 0.0, "end": 20.0}, {"start": 21.0, "end": 45.0}, {"start": 50.0, "end": 69.0}]
    rows = cohere_backend.transcribe("cohere_transcribe_nano", audio, regions,
                                     SimpleNamespace(requested_language="ja"))
    assert seen["task"] == "transcribe" and seen["key"] == "cohere_transcribe_nano"
    assert all(job["language"] == "Japanese" and 0 < job["window_end_ms"] - job["window_start_ms"] <= 30_000
               for job in seen["jobs"])
    assert len(rows) == len(seen["jobs"]) and rows[0]["text"] == "はい。"
    assert not rows[-1]['text'] and rows[-1]['cloud_gap']['reason'] == 'failed'
    assert (rows[-1]['start'], rows[-1]['end']) == (seen['jobs'][-1]['window_start_ms']/1000,
                                                    seen['jobs'][-1]['window_end_ms']/1000)
    assert rows[0]["start"] == seen["jobs"][0]["window_start_ms"] / 1000 + 0.4
    name, event = events[-1]
    assert name == "cohere_transcription" and event["windows_failed"] == 1 and event["token_timed"] == len(rows) - 1
    for language in ("zh", "auto", "en"):
        with pytest.raises(ValueError, match="日语"):
            cohere_backend.transcribe("cohere_transcribe", audio, regions, SimpleNamespace(requested_language=language))
    with pytest.raises(ValueError, match="未知"):
        cohere_backend.transcribe("cohere", audio, regions, SimpleNamespace(requested_language="ja"))


def test_review_is_skipped_for_other_languages_and_the_primary_goes_to_cohere(monkeypatch):
    from twobyteasr.recognition import asr, cohere_backend
    from twobyteasr.recognition.run_context import get_runtime_context
    calls = []
    monkeypatch.setattr(cohere_backend, "transcribe",
                        lambda backend, audio, regions, context: calls.append(backend) or [{"text": "はい"}])
    audio, regions = np.zeros(16000, np.float32), [{"start": 0.0, "end": 1.0}]
    context = get_runtime_context()
    monkeypatch.setattr(context, "requested_language", "zh", raising=False)
    assert asr.transcribe_qwen_reference("x.wav", regions, audio, backend_override="cohere_transcribe") == []
    monkeypatch.setattr(context, "requested_language", "ja", raising=False)
    assert asr.transcribe_qwen_reference("x.wav", regions, audio, backend_override="cohere_transcribe_nano") == [
        {"text": "はい"}]
    assert calls == ["cohere_transcribe_nano"]


def test_choices_settings_and_capabilities_know_the_new_backends():
    from twobyteasr.app import ui
    from twobyteasr.recognition import asr_capabilities, cohere_backend
    from twobyteasr.recognition.recognition_choices import HostProfile, language_timeline, unavailable_on_host
    from twobyteasr.storage.settings import DEFAULT_SETTINGS, _merge_known_settings
    for group, key in (("primary_asr_backend", "cohere_transcribe"), ("primary_asr_backend", "cohere_transcribe_nano"),
                       ("qwen_asr_backend", "cohere_transcribe"), ("qwen_asr_backend", "cohere_transcribe_nano"),
                       ("firered_asr_backend", "cohere_aligner"), ("firered_asr_backend", "cohere_aligner_nano")):
        merged, warnings = _merge_known_settings(DEFAULT_SETTINGS, {"models": {group: key}})
        assert merged["models"][group] == key and not [w for w in warnings if "backend" in w]
    assert DEFAULT_SETTINGS["models"]["primary_asr_backend"] not in cohere_backend.BACKENDS  # not a default
    for choices, keys in ((ui.PRIMARY_MODEL_CHOICES, cohere_backend.BACKENDS),
                          (ui.REVIEW_MODEL_CHOICES, cohere_backend.BACKENDS),
                          (ui.TIMELINE_MODEL_CHOICES, tuple(cohere_backend.ALIGNERS))):
        offered = {choice[1] for choice in choices}
        assert set(keys) <= offered
    timeline = {choice[1]: choice[2] for choice in ui.TIMELINE_MODEL_CHOICES}
    assert timeline["cohere_aligner"] == {"cohere_transcribe"}
    assert timeline["cohere_aligner_nano"] == {"cohere_transcribe_nano"}
    ja = language_timeline("cohere_aligner_nano", "ja", {})
    assert ja["rerouted"] is False and "Cohere" in ja["name"]
    for spoken in ("zh", "en"):
        other = language_timeline("cohere_aligner", spoken, {})
        assert other["rerouted"] is True and other["name"] == "Qwen3 对齐"
    assert language_timeline("cohere_aligner", "auto", {}) is None  # decided per task
    mac = HostProfile("darwin", "arm64", False, True, True)
    assert unavailable_on_host("timeline", "cohere_aligner", mac) == "目前只能在 Windows 上运行"
    assert unavailable_on_host("primary", "cohere_transcribe", mac) == "目前只能在 Windows 上运行"
    for key in cohere_backend.BACKENDS:
        capability = asr_capabilities.LOCAL[key]
        assert capability.languages == frozenset({"ja"}) and capability.timing == "native_token"


def test_workshop_cards_need_the_runtime_and_bind_three_roles(monkeypatch):
    from twobyteasr.local_models import model_workshop
    cards = {model.key: model for model in model_workshop.MODELS}
    for key, timeline in (("cohere_transcribe", "cohere_aligner"), ("cohere_transcribe_nano", "cohere_aligner_nano")):
        card = cards[key]
        assert dict(card.adapter_bindings) == {"primary": key, "review": key, "timeline": timeline}
        assert card.languages == ("日语",) and card.platforms == ("win32-x86_64",)
        page = SimpleNamespace(runtime_settings={"models": {}}, _installed={key}, _registry=None,
                               _active_download_dialog=lambda key: None, _active_haas_variant=lambda model: model,
                               _async_status=False, _registry_check_failed=False)
        monkeypatch.setattr(model_workshop, "_host_platform_tag", lambda: "win32-x86_64")
        monkeypatch.setattr("twobyteasr.recognition.cohere_backend.runtime_python", lambda: None)
        assert model_workshop.ModelWorkshopPage._compute_model_state(page, card, "primary") == "runtime_missing"
        monkeypatch.setattr(model_workshop, "_host_platform_tag", lambda: "darwin-arm64")
        assert model_workshop.ModelWorkshopPage._compute_model_state(page, card, "primary") == "platform_unavailable"
        japanese = {"models": {"firered_asr_backend": timeline}, "subtitle_language": {"recognition_language": "ja"}}
        chinese = dict(japanese, subtitle_language={"recognition_language": "zh"})
        assert model_workshop._spoken_timeline_state(japanese, card, "timeline", "selected") == "selected"
        assert model_workshop._spoken_timeline_state(chinese, card, "timeline", "selected") == "language_unused"


def test_lock_pins_both_models_and_the_runtime():
    lock = json.loads((ROOT / "dependencies.lock.json").read_text("utf-8"))
    for key, repository in (("cohere_transcribe", "CohereLabs/cohere-transcribe-2.0"),
                            ("cohere_transcribe_nano", "CohereLabs/cohere-transcribe-2.0-nano")):
        spec = lock["models"][key]
        assert spec["repository"] == spec["modelscope_repository"] == repository and len(spec["revision"]) == 40
        assert set(spec["required_files"]) == set(spec["sha256"]) and len(spec["required_files"]) == 10
        assert all(len(value) == 64 for value in spec["sha256"].values())
        assert spec["license"] == "Apache-2.0" and spec["runtime_environment"] == ".venv-cohere"
        assert {"model.safetensors", "alignment_tokenizer/tokenizer.json"} <= set(spec["required_files"])
    assert "cohere" in lock["environments"]
    sources = json.loads((ROOT / "scripts" / "model_download_sources.json").read_text("utf-8"))
    assert "CohereLabs/cohere-transcribe-2.0" in json.dumps(sources)
