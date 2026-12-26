"""只轉動畫面，不可以動到縮放動畫（歷史問題 F30）。

縮放在 0 秒到 2 秒由 80% 放大到 120%。播放頭停在中間轉動，縮放的關鍵幀與每一刻的大小都要維持原樣。
"""
import copy

import pytest

from tests.test_layer_cards import current, select, studio
from tests.test_motion_workflow_ui import close, make_page
from twobyteasr.caption_style.caption_keyframes import layer, shown
from twobyteasr.studio.video_keyframe_editor import MOTION
from twobyteasr.studio.video_property_keys import shown_transform

GROWING = [[0, 80.0, "linear"], [2000, 120.0, "linear"]]


@pytest.fixture
def caption_page(tmp_path):
    _app, page = make_page(tmp_path)
    page.style_scope.setCurrentIndex(page.style_scope.findData("current"))
    page.select_cue("a")
    page.project.cues[0].transform = {"language_layers": {"original": {
        "keyframes": {"scale_x": copy.deepcopy(GROWING), "scale_y": copy.deepcopy(GROWING)}}}}
    page._changed()
    page.timeline.set_playhead(1000)
    page.caption_transform_panel.refresh()
    yield page
    close(page)


def caption_curves(page):
    return layer(page.project.cues[0], "original").get("keyframes", {})


def caption_sizes(page):
    return [shown(page.project.cues[0], "original", {}, moment)["scale_x"] for moment in (0, 500, 1000, 1500, 2000)]


@pytest.mark.parametrize("rotation_is_animated", [False, True])
def test_turning_a_caption_keeps_its_growth(caption_page, rotation_is_animated):
    page = caption_page
    panel = page.caption_transform_panel
    if rotation_is_animated:
        page.timeline.set_playhead(0)
        panel.key_buttons["rotation"].toggle()
        page.timeline.set_playhead(1000)
    curves, sizes, count = copy.deepcopy(caption_curves(page)), caption_sizes(page), page.undo_stack.count()
    assert sizes == pytest.approx([80, 90, 100, 110, 120])

    panel.edit("rotation", 30.0)
    panel.finish_field("rotation")

    after = caption_curves(page)
    assert after["scale_x"] == curves["scale_x"] and after["scale_y"] == curves["scale_y"]
    assert caption_sizes(page) == sizes
    assert set(after) == set(curves)
    assert panel.current_values(page.project.cues[0], "original")["rotation"] == pytest.approx(30)
    assert page.undo_stack.count() == count + 1
    page.undo_stack.undo()
    assert caption_curves(page) == curves


@pytest.mark.parametrize("rotation_is_animated", [False, True])
def test_turning_a_clip_keeps_its_growth(tmp_path, monkeypatch, rotation_is_animated):
    with studio(tmp_path, monkeypatch) as page:
        track = page.project.video_tracks[0]
        clip = track.clips[0]
        length = clip.source_out_ms - clip.source_in_ms
        growing = [[clip.source_in_ms, 0.8, "linear"], [clip.source_out_ms, 1.2, "linear"]]
        curves = {"scale_x": growing, "scale_y": copy.deepcopy(growing)}
        if rotation_is_animated:
            curves["rotation"] = [[clip.source_in_ms, 0.0, "linear"]]
        clip.effects = {**(clip.effects or {}), MOTION: copy.deepcopy(curves)}
        select(page, track, clip)
        page.timeline.set_playhead(clip.timeline_in_ms + length // 4)
        before = shown_transform(page, clip)
        assert before["scale_x"] == pytest.approx(0.9, abs=0.01)

        # 畫布放開旋轉把手時送出的是整組數值，不是只有旋轉。
        page._video_transform_committed(track.id, clip.id, {**before, "rotation": 30.0})

        after = current(page)
        assert after.effects[MOTION]["scale_x"] == curves["scale_x"]
        assert after.effects[MOTION]["scale_y"] == curves["scale_y"]
        assert set(after.effects[MOTION]) == set(curves)
        assert shown_transform(page, after) == pytest.approx({**before, "rotation": 30.0})
        page.undo_stack.undo()
        assert current(page).effects[MOTION] == curves
