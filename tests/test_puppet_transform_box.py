"""The canvas' handles of a puppet's clip stand around its picture, not around the sheet with the transparent margins.

A puppet's still has a quarter of the picture as margin on each side. The box, what a press or the pointer grabs, the click
that picks a parent and 恢复默认值 / 适应画布 / 铺满画布 all mean the picture. The stored transform, what is painted and every
clip without a puppet stay as they are.
"""
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QEvent, QPointF, QRectF
from PySide6.QtGui import QPolygonF, QTransform

from tests.layer_parity import SIZE, clip, decoded, graph_of, preview_layers, write_movie, write_picture
from tests.puppet_fakes import quiet_hooks  # noqa: F401
from tests.test_parenting_canvas import drag
from tests.test_puppet_canvas import page, studio_page  # noqa: F401
from tests.test_puppet_project import data_root  # noqa: F401
from tests.test_puppet_session import bound_clip
from twobyteasr.playback import layer_crop, puppet_layer, transform_gizmo
from twobyteasr.playback.video_compositor import VideoCompositionScene, layer_geometry
from twobyteasr.timeline import picture_padding
from twobyteasr.timeline.layer_placement import GEOMETRY, picture_box

PICTURE, SHEET = (200, 120), (300, 180)
PLACED = dict(position_x=.4, position_y=.45, scale_x=.6, scale_y=.6)
BOUND = {'puppet': {'id': 'p', 'doc': 'd'}}
CROP = {'crop': dict(left=30., right=0., top=0., bottom=40., feather=0., zoom_to_fill=False)}


@pytest.fixture(scope='module')
def files(tmp_path_factory):
    from PySide6.QtWidgets import QApplication
    QApplication.instance() or QApplication([])
    folder = tmp_path_factory.mktemp('box')
    return write_movie(folder/'film.mkv', frames=2), write_picture(folder/'sheet.png', SHEET)


@pytest.fixture(autouse=True)
def drawn_as_it_is(monkeypatch):
    """No engine here: a puppet shows its still."""
    monkeypatch.setattr(puppet_layer, 'layer_picture', lambda image, _effects, _ms, **_options: image)


def scene_of(files, transform, effects, *, selected='puppet'):
    graph = graph_of(files[0], [clip('base'), clip('puppet', effects, transform, asset_id='sheet')], pictures={'sheet': files[1]})
    layers = preview_layers(graph, 0)
    scene = VideoCompositionScene()
    scene.resize(*SIZE)
    scene._layers, scene._composes_base, scene._selected_clip_id = layers, True, selected
    scene._players = {layer['clip_id']: SimpleNamespace(image=decoded(graph, layer), pts_ms=0, generation=1, frame_age_ms=0)
                      for layer in layers}
    scene._render_composition()
    return scene


def box_of(scene):
    return scene._layer_polygons['puppet'].boundingRect()


def sheet_box(transform, effects=None):
    local, matrix = layer_geometry(*SIZE, {'transform': transform, 'effects': effects or {}}, *SHEET)
    return matrix.mapRect(local)


def near(first, second, slack=.01):
    return all(abs(a-b) <= slack for a, b in zip(first.getRect(), second.getRect()))


def sixth_off(rect):
    return rect.adjusted(rect.width()/6, rect.height()/6, -rect.width()/6, -rect.height()/6)


@pytest.mark.parametrize('effects', ({}, CROP))
def test_the_box_of_a_clip_without_a_puppet_is_what_the_crop_leaves(files, effects):
    local, matrix = layer_geometry(*SIZE, {'transform': PLACED, 'effects': effects}, *SHEET)
    boxed = layer_crop.visible(local, effects)
    scene = scene_of(files, PLACED, effects)
    assert list(scene._layer_polygons['puppet']) == list(matrix.map(QPolygonF(boxed)))
    assert scene._layer_frames['puppet'] == transform_gizmo.screen_frame(boxed, matrix)
    assert puppet_layer.handle_box(boxed, local, effects) is boxed           # one lookup, the same object


