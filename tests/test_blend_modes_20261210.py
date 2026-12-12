"""The full blend-mode list (2026-12-10, user: the opacity chip's blend modes were too few).

Studio offered six modes; it now offers Photoshop's 26 in its groups. Every painter draws them the
same way (paused preview, playback thread, colour snapshot, still and film export; the 3D engine);
old projects keep their six values.
"""
import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import colorsys
import sys

import numpy as np
import pytest
from PySide6.QtCore import QRectF
from PySide6.QtGui import QColor, QImage, QPainter, QTransform
from PySide6.QtWidgets import QApplication

from twobyteasr.playback import blend_modes
from tests.layer_parity import FILM_PAINTERS, SIZE, all_painters, assert_same, clip, exported, graph_of, write_movie, \
    write_picture

NEW = tuple(mode for mode in blend_modes.MODES if mode not in blend_modes.LEGACY)


@pytest.fixture(scope='module', autouse=True)
def app():
    return QApplication.instance() or QApplication(sys.argv[:1])


@pytest.fixture(scope='module')
def media(tmp_path_factory):
    folder = tmp_path_factory.mktemp('blend')
    return write_movie(folder/'pattern.mkv'), write_picture(folder/'card.png', (240, 150))


def stack(media, mode, transform=None, **effects):
    movie, picture = media
    top = clip('top', dict(effects, blendMode=mode), transform if transform is not None else
               dict(scale_x=.8, scale_y=.8, position_x=.52, position_y=.47, rotation=12., opacity=.8), asset_id='p')
    return graph_of(movie, [clip('base', {'colorGradeV1': {'version': 1, 'exposure': -.5}}), top],
                    pictures={'p': picture})


# ---- the list --------------------------------------------------------------------------------

def test_the_menu_lists_photoshops_groups_and_keeps_the_old_names():
    assert len(blend_modes.MODES) == 26 == len(set(blend_modes.MODES))
    assert tuple(mode for group in blend_modes.GROUPS for mode in group) == blend_modes.MODES
    assert [len(group) for group in blend_modes.GROUPS] == [1, 5, 5, 7, 4, 4]
    assert set(blend_modes.LEGACY) == {'normal', 'screen', 'multiply', 'overlay', 'softLight', 'addition'}
    assert set(blend_modes.LEGACY) <= set(blend_modes.MODES)
    assert set(blend_modes.LABELS) == set(blend_modes.MODES)
    assert len(set(blend_modes.LABELS.values())) == 26
    # The stored values stay; only two names on screen changed.
    assert blend_modes.LABELS['screen'] == '滤色' and blend_modes.LABELS['addition'] == '线性减淡（添加）'
    assert blend_modes.known('screen') == 'screen' and blend_modes.known('hue') == 'hue'
    assert blend_modes.known('nonsense') == blend_modes.known(None) == blend_modes.known(7) == 'normal'
    painter = blend_modes.painter_modes()
    assert set(painter) == set(blend_modes.MODES)
    assert set(blend_modes.QT_COMPOSITION) | set(blend_modes.COMPUTED) == set(blend_modes.MODES)
    for mode in blend_modes.QT_COMPOSITION:
        assert isinstance(painter[mode], QPainter.CompositionMode), mode
    for mode in blend_modes.COMPUTED:
        assert painter[mode] == mode


def test_old_and_new_values_read_back_from_a_project():
    from twobyteasr.projects.studio_project import normalize_clip_effects
    for mode in blend_modes.MODES:
        assert normalize_clip_effects({'blendMode': mode})['blendMode'] == mode
    assert normalize_clip_effects({'blendMode': 'notAMode'})['blendMode'] == 'normal'
    assert normalize_clip_effects({})['blendMode'] == 'normal'


# ---- the arithmetic ---------------------------------------------------------------------------

