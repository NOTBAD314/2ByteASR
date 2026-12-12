"""Motion blur of shape and text layers (motion workbench M5): the shutter angle in the layer's document.

The answer to compare with is drawn the long way: the same film without a shutter, exported at many moments of the
time the shutter is open, and their mean.
"""
import json
import os

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from fractions import Fraction  # noqa: E402

import numpy as np  # noqa: E402
import pytest  # noqa: E402
from PIL import Image  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from tests import layer_parity as lp  # noqa: E402
from tests.layer_parity import FILM_PAINTERS, FPS, SIZE, all_painters, assert_same, clip, exported, graph_of, write_movie  # noqa: E402
from tests.test_clip_matte_paint import gives, marks, uses  # noqa: E402,F401
from twobyteasr.playback import content_layer, layer_shutter  # noqa: E402
from twobyteasr.timeline import content_shapes as shapes, content_text as text, parenting  # noqa: E402

MS = 400
ANGLE = 180.
pytestmark = pytest.mark.skipif(content_layer.module() is None, reason='the kernel is not built here')


@pytest.fixture(scope='module')
def media(tmp_path_factory):
    QApplication.instance() or QApplication([])
    folder = tmp_path_factory.mktemp('shutter')
    blank = folder / 'blank.png'
    Image.new('RGBA', SIZE, (0, 0, 0, 0)).save(blank)
    grey = np.full((SIZE[1], SIZE[0], 3), 90, np.uint8)
    return write_movie(folder / 'grey.mkv', picture=lambda index: grey), blank


def ball(angle=ANGLE, **doc):
    item = dict(id='dot', paths=[dict(type='ellipse', cx=240, cy=135, rx=30, ry=30)], fill=dict(color='#ff7a3c'))
    return shapes.clean(dict(kind='shape', doc=dict(dict(version=1, size=list(SIZE), items=[item], shutter=angle), **doc)))


def square(x, side=50):
    return dict(closed=True, pts=[[x+a*side, 110+b*side, x+a*side, 110+b*side, x+a*side, 110+b*side]
                                  for a, b in ((0, 0), (1, 0), (1, 1), (0, 1))])


def path_moving(angle=ANGLE):
    """A pen path that crosses the picture by its own keys; the layer stands still."""
    source = dict(square(60), type='path')
    for ms, x in ((0, 20), (800, 420)):
        source = shapes.set_path_key(source, ms, square(x))
    item = dict(id='box', paths=[source], fill=dict(color='#4dd0ff'))
    return shapes.clean(dict(kind='shape', doc=dict(version=1, size=list(SIZE), items=[item], shutter=angle)))


def letters_moving(angle=ANGLE):
    layer = text.new_layer(*SIZE)
    mover = text.clean_animator(dict(id='a', on=True, range={}, props=dict(x=0), keys=dict(x=[[0, -200., 'linear'], [800, 200., 'linear']])), 1)
    return text.clean(dict(layer, doc=dict(layer['doc'], animators=[mover], shutter=angle)))


ACROSS = dict(video_keyframes=dict(position_x=[[0, .1, 'linear'], [800, .9, 'linear']]))
TURNING = dict(video_keyframes=dict(rotation=[[0, 0., 'linear'], [800, 720., 'linear']], scale_x=[[0, .5, 'linear'], [800, 2., 'linear']],
                                    scale_y=[[0, .5, 'linear'], [800, 2., 'linear']]))


def film(media, layer, transform=None, under=(), over=(), **effects):
    movie, blank = media
    return graph_of(movie, [clip('v'), *under, clip('s', {shapes.KEY: layer, **effects}, transform, asset_id='s'), *over],
                    pictures={'s': blank})


def the_long_way(make, ms, angle=ANGLE, moments=48):
    frame = Fraction(1000, FPS)
    total = np.zeros((SIZE[1], SIZE[0], 3))
    for index in range(moments):
        total += exported(make, ms+frame*Fraction(angle)/360*(Fraction(2*index+1, 2*moments)-Fraction(1, 2)))
    return total/moments


