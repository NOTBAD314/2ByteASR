"""2026-12-10: the crop as an ellipse or a pen path, kept or cut out, drawn on the picture.

Old projects (no ``shape`` / ``path`` / ``invert``) keep their values and pixels; the four painters
(paused monitor, playback thread, colour snapshot, export) agree on every shape; the 裁剪 card and
the canvas editor write one undo step per change.
"""
import numpy as np
import pytest
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QImage, QKeyEvent, QMouseEvent
from PySide6.QtWidgets import QApplication

from twobyteasr.playback import crop_shape, layer_crop
from tests.layer_parity import (FILM_PAINTERS, SIZE, all_painters, assert_same, clip, exported, graph_of,
                                write_movie)
from tests.studio_layers import planted

TRIANGLE = [[.2, .15], [.85, .3], [.45, .9]]
# A closed curve with real handles (a rounded blob), as the pen leaves it after a few drags.
BLOB = [[.3, .2, .2, .25, .4, .15], [.8, .35, .75, .2, .85, .5], [.6, .85, .75, .9, .45, .8], [.2, .6, .25, .8, .15, .4]]


@pytest.fixture(scope='module')
def movie(tmp_path_factory):
    return write_movie(tmp_path_factory.mktemp('shapes')/'pattern.mkv')


def crop(**values):
    return dict(layer_crop.DEFAULT, **values)


def alpha_of(value, size=(240, 135), editing=False, draft=False):
    width, height = size
    pixels = np.full((height, width, 4), 255, np.uint8)
    image = QImage(pixels.data, width, height, width*4, QImage.Format_ARGB32)
    effects = {'crop': value}
    if editing:
        effects[layer_crop.EDITING] = True
    if draft:
        effects[layer_crop.DRAFT] = True
    result = layer_crop.picture(image, dict(effects=effects))
    return np.frombuffer(result.constBits(), np.uint8).reshape(height, result.bytesPerLine())[:, :width*4].reshape(
        height, width, 4)[..., 3].copy()


# ---------------------------------------------------------------- stored values
def test_an_old_rectangle_is_read_and_stored_as_it_always_was():
    old = crop(left=10, top=5, feather=20, zoom_to_fill=True)
    assert layer_crop.normalized(old) == old and layer_crop.stored(old) == old
    found = layer_crop.of({'crop': old})
    assert found.shape == 'rect' and not found.shaped and not found.invert and not found.ghost
    assert (found.left, found.top, found.right, found.bottom) == pytest.approx((.1, .05, 1., 1.))
    # The rectangle still takes the old per-edge ramps, pixel for pixel.
    plane = np.full((135, 240), 255, np.uint8)
    layer_crop.cut_alpha(plane, found)
    assert np.array_equal(alpha_of(old), plane)


def test_shapes_store_only_what_they_need():
    ellipse = layer_crop.stored(crop(shape='ellipse'))
    assert ellipse == dict(crop(), shape='ellipse')                  # a whole-frame ellipse still cuts the corners
    assert 'invert' not in ellipse and 'path' not in ellipse
    pen = layer_crop.stored(crop(shape='pen', path=TRIANGLE, feather=10))
    assert pen['shape'] == 'pen' and len(pen['path']) == 3 and all(len(knot) == 6 for knot in pen['path'])
    # The four edges of a pen are its bounding box: 铺满 and the selection box use them.
    assert (pen['left'], pen['top'], pen['right'], pen['bottom']) == pytest.approx((20, 15, 15, 10), abs=.01)
    assert layer_crop.stored(pen) == pen                              # stable
    assert layer_crop.stored(crop(shape='pen', path=TRIANGLE[:2])) is None     # still being drawn: nothing cut
    assert layer_crop.stored(crop(shape='pen', path=TRIANGLE[:2], left=10)) == crop(left=10)
    assert layer_crop.stored(crop(invert=True)) is None               # a hole the size of the picture
    assert layer_crop.stored(crop(invert=True, left=10))['invert'] is True
    assert layer_crop.stored(crop(shape='square')) is None            # an unknown shape is the rectangle
    broken = layer_crop.normalized(crop(shape='pen', path=[[.1, .1], 'x', [float('nan'), 0], [.9, .1], [.5, 2.]]))
    assert broken['path'] == [[.1, .1]*3, [.9, .1]*3, [.5, 1.]*3]