def _textbook(mode, b, s):
    """One opaque pixel (R, G, B in 0..1) by the W3C Compositing and Blending formulas, written out
    the long way (SetLum / ClipColor / SetSat), apart from the module's formulation."""
    def lum(c):
        return .3*c[0]+.59*c[1]+.11*c[2]

    def clip_colour(c):
        level, low, high = lum(c), min(c), max(c)
        if low < 0:
            c = [level+(x-level)*level/(level-low) for x in c]
        if high > 1:
            c = [level+(x-level)*(1-level)/(high-level) for x in c]
        return c

    def set_lum(c, level):
        shift = level-lum(c)
        return clip_colour([x+shift for x in c])

    def set_sat(c, saturation):
        low, high = min(c), max(c)
        return [0. if high == low else (x-low)*saturation/(high-low) for x in c]

    def sat(c):
        return max(c)-min(c)

    def burn(x, y):
        return 1. if x >= 1 else 0. if y <= 0 else 1-min(1., (1-x)/y)

    def dodge(x, y):
        return 0. if x <= 0 else 1. if y >= 1 else min(1., x/(1-y))
    channel = {
        'linearBurn': lambda x, y: max(0., x+y-1),
        'vividLight': lambda x, y: burn(x, 2*y) if y <= .5 else dodge(x, 2*y-1),
        'linearLight': lambda x, y: min(1., max(0., x+2*y-1)),
        'pinLight': lambda x, y: min(x, 2*y) if y <= .5 else max(x, 2*y-1),
        'hardMix': lambda x, y: 1. if round(x*255)+round(y*255) >= 255 else 0.,
        'subtract': lambda x, y: max(0., x-y),
        'divide': lambda x, y: (1. if x > 0 else 0.) if y <= 0 else min(1., x/y),
    }
    if mode in channel:
        return [channel[mode](x, y) for x, y in zip(b, s)]
    if mode == 'darkerColor':
        return s if lum(s) < lum(b) else b
    if mode == 'lighterColor':
        return s if lum(s) > lum(b) else b
    if mode == 'hue':
        return set_lum(set_sat(s, sat(b)), lum(b))
    if mode == 'saturation':
        return set_lum(set_sat(b, sat(s)), lum(b))
    if mode == 'color':
        return set_lum(s, lum(b))
    return set_lum(b, lum(s))


