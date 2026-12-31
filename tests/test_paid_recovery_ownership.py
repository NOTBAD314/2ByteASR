"""Paid recovery must remain per cue, independent of selection and project copies."""
import json
from types import SimpleNamespace

import pytest

from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, load_project, save_project
from twobyteasr.studio import translation_actions as actions
from twobyteasr.subtitle_rules import subtitle_translation as tr, translation_jobs as jobs


@pytest.fixture
def env(tmp_path, monkeypatch):
    path = tmp_path / "original.2byteproj"
    folder = tmp_path / "journal"
    monkeypatch.setattr(jobs, "folder", lambda: folder)
    p = SubtitleProject(StudioMedia("", duration_ms=4000), cues=[
        StudioCue("a", 0, 1000, "Welcome home."), StudioCue("b", 1200, 2000, "Go left.")])
    p.generation_metadata["language"] = {"code": "en"}
    save_project(p, path)
    state = SimpleNamespace(path=path, folder=folder, calls=[], error=None)

    class Fake:
        provider_id = "fixture"
        model = "fixture"

        def structured_complete(self, messages, *args, **kw):
            ids = json.loads(messages[-1]["content"])["output_ids"]
            state.calls.append(ids)
            if state.error:
                raise state.error
            words = {"a": "歡迎回家", "b": "往左走"}
            return dict(items=[dict(id=k, source_head={"a":"Welcom","b":"Go lef"}[k],
                                    translation=words[k]) for k in ids])

    state.fake = Fake()
    def run(project, ids, raw=False, **options):
        job = jobs.TranslationJob(project.project_id, project=project)
        if raw:
            # The durable response is the last record before a process dies.
            job.checked = lambda *a, **kw: None
        try:
            return tr.translate(project, ids, state.fake, job=job, target="zh-Hans",
                                official_terms=False, knowledge=False, retry_wait=lambda _: True, **options)
        finally:
            job.finish()
    state.run = run
    return state


def test_timeout_is_not_a_free_retry(env):
    p = load_project(env.path)
    env.error = TimeoutError("synthetic")
    result = env.run(p, ["a"])
    assert env.calls == [["a"]] and "核对" in result.failed["a"]
    env.error = None
    p = load_project(env.path)
    assert jobs.recovery_items(p, "zh-Hans")["unknown"] == ["a"]
    result = env.run(p, ["a", "b"])
    assert env.calls == [["a"], ["b"]]
    assert set(result.failed) == {"a"} and set(result.translations) == {"b"}


@pytest.mark.parametrize("raw", [True, False])
def test_recover_one_without_replacing_a_cleared_sibling(env, raw):
    p = load_project(env.path)
    env.run(p, ["a", "b"], raw=raw)
    tr.set_manual(p, "b", "人工", target="zh-Hans")
    tr.set_manual(p, "b", "", target="zh-Hans")
    save_project(p, env.path)
    jobs.project_saved(p)
    p = load_project(env.path)
    assert tr.statuses(p, target="zh-Hans")["b"] == tr.MANUAL
    status = jobs.recovery_items(p, "zh-Hans")
    assert status["verify" if raw else "ready"] == ["a"]
    result = env.run(p, ["a", "b"])
    assert env.calls == [["a", "b"]]
    assert set(result.translations) == {"a"} and not result.suggestions
    tr.apply_translation_result(p, result)
    save_project(p, env.path)
    rows = tr.read_records(load_project(env.path))
    assert rows["a"]["text"] == "歡迎回家" and rows["b"]["cleared"] and not rows["b"]["text"]


def test_copy_does_not_consume_or_reissue_original(env, tmp_path):
    p = load_project(env.path)
    env.run(p, ["a"])
    new_path = save_project(p, tmp_path / "copy.2byteproj")
    other = load_project(new_path)
    before = {f:f.read_bytes() for f in env.folder.glob("*.jsonl")}
    assert other.project_id == p.project_id and not jobs.waiting(other, "zh-Hans")
    result = env.run(other, ["a"])
    assert "核对" in result.failed["a"] and not result.translations
    jobs.project_saved(other)
    assert all(f.read_bytes() == raw for f, raw in before.items())
    original = env.run(load_project(env.path), ["a"])
    assert original.translations["a"].text == "歡迎回家" and env.calls == [["a"]]


