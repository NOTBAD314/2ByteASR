"""Effects on a picture with transparency: a shape, a title, a sticker (motion workbench M5).

Averaging and moving pixels is the same sum whether the layer is laid over a backdrop before or after
it, so drawing the effect on the transparent layer and then laying it over black or white has to give
what the effect makes of the flattened picture. Lights have to leave the shape. A picture without
transparency is drawn by the very same arithmetic as before (``test_w2b_effects_100_catalog``).
"""
import numpy as np
import pytest
from PIL import Image, ImageDraw

from twobyteasr.playback import video_effects_engine as engine
from twobyteasr.playback.video_effects_catalog import CATALOG

SIZE = (320, 180)
COLOUR = (225, 70, 40)

AVERAGES = ('gaussian_blur', 'box_blur', 'tilt_shift', 'mosaic', 'zoom_mosaic', 'echo_trail',
            'radial_blur_fx', 'zoom_blur_fx', 'directional_blur_fx', 'mirror_tiles')
MOVES = ('elastic_bounce', 'impact_pop', 'impact_shake', 'motion_tween', 'slow_zoom', 'pendulum', 'film_jitter',
         'wave_warp', 'heat_haze', 'rolling_shutter', 'ripple', 'fish_eye', 'bulge', 'pinch',
         'turbulent_displace', 'wave_warp_pro', 'lens_distortion', 'interlace', 'tracking', 'datamosh')
SPLITS = ('rgb_split', 'chromatic_lens', 'rgb_jitter', 'jlitch')
LIGHTS = ('bloom', 'glow_pro', 'edge_glow')
TORN = ('crt', 'vhs', 'digital_glitch')


def shape(colour=COLOUR, second=(245, 245, 245)):
    """Soft-edged shapes, as the kernel hands them over: nothing under full transparency."""
    mask = Image.new('L', (SIZE[0] * 4, SIZE[1] * 4))
    ImageDraw.Draw(mask).rounded_rectangle((340, 180, 740, 560), 60, fill=255)
    other = Image.new('L', mask.size)
    ImageDraw.Draw(other).ellipse((820, 260, 1060, 500), fill=200)
    picture = Image.new('RGBA', SIZE)
    for ink, part in ((colour, mask), (second, other)):
        layer = Image.new('RGBA', SIZE, (*ink, 255))
        layer.putalpha(part.resize(SIZE, Image.Resampling.BOX))
        picture.alpha_composite(layer)
    return picture


def over(picture, grey):
    ground = Image.new('RGBA', picture.size, (grey, grey, grey, 255))
    ground.alpha_composite(picture.convert('RGBA'))
    return np.asarray(ground.convert('RGB')).astype(float)


def drawn(name, picture, progress=.37, **params):
    return engine.render_effect(name, picture, progress, params, previous=picture)


@pytest.mark.parametrize('mix', [1., .6])
@pytest.mark.parametrize('name', AVERAGES + MOVES)
def test_an_effect_that_moves_or_averages_is_the_same_before_and_after_the_backdrop(name, mix):
    picture = shape()
    layer = drawn(name, picture, mix=mix)
    for grey in (0, 255):
        if grey and name in ('elastic_bounce', 'impact_pop', 'impact_shake', 'motion_tween', 'slow_zoom', 'pendulum', 'film_jitter'):
            continue                        # these leave black past the edge of an opaque picture
        flat = Image.fromarray(over(picture, grey).astype(np.uint8)).convert('RGBA')
        wanted = over(engine.render_effect(name, flat, .37, dict(mix=mix), previous=flat), 0)
        difference = np.abs(over(layer, grey) - wanted)
        assert difference.max() <= 4 and difference.mean() < 1, (name, grey, difference.max(), difference.mean())


@pytest.mark.parametrize('name', AVERAGES)
def test_a_softened_edge_keeps_the_colour_of_the_shape(name):
    pixels = np.asarray(drawn(name, shape(second=COLOUR))).astype(float)
    solid = pixels[..., 3] > 40
    assert solid.any()
    assert np.abs(pixels[solid][:, :3] - COLOUR).max() <= 8, name


def test_a_blur_softens_the_outline_itself():
    before, after = np.asarray(shape())[..., 3], np.asarray(drawn('gaussian_blur', shape()))[..., 3]
    assert ((after > 8) & (after < 247)).sum() > 3 * ((before > 8) & (before < 247)).sum()
    assert (after[before == 0] > 8).any()


