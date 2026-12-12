"""Effects, grade and looks on shape and text layers, in every picture output (motion workbench M5, M5-1 / M5-3).

The kernel draws the layer, the clip's effect stack works on that picture. Paused, playing, colour snapshot and
both exports have to show the same; a blurred edge is soft and keeps its colour, a glow shines past the shape.
"""
import os

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import numpy as np  # noqa: E402
import pytest  # noqa: E402
from PIL import Image  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from tests.layer_parity import FILM_PAINTERS, SIZE, all_painters, assert_same, clip, exported, graph_of, write_movie  # noqa: E402
from twobyteasr.playback import content_layer, effect_gpu  # noqa: E402
from twobyteasr.timeline import content_shapes as shapes, content_text as text  # noqa: E402

MS = 400
pytestmark = pytest.mark.skipif(content_layer.module() is None, reason='the kernel is not built here')

STACKS = {
    'blur': [dict(id='gaussian_blur', params=dict(amount=.7))],
    'glow': [dict(id='glow_pro', params=dict(amount=.9, threshold=.05, radius=.5, color='#ffd27a'))],
    'split': [dict(id='rgb_split', params=dict(amount=.5))],
    'blur, grain of colour, glow': [dict(id='box_blur', params=dict(amount=.2)), dict(id='warm'), dict(id='edge_glow')],
}
GRADE = dict(version=1, exposure=.35, contrast=.2, saturation=.4)


@pytest.fixture(scope='module')
def media(tmp_path_factory):
    QApplication.instance() or QApplication([])
    folder = tmp_path_factory.mktemp('content-effects')
    blank = folder / 'blank.png'
    Image.new('RGBA', SIZE, (0, 0, 0, 0)).save(blank)
    dark = np.full((SIZE[1], SIZE[0], 3), 26, np.uint8)
    return write_movie(folder / 'dark.mkv', picture=lambda index: dark), blank


@pytest.fixture(autouse=True)
def whole_size(monkeypatch):
    """Without a graphics card a playing picture is drawn smaller at first; here the arithmetic is compared."""
    from twobyteasr.playback.live_effects import LiveEffects
    monkeypatch.setattr(LiveEffects, '_choose', lambda self, route, signature: 1.)


def shape_layer():
    return {shapes.KEY: shapes.clean(dict(kind='shape', doc=dict(version=1, size=list(SIZE), items=[dict(
        id='dot', paths=[dict(type='ellipse', cx=240, cy=135, rx=65, ry=65)], fill=dict(color='#ff7a3c'))])))}


def text_layer():
    return {shapes.KEY: text.new_layer(*SIZE)}


LAYERS = dict(shape=shape_layer, text=text_layer)


def graph(media, layer, **effects):
    movie, blank = media
    return graph_of(movie, [clip('v'), clip('s', dict(LAYERS[layer](), **effects), dict(position_x=.52), asset_id='s')], pictures={'s': blank})


@pytest.mark.parametrize('layer', LAYERS)
@pytest.mark.parametrize('stack', STACKS)
def test_an_effect_stack_is_the_same_everywhere(media, layer, stack):
    made = graph(media, layer, fxStack=STACKS[stack])
    pictures = all_painters(made, MS, FILM_PAINTERS)
    assert_same(pictures)
    assert np.abs(pictures['exported'] - exported(graph(media, layer), MS)).mean() > .05, 'the effect shows'


@pytest.mark.parametrize('layer', LAYERS)
def test_a_grade_is_the_same_everywhere(media, layer):
    made = graph(media, layer, colorGradeV1=GRADE, fxStack=STACKS['blur'])
    assert_same(all_painters(made, MS, FILM_PAINTERS))


def test_a_blurred_shape_has_a_soft_edge_without_a_dark_rim(media):
    plain = exported(graph(media, 'shape'), MS)
    blurred = exported(graph(media, 'shape', fxStack=STACKS['blur']), MS)
    row = blurred[SIZE[1] // 2, :SIZE[0] // 2, 0]
    climb = row[np.argmax(row > 30):]
    assert (np.diff(climb[:60]) >= -1).all(), 'from the film into the shape it only gets brighter'
    assert ((blurred[..., 0] > 40) & (blurred[..., 0] < 240)).sum() > 3 * ((plain[..., 0] > 40) & (plain[..., 0] < 240)).sum()
    assert blurred.min() >= 24, 'nothing darker than the film behind it'


def test_a_glow_lights_the_film_around_the_shape(media):
    plain = exported(graph(media, 'shape'), MS)
    lit = exported(graph(media, 'shape', fxStack=STACKS['glow']), MS)
    outside = np.abs(plain - 26).max(axis=2) < 2
    assert (lit[outside].max(axis=1) > 60).sum() > 500
    assert (lit[outside] >= 22).all()


def test_the_preview_is_the_same_without_the_graphics_card(media, monkeypatch):
    """M5-3: the switch changes the speed, not the picture; the kernel's own picture never comes from the card."""
    from twobyteasr.playback import live_effects
    if os.environ.get('TWOBYTEASR_EFFECT_GPU') == '0':
        monkeypatch.setenv('TWOBYTEASR_EFFECT_GPU', '1')
    session = effect_gpu.EffectSession()
    try:
        if not session.wait():
            pytest.skip(f'no Direct3D 11 here: {session.error}')
        shown = {}
        for route, used in (('gpu', session), ('cpu', None)):
            live = live_effects.LiveEffects(playing=False, session=used or _Off())
            for name, stack in STACKS.items():
                image = content_layer.layer_picture(_blank(), shape_layer(), MS)
                stage = dict(stack=stack, phase=.4, seconds=.4, opaque=False)
                drawn = live.draw(image, stage, None).convertToFormat(image.format())
                shown[route, name] = np.frombuffer(drawn.constBits(), np.uint8).reshape(SIZE[1], SIZE[0], 4).astype(float)
                assert live.route == route
        for name in STACKS:
            for grey in (0, 255):
                first, second = (p[..., :3] * p[..., 3:] / 255 + grey * (1 - p[..., 3:] / 255)
                                 for p in (shown['gpu', name], shown['cpu', name]))
                assert np.abs(first - second).mean() < 1.6, name
    finally:
        session.close()


class _Off:
    def ready(self):
        return False

    def snapshot(self):
        return {}


def _blank():
    from PySide6.QtGui import QImage
    image = QImage(*SIZE, QImage.Format.Format_ARGB32)
    image.fill(0)
    return image
