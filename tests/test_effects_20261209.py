"""2026-12-09 新画面效果、过渡与字幕入场: what the generic catalogue tests do not pin down.

``test_effect_gpu`` compares every catalogue entry's GPU picture with the CPU engine, and
``test_motion_catalog`` checks every entrance starts hidden and settles; these are the rest.
"""
import time

import numpy as np
from PIL import Image

from twobyteasr.caption_style.motion_catalog import CATEGORIES, ENTRY
from twobyteasr.playback import effect_shaders as shaders, video_effects_engine as engine
from twobyteasr.playback.video_effects_catalog import CATALOG

NEW_EFFECTS = ('turbulent_displace', 'wave_warp_pro', 'echo_trail', 'lens_distortion', 'radial_blur_fx', 'zoom_blur_fx',
               'directional_blur_fx', 'glow_pro', 'edge_glow', 'zoom_mosaic', 'rgb_jitter', 'old_film')
NEW_TRANSITIONS = ('turbulent_dissolve', 'film_burn', 'iris_punch', 'rgb_whip', 'blinds_switch', 'elastic_zoom_cut')
NEW_ENTRIES = ('hover_in', 'jelly_stretch_in', 'char_bounce', 'char_converge', 'flip_pop_in', 'edge_shine_in', 'glitch_tear_in')


def picture(size=(160, 90), seed=3):
    rng = np.random.default_rng(seed)
    base = np.linspace(0, 255, size[0], dtype=np.float32)[None, :, None] * np.ones((size[1], 1, 3), np.float32)
    noise = rng.integers(0, 40, (size[1], size[0], 3))
    return Image.fromarray(np.clip(base + noise, 0, 255).astype(np.uint8)).convert('RGBA')


def test_every_new_preset_is_in_the_catalogue_and_drawn_by_the_gpu():
    assert {CATALOG[k].kind for k in NEW_EFFECTS} == {'effect'}
    assert {CATALOG[k].kind for k in NEW_TRANSITIONS} == {'transition'}
    image = picture()
    for name in NEW_EFFECTS:
        plan = shaders.Plan(image.size)
        assert shaders.stack_plan(plan, [dict(id=name)], .4) == 1, name      # no fallback to the CPU
        assert np.asarray(engine.render_effect(name, image, .4)).shape == (90, 160, 4)
    for name in NEW_TRANSITIONS:
        for incoming in (False, True):
            assert shaders.transition_plan(shaders.Plan(image.size), name, incoming, .5), name


def test_the_next_shot_stays_hidden_until_its_cut():
    image = picture()
    alpha = lambda name, progress: np.asarray(engine.transition_layer(name, image, True, progress))[..., 3]  # noqa: E731
    for name, before, after in (('elastic_zoom_cut', .4, .6), ('rgb_whip', .35, .7), ('blinds_switch', .05, .97)):
        assert alpha(name, before).max() == 0, name
        assert alpha(name, after).mean() > 200, name
    # 百叶: the bands turn one after another, top first.
    middle = alpha('blinds_switch', .62)
    assert middle[:10].mean() > middle[-10:].mean()


def test_barrel_distortion_keeps_the_corners_and_pincushion_pulls_in():
    image = picture()
    source = np.asarray(image)
    barrel = np.asarray(engine.render_effect('lens_distortion', image, .5, {'distortion': 1.}))
    for row, col in ((0, 0), (0, -1), (-1, 0), (-1, -1)):
        assert np.array_equal(barrel[row, col], source[row, col])
    pincushion = np.asarray(engine.render_effect('lens_distortion', image, .5, {'distortion': -1.}))
    assert not np.array_equal(pincushion[0], source[0])


def test_parameters_follow_keyframes():
    image = picture()
    keys = {'amount': [[0., 0.], [1., 1.]]}
    still = engine.render_effect('wave_warp_pro', image, 0., {}, keyframes=keys)
    moved = engine.render_effect('wave_warp_pro', image, 1., {}, keyframes=keys)
    assert np.array_equal(np.asarray(still), np.asarray(image))
    assert not np.array_equal(np.asarray(moved), np.asarray(image))


def test_a_picture_with_holes_moves_them_with_the_warp():
    image = picture()
    alpha = Image.new('L', image.size, 255)
    alpha.paste(0, (0, 0, 60, 90))
    image.putalpha(alpha)
    warped = np.asarray(engine.render_effect('turbulent_displace', image, .5, {'amount': 1.}))[..., 3]
    assert 0 < (warped == 0).mean() < 1 and not np.array_equal(warped, np.asarray(alpha))


def test_the_blurs_export_a_full_hd_frame_in_reasonable_time():
    image = picture((1920, 1080))
    for name in ('radial_blur_fx', 'zoom_blur_fx', 'directional_blur_fx'):
        began = time.perf_counter()
        engine.render_effect(name, image, .3, {})
        assert time.perf_counter() - began < 2.5, name       # 1.5–1.9 s before the PIL route; about .4 s now


def test_new_entrances_sit_in_their_categories():
    found = {m.key: m for m in ENTRY}
    assert set(NEW_ENTRIES) <= set(found)
    names = {c for c, _ in CATEGORIES['entry']}
    assert {found[k].category for k in NEW_ENTRIES} <= names
    assert found['char_bounce'].per_char and found['char_converge'].per_char
