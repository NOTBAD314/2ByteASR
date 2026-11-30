"""Stage-nine regressions and conservative recovery of source evidence."""
import json

import pytest
import requests

import subtitle_core
from twobyteasr.providers.asr_provider_snapshot import GroupedBatchResult
from twobyteasr.recognition.source_duplicates import remove_exact_source_copies
from twobyteasr.recognition.transcript_data import SpeechSegment, SubtitleCue
from twobyteasr.subtitle_rules.grouping import _reconcile_grouping_playback
from twobyteasr.subtitle_rules.grouping_contract import attach_grouping_spans, validate_grouping_result
from twobyteasr.subtitle_rules.japanese_grouping import build_candidates, cues_for, finalize_batch
from twobyteasr.subtitle_rules.language_rules import language_scope
from twobyteasr.subtitle_rules.text_rules import content_exact, display_length


def segment(key, start, end, text, speaker="S1", **kwargs):
    return SpeechSegment(key, start, end, text, .8, [], speaker, **kwargs)


def cue(start, end, text, speaker="S1"):
    return SubtitleCue(0, start, end, text, False, speaker)


def test_day1_fullwidth_and_prefix_reconstruction():
    # Row 276 is the first source in Day1 batch 36. The punctuation,
    # combining sequence and emoji row below are separate synthetic cases.
    rows = [segment(276, 821.12, 821.68, "おｋ", "R001_S04"),
            segment(277, 828.00, 830.08, "「ｶﾞ！１２Aはカ\u3099ーッャ👩‍💻é e\u0301İ」", "R001_S01")]
    raw = "".join(row.text for row in rows)
    with language_scope("ja"):
        assert content_exact(rows[0].text) == "おｋ"
        assert display_length(rows[0].text) == 2
        bounds = [2, display_length(raw)]
        result = cues_for(rows, bounds)
        attach_grouping_spans(rows, result)
        assert [c.text for c in result] == [r.text for r in rows]
        assert "".join(span["raw_text"] for c in result for span in c.source_spans) == raw
        marks = build_candidates(raw, mandatory=(3,), segment_offsets=(2,))
        assert 3 not in marks.candidates  # between half-width ｶ and voiced mark ﾞ


def test_dedup_keeps_identity_and_distinct_content():
    rows = [segment(1006, 4234.81, 4235.7, "いやこの", timing_locked=True),
            segment(1007, 4234.81, 4235.7, "いやこの", timing_locked=True),
            segment(1008, 4235.7, 4236.1, "いやこの"),
            segment(1009, 4234.81, 4235.7, "いやこの", "S2"),
            segment(1010, 4234.81, 4235.7, "いやこれ"),
            segment(1011, 4300, 4301, "いやこの")]
    events = []
    def record(event, **data):
        events.append((event, data))
    result = remove_exact_source_copies(rows, record=record, stage="test")
    assert [row.segment_id for row in result] == [1006, 1008, 1009, 1010, 1011]
    assert [row.segment_id for row in rows] == list(range(1006, 1012))
    assert remove_exact_source_copies(result, record=record, stage="test") is result
    assert events[0][1]["examples"][0]["removed_id"] == 1007


@pytest.mark.parametrize("language,first,second,other", [
    ("zh", "甲", "乙", "保留这一段"),
    ("en", "one ", "two", "Keep this line"),
    ("ja", "おｋ", "行きます", "ここは残す"),
])
def test_reconcile_preserves_other_batches_when_playback_inverts(language, first, second, other):
    rows = [segment(1, 1, 4, first + second), segment(2, 1.2, 4, first + second)]
    other_rows = [segment(3, 5, 6, other)]
    value = GroupedBatchResult([cue(1, 2, first), cue(2, 4, second),
                                cue(1.2, 2, first), cue(2, 4, second)], origin="ai", validated=True)
    untouched = GroupedBatchResult([cue(5, 6, other)], origin="ai", validated=True)
    with language_scope(language):
        assert validate_grouping_result(rows, value)
        with pytest.raises(ValueError, match="来源正文"):
            validate_grouping_result(rows, sorted(value, key=lambda item: item.start))
        results = {2: untouched, 1: value}
        _reconcile_grouping_playback(results, [(1, rows), (2, other_rows)])
        merged = sorted([*results[1], *results[2]], key=lambda item: item.start)
        assert validate_grouping_result([*rows, *other_rows], merged)
        assert results[2] is untouched and results[2].validated
        assert results[1].result_status == "unresolved"
        assert results[1][0].grouping_boundary_receipt["category"] == "playback_order_conflict"


