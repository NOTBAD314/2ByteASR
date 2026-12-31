"""Reconcile one AI delivery, including its pending and protected lines. No external IO."""
from copy import deepcopy
from types import SimpleNamespace
import json

import pytest

from tests.test_ai_translation_handoff import Service, project
from twobyteasr.glossary import knowledge_base, official_dictionary
from twobyteasr.recognition import processing_recovery as recovery
from twobyteasr.recognition.recognition_outcome import normalize_recognition_outcome
from twobyteasr.recognition.run_context import RuntimeContext
from twobyteasr.recognition.service import CancellationToken
from twobyteasr.recognition.translation_overlap import binding
from twobyteasr.subtitle_rules import recognition_translation as rt
from twobyteasr.subtitle_rules import subtitle_translation as tr
from twobyteasr.subtitle_rules import translation_diagnostics, translation_styles


class Log:
    path, error = "<memory>", ""

    def __call__(self, row):
        pass


@pytest.fixture
def task(monkeypatch):
    from twobyteasr.local_models import local_translation
    from twobyteasr.providers import asr_provider_snapshot

    ctx = RuntimeContext(task_language="zh", subtitle_output="bilingual", translation_script="en",
                         cancellation_token=CancellationToken(), job_id="test-ai")
    ctx.media_identity = {"fingerprint": "first"}
    cues = [SimpleNamespace(cue_id=c.id, start=c.start_ms / 1000, end=c.end_ms / 1000,
                            text=c.text, speaker="S00") for c in project().cues]
    service = Service()
    events = []
    legacy = SimpleNamespace(record_run_event=lambda key, **fields: events.append(dict(event=key, **fields)),
                             add_review_item=lambda *_a, **_k: None)
    monkeypatch.setattr(translation_diagnostics, "TranslationLog", Log)
    monkeypatch.setattr(translation_styles, "default_style", lambda target: {})
    monkeypatch.setattr(official_dictionary, "translation_recall", lambda *_: None)
    monkeypatch.setattr(knowledge_base, "background_block", lambda *_: "")
    monkeypatch.setattr(local_translation, "translation_provider", lambda *a, **kw: service)
    monkeypatch.setattr(asr_provider_snapshot, "resolve_provider_snapshot",
                        lambda *a, **kw: SimpleNamespace(execution_settings=lambda: {}))
    monkeypatch.setattr(rt, "load_cache", lambda: {})
    monkeypatch.setattr(rt, "save_cache", lambda _: None)
    monkeypatch.setattr(tr, "RECOMMENDED_BATCH_ITEMS", 1)
    return SimpleNamespace(ctx=ctx, cues=cues, service=service, events=events, legacy=legacy)


def render(task):
    return rt.translate_runtime_cues(task.cues, task.ctx, task.legacy, provider=task.service)


def resume(task, before, checkpoint=None):
    task.ctx.cancellation_token = CancellationToken()
    task.service.calls.clear()
    task.events.clear()
    task.service.reply = None
    return rt.resume_translation(task.cues, task.ctx, task.legacy, before, checkpoint or (lambda _: None))


def sent(task):
    return [row["output_ids"] for row in task.service.calls]


def test_binding_ignores_time_but_not_a_new_media_owner(task):
    original = binding(task.cues, task.ctx)
    task.cues[0].end += .2
    assert binding(task.cues, task.ctx) == original
    task.ctx.media_identity["fingerprint"] = "second"
    assert binding(task.cues, task.ctx) != original
    task.ctx.media_identity["fingerprint"] = "first"
    task.ctx.media_index += 1
    assert binding(task.cues, task.ctx) != original
    task.ctx.translation_ready = {"binding": original, "metadata": {}}
    task.ctx.reset_for_media()
    assert task.ctx.translation_ready is None


