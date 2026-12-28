"""調整字幕的位置、大小、角度：要求什麼，畫面上就是什麼；沒選到的、沒提到的都不能動。"""
import copy
import random

import pytest

from PySide6.QtGui import QUndoStack

from twobyteasr.caption_style import bulk_transform_preparation as bulk
from twobyteasr.caption_style.caption_layer_transform import GEOMETRY, GeometryBatch, displayed_layer, resolved_values, restore_automatic_layout_command, transform_command
from twobyteasr.caption_style.scoped_transform import transform_plan
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
from twobyteasr.projects.studio_revisions import StudioRevisionStore

LAYERS = ("original", "translation")


@pytest.fixture(autouse=True)
def application():
    from PySide6.QtWidgets import QApplication
    yield QApplication.instance() or QApplication([])


def film(translated=(0, 1, 3), size=(1920, 1080), group=None, **bilingual):
    p = SubtitleProject(media=StudioMedia("沒有.mp4", duration_ms=20_000, width=size[0], height=size[1]),
                        cues=[StudioCue(f"c{number}", number * 2000, number * 2000 + 1500, text) for number, text in enumerate(("今日はいい天気", "短い", "だれも訳していない", "とても長い字幕がここに入ります", "今日はいい天気"))],
                        generation_metadata={"translations": {f"c{number}": f"第{number}句的譯文" for number in translated}},
                        studio_state={"bilingual": {"mode": "bilingual", **bilingual}})
    p.render_settings.update(play_res_x=size[0], play_res_y=size[1])
    if group:
        p.studio_state["caption_group_transform"] = group
    p.validate()
    return p


KINDS = [{}, dict(layout="ink_v1"), dict(layout="ink_v1", order="original_first"), dict(size=(1080, 1920), layout="ink_v1"), dict(group=dict(dx=12., dy=-8., sx=1.2, sy=1.1), layout="ink_v1"), dict(mode="original")]
NAMES = ["old layout", "compact", "original on top", "upright", "moved as a group", "one language"]


def everything(p):
    return {(cue.id, layer): resolved_values(p, cue, layer) for cue in p.cues for layer in LAYERS}


def content(p):
    return [(cue.id, cue.text, cue.start_ms, cue.end_ms, cue.style_id, cue.effect_id) for cue in p.cues], copy.deepcopy(p.generation_metadata), copy.deepcopy(p.studio_state.get("bilingual"))


def alike(first, second):
    return (first is None) == (second is None) and (first is None or all(first[key] == pytest.approx(second[key], abs=.02) for key in GEOMETRY) and first["scale_link"] == second["scale_link"])


@pytest.mark.parametrize("kind", KINDS, ids=NAMES)
@pytest.mark.parametrize("layer", LAYERS)
def test_the_picture_shows_exactly_what_was_asked(kind, layer):
    p = film(**kind)
    before, said = everything(p), content(p)
    asked = dict(position_x=640.5, position_y=333., rotation=-17., scale_x=140., scale_y=60., font_size=52., anchor_x=.25, anchor_y=.75)
    stack = QUndoStack()
    stack.push(transform_command(p, ["c0", "c2"], layer, asked))
    after = everything(p)
    other = LAYERS[1 - LAYERS.index(layer)]
    assert {key: after["c0", layer][key] for key in asked} == pytest.approx(asked, abs=.02)
    shown = displayed_layer(p, p.cues[0], layer)
    assert shown is not None and content(p) == said
    for identity in ("c1", "c3", "c4"):
        assert all(alike(after[identity, name], before[identity, name]) for name in LAYERS), identity
    assert (after["c2", "translation"] is None) and (layer == "original") == (after["c2", "original"]["position_x"] == pytest.approx(640.5, abs=.02))
    fixed = ("scale_x", "scale_y", "rotation", "font_size", "anchor_x", "anchor_y")                # 另一行可能因為排版跟著移位，但樣子不變
    assert {key: after["c0", other][key] for key in fixed} == pytest.approx({key: before["c0", other][key] for key in fixed}, abs=.02)
    stack.undo()
    assert all(alike(value, before[key]) for key, value in everything(p).items()) and content(p) == said
    stack.redo()
    assert all(alike(value, after[key]) for key, value in everything(p).items())