def test_tiny_japanese_source_stays_pending_without_another_request():
    row = segment(1, 5, 5.002, "おｋ")
    with language_scope("ja"):
        candidates = build_candidates(row.text)
        cues, receipt = finalize_batch([row], [2], candidates, complete=lambda _: pytest.fail("unexpected retry"))
    assert cues[0].text == row.text
    assert (cues[0].start, cues[0].end) == (row.start, row.end)
    assert cues[0].grouping_origin == "unresolved"
    assert receipt["remaining_issues"][0]["kind"] == "duration_below_readable_range"


def test_tls_trust_fallback_keeps_validation_and_certificate_failures_are_terminal(monkeypatch):
    from twobyteasr.providers import asr_http_transport, network_policy
    from twobyteasr.providers.provider_input_budget import retry_delay

    monkeypatch.setattr(network_policy, "ca_bundle", lambda: ("package.pem", "certifi"))
    monkeypatch.setattr(network_policy, "system_trust_bundle", lambda: "trusted-windows.pem")
    payload = {"choices": [{"message": {"content": "{\"ok\":true}"}, "finish_reason": "stop"}]}
    calls = []

    class Response:
        status_code = 200
        headers = {}

        def iter_content(self, chunk_size):
            yield json.dumps(payload).encode()

        def close(self):
            pass

    def post(_url, **kwargs):
        calls.append(kwargs["verify"])
        if kwargs["verify"] != "trusted-windows.pem":
            raise requests.exceptions.SSLError("certificate verify failed")
        return Response()

    monkeypatch.setattr(requests, "post", post)
    complete = asr_http_transport.complete
    assert complete([], model="test", api_key="key", url="https://test.invalid/", max_tokens=16) == '{"ok":true}'
    assert calls == ["package.pem", "trusted-windows.pem"]
    assert retry_delay(requests.exceptions.SSLError("certificate verify failed"), 1) is None


def test_qwen_recovery_requires_complete_decodes_and_unique_overlap():
    from twobyteasr.recognition.qwen_generation import (
        generation_incomplete, generation_measure, initial_token_budget, join_overlap,
    )

    assert initial_token_budget(25, "Japanese", 160) > initial_token_budget(25, "English", 160)
    loop = generation_measure([1, 2] * 8 + [99], eos_ids=99, limit=60, input_tokens=20)
    assert loop["eos_observed"] and generation_incomplete(loop)
    assert join_overlap("次は東京駅です", "東京駅ですから降ります", "Japanese") == "次は東京駅ですから降ります"
    assert join_overlap("次は東京です", "すぐ発車します", "Japanese") is None
    assert join_overlap("we came to the station", "the station is closed", "English") == "we came to the station is closed"


def test_pending_ranges_reopen_by_verified_source_spans(tmp_path):
    from pathlib import Path
    import subprocess
    import sys

    from twobyteasr.projects.studio_project import (
        StudioCue, StudioMedia, SubtitleProject, load_project, save_project,
    )
    from twobyteasr.subtitle_rules.segmentation_review import history_rows
    from twobyteasr.subtitle_rules.sentence_refine_history import import_grouping_history

    project = SubtitleProject(media=StudioMedia(path="input.wav", duration_ms=3000),
        cues=[StudioCue("good", 0, 1000, "正しい"), StudioCue("recover", 1200, 2500, "おｋ")],
        generation_metadata={
            "job_id": "fixture", "media_identity": {"fingerprint": "stable"},
            "grouping_pending": [{"batch_id": 36, "source_segment_ids": [1, 2], "reason": "tls_error"}],
            "segmentation_source_spans": {"cues": {
                "good": {"origin": "ai_accepted", "parts": [{"source_id": 1, "raw_text": "正しい"}]},
                "recover": {"origin": "source_retained_after_local_rejection",
                            "parts": [{"source_id": 2, "raw_text": "おｋ"}]},
            }},
        })
    import_grouping_history(project)
    target = save_project(project, tmp_path / "partial.2byteproj")
    subprocess.run([sys.executable, "-X", "utf8", "-c",
        "from twobyteasr.projects.studio_project import load_project; import sys; load_project(sys.argv[1])",
        str(target)], cwd=Path(__file__).resolve().parents[1], check=True, timeout=25)
    project = load_project(target)
    import_grouping_history(project)
    windows = list(history_rows(project))
    assert len(windows) == 1
    _, recovered, status = windows[0]
    assert status == "actionable" and [cue.id for cue in recovered] == ["recover"]


