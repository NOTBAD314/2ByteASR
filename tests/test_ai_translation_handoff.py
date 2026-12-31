"""Only synthetic captions, no configuration, network, model or file-backed journal."""
from copy import deepcopy
import json
from threading import Event

import pytest

from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
from twobyteasr.providers.ai_providers import AIProviderError, _extract_json_object, _local_caption_schema
from twobyteasr.subtitle_rules import refined_translation as refine
from twobyteasr.subtitle_rules import subtitle_translation as tr
from twobyteasr.subtitle_rules import translation_jobs as jobs


def project():
    p = SubtitleProject(media=StudioMedia(""), cues=[
        StudioCue("a", 0, 1000, "今天天气很不错"),
        StudioCue("b", 1000, 2000, "我们出发吧"),
        StudioCue("c", 2000, 3000, "到路口等我"),
    ])
    p.generation_metadata["language"] = {"code": "zh"}
    return p


class Service:
    provider_id = "custom"
    model = "qwen/qwen3.5-9b"

    def __init__(self, reply=None):
        self.calls = []
        self.reply = reply

    def structured_complete(self, messages, schema, **options):
        body = json.loads(messages[-1]["content"])
        self.calls.append(body)
        if self.reply:
            return self.reply(body, schema)
        return literal(body)


def literal(body):
    return {"items": [{"id": row["id"], "source_head": row["text"][:6], "translation": "A synthetic line."}
                      for row in body["lines"] if row["translate"]]}


def translate(p, service, ids=None, **options):
    return tr.translate(p, ids, service, target="en", knowledge=False, official_terms=False,
                        retry_wait=lambda _: True, **options)


def test_only_loopback_caption_transport_requires_the_schema():
    endpoint = dict(provider="custom", model=Service.model, base_url="http://127.0.0.1:1234/v1")
    for schema in (tr.RESPONSE_SCHEMA, refine.REFLECT_SCHEMA, refine.POLISH_SCHEMA):
        fmt = _local_caption_schema(endpoint, tr.PROVIDER_STAGE, schema)
        assert fmt == {"type": "json_schema", "json_schema": {"name": tr.PROVIDER_STAGE, "schema": schema}}
    for change in ({"base_url": "https://example.invalid/v1"}, {"protocol": "responses"}, {"model": "other"}):
        assert _local_caption_schema({**endpoint, **change}, tr.PROVIDER_STAGE, tr.RESPONSE_SCHEMA) is None
    assert _local_caption_schema(endpoint, "unrelated", tr.RESPONSE_SCHEMA) is None


@pytest.mark.parametrize("text", [
    r'{"items":[{"id":"c","\u0069d":"a","translation":"Wrong."}]}',
    r'{"items":[{"id":"c","id":"a","translation":"Wrong."},{"id":',
    r'{"other":{"id":"a","translation":"Wrong."},"items":[',
    r'{"items":[{"id":"a","translation":"One."}]}{"items":[{"id":"c","translation":"Two."}]}',
])
def test_ambiguous_replies_cannot_be_promoted_or_implicitly_resent(text):
    service = Service(lambda *_: _extract_json_object(text))
    cache = {}
    result = translate(project(), service, cache=cache)
    assert len(service.calls) == result.requests == 1
    assert not cache and not result.translations and not result.pending
    assert set(result.failed) == {"a", "b", "c"}
    assert all("charge_unknown" in reason for reason in result.failed.values())


@pytest.mark.parametrize("mode", ["talk", "array", "cut", "broken_quote"])
def test_recover_only_intact_rows_of_one_list(mode):
    def answer(body, _schema):
        rows = literal(body)["items"]
        if len(service.calls) > 1:
            return {"items": rows}
        text = json.dumps({"items": rows})
        if mode == "array":
            text = json.dumps(rows)
        if mode == "talk":
            text = "Here are the translations.\n" + text + "\nDone."
        if mode == "cut":
            text = text[:text.rindex('{"id"') + 6]
        if mode == "broken_quote":
            rows[1]["translation"] = "bad doubled mark"
            text = json.dumps({"items": rows}).replace("doubled", '"quote"')
        return _extract_json_object(text)

    service = Service(answer)
    result = translate(project(), service)
    assert list(result.translations) == ["a", "b", "c"] and not result.failed
    # A missing tail can mean the previous row includes both captions.
    expected = {"cut": [["b"], ["c"]], "broken_quote": [["b"]]}.get(mode, [])
    assert [body["output_ids"] for body in service.calls] == [["a", "b", "c"], *expected]