def _pixels(count, seed, alpha=None):
    rng = np.random.default_rng(seed)
    out = np.empty((count, 4), np.uint8)
    out[:, :3] = rng.integers(0, 256, (count, 3))
    out[:, 3] = 255 if alpha is None else alpha
    if alpha is None:
        return out
    out[:, :3] = (out[:, :3].astype(np.uint32)*out[:, 3:].astype(np.uint32)//255).astype(np.uint8)
    return out


@pytest.mark.parametrize('mode', blend_modes.COMPUTED)
def test_the_modes_qt_has_not_got_follow_the_textbook(mode):
    under, over = _pixels(3000, 1), _pixels(3000, 2)
    under[:40, :3] = over[:40, :3]                      # equal colours: the ties of Darker / Lighter Color
    under[40:60, :3] = 255 - over[40:60, :3]            # sums of exactly 255: the edge of Hard Mix
    got = blend_modes.blend_arrays(under[None], over[None], mode)[0]
    worst = 0
    for index in range(len(under)):
        b = under[index, 2::-1] / 255
        s = over[index, 2::-1] / 255
        expected = np.clip(np.rint(np.array(_textbook(mode, list(b), list(s))) * 255), 0, 255)
        worst = max(worst, int(np.abs(expected - got[index, 2::-1].astype(int)).max()))
    assert worst <= 1, f'{mode}: off by {worst}'
    assert (got[:, 3] == 255).all()


@pytest.mark.parametrize('mode', ('hue', 'saturation', 'color', 'luminosity'))
def test_the_colour_modes_keep_what_photoshop_keeps(mode):
    """Hue from the layer and lightness from below (colour), and so on, in HLS terms."""
    under = np.array([[[60, 120, 200, 255]]], np.uint8)        # B, G, R: an orange
    over = np.array([[[220, 80, 40, 255]]], np.uint8)          # a blue
    out = blend_modes.blend_arrays(under, over, mode)[0, 0]
    hls = lambda pixel: colorsys.rgb_to_hls(*(pixel[2::-1][:3] / 255))
    lum = lambda pixel: .3*pixel[2]+.59*pixel[1]+.11*pixel[0]
    if mode in ('hue', 'color'):
        assert abs(hls(out)[0] - hls(over[0, 0])[0]) < .02
        assert abs(lum(out) - lum(under[0, 0])) <= 1.5
    else:
        assert abs(lum(out) - lum(over[0, 0] if mode == 'luminosity' else under[0, 0])) <= 1.5


def test_the_fast_paths_give_the_same_bytes_as_the_formula():
    """Opaque pixels go through a table (one-channel modes) or one factor a pixel (colour modes), big
    pictures in bands on threads; all must give what the plain formula gives."""
    rng = np.random.default_rng(5)
    height, width = 420, 520                             # over the size that is done on threads
    under = _pixels(height*width, 7, rng.integers(0, 256, height*width)).reshape(height, width, 4)
    over = _pixels(height*width, 8).reshape(height, width, 4)
    under[:300] = _pixels(300*width, 9).reshape(300, width, 4)          # mostly opaque, like video
    over[::9, :, 3] = 0
    over[::9, :, :3] = 0
    over[5::11] = _pixels(len(over[5::11].reshape(-1, 4)), 10, 90).reshape(over[5::11].shape)
    for mode in blend_modes.COMPUTED:
        for amount in (1., blend_modes.qt_opacity(.37)):
            fast = blend_modes.blend_arrays(under, over, mode, amount)
            plain = blend_modes._general(under, over, mode, amount)
            assert np.array_equal(fast, plain), (mode, amount)


@pytest.mark.parametrize('mode', ('linearBurn', 'hue', 'hardMix', 'divide'))
def test_drawing_through_a_painter_keeps_its_transform_opacity_and_clip(mode):
    backdrop = QImage(200, 140, QImage.Format.Format_ARGB32_Premultiplied)
    backdrop.fill(QColor(30, 140, 200))
    layer = QImage(120, 80, QImage.Format.Format_ARGB32_Premultiplied)
    layer.fill(QColor(230, 90, 40, 255))
    for y in range(80):                                   # a soft edge
        for x in range(0, 20):
            layer.setPixelColor(x, y, QColor(230, 90, 40, x * 12))
    matrix = QTransform().translate(40, 20).rotate(15).scale(1.1, .9)
    drawn = backdrop.copy()
    painter = QPainter(drawn)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
    painter.setOpacity(.6)
    painter.setTransform(matrix)
    blend_modes.draw(painter, QRectF(0, 0, 120, 80), layer, mode)
    painter.end()
    # By hand: the layer as QPainter places it, then the formula.
    placed = QImage(200, 140, QImage.Format.Format_ARGB32_Premultiplied)
    placed.fill(0)
    painter = QPainter(placed)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
    painter.setTransform(matrix)
    painter.drawImage(QRectF(0, 0, 120, 80), layer)
    painter.end()
    array = lambda image: np.frombuffer(image.constBits(), np.uint8).reshape(image.height(), image.width(), 4)
    expected = blend_modes.blend_arrays(array(backdrop), array(placed), mode, blend_modes.qt_opacity(.6))
    assert np.array_equal(array(drawn), expected)
    assert np.array_equal(array(drawn)[:, :15], array(backdrop)[:, :15])    # outside the layer: untouched
    # A clip limits it like any drawing.
    clipped = backdrop.copy()
    painter = QPainter(clipped)
    painter.setClipRect(0, 0, 100, 140)
    painter.setTransform(matrix)
    blend_modes.draw(painter, QRectF(0, 0, 120, 80), layer, mode)
    painter.end()
    assert np.array_equal(array(clipped)[:, 100:], array(backdrop)[:, 100:])


# ---- every painter --------------------------------------------------------------------------

@pytest.fixture(scope='module')
def plain(media):
    return exported(stack(media, 'normal'), 400)


def same_as_export(pictures):
    """The paused and playing previews and the export agree to a step (they did to the byte on
    2026-12-10). The colour snapshot draws a turned layer's edge and the graded base a level or two
    apart from the export with every mode, Normal too (worst 24 there); Hard Mix turns such a step
    into a jump, so the snapshot is held to the mean only."""
    assert_same({name: picture for name, picture in pictures.items() if name != 'snapshot'}, mean=.05, worst=2)
    assert_same(pictures, mean=.35)


@pytest.mark.parametrize('mode', NEW)
def test_every_painter_draws_each_new_mode_alike(media, plain, mode):
    pictures = all_painters(stack(media, mode), 400)
    same_as_export(pictures)
    assert np.abs(pictures['exported'] - plain).mean() > 1, 'the mode changed nothing'


@pytest.mark.parametrize('mode', ('vividLight', 'hue', 'difference'))
def test_the_film_export_draws_the_same(media, mode):
    same_as_export(all_painters(stack(media, mode), 400, FILM_PAINTERS))


@pytest.mark.parametrize('mode', ('colorBurn', 'linearLight', 'luminosity'))
def test_a_3d_layer_blends_alike_in_every_painter(media, monkeypatch, mode):
    from twobyteasr.playback import gpu_engine, space_composer
    from twobyteasr.timeline import layer3d
    for name in (gpu_engine.ENVIRONMENT_SWITCH, gpu_engine.ENVIRONMENT_MODULE, gpu_engine.ENVIRONMENT_ADAPTER):
        monkeypatch.delenv(name, raising=False)
    if space_composer._engine(True) is None:
        pytest.skip(f"the engine cannot be used here: {gpu_engine.status()['error']}")
    assert mode in gpu_engine.blend_modes(), 'the engine was built before 2026-12-10: rebuild it'
    deep = {layer3d.KEY: dict(enabled=True, rotation_y=30.)}
    pictures = all_painters(stack(media, mode, **deep), 400)
    assert_same(pictures, mean=.35)
    flat = exported(stack(media, 'normal', **deep), 400)
    assert np.abs(pictures['exported'] - flat).mean() > 1
    assert not gpu_engine.status()['disabled']


def test_an_engine_built_before_the_new_modes_reads_only_the_old_six(monkeypatch):
    from types import SimpleNamespace
    from twobyteasr.playback import gpu_engine
    monkeypatch.setattr(gpu_engine, 'module', lambda: SimpleNamespace())
    assert gpu_engine.blend_modes() == blend_modes.LEGACY
    monkeypatch.setattr(gpu_engine, 'module', lambda: SimpleNamespace(BLEND_MODES=list(blend_modes.MODES)))
    assert gpu_engine.blend_modes() == blend_modes.MODES