@pytest.mark.parametrize("changes", [dict(position=1), dict(position_x=float("nan")), dict(position_x="5"), dict(position_y=True), dict(anchor_x=1.01), dict(anchor_y=-.01), dict(scale_x=0), dict(scale_y=-5.), dict(font_size=0), dict(scale_link=1), dict(rotation=float("inf"))], ids=str)
def test_a_wrong_value_changes_nothing(changes):
    p = film()
    before = copy.deepcopy(p.to_dict())
    for language in (*LAYERS, "linked"):
        with pytest.raises(ValueError):
            transform_command(p, ["c0"], language, changes)
        with pytest.raises(ValueError):
            transform_plan(p, ["c0"], language, changes)
    with pytest.raises(ValueError):
        transform_command(p, ["c0"], "third", dict(position_x=1.))
    assert p.to_dict() == before


def test_width_and_height_stay_in_proportion_only_while_linked():
    p = film(layout="ink_v1")
    transform_command(p, ["c0"], "original", dict(scale_x=80., scale_y=40.)).redo()
    transform_command(p, ["c0"], "original", dict(scale_x=120.)).redo()
    now = resolved_values(p, p.cues[0], "original")
    assert (now["scale_x"], now["scale_y"]) == pytest.approx((120., 60.))
    transform_command(p, ["c0"], "original", dict(scale_y=30.)).redo()
    now = resolved_values(p, p.cues[0], "original")
    assert (now["scale_x"], now["scale_y"]) == pytest.approx((60., 30.))
    transform_command(p, ["c0"], "original", dict(scale_link=False)).redo()
    transform_command(p, ["c0"], "original", dict(scale_x=90.)).redo()
    now = resolved_values(p, p.cues[0], "original")
    assert (now["scale_x"], now["scale_y"], now["scale_link"]) == (90., 30., False)


@pytest.mark.parametrize("kind", KINDS, ids=NAMES)
def test_putting_it_back_leaves_no_trace(kind):
    p = film(**kind)
    p.cues[1].transform = {"language_layers": {"translation": {"opacity": .5, "position_x": 40.}}}
    p.validate()
    clean = film(**kind)
    before = copy.deepcopy(p.cues[0].transform)
    transform_command(p, ["c0", "c1"], "linked", dict(position_x=300., rotation=20., font_size=40.)).redo()
    transform_command(p, ["c0", "c1"], "original", {}, reset=True).redo()
    assert "original" not in p.cues[0].transform.get("language_layers", {}) and resolved_values(p, p.cues[0], "translation")["rotation"] == 20.
    transform_command(p, ["c0", "c1"], "linked", {}, reset=True).redo()
    assert p.cues[0].transform == before and alike(resolved_values(p, p.cues[0], "original"), resolved_values(clean, clean.cues[0], "original"))
    assert p.cues[1].transform == {"language_layers": {"translation": {"opacity": .5}}}            # 透明度不是位置，不能一起清掉
    assert transform_command(p, ["c0"], "linked", {}, reset=True) is None and transform_command(p, ["nobody"], "original", dict(position_x=1.)) is None


def test_back_to_the_automatic_places_keeps_size_and_angle():
    p = film(layout="ink_v1")
    wanted = everything(p)
    transform_command(p, ["c0", "c1", "c2"], "linked", dict(position_x=200., position_y=300., rotation=9., anchor_x=.1, anchor_y=.2)).redo()
    untouched = copy.deepcopy(p.cues[2].transform)
    restore_automatic_layout_command(p, ["c0", "c2"]).redo()
    now = resolved_values(p, p.cues[0], "original")
    assert p.cues[2].transform == untouched                                                       # 沒有譯文的那句沒有「雙語自動排列」
    assert now["rotation"] == 9. and now["position_x"] == pytest.approx(wanted["c0", "original"]["position_x"]) and now["anchor_x"] == wanted["c0", "original"]["anchor_x"]
    assert resolved_values(p, p.cues[1], "original")["position_x"] == pytest.approx(200., abs=.02)
    assert restore_automatic_layout_command(p, ["c0"]) is None


def test_a_drag_is_one_step_and_two_drags_are_two():
    p, stack = film(), QUndoStack()
    start = resolved_values(p, p.cues[0], "original")
    for x in (400., 410., 420.):
        stack.push(transform_command(p, ["c0"], "original", dict(position_x=x), merge_token="first"))
    assert stack.count() == 1
    stack.push(transform_command(p, ["c0"], "original", dict(position_x=500.), merge_token="second"))
    assert stack.count() == 2
    stack.push(transform_command(p, ["c0"], "original", dict(position_x=510.)))
    stack.push(transform_command(p, ["c0"], "original", dict(position_x=520.)))
    assert stack.count() == 4
    seen = []
    while stack.canUndo():
        stack.undo()
        seen.append(resolved_values(p, p.cues[0], "original")["position_x"])
    assert seen == pytest.approx([510., 500., 420., start["position_x"]])