@pytest.mark.parametrize("reverse", [False, True])
def test_a_wrong_type_does_not_hide_a_duplicate_id(reverse):
    def duplicate(body, _schema):
        rows = literal(body)["items"]
        rows.append({"id": "b", "translation": ["wrong"]})
        return {"items": rows[::-1] if reverse else rows}

    service = Service(duplicate)
    result = translate(project(), service)
    assert set(result.translations) == {"a", "c"}
    assert result.failed == {"b": "duplicate_id"}
    assert [call["output_ids"] for call in service.calls] == [["a", "b", "c"], ["b"]]


@pytest.mark.parametrize("when", ["progress", "event", "early"])
def test_cancel_before_dispatch_is_a_true_noop(when):
    stopped, p, service = Event(), project(), Service()
    if when == "early":
        stopped.set()

    def progress(_done, _total, message):
        if when == "progress" and "等待模型" in message:
            stopped.set()

    def event(row):
        if when == "event" and row["event"] == "request":
            stopped.set()

    before = deepcopy(p.generation_metadata)
    result = translate(p, service, event=event, progress=progress, cancel_check=stopped.is_set)
    assert result.cancelled and result.requests == 0 and not service.calls
    assert result.pending == ("a", "b", "c")
    prev, after = tr.apply_translation_result(p, result)
    assert prev == after and before == p.generation_metadata


def test_unsaved_copies_never_share_an_open_document_identity():
    p = project()
    first = jobs._owner(p)
    q = deepcopy(p)
    assert first and first == jobs._owner(p) and first != jobs._owner(q)
    p._studio_disk_version = ("one.2byteproj", 1)
    q._studio_disk_version = ("one.2byteproj", 2)
    assert jobs._owner(p) == jobs._owner(q) != first
    q._studio_disk_version = ("copy.2byteproj", 2)
    assert jobs._owner(p) != jobs._owner(q)


def test_manual_intent_is_not_a_request_or_an_undo_even_in_a_same_id_copy():
    p = project()
    twin = deepcopy(p)
    tr.apply_translation_result(p, translate(p, Service()))
    tr.set_manual(p, "b", "Please keep this.", target="en")
    original = deepcopy(p.generation_metadata)
    result = translate(p, Service(), ["b"])
    assert list(result.suggestions) == ["b"]
    assert not result.translations
    tr.apply_translation_result(p, result)
    tr.accept_suggestions(p, result, [])
    tr.accept_suggestions(p, result, locked=["b"])
    assert original == p.generation_metadata
    stale = deepcopy(result)
    before = deepcopy(twin.generation_metadata)
    tr.accept_suggestions(twin, stale, ["b"])
    assert stale.discarded["b"] == "project_changed"
    assert twin.generation_metadata == before
    tr.set_manual(p, "b", "", target="en")
    cleared = deepcopy(p.generation_metadata)
    tr.accept_suggestions(p, result, ["b"])
    service = Service()
    after_clear = translate(p, service, ["b"])
    tr.apply_translation_result(p, after_clear)
    assert not service.calls and after_clear.skipped_manual == ("b",)
    assert p.generation_metadata == cleared and "b" not in cleared["translations"]
    row = tr.read_records(p)["b"]
    assert row["cleared"] and not row["text"] and row["previous"][0]["text"] == "Please keep this."


