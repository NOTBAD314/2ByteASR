"""R4: the motion an AI style carries itself is what preview and export play.

Applying an AI graph recipe also stores a plain entrance (``pop``) for interchange. 0.8.0 (32b5eb55) taught preview and
export that this entrance is not a choice; the 0.8.2 snapshot was written over the repair and removed its test.
"""
import importlib

import pytest


def pick(name, *modules):
    for module in modules:
        try:
            return getattr(importlib.import_module(module), name)
        except (ImportError, AttributeError):
            continue
    pytest.skip(f"HRM: 此版沒有 {name}")


def styled_project(effect):
    glitch_graph = pick("glitch_graph", "twobyteasr.caption_design.visual_design_graph", "twobyteasr.visual_design_graph")
    recipe_of = pick("style_recipe_from_graph", "twobyteasr.caption_design.visual_design_graph", "twobyteasr.visual_design_graph")
    model = importlib.import_module(pick("SubtitleProject", "twobyteasr.projects.studio_project", "twobyteasr.studio_project").__module__)
    cue = model.StudioCue("a", 400, 2400, "故障字幕", style_id="ai", effect_id="used")
    project = model.SubtitleProject(media=model.StudioMedia(path="", duration_ms=8000, width=1280, height=720), cues=[cue])
    project.validate()
    project.style_recipes["ai"] = recipe_of(glitch_graph()).to_dict()
    cue.style_id = cue.base_preset_id = "ai"
    project.effects["used"] = effect
    cue.effect_id = "used"
    return project


def played(project):
    snapshot = pick("build_visual_cue_snapshot", "twobyteasr.caption_style.visual_snapshot", "twobyteasr.visual_snapshot")
    return snapshot(project, "a", width=640, height=360).motion_recipe["graph"]["tracks"]


def test_the_stored_entrance_does_not_replace_the_motion_of_an_ai_style():
    project = styled_project({"entry": {"type": "pop", "duration": 180}, "exit": {"type": "none"}})
    authored = project.style_recipes["ai"]["visualGraph"]["motionGraph"]["tracks"]
    assert played(project) == authored


def test_a_choice_made_on_the_motion_page_still_wins():
    project = styled_project({"entry": {"type": "fade", "duration": 240}, "exit": {"type": "none"}, "motion_override": True})
    assert [track["property"] for track in played(project)] == ["opacity"]