@pytest.mark.parametrize("kind", KINDS, ids=NAMES)
def test_measuring_many_at_once_equals_measuring_each(kind):
    p, pick = film(**kind), random.Random(4)
    for cue in p.cues:
        if pick.random() < .7:
            command = transform_command(p, [cue.id], pick.choice((*LAYERS, "linked")), pick.choice((dict(position_x=pick.uniform(100, 900)), dict(scale_x=pick.uniform(50, 150)), dict(font_size=44.), dict(position_x=1., position_y=2., rotation=3., scale_x=50., scale_y=60., anchor_x=0., anchor_y=1.))))
            assert command is not None or cue.id in ("c2", "c4")                                       # 只有沒譯文的那兩句可能沒事可做
            if command is not None:
                command.redo()
    batch = GeometryBatch(p)
    for _round in range(2):
        for cue in p.cues:
            for layer in LAYERS:
                assert alike(batch.values(cue, layer), resolved_values(p, cue, layer)), (cue.id, layer)
    batch.values(p.cues[0], "original")["position_x"] = -999.
    assert batch.values(p.cues[0], "original")["position_x"] != -999.


# ---------------------------------------------------------------- 大量字幕：在背景算好再一次套用

@pytest.mark.parametrize("kind", KINDS, ids=NAMES)
@pytest.mark.parametrize("language", ["original", "translation", "linked"])
def test_the_prepared_answer_is_the_ordinary_one(kind, language):
    p = film(**kind)
    p.generation_metadata["recognition_result"] = {"big": list(range(50))}
    ids = [cue.id for cue in p.cues if cue.id != "c2"]
    revision = StudioRevisionStore(p).render
    for changes, mode in ((dict(position_x=500., scale_x=70.), "absolute"), (dict(position_y=930.), "delta"), (dict(scale_y=130.), "ratio")):
        answer = bulk.prepare_plan_job((revision, ids, language, changes, dict(mode=mode, reference_id="c1", reset=False, inspect_geometry=True, remember=True)))
        expected = transform_plan(p, ids, language, changes, mode=mode, reference_id="c1") or {}
        changed = {cue.id: expected[cue.id] for cue in p.cues if cue.id in expected and expected[cue.id] != cue.transform}
        assert {key: bulk.thaw_json(after) for key, (_before, after) in answer["entries"].items()} == changed and changed
        done = copy.deepcopy(p)
        for cue in done.cues:
            cue.transform = copy.deepcopy(changed.get(cue.id, cue.transform))
        first, mixed = bulk.summarize_geometry(done, [cue for cue in done.cues if cue.id in ids], language)
        assert alike(answer["inspector"][0], first) and answer["inspector"][1] == mixed
        assert all(alike(answer["geometry"][key]["original"], resolved_values(p, cue, "original")) for cue in p.cues if (key := cue.id) in answer["geometry"])


def test_what_the_panel_says_about_many_captions():
    p = film(translated=(0, 1))
    for number, x in enumerate((300., 300.0005, 300.01)):
        transform_command(p, [f"c{number}"], "original", dict(position_x=x, position_y=100., rotation=5. * number)).redo()
    first, mixed = bulk.summarize_geometry(p, p.cues[:2], "original")
    assert first["position_x"] == 300. and "position_x" not in mixed and "position_y" not in mixed and "rotation" in mixed
    assert "position_x" in bulk.summarize_geometry(p, p.cues[:3], "linked")[1]
    revision = StudioRevisionStore(p).render
    assert bulk.prepare_summary_job((revision, ("c0", "gone", "c1"), "original"))[1] == mixed
    measured = bulk.prepare_geometry_job((revision, ("c0", "gone", "c2")))
    assert set(measured) == {"c0", "c2"} and measured["c2"]["translation"] is None and alike(measured["c0"]["translation"], resolved_values(p, p.cues[0], "translation"))
    assert bulk.summarize_geometry(p, [p.cues[2]], "translation") == (None, set()) and bulk.summarize_geometry(p, [], "original") == (None, set())