@pytest.mark.parametrize("fault", ["omit", "null", "bad", "duplicate_review", "duplicate_polish"])
def test_refinement_never_certifies_an_unreviewed_line(fault):
    def answer(body, schema):
        if schema is tr.RESPONSE_SCHEMA:
            return literal(body)
        if schema is refine.REFLECT_SCHEMA:
            rows = [{"id": key, "issues": [] if key == "c" else ["shorter"]} for key in "abc"]
            if fault == "omit":
                rows.pop(1)
            if fault in {"null", "bad"}:
                rows[1]["issues"] = None if fault == "null" else 42
            if fault == "duplicate_review":
                rows.append({"id": "b", "issues": []})
        else:
            rows = [{"id": row["id"], "translation": "Clearer."} for row in body["items"]]
            if fault == "duplicate_polish":
                rows.append({"id": "b", "translation": "This conflicts."})
        return {"items": rows}

    cache = {}
    result = translate(project(), Service(answer), mode="refined", cache=cache)
    assert set(result.refine.polished) == {"a"}
    assert result.refine.unchanged == ["c"] and set(result.refine.kept_literal) == {"b"}
    assert result.translations["b"].text == "A synthetic line."
    assert len([k for k in cache if k.startswith("refine:")]) == 2


@pytest.mark.parametrize("step", ["refine_reflect", "refine_polish"])
def test_cancel_at_refinement_delivery_retains_the_literal_only(step):
    stopped = Event()

    def answer(body, schema):
        if schema is tr.RESPONSE_SCHEMA:
            return literal(body)
        if schema is refine.REFLECT_SCHEMA:
            return {"items": [{"id": "a", "issues": ["shorter"]}]}
        return {"items": [{"id": "a", "translation": "Late."}]}

    service = Service(answer)
    result = translate(project(), service, ["a"], mode="refined", cancel_check=stopped.is_set,
                       event=lambda row: stopped.set() if row["event"] == step else None)
    assert result.cancelled and result.refine.cancelled and not result.refine.polished
    assert result.translations["a"].text == "A synthetic line."
    assert len(service.calls) == (2 if step == "refine_reflect" else 3)


@pytest.mark.parametrize("fault", ["conflict", "control"])
def test_never_clean_a_bad_id_into_a_real_one(fault):
    def answer(body, _schema):
        response = literal(body)
        if len(service.calls) == 1:
            row = response["items"][1]
            row["translation"] = "An unrelated answer."
            if fault == "conflict":
                row["cue_id"] = "a"
            else:
                row["id"] = "b\0"
        return response

    service = Service(answer)
    result = translate(project(), service)
    assert [call["output_ids"] for call in service.calls] == [["a", "b", "c"], ["b"]]
    assert result.translations["b"].text == "A synthetic line."


def test_two_translation_envelopes_are_not_a_request_to_retry():
    def answer(body, _schema):
        return dict(literal(body), results=[{"id": "a", "translation": "Unrelated."}])

    service = Service(answer)
    result = translate(project(), service)
    assert len(service.calls) == 1
    assert not result.translations and set(result.failed) == {"a", "b", "c"}


def test_same_project_object_after_save_as_cannot_receive_the_old_result():
    p = project()
    p._studio_disk_version = ("first.2byteproj", 1)
    previous = translate(p, Service())
    p._studio_disk_version = ("other.2byteproj", 1)
    original = deepcopy(p.generation_metadata)
    before, after = tr.apply_translation_result(p, previous)
    assert before == after and original == p.generation_metadata
    assert previous.discarded == dict.fromkeys("abc", "project_changed")


def test_cross_project_snapshot_is_rejected_before_any_service_or_journal_operation(monkeypatch):
    from pathlib import Path

    monkeypatch.setattr(jobs, "_live", {})
    monkeypatch.setattr(jobs.TranslationJob, "_clear_old", lambda _: None)
    p = project()
    p._studio_disk_version = ("first.2byteproj", 1)
    twin = deepcopy(p)
    twin._studio_disk_version = ("other.2byteproj", 1)
    job = jobs.TranslationJob(p.project_id, where=Path("not-used"), project=p)
    monkeypatch.setattr(job, "join_earlier", lambda *_: pytest.fail("read a foreign receipt"))
    service = Service()
    with pytest.raises(ValueError, match="翻译快照"):
        translate(tr.translation_source(twin), service, job=job)
    assert not service.calls and not job._header
    job.finish()


