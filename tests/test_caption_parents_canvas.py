"""Bound captions on the Studio canvas: they follow a parent that is being dragged and stay under the pointer."""
import time

import numpy as np
import pytest
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication

from twobyteasr.caption_style import caption_parents
from twobyteasr.caption_style.caption_layer_transform import resolved_values
from twobyteasr.caption_style.style_recipe import RecipeRoute
from twobyteasr.caption_style.visual_snapshot import build_visual_cue_snapshot
from twobyteasr.projects.studio_project import StudioCue
from twobyteasr.rendering.caption_playback_cache import PreparedCaption
from twobyteasr.rendering.caption_scene import SceneRasterizer

from .studio_layers import add_adjustment, studio
from .test_caption_parents import film, keyed, null

WIDTH, HEIGHT = 960, 540


@pytest.fixture(scope='module', autouse=True)
def app():
    return QApplication.instance() or QApplication([])


def pixels(image):
    image = image.convertToFormat(QImage.Format.Format_RGBA8888_Premultiplied)
    return np.ndarray((image.height(), image.width(), 4), np.uint8, image.constBits(), strides=(image.bytesPerLine(), 4, 1)).astype(int)


def live(project, ms, **options):
    """The scene raster of the first caption, as the canvas shows it."""
    snapshot = build_visual_cue_snapshot(project, 'a', width=WIDTH, height=HEIGHT)
    prepared = PreparedCaption(snapshot, snapshot.stable_hash(), RecipeRoute('native', ()),
                               follow=caption_parents.Carriers(project).of('a'))
    renderer = SceneRasterizer()
    try:
        image, rows = renderer.frame([('a', prepared)], ms, WIDTH, HEIGHT, **options)
    finally:
        renderer.close()
    return snapshot, image, rows[0]


@pytest.mark.parametrize('moved', [dict(position_x=.7), dict(rotation=30.), dict(scale_x=1.6, scale_y=1.6)])
def test_the_canvas_shows_the_same_pixels_as_the_still_export(moved):
    from twobyteasr.rendering.caption_pose import carried_still
    project = film()
    caption_parents.bind(project, ['a'], 'null', 1000)
    for name, value in moved.items():
        setattr(null(project).transform, name, value)
    snapshot, image, row = live(project, 1500)
    carrier = caption_parents.Carriers(project).of('a')
    exported = carried_still(snapshot, 0., carrier, 1500, width=WIDTH, height=HEIGHT)
    assert np.abs(pixels(image)-pixels(exported)).max() <= 2
    own = resolved_values(project, project.cues[0], 'original')
    expected = carrier.pose(own, 1500)
    assert row['position'] == pytest.approx([expected['position_x'], expected['position_y']], abs=.5)


def test_a_moving_parent_is_drawn_for_every_moment():
    project = film(effects=keyed(position_x=((0, .5), (10000, 1.5))))
    caption_parents.bind(project, ['a'], 'null', 1000)
    centres = []
    for ms in (1000, 2000, 2500):
        _snapshot, image, _row = live(project, ms)
        shown = pixels(image)[..., 3].any(axis=0).nonzero()[0]
        centres.append((shown[0]+shown[-1])/2)
    assert np.diff(centres) == pytest.approx([.1*WIDTH, .05*WIDTH], abs=1.5)


def until(condition, seconds=8.):
    limit = time.perf_counter()+seconds
    while time.perf_counter() < limit:
        QApplication.processEvents()
        if condition():
            return True
        time.sleep(.005)
    return False


def shown_at(page, sample=lambda row: row['position']):
    """Where the last published scene has the caption (project pixels)."""
    scene = page._caption_scene
    assert until(lambda: scene.token is not None and getattr(scene, 'last_result_token', None) == scene.token
                 and scene.trace()['cue_pixels']), (scene.token, scene.failures, scene.metrics[-1:])
    return sample(scene.trace()['cue_pixels'][0])


@pytest.fixture
def bound(tmp_path, monkeypatch):
    """A Studio page whose caption hangs on a control layer; the playhead is on the caption."""
    with studio(tmp_path, monkeypatch, cues=[StudioCue('cue', 0, 900, '跟随父级')]) as page:
        track, layer = add_adjustment(page)
        page.select_cue('cue')
        page.undo_stack.push(caption_parents.bind_command(page.project, ['cue'], layer.id, 0, changed=page._changed))
        assert until(lambda: getattr(page, '_caption_scene', None) is not None)
        yield page, track, layer