def test_the_box_the_handles_and_the_pointer_stand_around_the_picture(files):
    scene, whole = scene_of(files, PLACED, BOUND), sheet_box(PLACED)
    picture = sixth_off(whole)
    assert near(box_of(scene), picture)
    frame = scene._layer_frames['puppet']
    assert near(frame[1].mapRect(frame[0]), picture)
    at = lambda point: transform_gizmo.hit_test(*frame, point)
    assert at(picture.topLeft()) == transform_gizmo.Hit('corner', 0) and at(picture.center()).kind == 'move'
    assert at(QPointF(picture.right(), picture.center().y())) == transform_gizmo.Hit('edge', 1)
    outside = QPointF(whole.left()+2, whole.center().y())       # on the sheet, off the picture
    assert at(outside) is None


def test_a_crop_and_the_picture_both_limit_the_box(files):
    effects = {**BOUND, **CROP}                 # 30 % of the sheet from the left and 40 % from below are cut
    whole = sheet_box(PLACED)
    expected = QRectF(QPointF(whole.left()+.3*whole.width(), whole.top()+whole.height()/6),
                      QPointF(whole.right()-whole.width()/6, whole.top()+.6*whole.height()))
    assert near(box_of(scene_of(files, PLACED, effects)), expected)
    margin_only = dict(BOUND, crop=dict(CROP['crop'], left=0., right=90., bottom=0.))   # nothing of the picture is left
    assert box_of(scene_of(files, PLACED, margin_only)).width() > 1


@pytest.mark.parametrize('index, fixed', ((0, 'bottomRight'), (2, 'topLeft')))
def test_a_corner_dragged_keeps_the_pictures_opposite_corner(files, index, fixed):
    scene, picture = scene_of(files, PLACED, BOUND), sixth_off(sheet_box(PLACED))
    start = transform_gizmo.corners(picture)[index]
    outwards = QPointF(-30, -18) if index == 0 else QPointF(30, 18)
    shown, sent = drag(scene, start, start+outwards)
    after = shown.boundingRect()
    assert len(sent) == 1 and after.width() > picture.width()+20
    assert (getattr(after, fixed)()-getattr(picture, fixed)()).manhattanLength() < .05
    moved = {name: sent[0][name] for name in PLACED}
    assert near(after, sixth_off(sheet_box(moved)))            # what is stored is the sheet's transform, as before


def test_a_puppet_turned_in_space_gets_the_same_part_of_its_outline(files):
    """Seen through the camera the sheet is a quadrilateral: its picture is found in perspective."""
    quad = QPolygonF([QPointF(10, 20), QPointF(210, 60), QPointF(200, 160), QPointF(20, 220)])
    assert puppet_layer.handle_outline(quad, {}) is quad and puppet_layer.handle_outline(quad, None) is quad
    inner = puppet_layer.handle_outline(quad, BOUND)
    back, possible = QTransform.squareToQuad(quad).inverted()
    assert possible and inner.size() == 4
    for point, (x, y) in zip(inner, ((1/6, 1/6), (5/6, 1/6), (5/6, 5/6), (1/6, 5/6))):
        flat = back.map(point)
        assert flat.x() == pytest.approx(x, abs=1e-6) and flat.y() == pytest.approx(y, abs=1e-6)


def test_a_puppet_turned_in_space_is_grabbed_by_its_picture(files):
    from twobyteasr.timeline import layer3d
    effects = {layer3d.KEY: dict(enabled=True, position_z=0., rotation_x=0., rotation_y=25., keys={})}
    plain, bound = (box_of(scene_of(files, PLACED, {**effects, **more})) for more in ({}, BOUND))
    assert plain.contains(bound) and .6 < bound.width()/plain.width() < .74 and .6 < bound.height()/plain.height() < .74


