"""一次改很多句字幕的樣式：每一句只變使用者改的那一項，其他全部是自己的原樣；復原後一點都不差。"""
import copy
from dataclasses import asdict

import pytest

import subtitle_core  # noqa: F401  載入順序
from twobyteasr.caption_style.style_field_patch import style_fields_command
from twobyteasr.caption_style.style_recipe import StyleRecipe
from twobyteasr.caption_style.style_resolution import resolve_cue_visual
from twobyteasr.projects.studio_project import StudioSpeaker, StudioCue, StudioMedia, SubtitleProject, SubtitleStyle

NAMES = ("a", "b", "c", "d", "e")


def film():
    styles = [SubtitleStyle("default", "一般"), SubtitleStyle("loud", "大聲", font_size=88, primary_color="#FFAA0000", outline_width=5), SubtitleStyle("guest", "來賓", font_size=40, position_x=300, position_y=200)]
    cues = [StudioCue(name, number * 1000, number * 1000 + 900, f"第{name}句", speaker_id="S01" if name == "d" else "S00", style_id={"b": "loud", "d": "guest"}.get(name, "default")) for number, name in enumerate(NAMES)]
    cues[2].appearance_override = {"primary_color": "#FF00AA00", "text_marks": [{"start": 0, "end": 1, "bold": True}]}
    cues[2].transform = {"position_x": 500, "position_y": 600, "rotation": 12, "private": ["c"]}
    cues[4].transform = {"rotation": 7, "initial_layout": {"version": 1, "source": "temporal_overlap", "position_x": 960, "position_y": 700, "offset_y": -40}}
    project = SubtitleProject(media=StudioMedia("片.mp4", duration_ms=6000), cues=cues, styles=styles, speakers=[StudioSpeaker("S00", "主持"), StudioSpeaker("S01", "來賓", style_id="guest")])
    project.validate()
    return project


def look(project):
    return {cue.id: asdict(resolve_cue_visual(project, cue).style) for cue in project.cues}


def without(style, *names):
    return {name: value for name, value in style.items() if name not in {"id", "name", *names}}


def everything(project):
    return copy.deepcopy([[asdict(cue) if hasattr(cue, "__dataclass_fields__") else vars(cue) for cue in project.cues], [asdict(style) for style in project.styles], project.style_recipes, project.effects])


def visible(project):
    """復原後要相同的內容（樣式版本號只會往前，不算在內）。"""
    cues, styles, recipes, effects = everything(project)
    for cue in cues:
        cue.pop("appearance_generation", None)
    return [cues, styles, recipes, effects]


@pytest.mark.parametrize("patch", [{"font_size": 71}, {"primary_color": "#FF123456"}, {"outline_width": 3.5, "outline_color": "#FF010203"}, {"bold": True}, {"spacing": 6}, {"position_x": 111, "position_y": 222}, {"underline": True},
                                   {"back_color": "#80112233"}, {"font_family": "Noto Sans CJK SC"}], ids=lambda patch: "+".join(patch))
def test_only_the_changed_field_changes_and_undo_is_exact(patch):
    project = film()
    before, whole = look(project), visible(project)
    command = style_fields_command(project, ["a", "b", "c", "e"], patch)
    assert visible(project) == whole                                                          # 還沒執行以前什麼都沒變
    command.redo()
    after = look(project)
    for name in ("a", "b", "c", "e"):
        assert {field: after[name][field] for field in patch} == patch, name
        assert without(after[name], *patch) == without(before[name], *patch), name
    assert after["d"] == before["d"]                                                          # 沒選的那句
    assert project.cues[2].appearance_override["text_marks"] == [{"start": 0, "end": 1, "bold": True}] and project.cues[2].transform["private"] == ["c"]
    done = visible(project)
    command.undo()
    assert visible(project) == whole and look(project) == before
    command.redo()
    assert visible(project) == done
    project.validate()


