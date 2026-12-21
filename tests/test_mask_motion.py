"""Object outlines -> motion card -> parent, including cutout tracks."""
import numpy as np
import pytest
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from twobyteasr.timeline import parenting
from twobyteasr.timeline.mask_motion import transform_keys
from twobyteasr.timeline.object_masks import Key, ObjectMask, Shape, extract_command, mask_command
from twobyteasr.timeline.video_keyframes import MOTION
from tests.test_parenting import clip, project, corners, find, same
from tests.test_w2e_object_mask_and_tracking import await_gui
from tests.studio_layers import studio


@pytest.fixture
def studio_masks(tmp_path, monkeypatch):
    with studio(tmp_path, monkeypatch) as page:
        page._seek(0.)
        page.object_mask_button.click()
        control = page.video.object_masks
        await_gui(lambda: control.target and control.canvas.isVisible())
        yield page, control


def moving():
    return ObjectMask("m", tuple(Key(t, Shape.box('rect', box)) for t, box in (
        (0, (.1, .3, .3, .5)), (400, (.4, .4, .7, .7)), (800, (.5, .4, .9, .8)))), end_ms=900)


def test_axes_and_source_clock():
    p = project(clip("a", source_in_ms=400, source_out_ms=1000, timeline_in_ms=500,
                     timeline_out_ms=800, playback_rate=2.))
    first, keys = transform_keys(p, "a", moving())
    assert first == 500 and keys["scale_x"][-1][1] == pytest.approx(4/3)
    assert keys["position_x"][-1][0] == 200
    assert keys["position_x"][-1][1] == pytest.approx(.7)
    assert set(transform_keys(p, "a", moving(), position=False)[1]) == {"scale_x", "scale_y"}


def test_major_axis_rotation():
    y, x = np.indices((90, 160))
    keys = []
    for i, theta in enumerate(np.deg2rad([70, 90, 110])):
        u = np.cos(theta)*(x-80)+np.sin(theta)*(y-45)
        v = np.cos(theta)*(y-45)-np.sin(theta)*(x-80)
        keys.append(Key(i*200, Shape.bitmap(255*((u/32)**2+(v/10)**2 < 1))))
    _, data = transform_keys(project(clip("a")), "a", ObjectMask("m", tuple(keys)), rotation=True)
    assert data["rotation"][-1][1] == pytest.approx(40, abs=2)
    assert data["scale_y"][-1][1] == pytest.approx(1, abs=.02)


def test_control_and_paste(studio_masks, tmp_path):
    from twobyteasr.timeline.media_generators import CreateGeneratorCommand, GeneratorSpec
    page, controller = studio_masks
    p = page.project
    track, source = controller.target[:2]
    track_id = track.id if hasattr(track, "id") else track
    page.undo_stack.push(mask_command(p, track_id, source.id, "m", moving(), "追踪"))
    controller.select("m")
    panel = controller.panel
    QTest.qWait(300)
    panel.controls["follow_jump"].click()
    QTest.qWait(350)
    assert panel.motion_box.isVisible()
    panel.motion_options["rotation"].setChecked(True)
    panel.controls["motion_copy"].click()
    copied = page._motion_key_clipboard
    assert len(copied) == 5
    if QApplication.platformName() == "windows":
        assert page.windowHandle().isExposed()
        assert page.screen().grabWindow(int(page.winId())).scaledToWidth(1000).save(str(tmp_path / "motion.png"))
        print("Windows", tmp_path / "motion.png")
    count = page.undo_stack.index()
    from PySide6.QtCore import Qt
    QTest.mouseClick(panel.controls["motion_control"], Qt.LeftButton)
    QTest.qWait(100)
    assert page.undo_stack.index() == count+1
    control = page._selected_video_clip()[1]
    assert control.effects[MOTION] == copied
    page.undo_stack.undo()
    assert control.id not in parenting.Family.of(p).clips
    page.undo_stack.redo()
    cmd = CreateGeneratorCommand(p, GeneratorSpec("text", width=144, height=88, duration_ms=900), 0, "")
    page.undo_stack.push(cmd)
    lane, child = next((t,c) for t in p.video_tracks for c in t.clips if c.asset_id == cmd.asset.asset_id)
    page._video_clip_selected(lane.id, child.id)
    page._refresh_video_transform_panel()
    assert page.parent_card.bind(control.id)
    assert not same(corners(p, child.id), corners(p, child.id, 800))
    page.undo_stack.undo()
    page._video_clip_selected(lane.id, child.id)
    page.video_motion_list.refresh(force=True)
    assert page.video_motion_list.stamp == 0
    page.video_motion_list.gestures.shortcut("Ctrl+V")
    assert find(p, child.id).effects[MOTION] == copied
    page.undo_stack.undo()
    page.undo_stack.push(extract_command(p, track_id, source.id, "m")[0])
    matte = next(c for t in p.video_tracks for c in t.clips if c.effects.get("object_masks"))
    page._video_clip_selected(lane.id, child.id)
    before = corners(p, child.id)
    assert page.parent_card.bind(matte.id)
    assert find(p, child.id).effects[parenting.KEY]["kind"] == "mask_anchor"
    assert same(before, corners(p, child.id))
    assert not same(before, corners(p, child.id, 800))
    assert not page.parent_card.tracked.isHidden()
    page._video_transform_committed(lane.id, child.id, dict(position_x=.35, position_y=.4,
                                                             scale_x=.4, scale_y=.4, rotation=15.))
    changed = corners(p, child.id)
    assert not same(changed, before) and not same(changed, corners(p, child.id, 800))
    assert find(p, child.id).effects[parenting.KEY]["mask_id"] == "m"


def test_encoded_tracking(tmp_path):
    import av
    from tests.layer_parity import clip as layer, exported_film, graph_of, playing, write_movie, write_picture
    from tests.test_parenting_render import hang
    app = QApplication.instance() or QApplication([])
    base = write_movie(tmp_path / "base.mkv")
    image = write_picture(tmp_path / "sticker.png")
    _, keys = transform_keys(project(clip("a")), "a", moving(), rotation=True)
    sticker = layer("sticker", {}, dict(position_x=.2, position_y=.4, scale_x=.12, scale_y=.12), asset_id="pic")
    control = layer("control", dict(video_keyframes=keys, fxLayer="adjustment", affectBelow=False))
    graph = hang(graph_of(base, [layer("base"), sticker, control], pictures={"pic": image}), "sticker", "control")
    target = write_movie(tmp_path / "tracked.mkv", picture=lambda i: exported_film(graph, i*40).astype(np.uint8))
    with av.open(str(target)) as container:
        frames = [f.to_ndarray(format="rgb24").astype(np.int16) for f in container.decode(video=0)]
    assert len(frames) == 25
    for index in (0, 10, 20):
        preview = playing(graph, index*40)
        assert np.abs(frames[index]-preview).mean() < .4
        y, x = np.nonzero((frames[index][:, :, 1] > 248) & (frames[index][:, :, 0] < 12))
        assert len(x) and np.mean(x)/480 == pytest.approx([.2, .55, .7][index//10], abs=.07)
    print("Film", target, app.platformName())