def test_same_object_save_as_during_delivery(env, tmp_path, monkeypatch):
    p = load_project(env.path)
    page = SimpleNamespace(project=p, project_path=env.path)
    deliver = actions._apply_single_retranslation
    def switch(*args):
        page.project_path = save_project(p, tmp_path / "new.2byteproj")
        p._studio_disk_version = load_project(page.project_path)._studio_disk_version
        return deliver(*args)
    monkeypatch.setattr(actions, "_apply_single_retranslation", switch)
    assert not actions.retranslate_cue(page, "a", provider=env.fake, sync=True)
    assert not tr.read_records(p) and env.calls == [["a"]]


def test_raw_orphan_is_not_reused_after_other_source_changes(env):
    p = load_project(env.path)
    env.run(p, ["a", "b"], raw=True)
    p = load_project(env.path)
    p.cues[1].text = "Go right."
    result = env.run(p, ["a"])
    assert env.calls == [["a", "b"]] and "核对" in result.failed["a"]
    assert not result.translations


def test_partial_timeout_uses_only_complete_items(env):
    p = load_project(env.path)
    error = TimeoutError("response interrupted")
    error.partial = '{"items":[{"id":"a","source_head":"Welcom","translation":"歡迎回家"},{"id":"b"'
    env.error = error
    result = env.run(p, ["a", "b"])
    assert env.calls == [["a", "b"]]
    # A missing tail also makes the preceding line ambiguous under the
    # product's existing merged-line check. Keep its bytes, do not adopt it.
    assert not result.translations and set(result.failed) == {"a", "b"}
    assert all("核对" in reason for reason in result.failed.values())
    assert any("歡迎回家" in json.dumps(json.loads(line), ensure_ascii=False)
               for path in env.folder.glob("*.jsonl") for line in path.read_text().splitlines())
    env.error = None
    reopened = load_project(env.path)
    assert jobs.recovery_items(reopened, "zh-Hans")["unknown"] == ["a", "b"]
    recovered = env.run(reopened, ["a", "b"])
    assert env.calls == [["a", "b"]] and not recovered.translations
    assert set(recovered.failed) == {"a", "b"}


def test_partial_timeout_with_proven_last_row(env):
    p = load_project(env.path)
    error = TimeoutError("interrupted")
    error.partial = '{"items":[{"id":"b","source_head":"Go lef","translation":"往左走"}]}'
    env.error = error
    result = env.run(p, ["a", "b"])
    assert result.translations["b"].text == "往左走" and "核对" in result.failed["a"]
    env.error = None
    reopened = load_project(env.path)
    inventory = jobs.recovery_items(reopened, "zh-Hans")
    assert inventory["ready"] == ["b"] and inventory["unknown"] == ["a"]
    recovered = env.run(reopened, ["a", "b"])
    assert recovered.translations["b"].text == "往左走" and "核对" in recovered.failed["a"]
    assert env.calls == [["a", "b"]]


def test_cancel_during_back_is_saved_but_not_applied(env, monkeypatch):
    import threading
    flag = threading.Event()
    original = jobs.TranslationJob.back
    def cancel(job, number, payload):
        original(job, number, payload)
        flag.set()
    p = load_project(env.path)
    with monkeypatch.context() as patch:
        patch.setattr(jobs.TranslationJob, "back", cancel)
        result = env.run(p, ["a"], cancel_check=flag.is_set)
    assert result.cancelled and not result.translations
    assert not tr.read_records(p)
    assert jobs.recovery_items(p, "zh-Hans")["ready"] == ["a"]
    p = load_project(env.path)
    result = env.run(p, ["a"])
    assert env.calls == [["a"]]
    tr.apply_translation_result(p, result)
    tr.set_manual(p, "b", "人工續作", target="zh-Hans")
    save_project(p, env.path)
    reopened = load_project(env.path)
    assert [tr.read_records(reopened)[i]["text"] for i in ("a","b")] == ["歡迎回家", "人工續作"]
    assert not any(jobs.recovery_items(reopened, "zh-Hans").values())


def test_disjoint_jobs_can_both_dispatch(env):
    p = load_project(env.path)
    left, right = [jobs.TranslationJob(p.project_id, project=p) for _ in range(2)]
    try:
        for job in (left, right):
            job.join_earlier({}, lambda: False)
            job.begin(captions={"a":"sa", "b":"sb"}, provider="fixture", target="zh-Hans")
        left.sent({"a":{"sha":"sa","key":"qa"}})
        right.sent({"b":{"sha":"sb","key":"qb"}})
        with pytest.raises(RuntimeError, match="核对"):
            right.sent({"a":{"sha":"sa","key":"qa"}})
    finally:
        for job in (left, right):
            for number in list(job.out):
                job.over(number)
            job.finish()