def test_a_shut_shutter_is_the_layer_as_it_was():
    plain = ball(0)
    assert 'shutter' not in plain['doc']
    assert shapes.digest(plain) == shapes.digest(shapes.clean(dict(plain, doc=dict(plain['doc'], shutter=0))))
    assert ball()['doc']['shutter'] == 180
    assert ball(500)['doc']['shutter'] == 360 and 'shutter' not in ball(-1)['doc'], 'kept within its limits, like every number'
    for wrong in ('wide', float('nan'), True):
        with pytest.raises(ValueError):
            ball(wrong)
    still = {shapes.KEY: plain}
    assert content_layer.frame_key(still, MS, frame_ms=40.) == content_layer.frame_key(still, MS)
    moving = {shapes.KEY: path_moving(0)}
    assert content_layer.frame_key(moving, MS, frame_ms=40.) == content_layer.frame_key(moving, MS)
    opened = {shapes.KEY: path_moving()}
    assert content_layer.frame_key(opened, MS, frame_ms=40.) != content_layer.frame_key(opened, MS, frame_ms=80.)


@pytest.mark.parametrize('layer', [ball, path_moving, letters_moving])
def test_a_layer_that_stands_still_keeps_its_bytes(media, layer):
    moment = 900        # after the last key
    assert (exported(film(media, layer()), moment) == exported(film(media, layer(0)), moment)).all()


@pytest.mark.parametrize('effects', [ACROSS, TURNING], ids=['across', 'turning'])
def test_the_layers_own_way_is_the_mean_of_its_places(media, effects):
    pictures = all_painters(film(media, ball(), dict(position_x=.4), **effects), MS, FILM_PAINTERS)
    assert_same(pictures)
    sharp = film(media, ball(0), dict(position_x=.4), **effects)
    wanted = the_long_way(sharp, MS)
    apart = np.abs(pictures['exported']-wanted)
    assert apart.mean() < .35 and np.percentile(apart, 99.5) < 14
    assert np.abs(exported(sharp, MS)-wanted).mean() > 3*apart.mean()


@pytest.mark.parametrize('layer', [path_moving, letters_moving])
def test_the_drawings_own_movement_is_the_mean_of_its_moments(media, layer):
    pictures = all_painters(film(media, layer()), MS, FILM_PAINTERS)
    assert_same(pictures)
    sharp = film(media, layer(0))
    wanted = the_long_way(sharp, MS)
    apart = np.abs(pictures['exported']-wanted)
    assert apart.mean() < .35 and np.percentile(apart, 99.5) < 14
    assert np.abs(exported(sharp, MS)-wanted).mean() > 3*apart.mean()


def test_the_edges_are_soft_and_never_darker_than_both_sides(media):
    row = exported(film(media, ball(360.), **ACROSS), MS)[135]
    reds = row[:, 0]
    assert reds.min() >= 89, 'the film behind is 90, the ball 255'
    between = (reds > 95) & (reds < 250)
    assert between.sum() >= 24, 'a 19 pixel way, on both sides'
    assert (row[:, 2] >= 58).all() and (row[:, 2] <= 92).all()


def test_a_parent_takes_the_shutter_along(media):
    """The child has no key of its own."""
    graph = film(media, ball(), under=[clip('p', {shapes.KEY: ball(0), **ACROSS}, asset_id='s')])
    family = parenting.Family(graph['video_tracks'], graph['media_pool'])
    family.clips['s']['effects'][parenting.KEY] = family.reference('p', 0, SIZE[0]/SIZE[1])
    pictures = all_painters(graph, MS)
    assert_same(pictures)
    family.clips['s']['effects'][shapes.KEY] = ball(0)
    assert np.abs(pictures['exported']-exported(graph, MS)).max() > 60