def test_cancellation_during_journal_intent_does_not_cross_the_provider_boundary(monkeypatch):
    from pathlib import Path

    stopped = Event()
    monkeypatch.setattr(jobs, "_live", {})
    monkeypatch.setattr(jobs, "_files", lambda *_: [])
    p = project()
    job = jobs.TranslationJob(p.project_id, where=Path("not-used"), project=p)
    kinds = []

    def write(kind, **_fields):
        if kind == "sent":
            stopped.set()
        kinds.append(kind)
        return True

    monkeypatch.setattr(job, "_line", write)
    monkeypatch.setattr(job, "sent", lambda facts: job._record_intent(facts, True))
    service = Service()
    result = translate(p, service, job=job, cancel_check=stopped.is_set)
    job.finish()
    assert not result.requests and not service.calls
    assert result.cancelled and result.pending == ("a", "b", "c")
    assert kinds == ["job", "sent", "failed"] and not job.good and not job.out


def test_a_matching_cache_entry_cannot_override_foreign_receipt_evidence(monkeypatch):
    from pathlib import Path

    p = project()
    cache = {}
    assert translate(p, Service(), cache=cache).translations
    monkeypatch.setattr(jobs, "_live", {})
    monkeypatch.setattr(jobs, "_files", lambda *_: [])
    job = jobs.TranslationJob(p.project_id, where=Path("not-used"), project=p)
    monkeypatch.setattr(job, "_line", lambda *a, **kw: True)

    def unresolved(asked, _stopped):
        job._unknown.update((cid, *pair) for cid, pair in asked.items())

    monkeypatch.setattr(job, "join_earlier", unresolved)
    service = Service()
    result = translate(p, service, cache=cache, job=job)
    job.finish()
    assert not result.translations and not service.calls and not result.cache_hits
    assert set(result.failed) == {"a", "b", "c"}
    assert all("charge_unknown" in why for why in result.failed.values())


def test_clearing_during_a_request_never_creates_a_late_suggestion():
    p = project()
    tr.apply_translation_result(p, translate(p, Service(), ["b"]))
    in_flight = translate(p, Service(), ["a", "b"])
    tr.set_manual(p, "b", "", target="en")
    blank = deepcopy(tr.read_records(p)["b"])
    tr.apply_translation_result(p, in_flight)
    assert list(in_flight.translations) == ["a"]
    assert in_flight.discarded["b"] == "translation_revision_changed"
    assert not in_flight.suggestions
    assert tr.read_records(p)["b"] == blank
    assert "b" not in p.generation_metadata["translations"]


@pytest.mark.parametrize("origin", ["studio", "studio_style_trial", "recognition_auto"])
def test_bulk_overwrite_permission_does_not_include_deliberate_blanks(origin):
    p = project()
    tr.apply_translation_result(p, translate(p, Service(), ["b"]))
    tr.set_manual(p, "b", "", target="en")
    before = deepcopy(tr.read_records(p)["b"])
    service = Service()
    result = translate(p, service, overwrite_manual=True, overwrite_legacy=True, entrypoint=origin)
    assert [call["output_ids"] for call in service.calls] == [["a", "c"]]
    assert all(line["id"] != "b" for call in service.calls for line in call["lines"])
    assert not result.suggestions and not result.failed
    tr.apply_translation_result(p, result)
    assert tr.read_records(p)["b"] == before
    assert "b" not in p.generation_metadata["translations"]


def test_explicit_single_retranslation_is_separate_from_bulk_recovery():
    p = project()
    tr.apply_translation_result(p, translate(p, Service(), ["b"]))
    tr.set_manual(p, "b", "", target="en")
    service = Service()
    result = translate(p, service, ["b"], overwrite_manual=True, entrypoint="studio_single_retranslate")
    assert [call["output_ids"] for call in service.calls] == [["b"]]
    assert list(result.translations) == ["b"] and not result.suggestions
