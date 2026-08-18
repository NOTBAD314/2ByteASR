import json

import pytest

from twobyteasr.ass_compiler import compile_ass
from twobyteasr.effect_dsl import EffectValidationError, compile_effect_override, validate_effect
from twobyteasr.style_presets import BUILTIN_PRESETS, StylePresetStore
from twobyteasr.studio_project import StudioCue, StudioMedia, SubtitleProject, SubtitleStyle


def test_effect_dsl_validates_bounds_and_rejects_raw_fields():
    assert validate_effect({"type": "pop", "duration": 180})["entry"]["scale_from"] == 85
    with pytest.raises(EffectValidationError, match="between"):
        validate_effect({"type": "fade", "duration": 9000})
    with pytest.raises(EffectValidationError, match="unknown"):
        validate_effect({"type": "pop", "raw_ass": "{\\p1}"})


def test_effect_compiler_is_deterministic_and_clamps_to_cue_duration():
    override = compile_effect_override(
        {"entry": {"type": "pop", "duration": 500, "scale_from": 80}, "exit": {"type": "fade", "duration": 200}},
        cue_duration_ms=300,
        play_res_x=1920,
        play_res_y=1080,
    )
    assert "\\t(0,300," in override
    assert "\\fad(0,200)" in override


def test_ass_compiler_applies_effect_without_polluting_cue_text():
    project = SubtitleProject(
        media=StudioMedia(path="D:/game.mp4"),
        cues=[StudioCue("a", 0, 1000, "原文", effect_id="pop", original_text="原文")],
    )
    rendered = compile_ass(project)
    assert "{\\fscx85\\fscy85\\t(0,180,\\fscx100\\fscy100)}原文" in rendered
    assert project.cues[0].text == "原文"


def test_style_store_keeps_builtins_read_only_and_user_presets_isolated(tmp_path):
    store = StylePresetStore(tmp_path)
    user = SubtitleStyle("my-game", "我的游戏字幕", font_size=60)
    store.upsert(user)
    assert store.all()["my-game"].font_size == 60
    assert "default" in store.all()
    with pytest.raises(ValueError, match="read-only"):
        store.upsert(BUILTIN_PRESETS["default"])
    with pytest.raises(ValueError, match="cannot be deleted"):
        store.delete("default")
    payload = json.loads(store.path.read_text(encoding="utf-8"))
    assert payload["presets"][0]["id"] == "my-game"