@pytest.mark.parametrize("stop", ["before", "after", "inflight"])
def test_dispatch_evidence_controls_resume(task, stop):
    if stop == "before":
        task.ctx.cancellation_token.cancel()
    if stop == "after":
        initial_token = task.ctx.cancellation_token

        def progress(event, **fields):
            if event == "subtitle_translation_progress" and fields["done"] == 1:
                initial_token.cancel()
        task.legacy.record_run_event = progress
    if stop == "inflight":
        def cancel_during_call(*args):
            task.ctx.cancellation_token.cancel()
            raise TimeoutError()
        task.service.reply = cancel_during_call

    old = render(task)
    assert sent(task) == ([] if stop == "before" else [["a"]])
    assert not rt.metadata_complete(old, task.cues, task.ctx)
    saved = []
    restored = resume(task, json.loads(json.dumps(old)), lambda state: saved.append(deepcopy(state)))
    expected = [["a"], ["b"], ["c"]] if stop == "before" else [["b"], ["c"]]
    assert sent(task) == expected
    assert len(saved) == len(expected)
    for snapshot, (key,) in zip(saved, expected):
        assert snapshot["translation_records"]["records"][key]["error"] == rt.UNCONFIRMED
    assert rt.metadata_complete(restored, task.cues, task.ctx) == (stop != "inflight")
    if stop == "after":
        assert restored["translations"]["a"] == old["translations"]["a"]
    third = resume(task, restored)
    assert not sent(task) and third["translations"] == restored["translations"]


def test_a_failed_intent_cannot_authorize_later_calls_or_consume_unsent_rows(task):
    task.ctx.cancellation_token.cancel()
    old = render(task)

    def refuse(_):
        raise OSError(28, "synthetic disk full")

    failed = resume(task, old, refuse)
    assert not sent(task)
    assert {row["error"] for row in failed["translation_records"]["records"].values()} == {rt.UNSENT}
    good = resume(task, failed)
    assert sent(task) == [["a"], ["b"], ["c"]]
    assert rt.metadata_complete(good, task.cues, task.ctx)


@pytest.mark.parametrize("value", ["My own draft.", ""])
def test_incomplete_legacy_delivery_preserves_manual_and_stops_unknown(task, value):
    old = render(task)
    records = old["translation_records"]["records"]
    records["a"].update(origin="manual", text=value, cleared=not value)
    if value:
        old["translations"]["a"] = value
    else:
        old["translations"].pop("a")
    del records["b"], old["translations"]["b"]
    original = deepcopy(old)
    assert not rt.metadata_complete(old, task.cues, task.ctx)
    restored = resume(task, old)
    assert not sent(task) and old == original
    assert restored["translation_records"]["records"]["a"] == records["a"]
    assert restored["translations"].get("a", "") == value
    assert restored["translation_records"]["records"]["b"]["error"].startswith("provider_error:charge_unknown:")
    assert not any(x["event"] == "translation_ready_reused" for x in task.events)
    p = project()
    p.generation_metadata.update(restored)
    units = [u for u in recovery.recover_units(p, {}) if u["stage"] == "translation"]
    assert len(units) == 1 and units[0]["cue_ids"] == ["b"]
    assert units[0]["status"] == "blocked" and not units[0]["retryable"]


def test_recognition_with_no_translation_requested_or_same_language_needs_no_service(task):
    for output, target in [("original", "en"), ("bilingual", "zh-Hans")]:
        task.ctx.subtitle_output, task.ctx.translation_script = output, target
        assert rt.metadata_complete({}, task.cues, task.ctx)
        assert resume(task, None) == {} and not sent(task)


def report(status, *, mode="bilingual"):
    return dict(status=status, result=dict(cue_count=3), settings=dict(subtitle_output=mode),
                events=[dict(event="subtitle_translation", translated=2, failed=1, requested_output=mode)],
                review_items=[dict(category="翻译未全部完成", severity="warning", detail="一条待查")])


@pytest.mark.parametrize("raw,expected", [
    ("success", "partial"), ("degraded_success", "partial"), ("cancelled", "cancelled"),
    ("interrupted", "interrupted"), ("failed", "failed"),
])
def test_a_translation_gap_never_masks_the_real_terminal_state(raw, expected):
    payload = report(raw)
    original = deepcopy(payload)
    outcome = normalize_recognition_outcome(payload)
    assert outcome.core_status == expected
    if expected == "partial":
        assert outcome.result_usable
    assert payload == original