def test_a_click_beside_the_picture_does_not_pick_the_puppet_as_parent(files):
    from twobyteasr.studio import parenting_ui

    def found(effects, point):
        layer = dict(clip_id='puppet', transform=PLACED, effects=effects, source_w=SHEET[0], source_h=SHEET[1])
        item = SimpleNamespace(id='puppet', effects=effects, timeline_in_ms=0, timeline_out_ms=1000, source_in_ms=0,
                               source_out_ms=1000, playback_rate=1., active_at=lambda _ms: True)
        family = SimpleNamespace(clips={'puppet': item}, effects=lambda _clip_id: effects)
        page = SimpleNamespace(_layer_family=lambda: family, timeline=SimpleNamespace(playhead_ms=0),
                               _canvas_aspect=lambda: SIZE[0]/SIZE[1], _multitrack_preview_layers=lambda _ms: [layer])
        return parenting_ui.found_on_canvas(page, point.x()/SIZE[0], point.y()/SIZE[1])
    whole = sheet_box(PLACED)
    beside, on = QPointF(whole.left()+2, whole.center().y()), sixth_off(whole).topLeft()+QPointF(1, 1)
    assert found({}, beside) == ('puppet', '') and found({}, on) == ('puppet', '')
    assert found(BOUND, beside) is None and found(BOUND, on) == ('puppet', '')


# ---- back to 100 %

def crop(**values):
    return dict(dict(left=0., right=0., top=0., bottom=0., feather=0., zoom_to_fill=False), **values)


CUTS = (None, crop(left=20., top=10.), crop(zoom_to_fill=True), crop(left=20., right=5., top=10., zoom_to_fill=True),
        crop(left=20., feather=30., zoom_to_fill=True), crop(left=10., shape='ellipse', zoom_to_fill=True),
        crop(left=10., shape='ellipse', invert=True, zoom_to_fill=True))


@pytest.mark.parametrize('fit', ('contain', 'cover', 'stretch'))
@pytest.mark.parametrize('cut', CUTS)
def test_a_hundred_percent_of_the_picture_is_where_it_was_before_the_puppet(cut, fit):
    """The same as making the puppet from a picture at 100 % in the middle."""
    canvas, before = (1920, 1080), dict(fit_mode=fit, **GEOMETRY)
    for size in ((1000, 1000), (417, 305), (1920, 1080), (601, 1501)):
        pad = picture_padding.even(*size)
        transform, effects = picture_padding.padded(before, {'crop': cut} if cut else {}, pad, canvas)
        found = picture_padding.at_rest(fit, effects.get('crop'), pad, canvas)
        for name in ('scale_x', 'scale_y', 'anchor_x', 'anchor_y'):
            assert found[name] == pytest.approx(getattr(transform, name), abs=1e-6), (size, name)
        left, top, wide, high = picture_box(*canvas, dict(before, **found), effects, *pad.size)
        old = picture_box(*canvas, before, {'crop': cut} if cut else {}, *size)
        assert (left+wide*pad.left/pad.size[0], top+high*pad.top/pad.size[1]) == pytest.approx(old[:2], abs=.01), size


def test_a_square_picture_comes_back_to_a_hundred_and_fifty_percent_of_its_sheet():
    assert picture_padding.at_rest('contain', None, picture_padding.even(1000, 1000), (1920, 1080)) == dict(
        scale_x=1.5, scale_y=1.5, anchor_x=.5, anchor_y=.5)


@pytest.mark.parametrize('bound', (False, True))
def test_restore_defaults_and_both_fits_put_the_picture_in_the_middle(page, bound):
    from twobyteasr.studio import canvas_fit_menu, video_property_keys
    if bound:
        bound_clip(page)
    live = lambda: page.project.video_tracks[1].clips[0]
    stored = lambda: {name: getattr(live().transform, name) for name in video_property_keys.DEFAULTS}
    whole = 1.5 if bound else 1.                # the sheet is half as large again as the picture on it
    centred = dict(video_property_keys.DEFAULTS, scale_x=whole, scale_y=whole)
    away = dict(vars(live().transform), scale_x=.4, scale_y=.4, position_x=.2, rotation=20., anchor_x=.3)
    for act in (lambda: video_property_keys.restore_defaults(page), lambda: canvas_fit_menu.apply_fit(page, 'contain'),
                lambda: canvas_fit_menu.apply_fit(page, 'cover')):
        page._video_transform_committed(page.project.video_tracks[1].id, live().id, dict(away))
        assert act() and stored() == pytest.approx(centred)
    assert live().transform.fit_mode == 'cover'
    assert not video_property_keys.restore_defaults(page)       # it is there already: no empty step
