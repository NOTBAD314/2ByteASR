"""W12 compiler, no GPU or browser required."""
from copy import deepcopy
from dataclasses import replace
import json

import pytest

from twobyteasr.caption_design.caption_kits import compose
from twobyteasr.caption_design.web_theme import WebThemeDocument, builtin_web_themes
from twobyteasr.caption_style.style_recipe import StyleRecipe
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
from twobyteasr.rendering.caption_fx_compiler import (
    compile_caption_fx_project, compile_caption_fx_scene, karaoke_text,
    supports_native_caption_fx,
)


def recipe():
    return dict(name="FX", engine="remotion",
                typography=dict(fontFamily="Source Han Sans SC Medium", fontSize=60, bold=False),
                colors=dict(fill=dict(type="radial", radius=.84, stops=[
                    dict(pos=.88, color="#FFFFCC00"), dict(pos=0, color="#80776655")])),
                outline=dict(layers=[dict(width=2, color="#080A21"), dict(width=7, color="#FFEEDD")],
                             shadow=dict(color="#80000000", offset_y=4, blur=6)),
                effects=dict(shadows=[dict(color="#33010203", offset_x=9, blur=10)],
                             glow=dict(color="#55BBFF", radius=9, opacity=.4)),
                background=dict(type="cut", enabled=True, color="#88223344", padding=[3, 4, 5, 6],
                                marks=["scanline", "particle_lite"]))


def test_frozen_colors_sizes_and_char_offsets():
    raw = recipe()
    before = deepcopy(raw)
    marks = [dict(start=1, end=3, bold=True, highlight=True), dict(start=2, end=4, strike=True)]
    scene = compile_caption_fx_scene(raw, width=3840, height=2160, fps=60, duration_ms=800,
                                     text="😀𠮷野家", marks=marks, translation="Yoshinoya")
    assert supports_native_caption_fx(scene), scene.reason
    assert scene.to_json() == compile_caption_fx_scene(StyleRecipe.from_dict(raw), width=3840,
        height=2160, fps=60, duration_ms=800, text="😀𠮷野家", marks=marks, translation="Yoshinoya").to_json()
    assert before == raw
    cue, = json.loads(scene.to_json())["cues"]
    assert scene.duration_us == 800000
    assert cue["paint"] == dict(kind="radial", radius=.84, angle=0,
                                 colors=[[119, 102, 85, 128], [255, 204, 0, 255]], stops=[0, .88])
    assert [l["kind"] for l in cue["layers"]] == ["shadow", "shadow", "glow", "stroke", "stroke"]
    assert cue["layers"][0]["paint"]["colors"][0][-1] == 128
    assert cue["layers"][1]["offset"] == [18, 0]
    assert cue["layers"][-2]["radius"] == 14
    assert cue["panel"]["padding"] == [6, 8, 10, 12]
    assert cue["panel"]["kind"] == "cut" and cue["particles"]["count"] == 28
    assert cue["text"] == "😀𠮷野家\nYoshinoya"
    assert cue["runs"][2]["bold"] and cue["runs"][2]["strike"]
    assert cue["runs"][2]["color"] == [255, 209, 102, 255]
    assert cue["runs"][1]["start"] == 1 and not cue["runs"][1]["strike"]
    assert cue["runs"][-1]["size"] == pytest.approx(86.4)
    assert scene.frame_time_us(48) == 800000
    assert scene.frame_time_us(1) == 16667
    assert scene.frame_time_us(2) == 33333
    assert not supports_native_caption_fx(replace(scene, version=2))


@pytest.mark.parametrize("entry", ["spring_in", "char_pop", "char_wave", "char_bounce", "jelly_in", "zoom_in"])
def test_real_catalog_keeps_original_keys_and_loop(entry):
    scene = compile_caption_fx_scene(dict(name="motion", motion={
        "entry": {"type": entry}, "exit": {"type": "char_drop_out"}, "loop": {"type": "loop_wave"}}),
        text="春天𠮷", duration_ms=800)
    assert supports_native_caption_fx(scene), scene.reason
    units = scene.cues[0]["units"]
    assert [(u["start"], u["end"]) for u in units] == [(0, 1), (1, 2), (2, 3)]
    assert all(u["cycle"]["kind"] == "loop_wave" for u in units)
    assert len(units[1]["frames"]) > 20
    assert units[-1]["frames"][-1][0] == 800000
    assert units[-1]["frames"][-1][1][0] == 0


