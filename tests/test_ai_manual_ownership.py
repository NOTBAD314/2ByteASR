"""Disk-backed, synthetic-only tests of batches re-opened after a deliberate clear."""
from copy import deepcopy
import json

import pytest

from tests.test_paid_recovery_ownership import env  # noqa: F401 - isolated fake service + journal
from twobyteasr.projects.studio_project import load_project, save_project
from twobyteasr.subtitle_rules import subtitle_translation as tr, translation_jobs as jobs


def cleared(p):
    assert tr.cue_status(p, "b", target="zh-Hans") == "manual"
    assert tr.statuses(p, target="zh-Hans")["b"] == tr.MANUAL
    assert "b" not in p.generation_metadata["translations"]
    record = tr.read_records(p)["b"]
    assert record["cleared"] is True and record["text"] == "" and record["origin"] == tr.ORIGIN_MANUAL
    assert record["previous"][0]["text"] == "往左走"
    assert all("b" not in ids for ids in jobs.recovery_items(p, "zh-Hans").values())
    return deepcopy(record)


def cleared_project(env):
    p = load_project(env.path)
    paid = env.run(p, ["b"])
    tr.apply_translation_result(p, paid)
    tr.set_manual(p, "b", "", target="zh-Hans")
    before = cleared(p)
    save_project(p, env.path)
    jobs.project_saved(p)
    assert env.calls == [["b"]]
    opened = load_project(env.path)
    assert cleared(opened) == before
    return opened, before


@pytest.mark.parametrize("ids", [None, ["a", "b"], ["b"]])
@pytest.mark.parametrize("mode", ["single", "refined"])
def test_a_batch_never_targets_the_cleared_caption(env, ids, mode):
    p, before = cleared_project(env)
    # The empty-only selection is a no-op even when refinement is enabled.
    # For mixed refinement use the normal no-issues acknowledgement.
    structured = env.fake.structured_complete
    steps = []

    def reply(messages, schema, **kw):
        if schema is tr.RESPONSE_SCHEMA:
            assert all(row["id"] != "b" for row in json.loads(messages[-1]["content"])["lines"])
            return structured(messages, schema, **kw)
        from twobyteasr.subtitle_rules.refined_translation import REFLECT_SCHEMA
        assert schema is REFLECT_SCHEMA
        keys = [row["id"] for row in json.loads(messages[-1]["content"])["items"]]
        steps.append(keys)
        return {"items": [{"id": key, "issues": []} for key in keys]}

    env.fake.structured_complete = reply
    result = env.run(p, ids, cache={}, mode=mode, suggest_for_manual=True, overwrite_legacy=True)
    assert result.skipped_manual == ("b",) and not result.suggestions
    empty = ids == ["b"]
    assert env.calls == ([["b"]] if empty else [["b"], ["a"]])
    assert steps == ([["a"]] if mode == "refined" and not empty else [])
    assert set(result.translations) == (set() if empty else {"a"})
    tr.apply_translation_result(p, result)
    assert cleared(p) == before
    save_project(p, env.path)
    last = load_project(env.path)
    assert cleared(last) == before
    print("BATCH", mode, ids, "literal IDs", env.calls, "reviews", steps, "protected", "b")


@pytest.mark.parametrize("raw", [False, True])
def test_restart_never_replays_the_cleared_caption_or_the_saved_answer(env, raw):
    p, before = cleared_project(env)
    env.run(p, ["a"], raw=raw)
    assert env.calls == [["b"], ["a"]]
    reopened = load_project(env.path)
    recovery = jobs.recovery_items(reopened, "zh-Hans")
    assert recovery["verify" if raw else "ready"] == ["a"]
    result = env.run(reopened, ["a", "b"], cache={})
    assert result.skipped_manual == ("b",) and result.cache_hits == ["a"]
    assert env.calls == [["b"], ["a"]] and not result.requests
    assert not result.suggestions and not result.failed and not result.pending
    tr.apply_translation_result(reopened, result)
    save_project(reopened, env.path)
    jobs.project_saved(reopened)
    final = load_project(env.path)
    assert cleared(final) == before
    assert tr.read_records(final)["a"]["text"] == "歡迎回家"
    assert not any(jobs.recovery_items(final, "zh-Hans").values())
    print("RESTORE", raw, "literal IDs", env.calls, "replayed requests", result.requests, "ready", result.cache_hits)
