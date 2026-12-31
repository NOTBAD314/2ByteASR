"""Regression coverage for the single-source Studio portrait entry."""
from dataclasses import replace

import numpy as np
import pytest
from PySide6.QtWidgets import QApplication

from twobyteasr.caption_style import dual_view
from twobyteasr.media.smart_object_mask import absent_shape
from twobyteasr.studio import project_canvas
from twobyteasr.timeline.object_masks import Key, ObjectMask, Shape
from .test_studio_portrait_layout import page_for, project

RIGHT = (.77, .6, .97, .96)
LEFT = (.04, .08, .24, .44)


@pytest.fixture(scope="module", autouse=True)
def app():
    yield QApplication.instance() or QApplication([])


def box(ms, rect, manual=True):
    return Key(ms, Shape.box("rect", rect), manual)


def absent(ms):
    return Key(ms, absent_shape((320, 180)), False)


def effects(*keys):
    mask = ObjectMask("inset", keys, end_ms=3000)
    return {"dual_view": {"mask": mask.id, "size": [1080, 1920], "version": 1},
            "object_masks": [mask.to_dict()]}


def test_gap_never_animates_to_the_origin_or_looks_ahead():
    fx = effects(box(0, RIGHT), absent(100), absent(300), box(400, LEFT))
    for ms in (0, 25, 99.9, 100, 150, 299, 300, 310, 399.9):
        assert dual_view.region(fx, ms) == pytest.approx(RIGHT), ms
    assert dual_view.region(fx, 400) == pytest.approx(LEFT)
    assert dual_view.region(fx, 2999) == pytest.approx(LEFT)


def test_zero_bitmap_is_a_tracking_gap_at_either_end():
    fx = effects(absent(0), absent(100), box(300, RIGHT), absent(900))
    for ms in (-1, 0, 120, 299, 300, 600, 899, 900, 2100):
        assert dual_view.region(fx, ms) == pytest.approx(RIGHT), ms


def test_missing_or_invalid_geometry_does_not_fabricate_a_crop():
    with pytest.raises(ValueError, match="重新框选"):
        dual_view.region(effects(absent(0), absent(200)), 0)
    with pytest.raises(ValueError):
        dual_view.region(effects(box(0, RIGHT), box(100, (0, 0, 0, 0))), 100)
    fx = effects(box(0, RIGHT))
    fx["object_masks"].clear()
    with pytest.raises(ValueError, match="重新框选"):
        dual_view.region(fx, 0)


def test_visible_keys_still_use_source_time_and_easing():
    fx = effects(box(10, RIGHT), replace(box(100, RIGHT), ease="ease-in"), box(300, LEFT))
    from twobyteasr.timeline.object_masks import eased
    for ms in (100, 101, 151.75, 200, 298.9, 300):
        t = eased((ms - 100) / 200, "ease-in")
        assert dual_view.region(fx, ms) == pytest.approx([a + t * (b - a) for a, b in zip(RIGHT, LEFT)])


def samples(*, inset=True, second=False, hud=False, text=False):
    a = np.zeros((180, 320, 3), dtype=np.uint8)
    if inset:
        a[112:, 240:] = (23, 138, 166)
    if second:
        a[:68, :80] = (23, 138, 166)
    b = a.copy()
    if inset:
        b[132:156, 264:288] = 245
    if second:
        b[24:48, 32:56] = 245
    if hud:
        b[45:102, 110:206] = 222
    if text:
        b[148:157, 40:224] = 217
    return [a, b, a, b, a]


@pytest.mark.parametrize("xflip,yflip", [(False, False), (False, True), (True, False), (True, True)])
def test_larger_central_hud_cannot_displace_a_bordered_corner(xflip, yflip):
    frames = [np.flip(a, axis=tuple(k for k, v in ((0, yflip), (1, xflip)) if v))
              for a in samples(hud=True)]
    target = (0 if xflip else .75, 0 if yflip else 112 / 180,
              .25 if xflip else 1, 68 / 180 if yflip else 1)
    assert dual_view.motion_region(frames) == pytest.approx(target, abs=.008)


def test_no_winner_for_two_equally_plausible_insets():
    assert dual_view.motion_region(samples(second=True)) is None


