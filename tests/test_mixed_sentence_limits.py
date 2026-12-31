"""Recognition and Studio must agree on the length of English inside a Chinese task."""
import json
from types import SimpleNamespace

import pytest
import subtitle_core  # Initialize the normal subtitle-rule entry before the quality helpers.
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
from twobyteasr.subtitle_rules.grouping_quality import mixed_chinese_length_cost
from twobyteasr.subtitle_rules.language_rules import language_scope
from twobyteasr.subtitle_rules.sentence_refine import CueRefineAction, refine_cues_with_llm
from twobyteasr.subtitle_rules.sentence_refine_ranges import (
    RefineError, make_ranges, refinement_limits, validate_quality,
)


def run_mixed(monkeypatch, text):
    sent = []

    def complete(messages, **kwargs):
        request = json.loads(messages[-1]["content"])
        sent.extend(request["cues"])
        return json.dumps({"results": [dict(cue_id=v["cue_id"], action="keep")
                                        for v in reversed(request["cues"])]})

    def get_provider(*args, **kwargs):
        return SimpleNamespace(complete=complete, provider_id="fixture", model="test-mixed")

    monkeypatch.setattr("twobyteasr.providers.ai_providers.provider_for_stage", get_provider)
    cues = [StudioCue("a", 820, 2880, "快开门马上开门"), StudioCue("b", 4620, 6120, text),
            StudioCue("c", 17220, 19300, "快开门马上开门")]
    p = SubtitleProject(media=StudioMedia("", duration_ms=22000), cues=cues)
    p.generation_metadata = dict(language={"code":"zh"})
    original = [(c.id, c.text, c.start_ms, c.end_ms) for c in cues]
    outcome = refine_cues_with_llm(cues, project=p, boundary_only=True, max_attempts=1,
                                   max_extra_calls=0, runtime_settings={"models":{"group_model":"test-mixed"}})
    assert [(c.id, c.text, c.start_ms, c.end_ms) for c in p.cues] == original
    return sent, outcome


@pytest.mark.parametrize("text", [
    "Open the door and check the map.", "Open the door and check the map",
    "去拿 SuperMegaBossKey", "Check the map and run back to the bridge",
])
def test_keep_authorized_by_the_request_is_valid_in_studio(monkeypatch, text):
    rows, outcome = run_mixed(monkeypatch, text)
    assert outcome.llm_status == "completed", outcome.llm_error
    assert [v["cue_id"] for v in rows] == ["a", "b", "c"]
    item = rows[1]
    assert item["keep_allowed"]
    width = item["max_units_per_piece"]
    assert item["total_units"] == pytest.approx(mixed_chinese_length_cost(text, width), abs=.0001)
    assert item["total_units"] <= width
    # Only length accounting may be weighted. Offsets and candidate IDs refer to the raw text.
    parts = ""
    for v in item["boundary_candidates"]:
        parts += v["text"]
        if v["id"]:
            assert int(v["id"][1:]) == len(parts)
            assert v["units_from_start"] == pytest.approx(mixed_chinese_length_cost(parts, width), abs=.0001)
    assert parts == text
    assert all(a.action == "keep" for a in outcome.actions)


@pytest.mark.parametrize("text", [
    "Open the door and check the map again now",  # 41 characters, just over the English maximum.
    "Open the door and look at the map before turning left",
])
def test_overlong_mixed_text_rejects_keep_in_both_directions(monkeypatch, text):
    rows, outcome = run_mixed(monkeypatch, text)
    item, = [r for r in rows if r["cue_id"] == "b"]
    assert item["total_units"] > item["max_units_per_piece"]
    assert item["keep_allowed"] is False
    assert item["original_boundary_failure"]["category"] == "constraint_conflict"
    assert outcome.llm_status == "partial" and outcome.results["b"]["status"] == "failed"
    assert {a.cue_id for a in outcome.actions} == {"a", "c"}


def test_actual_overflow_is_not_approved_or_sent_twice(monkeypatch):
    rows, outcome = run_mixed(monkeypatch, "SuperBoss" * 12)
    assert [r["cue_id"] for r in rows] == ["a", "c"]
    assert outcome.results["b"]["category"] == "constraint_conflict"
    assert outcome.results["b"]["attempts"] == 0
    assert {a.cue_id for a in outcome.actions} == {"a", "c"}


def test_han_only_limit_and_english_profile_are_unchanged():
    with language_scope("zh"):
        _, hard_limit, length = refinement_limits("zh")
        assert length("开门123") == 5
        text = "走" * (round(hard_limit)+10)
        c = StudioCue("z", 100, 5000, text)
        p = SubtitleProject(media=StudioMedia(""), cues=[c])
        unit, = make_ranges([c], p, "zh")
        with pytest.raises(RefineError, match="硬限制"):
            validate_quality(unit, CueRefineAction(c.id, "keep"), "zh", hard_limit=hard_limit, project=p)
    with language_scope("en"):
        from twobyteasr.subtitle_rules.segmentation_profiles import measure
        _, _, english_length = refinement_limits("en")
        assert english_length("Look left.") == measure("Look left.", "en")


def test_explicit_zh_limit_still_scales_latin_by_the_english_profile():
    with language_scope("zh"):
        line = "打开地图 Search the map"
        c = StudioCue("z", 100, 3000, line)
        p = SubtitleProject(media=StudioMedia(""), cues=[c])
        unit, = make_ranges([c], p, "zh")
        keep = CueRefineAction(c.id, "keep")
        assert validate_quality(unit, keep, "zh", hard_limit=7, project=p) == [line]
        with pytest.raises(RefineError, match="硬限制"):
            validate_quality(unit, keep, "zh", hard_limit=4, project=p)
