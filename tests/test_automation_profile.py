"""The profile is a strict, portable recipe, separate from every user store."""
from dataclasses import replace
import json
from pathlib import Path

import pytest

from twobyteasr.automation.profile import (
    AutomationProfile, bind_series, resolve_series, series_profile,
)
from twobyteasr.projects.series_store import CastMember, SeriesStore, VoiceprintObservation


def test_round_trip(tmp_path):
    profile = AutomationProfile(
        name="番剧", recognition_plan="japanese", language="ja", expected_speakers=2,
        dialogue_coverage_mode="host_priority", glossary_ids=("A", "B", "A"),
        series_id="ser_test", host_voiceprint_ids=("host",), translation="hy-mt3",
        pause_mode="smart", minimum_pause_s=2, style_preset="game",
        exports=("srt", "ass", "jianying", "video"), render_preset="fast", output_dir="输出",
        naming_template="{series}-{index:02d}-{stem}-{hash}", retries=2, max_concurrency=2,
    )
    file = profile.save(tmp_path / "季一.json")
    loaded = AutomationProfile.load(file)
    assert loaded == profile and loaded.glossary_ids == ("A", "B")
    assert loaded.output_stem(Path("1.test.MP4"), 5, "a" * 64, "番/剧") == "番_剧-05-1.test-aaaaaaaaaaaa"
    assert replace(loaded, retries=0).fingerprint() == profile.fingerprint()
    assert replace(loaded, language="zh").fingerprint() != profile.fingerprint()
    assert json.loads(file.read_text("utf8"))["schema_version"] == 1


@pytest.mark.parametrize("bad", [
    {"schema_version": 2}, {"schema_version": True}, {"settings": {"token": "no"}},
    {"glossary_ids": "one"}, {"series_id": "../../folder"}, {"expected_speakers": 7},
    {"retries": -1}, {"skip_processed": 1}, {"minimum_pause_s": float("nan")},
    {"max_concurrency": True}, {"pause_mode": "noop"}, {"language": "xxx"},
    {"translation": "unknown"}, {"recognition_plan": "typo"}, {"host_voiceprint_ids": ["a"]},
    {"exports": []}, {"exports": ["mov"]}, {"naming_template": "../{stem}"},
    {"naming_template": "{stem.__class__}"}, {"naming_template": "{index:200000d}"},
    {"naming_template": "NUL"}, {"naming_template": ".."},
])
def test_reject_invalid_or_secret_configuration(bad):
    with pytest.raises(ValueError):
        AutomationProfile.from_dict({"schema_version": 1, **bad})


def test_series_is_not_modified_or_copied_into_shared_json(tmp_path, monkeypatch):
    monkeypatch.setattr("twobyteasr.runtime_paths.user_data_root", lambda: tmp_path)
    monkeypatch.setattr("twobyteasr.automation.profile.user_data_root", lambda: tmp_path)
    store = SeriesStore()
    rec = store.create("游戏实况", glossary_ids=["own", "shared"], cast=[CastMember("m1", "private name")])
    store.enroll_voiceprint(rec.id, "m1", VoiceprintObservation("S00", [1, 0], [1, 0], [1, 0], 8))
    original = {f: f.read_bytes() for f in store.root.rglob("*.json")}
    recipe = replace(series_profile(rec.id), host_voiceprint_ids=("m1",), glossary_ids=("extra", "shared"))
    assert bind_series(rec.id, recipe) == series_profile(rec.id)
    effective, series = resolve_series(series_profile(rec.id))
    assert series.id == rec.id and effective.glossary_ids == ("own", "shared", "extra")
    assert resolve_series(replace(recipe, use_series_glossaries=False))[0].glossary_ids == ("extra", "shared")
    assert {f: f.read_bytes() for f in store.root.rglob("*.json")} == original
    exported = recipe.save(tmp_path / "share.json").read_text("utf8")
    assert not any(s in exported for s in ("private name", "embedding", "cast_vectors", "centroid"))
    with pytest.raises(ValueError, match="声纹"):
        bind_series(rec.id, replace(recipe, host_voiceprint_ids=("unknown",)))
    assert series_profile(rec.id) == recipe
    store.delete(rec.id)
    with pytest.raises(ValueError, match="找不到系列"):
        series_profile(rec.id)