def test_the_next_change_starts_from_the_last_one():
    project = film()
    for patch in ({"font_size": 71}, {"spacing": 4}, {"font_size": 66}, {"primary_color": "#FF0000FF"}):
        style_fields_command(project, ["a", "b", "c"], patch).redo()
    after = look(project)
    for name in "abc":
        assert (after[name]["font_size"], after[name]["spacing"], after[name]["primary_color"]) == (66, 4, "#FF0000FF")
    assert after["b"]["outline_width"] == 5 and after["c"]["position_x"] == 500


def test_old_leftover_variants_are_cleared_but_nothing_in_use():
    """反覆調字號不會在工程裡留下一堆用不到的樣式；別人還在用的一定留著。"""
    project = film()
    style_fields_command(project, ["a", "b"], {"font_size": 71}).redo()
    first = {name: next(cue.style_id for cue in project.cues if cue.id == name) for name in "ab"}
    assert first["a"] != first["b"]
    project.cues[4].style_id, project.cues[4].appearance_override = first["a"], copy.deepcopy(project.cues[0].appearance_override)       # e 也用 a 的那個樣式
    style_fields_command(project, ["a", "b"], {"font_size": 72}).redo()
    kept = {style.id for style in project.styles}
    assert first["b"] not in kept and first["b"] not in project.style_recipes
    assert first["a"] in kept and first["a"] in project.style_recipes
    assert {"default", "loud", "guest"} <= kept and all(cue.style_id in kept for cue in project.cues)
    assert look(project)["e"]["font_size"] == 71 and look(project)["a"]["font_size"] == 72
    for size in range(40, 60):
        style_fields_command(project, ["a", "b"], {"font_size": size}).redo()
    assert len(project.styles) == 6                                                          # 三個原有的、e 用的、a 與 b 各一個


def test_the_speakers_own_style_is_never_cleared():
    project = film()
    style_fields_command(project, ["d"], {"font_size": 50}).redo()
    variant = project.cues[3].style_id
    project.speakers[1].style_id = variant
    style_fields_command(project, ["d"], {"font_size": 51}).redo()
    assert variant in {style.id for style in project.styles} and "guest" in {style.id for style in project.styles}


def test_a_changed_preset_still_reaches_captions_that_only_changed_their_size():
    project = film()
    style_fields_command(project, ["b"], {"font_size": 71}).redo()
    assert project.cues[1].base_preset_id == "loud"
    next(style for style in project.styles if style.id == "loud").primary_color = "#FF00FFFF"
    assert (look(project)["b"]["primary_color"], look(project)["b"]["font_size"]) == ("#FF00FFFF", 71)


def test_captions_with_the_same_look_get_the_same_style_but_not_the_same_record():
    project = film()
    project.cues[0].transform, project.cues[1].transform = {"rotation": 5, "note": "a"}, {"rotation": 5, "note": "b"}
    project.cues[1].style_id = project.cues[1].base_preset_id = "default"
    style_fields_command(project, ["a", "b"], {"position_x": 640, "scale_x": 150, "primary_color": "#FF102030"}).redo()
    first, second = project.cues[:2]
    assert first.style_id == second.style_id and (first.transform["note"], second.transform["note"]) == ("a", "b")
    assert first.transform["position_x"] == second.transform["position_x"] == 640 and first.appearance_override == second.appearance_override
    first.transform["position_x"] = 1
    first.appearance_override["primary_color"] = "#FFFFFFFF"
    assert second.transform["position_x"] == 640 and second.appearance_override["primary_color"] == "#FF102030"


def test_nothing_selected_does_nothing():
    project = film()
    assert style_fields_command(project, [], {"font_size": 71}) is None and style_fields_command(project, ["no such caption"], {"font_size": 71}) is None


# ---------------------------------------------------------------- 陰影與發光

def recipe_of(project, name):
    return StyleRecipe.from_dict(project.style_recipes[next(cue.style_id for cue in project.cues if cue.id == name)])