def test_unbounded_hud_and_subtitle_bar_need_manual_selection():
    assert dual_view.motion_region(samples(inset=False, hud=True)) is None
    assert dual_view.motion_region(samples(inset=False, text=True)) is None
    assert dual_view.motion_region(samples(text=True)) == pytest.approx((.75, 112 / 180, 1, 1), abs=.008)


def test_motion_before_a_hard_cut_cannot_label_a_still_new_shot():
    a, b = samples()[:2]
    new = np.full_like(a, 244)
    assert dual_view.motion_region([a, b, new, new, new]) is None
    assert dual_view.motion_region([new, new, new, b, a]) is None


def test_follow_keeps_the_confirmed_region_and_later_manual_corrections():
    page = page_for(project())
    page.project.cues.clear()
    project_canvas.apply_layout(page, "9:16", "dual", host=RIGHT)
    clip = page.project.video_tracks[0].clips[0]
    original = ObjectMask.from_dict(clip.effects["object_masks"][0])
    edited = original.with_keys([box(1200, (.74, .6, .94, .96))])
    clip.effects["object_masks"] = [edited.to_dict()]
    before = project_canvas._layout_state(page.project)
    project_canvas.apply_layout(page, "9:16", "follow")
    assert clip.effects.get("object_masks") == [edited.to_dict()]
    assert "dual_view" not in clip.effects
    assert page.project.studio_state["portrait_canvas"]["generated"]
    page.undo_stack.undo()
    assert project_canvas._layout_state(page.project) == before
    page.undo_stack.redo()
    assert clip.effects["object_masks"] == [edited.to_dict()]


def test_lock_and_failed_commit_leave_manual_key_and_history_unchanged(monkeypatch):
    page = page_for(project())
    project_canvas.apply_layout(page, "9:16", "dual", host=RIGHT)
    track = page.project.video_tracks[0]
    for locked in (True, False):
        track.locked = locked
        before = project_canvas._layout_state(page.project)
        position = page.undo_stack.index()
        if locked:
            with pytest.raises(ValueError, match="锁定"):
                project_canvas.apply_layout(page, "9:16", "dual", host=LEFT)
        else:
            def fail(*args):
                raise RuntimeError("injected geometry failure")
            monkeypatch.setattr(dual_view, "bind", fail)
            with pytest.raises(RuntimeError, match="injected"):
                project_canvas.apply_layout(page, "9:16", "dual", host=LEFT)
        assert page.undo_stack.index() == position
        assert project_canvas._layout_state(page.project) == before


@pytest.mark.parametrize("broken", [False, True])
def test_low_confidence_hint_keeps_manual_path_and_no_history(monkeypatch, broken):
    from types import SimpleNamespace
    from PySide6.QtGui import QImage
    from PySide6.QtWidgets import QWidget
    from twobyteasr.studio import host_selection
    from twobyteasr.exports import frame_export

    page = page_for(project())
    page.video = QWidget()
    page.video.resize(640, 360)
    page.timeline = SimpleNamespace(playhead_ms=500)
    page._multitrack_preview_layers = lambda ms: [
        dict(source_path="synthetic.mkv", source_ms=ms, source_in_ms=0, source_out_ms=3000)]
    messages = []
    page._show_studio_hint = messages.append
    frame = QImage(320, 180, QImage.Format_RGB888)
    frame.fill(0)
    calls = []

    def decode(path, second):
        calls.append(second)
        if broken and len(calls) > 1:
            raise OSError("injected sampling failure")
        return frame, {}

    monkeypatch.setattr(frame_export, "decode_frame", decode)
    before = project_canvas._layout_state(page.project)
    host_selection.begin(page, True)
    picker = page.host_picker
    try:
        assert picker.box is None and picker.confirm.isHidden()
        assert "拖框" in picker.note and "运动" in picker.note
        assert ("失败" if broken else "不确定") in messages[-1]
        assert "拖框" in messages[-1]
        assert project_canvas._layout_state(page.project) == before
        assert not page.undo_stack.count()
        picker.box = RIGHT
        page.project.video_tracks[0].clips[0].enabled = False
        picker.commit()
        assert "工程已改变" in messages[-1]
        assert not page.undo_stack.count()
    finally:
        picker.close()
        page.video.close()