def test_inverted_crops_leave_the_whole_picture_for_fill_and_selection():
    found = layer_crop.of({'crop': crop(shape='ellipse', invert=True, left=30, right=30, top=20, bottom=20, zoom_to_fill=True)})
    assert (found.left, found.top, found.right, found.bottom) == (0., 0., 1., 1.)
    assert found.outline == pytest.approx((.3, .2, .7, .8)) and found.cuts and found.soft


def test_editing_shows_the_whole_picture_and_dims_what_is_cut():
    value = crop(shape='ellipse', left=20, right=20, zoom_to_fill=True)
    found = layer_crop.of({'crop': value, layer_crop.EDITING: True})
    assert not found.zoom and found.ghost
    alpha = alpha_of(value, editing=True)
    assert alpha[0, 0] == crop_shape.GHOST and alpha[67, 120] == 255
    # The rectangle too, while it is edited.
    assert alpha_of(crop(left=50), editing=True)[60, 10] == crop_shape.GHOST


# ---------------------------------------------------------------- the mask
def test_an_ellipse_keeps_its_middle_and_cuts_its_corners():
    alpha = alpha_of(crop(shape='ellipse', left=10, right=10, top=10, bottom=10))
    height, width = alpha.shape
    assert alpha[height//2, width//2] == 255
    assert alpha[0, 0] == 0 and alpha[height//2, 5] == 0                 # outside the box and the curve
    box = np.s_[round(.1*height):round(.9*height), round(.1*width):round(.9*width)]
    assert alpha[box][0, 0] == 0                                          # the box's corner is not in the ellipse
    assert ((0 < alpha) & (alpha < 255)).sum() > 0                        # an antialiased edge


def test_feather_follows_the_outline_inwards_and_never_the_picture_border():
    alpha = alpha_of(crop(shape='ellipse', feather=60), (300, 300))
    row = alpha[150].astype(int)
    assert row[0] < 30 and row[150] == 255
    assert (np.diff(row[:150]) >= 0).all(), 'rises from the outline towards the middle'
    assert 30 < row[40] < 255
    # A path that runs along the picture's left border: that side is not a cut, so it stays sharp.
    half = alpha_of(crop(shape='pen', path=[[0., 0.], [.5, 0.], [.5, 1.], [0., 1.]], feather=40), (300, 300))
    assert (half[100:200, 0] == 255).all() and half[150, 149] < 40


def test_an_inverted_shape_keeps_the_outside_and_softens_outwards():
    alpha = alpha_of(crop(shape='ellipse', invert=True, left=35, right=35, top=35, bottom=35, feather=50), (300, 300))
    assert alpha[150, 150] == 0 and alpha[0, 0] == 255 and alpha[150, 0] == 255
    row = alpha[150, :150].astype(int)
    assert (np.diff(row) <= 0).all() and 0 < row[90] < 255


def test_a_pen_path_with_handles_is_curved():
    corners = alpha_of(crop(shape='pen', path=[knot[:2] for knot in BLOB]), (400, 400)).astype(int)
    curved = alpha_of(crop(shape='pen', path=BLOB), (400, 400)).astype(int)
    assert np.abs(curved-corners).mean() > 2


def test_the_mask_does_not_depend_on_the_picture_size():
    value = crop(shape='pen', path=BLOB, feather=30)
    small = alpha_of(value, (240, 136)).astype(float)
    large = alpha_of(value, (480, 272)).astype(float)
    shrunk = large.reshape(136, 2, 240, 2).mean(axis=(1, 3))
    assert np.abs(shrunk-small).mean() < 2.


def test_pen_helpers_keep_the_curve():
    knots = crop_shape.clean_path(BLOB)
    split = crop_shape.split(knots, 1, .4)
    assert len(split) == 5
    before = alpha_of(crop(shape='pen', path=[list(k) for k in knots]), (300, 300)).astype(int)
    after = alpha_of(crop(shape='pen', path=[list(k) for k in split]), (300, 300)).astype(int)
    assert np.abs(after-before).mean() < .2
    circle = crop_shape.ellipse_knots((.2, .2, .8, .8))
    as_path = alpha_of(crop(shape='pen', path=[list(k) for k in circle]), (300, 300)).astype(int)
    as_ellipse = alpha_of(crop(shape='ellipse', left=20, right=20, top=20, bottom=20), (300, 300)).astype(int)
    assert np.abs(as_path-as_ellipse).mean() < .5
    smooth = crop_shape.smoothed(crop_shape.rect_knots((.2, .2, .8, .8)), 0)
    assert not crop_shape.is_corner(smooth) and crop_shape.is_corner(crop_shape.cornered(smooth))


# ---------------------------------------------------------------- every painter the same
@pytest.mark.parametrize('values,transform', [
    (dict(shape='ellipse', feather=30), {}),
    (dict(shape='ellipse', left=10, right=25, top=5, bottom=20), dict(scale_x=.7, scale_y=.7, position_x=.6, rotation=14)),
    (dict(shape='pen', path=TRIANGLE, feather=25), {}),
    (dict(shape='pen', path=BLOB, zoom_to_fill=True), {}),
    (dict(shape='ellipse', invert=True, left=30, right=30, top=25, bottom=25, feather=40), dict(opacity=.8)),
])
def test_four_painters_agree_on_shapes(movie, values, transform):
    below = clip('base', {'colorGradeV1': {'version': 1, 'exposure': -1.5}})
    pictures = all_painters(graph_of(movie, [below, clip('top', {'crop': crop(**values)}, transform)]), 400)
    assert_same(pictures, mean=.6)
    rectangle = {key: value for key, value in values.items() if key not in ('shape', 'path', 'invert')}
    plain = exported(graph_of(movie, [below, clip('top', {'crop': crop(**rectangle)}, transform)]), 400)
    assert np.abs(pictures['exported']-plain).mean() > 1, 'the shape is not the rectangle'


def test_a_graded_layer_is_cut_before_its_effects_in_every_painter(movie):
    """The shape is cut at the source, then the grade and the effects stack work on what stays."""
    looks = {'colorGradeV1': {'version': 1, 'saturation': -1.}, 'fxStack': [dict(id='vignette', enabled=True, params={})]}
    below = clip('base', {'colorGradeV1': {'version': 1, 'exposure': -1.5}})
    pictures = all_painters(graph_of(movie, [below, clip('top', dict(looks, crop=crop(shape='ellipse', left=10, right=10,
                                                                                     feather=20)))]), 400)
    assert_same({name: pictures[name] for name in ('paused', 'snapshot', 'exported')}, mean=.6)
    # The playback thread's grade and vignette are a little off the export's with or without a crop
    # (about 1.1 levels here on 2026-12-10); the shape adds nothing to that.
    uncut = all_painters(graph_of(movie, [below, clip('top', looks)]), 400)
    gap = lambda found: float(np.abs(found['playing']-found['exported']).mean())
    assert gap(pictures) <= gap(uncut)+.1


def test_the_film_export_draws_the_same_shape(movie):
    graph = graph_of(movie, [clip('base', {'colorGradeV1': {'version': 1, 'exposure': -1.5}}),
                             clip('top', {'crop': crop(shape='pen', path=BLOB, feather=20)})])
    assert_same(all_painters(graph, 400, FILM_PAINTERS), mean=.6)


def test_an_ellipse_shows_the_layer_inside_and_the_one_below_outside(movie):
    below = clip('base', {'colorGradeV1': {'version': 1, 'exposure': -1.5}})
    cut = exported(graph_of(movie, [below, clip('top', {'crop': crop(shape='ellipse', left=20, right=20, top=20, bottom=20)})]), 400)
    alone = exported(graph_of(movie, [below]), 400)
    whole = exported(graph_of(movie, [below, clip('top')]), 400)
    width, height = SIZE
    assert np.abs(cut[:20, :20]-alone[:20, :20]).max() <= 2
    middle = np.s_[height//2-10:height//2+10, width//2-10:width//2+10]
    assert np.abs(cut[middle]-whole[middle]).max() <= 2


def test_old_projects_keep_their_pixels(movie):
    """A rectangle written before shapes existed: the same picture in all four painters as ever."""
    below = clip('base', {'colorGradeV1': {'version': 1, 'exposure': -1.5}})
    value = crop(left=20, bottom=15, feather=45)
    pictures = all_painters(graph_of(movie, [below, clip('top', {'crop': value})]), 400)
    assert_same(pictures, mean=.6)
    assert layer_crop.stored(value) == value


def test_a_3d_layer_keeps_its_shape(movie, monkeypatch):
    from twobyteasr.playback import gpu_engine, space_composer
    from twobyteasr.timeline import layer3d
    for name in (gpu_engine.ENVIRONMENT_SWITCH, gpu_engine.ENVIRONMENT_MODULE, gpu_engine.ENVIRONMENT_ADAPTER):
        monkeypatch.delenv(name, raising=False)
    if space_composer._engine(True) is None:
        pytest.skip(f"the engine cannot be used here: {gpu_engine.status()['error']}")
    deep = {layer3d.KEY: dict(enabled=True, rotation_y=35.)}
    card = lambda effects: clip('card', effects, dict(scale_x=.5, scale_y=.5, position_x=.55, position_y=.45, rotation=10.))
    shaped = dict(deep, crop=crop(shape='ellipse', feather=30))
    pictures = all_painters(graph_of(movie, [clip('base'), card(shaped)]), 400)
    assert_same(pictures, mean=.35)
    bare = exported(graph_of(movie, [clip('base'), card(deep)]), 400)
    assert np.abs(pictures['exported']-bare).mean() > .02


# ---------------------------------------------------------------- the card and the canvas
def _studio(tmp_path, monkeypatch):
    from .studio_layers import select, studio
    return studio(tmp_path, monkeypatch), select


def _open(page):
    from .test_layer_cards import open_crop_card
    track = page.project.video_tracks[0]
    page._video_clip_selected(track.id, track.clips[0].id)
    QApplication.processEvents()
    open_crop_card(page)
    return page.layer_cards


def _stored(page):
    return dict((page._selected_video_clip()[1].effects or {}).get('crop') or {})


def _send(scene, kind, point, button=Qt.MouseButton.LeftButton, modifiers=Qt.KeyboardModifier.NoModifier):
    held = Qt.MouseButton.NoButton if kind == QEvent.Type.MouseButtonRelease else button
    pressed = Qt.MouseButton.NoButton if kind == QEvent.Type.MouseMove else button
    QApplication.sendEvent(scene, QMouseEvent(kind, QPointF(point), QPointF(scene.mapToGlobal(QPointF(point))),
                                              pressed, held, modifiers))


def _at(page, u, v):
    editor = page.layer_cards.editor
    return editor._screen(page.video_compositor.crop_space(), u, v)


def _drag(page, start, end, steps=3, **options):
    scene = page.video_compositor
    _send(scene, QEvent.Type.MouseButtonPress, start, **options)
    for step in range(1, steps+1):
        _send(scene, QEvent.Type.MouseMove, start+(end-start)*(step/steps), **options)
    _send(scene, QEvent.Type.MouseButtonRelease, end, **options)


def _click(page, point, **options):
    scene = page.video_compositor
    _send(scene, QEvent.Type.MouseButtonPress, point, **options)
    _send(scene, QEvent.Type.MouseButtonRelease, point, **options)


def _key(page, key):
    scene = page.video_compositor
    QApplication.sendEvent(scene, QKeyEvent(QEvent.Type.KeyPress, key, Qt.KeyboardModifier.NoModifier))


def test_picking_an_ellipse_draws_it_and_the_canvas_redraws_it(tmp_path, monkeypatch):
    context, _select = _studio(tmp_path, monkeypatch)
    with context as page:
        cards = _open(page)
        clip_id = page._selected_video_clip()[1].id
        cards.shape_segments.buttons[1].click()                       # 椭圆
        assert _stored(page) == dict(crop(), shape='ellipse') and page.undo_stack.count() == 1
        assert cards.editor.active and cards.canvas_edit.isChecked()
        assert cards.canvas_edit._i18n_bindings['text'][0] == '完成调整'
        assert page.video_compositor.window().focusWidget() is page.video_compositor, 'Esc works without a click first'
        assert page._video_effects_preview_overrides[clip_id].get(layer_crop.EDITING) is True
        scene = page.video_compositor
        assert scene._crop_editing() is cards.editor and scene.crop_space() is not None
        # A new ellipse dragged on the picture, Shift held: a circle on the screen.
        _drag(page, _at(page, .3, .3), _at(page, .5, .9), modifiers=Qt.KeyboardModifier.ShiftModifier)
        value = _stored(page)
        assert value['shape'] == 'ellipse' and page.undo_stack.count() == 2
        local, matrix = scene.crop_space()
        wide = (1-value['left']/100-value['right']/100)*local.width()*matrix.m11()
        high = (1-value['top']/100-value['bottom']/100)*local.height()*matrix.m22()
        assert wide == pytest.approx(high, rel=.05)
        assert value['left'] == pytest.approx(30, abs=.2) and value['top'] == pytest.approx(30, abs=.2)
        # The bottom-right handle, then a drag inside: one undo step each.
        box = (value['left']/100, value['top']/100, 1-value['right']/100, 1-value['bottom']/100)
        _drag(page, _at(page, box[2], box[3]), _at(page, box[2]+.1, box[3]+.05))
        grown = _stored(page)
        assert grown['right'] == pytest.approx(value['right']-10, abs=.3) and page.undo_stack.count() == 3
        middle = ((box[0]+box[2])/2, (box[1]+box[3])/2)
        _drag(page, _at(page, *middle), _at(page, middle[0]-.1, middle[1]))
        moved = _stored(page)
        assert moved['left'] == pytest.approx(grown['left']-10, abs=.3) and page.undo_stack.count() == 4
        page.undo_stack.undo()
        assert _stored(page) == grown and cards.shape() == 'ellipse'
        # Esc leaves the editor and takes the preview marker away.
        _key(page, Qt.Key.Key_Escape)
        assert not cards.editor.active and not cards.canvas_edit.isChecked()
        assert cards.canvas_edit._i18n_bindings['text'][0] == '在画面上调整'
        assert layer_crop.EDITING not in page._video_effects_preview_overrides.get(clip_id, {})
        assert scene._crop_editing() is None
        cards.shape_segments.buttons[0].click()                       # back to 矩形: the box stays
        back = _stored(page)
        assert 'shape' not in back and back['left'] == grown['left']


def test_the_pen_draws_closes_and_edits_a_path(tmp_path, monkeypatch):
    context, _select = _studio(tmp_path, monkeypatch)
    with context as page:
        cards = _open(page)
        cards.shape_segments.buttons[2].click()                       # 钢笔, nothing cut yet
        assert cards.shape() == 'pen' and cards.editor.active and not _stored(page)
        assert page.undo_stack.count() == 0
        points = [(.2, .2), (.8, .2), (.8, .8), (.2, .8)]
        _click(page, _at(page, *points[0]))
        _drag(page, _at(page, *points[1]), _at(page, .9, .3))         # a pulled point: a curve
        for point in points[2:]:
            _click(page, _at(page, *point))
        assert len(cards.editor.draft) == 4 and not _stored(page)
        _click(page, _at(page, *points[0]))                           # the first point closes it
        value = _stored(page)
        assert value['shape'] == 'pen' and len(value['path']) == 4 and page.undo_stack.count() == 1
        assert not crop_shape.is_corner(value['path'][1]) and crop_shape.is_corner(value['path'][0])
        # Drag a point: one undo step, the four edges follow the path's box.
        _drag(page, _at(page, .8, .8), _at(page, .9, .9))
        moved = _stored(page)
        assert moved['path'][2][:2] == pytest.approx([.9, .9], abs=.01) and moved['right'] == pytest.approx(10, abs=.6)
        assert page.undo_stack.count() == 2
        # Double-click a corner: smooth.
        scene = page.video_compositor
        corner = _at(page, .2, .8)
        _click(page, corner)
        QApplication.sendEvent(scene, QMouseEvent(QEvent.Type.MouseButtonDblClick, corner, scene.mapToGlobal(corner),
                                                  Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton,
                                                  Qt.KeyboardModifier.NoModifier))
        _send(scene, QEvent.Type.MouseButtonRelease, corner)
        assert not crop_shape.is_corner(_stored(page)['path'][3]) and page.undo_stack.count() == 3
        # A click on the line adds a point; right-click removes it again. The first segment bends up
        # to the pulled handle: its middle (t = .5) is at (.4625, .1625).
        _click(page, _at(page, .4625, .1625))
        added = _stored(page)['path']
        assert len(added) == 5 and page.undo_stack.count() == 4
        index = min(range(5), key=lambda i: abs(added[i][0]-.5)+abs(added[i][1]-.2))
        _click(page, _at(page, *added[index][:2]), button=Qt.MouseButton.RightButton)
        assert len(_stored(page)['path']) == 4 and page.undo_stack.count() == 5
        # Delete on the chosen point; a path keeps at least three.
        _click(page, _at(page, *(_stored(page)['path'][0][:2])))
        _key(page, Qt.Key.Key_Delete)
        assert len(_stored(page)['path']) == 3
        _click(page, _at(page, *(_stored(page)['path'][0][:2])))
        _key(page, Qt.Key.Key_Delete)
        assert len(_stored(page)['path']) == 3 and cards.editor.message
        # 反转 and 全部平滑 from the card; 重画 starts over with nothing cut.
        cards.invert.click()
        assert _stored(page)['invert'] is True
        cards.smooth_button.click()
        assert not any(crop_shape.is_corner(knot) for knot in _stored(page)['path'])
        count = page.undo_stack.count()
        cards.redraw_button.click()
        assert cards.shape() == 'pen' and not cards.path and page.undo_stack.count() == count+1
        stored = _stored(page)
        assert 'shape' not in stored and not any(stored.get(name) for name in layer_crop.EDGES)


def test_drawing_an_open_path_can_be_dropped_and_old_rectangles_open_as_rectangles(tmp_path, monkeypatch):
    context, _select = _studio(tmp_path, monkeypatch)
    with context as page:
        cards = _open(page)
        track, clip = page._selected_video_clip()
        cards.write_crop(crop(left=10, right=5))                     # as an old project holds it
        assert cards.shape() == 'rect' and not cards.editor.active and not cards.smooth_button.isVisible()
        assert cards.crop_frame.spins['left'].isVisible()
        cards.shape_segments.buttons[2].click()                       # the rectangle becomes the first path
        value = _stored(page)
        assert value['shape'] == 'pen' and len(value['path']) == 4
        assert value['left'] == pytest.approx(10, abs=.01) and value['right'] == pytest.approx(5, abs=.01)
        assert not cards.crop_frame.spins['left'].isVisible()          # a path has no edges to drag in the card
        cards.redraw_button.click()
        _click(page, _at(page, .3, .3))
        _click(page, _at(page, .6, .3))
        _key(page, Qt.Key.Key_Escape)                                 # drops the open path, stays in the editor
        assert not cards.editor.draft and cards.editor.active
        _key(page, Qt.Key.Key_Escape)
        assert not cards.editor.active
        page.project.video_tracks[0].locked = True
        page._refresh_video_transform_panel()
        assert not cards.canvas_edit.isEnabled() and not cards.editor.start()
        planted(page)


# ---------------------------------------------------------------- a drag stays smooth (2026-12-10)
def test_a_draft_is_close_to_the_exact_mask():
    """While dragged, a 1080p feathered shape is worked out at half size and enlarged."""
    for value in (crop(shape='ellipse', left=10, right=10, top=10, bottom=10, feather=30),
                  crop(shape='pen', path=BLOB, feather=20), crop(shape='ellipse', invert=True, left=30, right=30, feather=40)):
        exact = alpha_of(value, (1920, 1080)).astype(int)
        draft = alpha_of(value, (1920, 1080), draft=True).astype(int)
        assert np.abs(draft-exact).mean() < 1. and np.abs(draft-exact).max() < 64
        assert np.array_equal(alpha_of(value, (480, 270), draft=True), alpha_of(value, (480, 270))), 'small: exact anyway'
    hard = crop(shape='ellipse', left=10, right=10)                      # no feather: always exact
    assert np.array_equal(alpha_of(hard, (1920, 1080), draft=True), alpha_of(hard, (1920, 1080)))


def test_opencv_and_numpy_round_alike(monkeypatch):
    from twobyteasr.playback import crop_shape as shapes
    a, f = (grid.astype(np.uint8) for grid in np.meshgrid(np.arange(256), np.arange(256)))
    expected = ((a.astype(np.uint16)*f+127)//255).astype(np.uint8)
    fast = a.copy()
    shapes._scale(fast[3:200, 5:250], f[3:200, 5:250])
    assert np.array_equal(fast[3:200, 5:250], expected[3:200, 5:250]) and np.array_equal(fast[:3], a[:3])
    monkeypatch.setattr(shapes, '_CV2', [None])
    plain = a.copy()
    shapes._scale(plain, f)
    assert np.array_equal(plain, expected)
    value = crop(shape='ellipse', left=12, right=20, top=8, bottom=30)
    shapes.mask.cache_clear()
    without = alpha_of(value, (320, 180), editing=True)
    monkeypatch.undo()
    shapes.mask.cache_clear()
    assert np.array_equal(without, alpha_of(value, (320, 180), editing=True))


def test_a_drag_shows_a_draft_and_letting_go_draws_it_exactly(tmp_path, monkeypatch):
    context, _select = _studio(tmp_path, monkeypatch)
    with context as page:
        cards = _open(page)
        cards.shape_segments.buttons[1].click()
        cards.write_crop(crop(shape='ellipse', left=20, right=20, top=20, bottom=20, feather=30))
        scene, clip_id = page.video_compositor, page._selected_video_clip()[1].id
        shown = lambda: layer_crop.of(scene._selected_layer()['effects'])
        start = _at(page, .5, .5)
        _send(scene, QEvent.Type.MouseButtonPress, start)
        _send(scene, QEvent.Type.MouseMove, start+QPointF(30, 0))
        assert page._video_effects_preview_overrides[clip_id].get(layer_crop.DRAFT) is True and shown().draft
        _send(scene, QEvent.Type.MouseButtonRelease, start+QPointF(30, 0))
        assert layer_crop.DRAFT not in page._video_effects_preview_overrides.get(clip_id, {}) and not shown().draft
        assert layer_crop.DRAFT not in (page._selected_video_clip()[1].effects or {})       # never stored
        # Dragged and brought back: nothing to write, the exact picture still comes back.
        count = page.undo_stack.count()
        _send(scene, QEvent.Type.MouseButtonPress, start)
        _send(scene, QEvent.Type.MouseMove, start+QPointF(30, 0))
        _send(scene, QEvent.Type.MouseMove, start)
        _send(scene, QEvent.Type.MouseButtonRelease, start)
        assert page.undo_stack.count() == count and not shown().draft