def test_a_caption_follows_the_parent_that_is_being_dragged(bound, monkeypatch):
    page, track, layer = bound
    width, height = (page.project.render_settings[name] for name in ('play_res_x', 'play_res_y'))
    x, y = shown_at(page)
    withdrawn = []
    monkeypatch.setattr(page.video, 'remove_compositor_overlay', lambda overlay, **_options: withdrawn.append(overlay))
    values = dict(position_x=.5, position_y=.5, scale_x=1., scale_y=1., rotation=0.)
    for step in (.02, .05, .1):
        page._video_transform_previewed(track.id, layer.id, dict(values, position_x=.5+step, position_y=.5-step))
        assert shown_at(page) == pytest.approx([x+step*width, y-step*height], abs=.6)
    assert page.video.ADVANCED_OVERLAY_ID not in withdrawn      # the caption never blinks while it follows
    page._video_transform_committed(track.id, layer.id, dict(values, position_x=.6, position_y=.4))
    assert until(lambda: shown_at(page) == pytest.approx([x+.1*width, y-.1*height], abs=.6))
    page.undo_stack.undo()
    assert until(lambda: shown_at(page) == pytest.approx([x, y], abs=.6)), shown_at(page)
    page.undo_stack.redo()
    assert until(lambda: shown_at(page) == pytest.approx([x+.1*width, y-.1*height], abs=.6)), shown_at(page)


def test_a_dragged_caption_goes_back_on_the_canvas_too(bound):
    # The project went back and the picture did not: a step that puts back whole rows said it knew every caption
    # it changed, and named none.
    page, _track, _layer = bound
    page.undo_stack.undo()                              # no parent: the most ordinary caption there is
    page.caption_transform_panel.sync_overlay()
    x, y = shown_at(page)
    page._position_overlay_interaction_started()
    page._position_overlay_committed(round(x)+60, round(y)-40)
    assert until(lambda: shown_at(page) == pytest.approx([x+60, y-40], abs=1.5)), shown_at(page)
    for step, place in (('undo', [x, y]), ('redo', [x+60, y-40]), ('undo', [x, y])):
        getattr(page.undo_stack, step)()
        assert until(lambda: shown_at(page) == pytest.approx(place, abs=1.5)), (step, shown_at(page))


def test_a_bound_caption_stays_under_the_pointer(bound):
    page, track, layer = bound
    page._video_transform_committed(track.id, layer.id, dict(position_x=.4, position_y=.45, scale_x=.5, scale_y=.5, rotation=90.))
    page.caption_transform_panel.sync_overlay()
    overlay = page.position_overlay
    x, y = shown_at(page)
    assert (overlay.position_x, overlay.position_y) == pytest.approx((x, y), abs=1)
    page._position_overlay_interaction_started()
    page._position_overlay_moved(round(x)+60, round(y)-40)
    assert shown_at(page) == pytest.approx([x+60, y-40], abs=1.5)
    page._position_overlay_committed(round(x)+60, round(y)-40)
    assert until(lambda: shown_at(page) == pytest.approx([x+60, y-40], abs=1.5)), shown_at(page)
    # The parent is turned by 90 degrees and half as big, so the caption's own values moved by twice as much, turned.
    page.undo_stack.undo()
    assert until(lambda: shown_at(page) == pytest.approx([x, y], abs=1.)), shown_at(page)


def test_a_caption_follows_the_number_boxes_of_its_parent(bound):
    from .studio_layers import select
    page, track, layer = bound
    width = page.project.render_settings['play_res_x']
    x, y = shown_at(page)
    select(page, track, layer)
    page.video_position_x.setValue(60.)         # typing: shown at once, stored when the box is left
    assert layer.transform.position_x == .5
    assert shown_at(page) == pytest.approx([x+.1*width, y], abs=.6)
    page.video_position_x.setValue(50.)
    page._video_transform_control_committed()   # nothing changed in the end
    assert shown_at(page) == pytest.approx([x, y], abs=.6)