def test_live_completion_can_clear_the_warning_only_after_a_real_edit(task):
    p = project()
    metadata = render(task)
    line = metadata["translation_records"]["records"]["b"]
    line.update(status=tr.FAILED, text="", error=rt.UNCONFIRMED)
    metadata["translations"].pop("b")
    p.generation_metadata.update(metadata)
    payload = report("degraded_success")
    evidence = {"display_payload": payload}
    recovery.refresh_completion_evidence(p, evidence)
    assert evidence["outcome"].core_status == "partial"
    assert evidence["stage_recovery"]["retryable_tasks"] == 0
    tr.set_manual(p, "b", "A deliberate correction.", target="en")
    recovery.refresh_completion_evidence(p, evidence)
    assert evidence["outcome"].core_status == "completed"
    assert evidence["stage_recovery"]["failed_tasks"] == 0
    assert payload == report("degraded_success")


def test_unrelated_warnings_and_disabled_translation_do_not_create_missing_lines():
    payload = report("degraded_success", mode="original")
    assert normalize_recognition_outcome(payload).core_status == "completed"
    payload["events"] = []
    payload["settings"]["subtitle_output"] = "bilingual"
    payload["review_items"][0]["category"] = "阅读较快"
    assert normalize_recognition_outcome(payload).core_status == "completed"


class Artifacts:
    """The journal's value and dependency contract, entirely in memory."""
    def __init__(self):
        self.data = {}
        self.record = {"task": {"artifacts": self.data}}

    def publish(self, name, data, dependency):
        self.data[name] = (deepcopy(data), deepcopy(dependency))

    def load_artifact(self, name, dependency):
        data, expected = self.data[name]
        return deepcopy(data) if expected == dependency else None


@pytest.mark.parametrize("variant", ["same", "different_media", "different_slot", "different_job"])
def test_only_a_matching_task_can_resolve_an_incomplete_delivery_from_memory(task, variant):
    task.ctx.task_journal = Artifacts()
    done = render(task)
    assert len(done["translations"]) == 3
    assert task.ctx.task_journal.data
    if variant == "different_media":
        task.ctx.media_identity["fingerprint"] = "other"
    elif variant == "different_slot":
        task.ctx.media_index += 1
    elif variant == "different_job":
        task.ctx.job_id = "other"
    restored = resume(task, None)
    assert not sent(task)
    if variant == "same":
        assert restored["translations"] == done["translations"]
    else:
        assert not restored["translations"]
        assert {r["error"] for r in restored["translation_records"]["records"].values()} == {rt.UNCONFIRMED}


def test_unavailable_provider_cannot_erase_a_healthy_sibling_or_a_manual_draft(task, monkeypatch):
    from twobyteasr.local_models import local_translation

    saved = render(task)
    records = saved["translation_records"]["records"]
    records["a"].update(text="Handwritten.", origin="manual")
    saved["translations"]["a"] = "Handwritten."
    del records["b"], saved["translations"]["b"]

    def unavailable(*args, **kwargs):
        raise RuntimeError("synthetic missing profile")

    monkeypatch.setattr(local_translation, "translation_provider", unavailable)
    result = resume(task, saved)
    assert not sent(task)
    assert result["translations"] == saved["translations"]
    assert result["translation_records"]["records"]["a"] == records["a"]
    assert result["translation_records"]["records"]["c"] == records["c"]
    assert result["translation_records"]["records"]["b"]["error"] == rt.UNCONFIRMED


@pytest.mark.parametrize("change", ["edit", "legacy", "render"])
def test_deliberate_clear_outlives_a_source_edit_or_old_render_view(task, change):
    original = render(task)
    row = original["translation_records"]["records"]["b"]
    prior = row["text"]
    row.update(text="", cleared=True, origin="manual", previous=[dict(text=prior, origin="ai")])
    if change != "render":
        original["translations"].pop("b")
    if change == "legacy":
        row.pop("source_sha")
    if change == "edit":
        task.cues[1].text = "我们现在出发吧"
    before = deepcopy(row)
    restored = resume(task, original)
    assert not sent(task) and "b" not in restored["translations"]
    assert restored["translation_records"]["records"]["b"] == before
    assert tr.status_of(before, task.cues[1].text, target="en") == tr.MANUAL
    assert rt.metadata_complete(restored, task.cues, task.ctx)