@pytest.mark.parametrize('more', [
    dict(fxStack=[dict(id='gaussian_blur', params=dict(amount=.3))]),
    dict(colorGradeV1=dict(version=1, exposure=.3)),
    dict(colorGradeV1=dict(version=1, exposure=.3), fxStack=[dict(id='glow_pro', params=dict(amount=.8, threshold=.05))]),
    dict(blendMode='screen'),
    dict(crop=dict(left=20., right=0., top=0., bottom=0., feather=0., zoom_to_fill=False)),
], ids=['effect', 'grade', 'grade and effect', 'screen', 'crop'])
def test_it_goes_with_the_rest_of_the_layer(media, more, monkeypatch):
    from twobyteasr.playback.live_effects import LiveEffects
    monkeypatch.setattr(LiveEffects, '_choose', lambda self, route, signature: 1.)
    pictures = all_painters(film(media, ball(), dict(opacity=.8), **ACROSS, **more), MS, FILM_PAINTERS)
    assert_same(pictures)
    wanted = the_long_way(film(media, ball(0), dict(opacity=.8), **ACROSS, **more), MS, moments=24)
    if more.get('blendMode') != 'screen':       # the mean is taken before the layer is laid on the film
        assert np.abs(pictures['exported']-wanted).mean() < .5


def test_a_moving_layer_is_cut_by_a_matte_and_cuts_as_one(media):
    for matte, cut in ((ball(0), ball()), (ball(), ball(0))):
        moves = (dict(), ACROSS) if matte is not None and 'shutter' not in matte['doc'] else (ACROSS, dict())
        graph = film(media, cut, **uses('m'), **moves[1],
                     over=[clip('matte', gives('m', **{shapes.KEY: matte}, **moves[0]), asset_id='s')])
        pictures = {name: paint(graph, MS) for name, paint in lp.PAINTERS.items() if name != 'exported_film'}
        assert_same(pictures)


def test_the_blur_is_as_long_as_the_film_moves_in_a_frame(media):
    """A clip at twice the speed passes twice as much of its own time in one project frame."""
    movie, blank = media
    def made(angle):
        return graph_of(movie, [clip('v'), clip('s', {shapes.KEY: path_moving(angle)}, asset_id='s', playback_rate=2.,
                                                timeline_out_ms=500)], pictures={'s': blank})
    pictures = all_painters(made(ANGLE), 200)
    assert_same(pictures)
    assert np.abs(pictures['exported']-the_long_way(made(0), 200)).mean() < .35


def test_a_layer_in_space_keeps_its_place_sharp():
    pose = dict(transform={})
    effects = {shapes.KEY: ball()}
    assert layer_shutter.samples(lambda offset: dict(transform=dict(position_x=.5+offset/100)), effects, 40., 16/9)
    assert layer_shutter.samples(lambda offset: pose, effects, 40., 16/9) is None
    assert layer_shutter.samples(lambda offset: pose, {shapes.KEY: ball(0)}, 40., 16/9) is None
    from twobyteasr.timeline import layer3d
    space = {**effects, layer3d.KEY: dict(enabled=True)}
    if layer3d.enabled(space):
        assert layer_shutter.samples(lambda offset: dict(transform=dict(position_x=.5+offset/100)), space, 40., 16/9) is None


def test_few_moments_do_where_hardly_anything_moves(monkeypatch):
    drawn = []
    kernel = content_layer.module()
    monkeypatch.setattr(content_layer, 'renderer', lambda *asked: drawn.append(1) or kernel.render_shapes(*asked))
    content_layer.forget()
    from PySide6.QtGui import QImage
    blank = QImage(*SIZE, QImage.Format.Format_ARGB32)
    blank.fill(0)
    content_layer.layer_picture(blank, {shapes.KEY: path_moving()}, MS, frame_ms=.5)
    assert len(drawn) == layer_shutter.FEW
    drawn.clear()
    content_layer.layer_picture(blank, {shapes.KEY: path_moving()}, MS, frame_ms=40.)
    assert len(drawn) == layer_shutter.MANY
    drawn.clear()
    content_layer.layer_picture(blank, {shapes.KEY: path_moving()}, 900, frame_ms=40.)
    assert len(drawn) == 1
    content_layer.forget()