@pytest.mark.parametrize('name', SPLITS + TORN)
def test_torn_channels_take_their_own_edge_along(name):
    picture = shape(colour=(255, 255, 255), second=(255, 255, 255))
    layer = drawn(name, picture, amount=.9)
    if name in SPLITS:
        flat = Image.fromarray(over(picture, 0).astype(np.uint8)).convert('RGBA')
        wanted = over(engine.render_effect(name, flat, .37, dict(amount=.9)), 0)
        assert np.abs(over(layer, 0) - wanted).max() <= 3
    pixels = np.asarray(layer).astype(int)
    solid = pixels[..., 3] > 250
    assert solid.any()
    assert pixels[solid][:, :3].max(axis=1).min() > 60, f'{name}: black inside a white shape'


@pytest.mark.parametrize('name', SPLITS)
def test_a_split_colour_leaves_no_dark_line(name):
    """The blue of an orange shape is weak: alone past the edge it is a faint tint, not a black rim."""
    picture = shape(second=COLOUR)
    layer = np.asarray(drawn(name, picture, amount=.5)).astype(float)
    dark = (layer[..., 3] > 128) & (layer[..., :3].max(axis=2) < 60)
    assert not dark.any(), int(dark.sum())


@pytest.mark.parametrize('name', LIGHTS)
def test_light_leaves_the_shape(name):
    picture = shape()
    layer = drawn(name, picture, amount=.9, threshold=.1) if name == 'glow_pro' else drawn(name, picture, amount=.9)
    outside = np.asarray(picture)[..., 3] == 0
    alpha = np.asarray(layer)[..., 3].astype(int)
    assert alpha[outside].max() > 25
    assert alpha[0, 0] == 0 and (alpha + 1 >= np.asarray(picture)[..., 3]).all()
    # no dark ring around the shape: never darker than before in its strongest channel
    for grey in (0, 60):
        assert (over(layer, grey)[..., 0] >= over(picture, grey)[..., 0] - 2).all(), grey


def test_a_dark_shape_throws_no_shadow_when_it_glows():
    picture = shape(colour=(0, 0, 0), second=(0, 0, 0))
    for name in ('bloom', 'glow_pro'):
        outside = np.asarray(picture)[..., 3] == 0
        assert np.asarray(drawn(name, picture, amount=1.))[..., 3][outside].max() == 0, name


def test_sharpening_does_not_brighten_the_rim_of_a_flat_shape():
    pixels = np.asarray(drawn('sharpen', shape(second=COLOUR), amount=1.)).astype(float)
    solid = pixels[..., 3] > 60
    assert np.abs(pixels[solid][:, :3] - COLOUR).max() <= 6


def test_a_half_strength_fill_keeps_its_colour():
    pixels = np.asarray(drawn('solid_color', shape(), color='#204080', mix=.5))
    assert np.abs(pixels[0, 0].astype(int) - (0x20, 0x40, 0x80, 128)).max() <= 2


@pytest.mark.parametrize('name', ('mono', 'sepia', 'invert', 'warm', 'vignette', 'old_film', 'film_grain', 'light_leak_fx'))
def test_colour_effects_leave_the_outline_alone(name):
    picture = shape()
    assert np.array_equal(np.asarray(drawn(name, picture))[..., 3], np.asarray(picture)[..., 3])


def test_every_effect_takes_a_picture_with_transparency():
    for preset in CATALOG.values():
        if preset.kind == 'effect':
            result = engine.render_effect(preset.id, shape(), .5, {}, previous=shape())
            assert result.mode == 'RGBA', preset.id
            if preset.family != 'canvas':
                assert result.size == SIZE, preset.id


@pytest.mark.parametrize('name', ('gaussian_blur', 'box_blur', 'bloom', 'glow_pro', 'edge_glow'))
def test_a_small_shape_is_drawn_as_the_whole_picture_would_be(name):
    """Only the part the effect can reach is computed; the numbers are those of the whole picture."""
    small = Image.new('RGBA', (640, 360))
    small.paste(shape().resize((160, 90)), (400, 250))
    whole = small.copy()
    whole.putpixel((0, 0), (0, 0, 0, 1)); whole.putpixel((639, 359), (0, 0, 0, 1))        # its box is everything
    first, second = (np.asarray(engine.render_effect(name, item, .5, {})).astype(int) for item in (small, whole))
    assert np.abs(first - second)[4:-4, 4:-4].max() <= 1