def test_failed_atomic_checkpoint_preserves_last_verified_value(tmp_path, monkeypatch):
    import os
    from pathlib import Path

    from twobyteasr.recognition.grouping_checkpoint import load, save
    from twobyteasr.recognition.run_context import RuntimeContext
    from twobyteasr.recognition.service import RunOptions
    from twobyteasr.recognition.task_journal import TaskJournal

    journal = TaskJournal("long-japanese", tmp_path).create([], RunOptions())
    context = RuntimeContext(job_id=journal.job_id, task_language="ja", resume=True,
        task_journal=journal, media_identity={"fingerprint": "same_audio"}, subtitle_output="bilingual")
    rows = [segment(1, 0, 2, "おｋ")]
    options = dict(seconds=3, fps=30, stage=9, use_ai=True, cache_context={"identity": context.media_identity})
    save(context, subtitle_core, rows, [], [], **options)
    committed = load(context)
    replace = os.replace

    def fail_replace(source, target, *args, **kwargs):
        if "artifacts" in Path(target).parts:
            raise OSError("simulated interruption before publication")
        return replace(source, target, *args, **kwargs)

    monkeypatch.setattr(os, "replace", fail_replace)
    rows[0].text = "別の草稿"
    with pytest.raises(OSError, match="simulated interruption"):
        save(context, subtitle_core, rows, [], [], **options)
    assert load(context) == committed


def test_removing_source_copy_only_reissues_changed_batch(tmp_path, monkeypatch):
    from twobyteasr.providers.asr_provider_snapshot import resolve_provider_snapshot
    from twobyteasr.recognition.run_context import RuntimeContext, activate_runtime_context
    from twobyteasr.subtitle_rules import grouping, grouping_request

    raw = [segment(1, 0, 1, "最初"), segment(2, 1.3, 2, "この話"),
           segment(3, 1.3, 2, "この話"), segment(4, 2.2, 3, "次の話"),
           segment(5, 3.1, 4, "終わり"), segment(6, 4.2, 5, "またね")]
    calls = []

    def api(rows, **kwargs):
        calls.append([row.segment_id for row in rows])
        return GroupedBatchResult([cue(row.start, row.end, row.text, row.speaker) for row in rows],
            origin="ai", validated=True, data_validated=True, result_status="ai_accepted")

    monkeypatch.setattr(grouping, "call_grouping_api", api)
    monkeypatch.setattr(grouping, "_clear_short_utterance", lambda *_: False)
    monkeypatch.setattr(grouping, "PARALLEL_CLOUD_BATCHES", False)
    monkeypatch.setattr(grouping_request, "grouping_batch_limits", lambda *_a, **_k: (2, 900, "original"))
    snapshot = resolve_provider_snapshot(subtitle_core.RUNTIME_SETTINGS)
    cache = {"identity": {"fingerprint": "same-audio"}, "cache_dir": str(tmp_path)}
    context = RuntimeContext(task_language="ja", requested_language="ja", provider_snapshot=snapshot)
    with activate_runtime_context(context, legacy=subtitle_core):
        grouping.group_subtitles(raw, cache_context=cache, provider_snapshot=snapshot)
        assert calls == [[1, 2], [3, 4], [5, 6]]
        calls.clear()
        adopted = remove_exact_source_copies(raw, record=lambda *a, **k: None, stage="test")
        result = grouping.group_subtitles(adopted, packing_segments=raw,
            cache_context=cache, provider_snapshot=snapshot)
        assert calls == [[4]]
        assert validate_grouping_result(adopted, result)