# ---------------------------------------------------------------- the cards, conversion, Lottie

def _shutter_row(page, card, layer_of):
    row = card.shutter
    card.tabs[2].click()
    assert row.isVisibleTo(card.card) and row.spin.value() == 0 == row.slider.value()
    steps = page.undo_stack.index()
    row.slider.setSliderDown(True)
    for angle in (40, 120, 200):
        row.slider.setValue(angle)
        shown = page._video_effects_preview_overrides[card.target()[1].id]
        assert layer_shutter.angle_of(shown) == angle == row.spin.value(), 'the picture follows the drag'
        assert page.undo_stack.index() == steps
    row.slider.setSliderDown(False)
    assert layer_of()['doc']['shutter'] == 200 and page.undo_stack.index() == steps+1
    assert card.target()[1].id not in page._video_effects_preview_overrides
    row.spin.setValue(180)
    row.spin.editingFinished.emit()
    assert layer_of()['doc']['shutter'] == 180 == row.slider.value() and page.undo_stack.index() == steps+2
    row.spin.setValue(0)
    row.spin.editingFinished.emit()
    assert 'shutter' not in layer_of()['doc'], 'shut again: the document it was'
    page.undo_stack.undo()
    card.refresh()
    assert row.spin.value() == 180 == row.slider.value()


def test_the_shape_card_has_the_shutter(tmp_path, monkeypatch):
    from tests.test_shape_pen_editor import shape_page
    with shape_page(tmp_path, monkeypatch, shape='rect') as (page, card):
        _shutter_row(page, card, card.stored_layer)
        card.add_item('ellipse')
        assert card.stored_layer()['doc']['shutter'] == 180, "it is the layer's, not one shape's"


def test_the_text_card_has_the_shutter_and_the_shape_made_of_it_keeps_it(tmp_path, monkeypatch):
    from tests.text_page import text_page
    from twobyteasr.playback import text_fonts
    from twobyteasr.timeline.text_to_shape import convert
    with text_page(tmp_path, monkeypatch) as (page, card, _kernel):
        _shutter_row(page, card, card.stored_layer)
    made = text.clean(dict(text.new_layer(*SIZE), doc=dict(text.new_layer(*SIZE)['doc'], shutter=ANGLE)))
    text_fonts.require(made)
    described = text.frame_json(made, 0, text_fonts.registered_key, text_fonts.registered_fallback(made))
    shape, _lost = convert(made, content_layer.module('outline_text').outline_text(described))
    assert shape['doc']['shutter'] == ANGLE


def test_lottie_brings_and_takes_the_blur():
    from twobyteasr.timeline import lottie_import
    square = [dict(ty='gr', it=[dict(ty='rc', p=dict(k=[50, 50]), s=dict(k=[60, 60]), r=dict(k=0)), dict(ty='fl', c=dict(k=[1, 0, 0]), o=dict(k=100)),
                                dict(ty='tr', p=dict(k=[0, 0]), a=dict(k=[0, 0]), s=dict(k=[100, 100]), r=dict(k=0), o=dict(k=100))])]
    def read(**more):
        layer = dict(dict(ty=4, nm='L', ind=1, ip=0, op=60, st=0, ks={}, shapes=square), **more.pop('layer', {}))
        data = dict(dict(v='5.7.0', fr=30, ip=0, op=60, w=400, h=300, layers=[layer]), **more)
        plan = lottie_import.convert(lottie_import.read(json.dumps(data).encode()), (400, 300))
        return plan.layers[0].content['doc'], [note.plain() for note in plan.notes]
    assert 'shutter' not in read()[0]
    assert read(layer=dict(mb=1))[0]['shutter'] == 180, "After Effects' own"
    doc, said = read(layer=dict(mb=1), mb=dict(sa=270))
    assert doc['shutter'] == 270 and not any('运动模糊' in text for text in said)