def test_sweep_is_explicit_and_does_not_parse_ordinary_project_text():
    source = r"{\k10}风{\kf20}😀{\k50}雨"
    assert karaoke_text(source)[0] == "风😀雨"
    raw = dict(name="plain")
    assert compile_caption_fx_scene(raw, text=source).cues[0]["text"] == source
    cue = compile_caption_fx_scene(raw, text=source, karaoke=True, duration_ms=800).cues[0]
    assert cue["text"] == "风😀雨"
    assert [u["frames"][-1][0] for u in cue["units"]] == [100000, 300000, 800000]
    assert [row[1][8] for row in cue["units"][1]["frames"]] == [0, 1]
    tags = [dict(name="k", value=x) for x in (10, 20, 50)]
    typed = compile_caption_fx_scene(dict(raw, ass=dict(enabled=True, tags=tags)),
                                     text=cue["text"], duration_ms=800)
    assert typed.cues[0]["units"] == cue["units"]
    with pytest.raises(ValueError):
        karaoke_text(r"{\pos(10,20)}{\k40}bad")


@pytest.mark.parametrize("kit", ["neon", "hud", "variety", "sticker", "pixel"])
def test_kit_is_recognized_by_structure_and_not_id(kit):
    source = dict(compose(dict(version=11, kit=kit, emphasis=["重点"], tilt=1.5)), name="AI")
    doc = WebThemeDocument.from_dict(source)
    scene = compile_caption_fx_scene(doc, text="重点来了", duration_ms=800)
    assert supports_native_caption_fx(scene), scene.reason
    cue = scene.cues[0]
    assert cue["kit"] == kit and cue["tracks"]
    assert cue["runs"][0]["focus"] and cue["transform"][2] == 1.5
    assert "cueHtml" not in scene.to_json() and "gsap" not in scene.to_json()
    for key, value in (("cueHtml", "<div></div>"), ("cueCss", ".fake{opacity:.1}")):
        changed = doc.to_dict()
        changed[key] += value
        rejected = compile_caption_fx_scene(changed, text="重点来了")
        assert not supports_native_caption_fx(rejected)
        assert "DOM" in rejected.reason
        assert not rejected.cues


def test_motion_spec_4_atmosphere_and_pixel_reveal():
    theme = dict(name="Spark", palette=dict(primary="#25E2F2", text="#FFFFFF"),
                 cueHtml='<div class="title">{{words}}</div>',
                 cueCss=".title{font-family:var(--wt-font);color:var(--wt-color)}",
                 motionSpec=dict(version=4, runtime="gsap", timingProfile="natural",
                    atmosphere=dict(mode="embers", color="#EFDA67", accent="#FF5522", count=40, seed=37, wind=.2),
                    tracks=[dict(selector=".title", phase="build", ease="none",
                        pixels=dict(mode="mineral", seed=42, blockSize=16, intensity=1.2),
                        **{"from": {"--pixel-progress": 0}, "to": {"--pixel-progress": 1}}),
                        dict(selector=".title", phase="breathe", ease="none",
                        **{"from": {"--caption-sheen": 0}, "to": {"--caption-sheen": 100}})]))
    scene = compile_caption_fx_scene(theme, text="spark", duration_ms=800)
    assert supports_native_caption_fx(scene), scene.reason
    cue = scene.cues[0]
    assert cue["particles"]["count"] == 40 and cue["pixels"]["seed"] == 42
    assert [t["prop"] for t in cue["tracks"]] == ["pixel", "shine"]
    assert cue["tracks"][1]["v1"] == 1.0


@pytest.mark.parametrize("unsupported", [
    {"script": "throw 1"}, {"effects": {"customJS": "alert(1)"}},
    {"effects": {"unhandled": True}}, {"motion": {"entry": {"type": "not_a_catalog_effect"}}},
    {"motion": {"entry": {"type": "glitch_in"}}}, {"typography": {"fontSize": float("nan")}},
    {"background": {"enabled": True, "type": "alien"}},
    {"webTheme": {"name": "x", "cueHtml": "<script>run()</script>", "cueCss": ""}},
])
def test_any_unknown_operator_declines_entire_scene(unsupported):
    raw = dict(name="bad", **unsupported)
    scene = compile_caption_fx_scene(raw, text="请回退")
    ok, reason = supports_native_caption_fx(scene)
    assert not ok and reason
    with pytest.raises(ValueError):
        scene.to_json()


def test_plain_dom_uses_original_path_and_no_arbitrary_code_runs():
    for doc in builtin_web_themes().values():
        result = supports_native_caption_fx(doc, text="字幕")
        assert not result and result.reason


