"""A number box that nobody changed stands for the exact value behind it (2026-12-12)."""
import pytest

from tests.test_motion_workflow_ui import close, make_page
from tests.test_studio_transform_controls import video_graph
from twobyteasr.studio.video_keyframe_editor import MOTION


@pytest.fixture
def opened(tmp_path):
    _app, page = make_page(tmp_path)
    track, clip = video_graph(page)
    track.locked = False
    yield page, track, clip
    close(page)


def _show(page, track, clip):
    page.timeline.selected_video_track_id = track.id
    page.timeline.selected_video_clip_id = clip.id
    page._refresh_video_transform_panel()


def _live(page):
    return page.project.video_tracks[0].clips[0]


def test_turning_a_clip_whose_scale_is_animated_writes_no_scale_key(opened):
    page, track, clip = opened
    curves = {key: [[0, 1.0, 'linear'], [3000, 1.23457, 'linear']] for key in ('scale_x', 'scale_y')}
    clip.effects = dict(clip.effects or {}, **{MOTION: curves})
    page.timeline.set_playhead(1234) if hasattr(page.timeline, 'set_playhead') else setattr(page.timeline, 'playhead_ms', 1234)
    _show(page, track, clip)
    page.video_rotation.setValue(15)
    page.video_rotation.editingFinished.emit()
    assert _live(page).transform.rotation == 15
    assert _live(page).effects[MOTION] == curves


def test_turning_a_clip_keeps_a_scale_finer_than_its_box_shows(opened):
    page, track, clip = opened
    clip.transform.scale_x = clip.transform.scale_y = 1 / 3
    _show(page, track, clip)
    assert page.video_scale_x.value() == 33.3
    page.video_rotation.setValue(15)
    page.video_rotation.editingFinished.emit()
    assert _live(page).transform.scale_x == _live(page).transform.scale_y == 1 / 3


def test_a_scale_that_was_typed_is_the_one_written(opened):
    page, track, clip = opened
    clip.transform.scale_x = clip.transform.scale_y = 1 / 3
    _show(page, track, clip)
    page.video_scale_link.setChecked(False)
    page.video_scale_x.setValue(40)
    page.video_scale_x.editingFinished.emit()
    assert _live(page).transform.scale_x == .4 and _live(page).transform.scale_y == 1 / 3