def test_shadow_settings_are_added_to_what_was_there():
    project = film()
    before = look(project)
    project.cues[0].appearance_override = {"shadow": 9.0}
    style_fields_command(project, ["a", "b"], {}, shadow_patch={"offset_x": 6, "offset_y": -8, "opacity": .5, "blur_radius": 3, "color": "#FF445566"}).redo()
    for name in "ab":
        shadow = recipe_of(project, name).outline["shadow"]
        assert (shadow["offset_x"], shadow["offset_y"], shadow["opacity"], shadow["blur_radius"], shadow["enabled"]) == (6, -8, .5, 3, True), name
        assert shadow["strength"] == 8 and next(style for style in project.styles if style.id == next(cue.style_id for cue in project.cues if cue.id == name)).shadow == 8
    assert "shadow" not in project.cues[0].appearance_override                                # 單一數字會把完整設定蓋掉
    assert without(look(project)["b"], "shadow") == without(before["b"], "shadow")
    style_fields_command(project, ["a"], {}, shadow_patch={"opacity": 0}).redo()
    gone = recipe_of(project, "a").outline["shadow"]
    assert gone["enabled"] is False and (gone["offset_x"], gone["offset_y"]) == (6, -8)          # 只是看不見，設定還在
    style_fields_command(project, ["a"], {}, shadow_patch={"opacity": .7}).redo()
    assert recipe_of(project, "a").outline["shadow"]["enabled"] is True and recipe_of(project, "b").outline["shadow"]["opacity"] == .5


def test_glow_can_be_turned_on_and_sized():
    project = film()
    style_fields_command(project, ["a", "b"], {}, glow_patch={"enabled": True, "radius": 14, "color": "#FF00FF00"}).redo()
    for name in "ab":
        glow = recipe_of(project, name).effects["glow"]
        assert glow["enabled"] and glow["radius"] == 14 and glow["strength"] == glow["blur"] == 14 and glow["opacity"] > 0 and glow["color"].upper().endswith("00FF00"), glow
    style_fields_command(project, ["a"], {}, glow_patch={"opacity": 0, "enabled": False}).redo()
    assert not recipe_of(project, "a").effects["glow"]["enabled"]
    style_fields_command(project, ["a"], {}, glow_patch={"enabled": True}).redo()
    again = recipe_of(project, "a").effects["glow"]
    assert again["enabled"] and again["opacity"] > 0 and again["radius"] == 14 and recipe_of(project, "b").effects["glow"]["radius"] == 14


def test_the_colour_of_a_designed_style_follows_the_new_colour():
    project = film()
    project.style_recipes = {**project.style_recipes, "loud": StyleRecipe(name="設計", engine="native", colors={"fill": "#FFAA0000", "accent": "#FF999999"}, motion={"preset": "fade"}).to_dict()}
    style_fields_command(project, ["b"], {"primary_color": "#FF0A0B0C"}).redo()
    recipe = recipe_of(project, "b")
    assert recipe.colors["fill"] == "#FF0A0B0C" and recipe.colors["accent"] == "#FF999999" and recipe.motion.get("preset") == "fade"
    assert project.style_recipes["loud"]["colors"]["fill"] == "#FFAA0000"                      # 樣式庫裡的那份不動


def test_two_different_shadows_of_the_same_strength_stay_two():
    """一句的陰影往右上、另一句往左下，強度一樣；後改的那一句不能把前一句的方向也改掉。"""
    project = film()
    project.cues[1].style_id = project.cues[1].base_preset_id = "default"
    assert without(look(project)["a"]) == without(look(project)["b"]), "兩句原本的樣子一樣"
    ways = {"a": (6, -8), "b": (-6, 8)}
    for name, (x, y) in ways.items():
        style_fields_command(project, [name], {}, shadow_patch={"offset_x": x, "offset_y": y, "opacity": 1, "blur_radius": 0}).redo()
    for name, way in ways.items():
        shadow = recipe_of(project, name).outline["shadow"]
        assert (shadow["offset_x"], shadow["offset_y"]) == way, name