def test_partial_export_does_not_restart_bilingual_cue():
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    p = SubtitleProject(media=StudioMedia("none.mp4", duration_ms=3000, width=1920, height=1080),
        cues=[StudioCue("a", 200, 2200, "Alpha", style_id="advanced")],
        generation_metadata={"translations": {"a": "第一句"}},
        studio_state={"bilingual": {"mode": "bilingual", "order": "translation_first"}})
    raw = recipe()
    raw["background"] = {}
    p.style_recipes["advanced"] = raw
    scene = compile_caption_fx_project(p, width=1920, height=1080, fps=29.97,
                                       start_ms=500, duration_ms=1200, advanced_only=True)
    assert supports_native_caption_fx(scene), scene.reason
    assert {c["text"] for c in scene.cues} == {"Alpha", "第一句"}
    assert len({c["position"][1] for c in scene.cues}) == 2
    for c in scene.cues:
        assert (c["start_us"], c["end_us"], c["offset_us"], c["duration_us"]) == (0, 1200000, 300000, 2000000)
    assert scene.frame_time_us(2997) == 100000000
    assert len(p.cues) == 1 and p.cues[0].text == "Alpha"
    assert app


def test_kit_clear_and_short_settled_boundaries():
    hud = dict(compose(dict(version=11, kit="hud")), name="HUD")
    regular = compile_caption_fx_scene(hud, text="短句", duration_ms=800)
    clear = regular.cues[0]["tracks"][-1]
    assert clear["target"] == "group" and clear["prop"] == "opacity"
    assert clear["begin"] == clear["end"] <= 755000
    assert clear["v1"] == 0
    tiny = compile_caption_fx_scene(hud, text="短句", duration_ms=200)
    assert all(t["v0"] == t["v1"] and t["begin"] == 0 for t in tiny.cues[0]["tracks"])
    neon = dict(compose(dict(version=11, kit="neon")), name="Neon")
    tracks = compile_caption_fx_scene(neon, text="次序").cues[0]["tracks"]
    times = [t["begin"] for t in tracks if t["target"] == "right" and t["prop"] == "opacity"]
    assert times == sorted(times)
    assert not supports_native_caption_fx(hud, text=r"{\k45}短", karaoke=True)


def test_missing_word_plan_unknown_script_and_hardware_limits_fail_closed():
    assert not supports_native_caption_fx(dict(name="w", motion={"entry": {"type": "word_mist"}}), text="字")
    assert not supports_native_caption_fx(dict(name="w", typography={"domScript": "x"}))
    shadows = [dict(blur=i+1) for i in range(5)]
    assert not supports_native_caption_fx(dict(name="w", effects={"shadows": shadows}), text="字")
    scene = compile_caption_fx_scene(recipe(), text="字幕")
    data = scene.to_dict()
    assert supports_native_caption_fx(data)
    data["cues"][0]["layers"][0]["kind"] = "unknown"
    assert not supports_native_caption_fx(data)
    assert supports_native_caption_fx(scene)
    scene.cues[0]["js"] = "bad"
    assert not supports_native_caption_fx(scene)


def test_preset_controls_are_not_lost():
    scene = compile_caption_fx_scene(dict(name="slide", motion=dict(
        preset="slide", duration=355, offsetX=36, offsetY=0)), text="Move")
    assert supports_native_caption_fx(scene), scene.reason
    tracks = scene.cues[0]["tracks"]
    assert tracks[0]["prop"] == "x" and tracks[0]["v0"] == 36
    assert tracks[-1]["end"] == 355000


def test_renderer_neutral_visual_recipe_resolves_three_keyframe_phases():
    from twobyteasr.caption_style.style_recipe import MotionRecipe, VisualStyleRecipe
    visual = VisualStyleRecipe(name="Phases", engine_requirement="advanced", motion=MotionRecipe(
        entrance=dict(keyframes=[dict(t=0, opacity=0, y=18), dict(t=150, opacity=1, y=0)]),
        hold=dict(keyframes=[dict(t=0, scale=1), dict(t=200, scale=1.05, easing="spring")]),
        exit=dict(keyframes=[dict(t=0, opacity=1), dict(t=120, opacity=0)])))
    scene = compile_caption_fx_scene(visual, text="升起", duration_ms=800)
    assert supports_native_caption_fx(scene), scene.reason
    assert scene == compile_caption_fx_scene(visual.to_dict(), text="升起", duration_ms=800)
    tracks = scene.cues[0]["tracks"]
    assert [(s["begin"], s["end"]) for s in tracks if s["prop"] == "opacity"] == [
        (0, 150000), (150000, 680000), (680000, 800000)]
    assert any(s["ease"] == "spring" and s["begin"] == 150000 for s in tracks)
    assert not supports_native_caption_fx(visual, text="短", duration_ms=100)
    assert not supports_native_caption_fx(dict(name="DOM", layout=dict(customDom="<blink>")))


def test_millisecond_alias_uses_catalog_window():
    raw = dict(name="slide", motion=dict(entrance=dict(type="slide", duration_ms=321, offset_x=22)))
    ir = compile_caption_fx_scene(raw, text="Move")
    assert supports_native_caption_fx(ir), ir.reason
    assert ir.cues[0]["tracks"][-1]["end"] == 321000
    assert raw["motion"]["entrance"]["duration_ms"] == 321
