"""The GPU effects against the CPU engine: same look, same size, and a clean way back to the CPU."""
import math
import os
import sys

import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageFilter

from twobyteasr.playback import effect_shaders as shaders, video_effects_engine as engine
from twobyteasr.playback.effect_gpu import EffectSession
from twobyteasr.playback.video_effects_catalog import CATALOG

SIZE = (320, 180)
# per-pixel noise is drawn by the GPU itself: compared by its spread, not pixel by pixel
NOISY = {'vhs', 'film_grain', 'vhs_damage', 'grunge'}
CPU_ONLY = {'pixel_sort'}


def picture(tint=0):
    """Something like footage: soft gradients, a few hard edges, no single-pixel texture."""
    xs, ys = np.meshgrid(np.linspace(0, 1, SIZE[0]), np.linspace(0, 1, SIZE[1]))
    planes = [.5 + .45 * np.sin(5 * xs + tint), .45 + .4 * np.cos(4 * ys + 2 * xs), .3 + .6 * xs * (1 - ys)]
    image = Image.fromarray((np.stack(planes, -1) * 255).clip(0, 255).astype(np.uint8))
    draw = ImageDraw.Draw(image)
    draw.rectangle((40, 30, 130, 110), fill=(230, 60 + tint * 20, 40))
    draw.ellipse((170, 50, 290, 160), fill=(30, 120, 220))
    draw.polygon([(90, 170), (150, 60), (210, 170)], fill=(240, 235, 90))
    return image.filter(ImageFilter.GaussianBlur(.8)).convert('RGBA')


@pytest.fixture(scope='module')
def gpu():
    if os.environ.get('TWOBYTEASR_EFFECT_GPU') == '0':      # conftest.py: every other test draws with the CPU
        os.environ['TWOBYTEASR_EFFECT_GPU'] = '1'
    session = EffectSession()
    if not session.wait():
        session.close()
        if os.environ.get('TWOBYTEASR_REQUIRE_GPU') == '1':
            pytest.fail(session.error)
        pytest.skip(f'no Direct3D 11 here: {session.error}')
    yield session
    session.close()


def cut_out(tint=0):
    """The same picture as a layer with soft-edged shapes and nothing around them."""
    image, mask = picture(tint), Image.new('L', (SIZE[0]*4, SIZE[1]*4))
    brush = ImageDraw.Draw(mask)
    brush.rounded_rectangle((180, 130, 700, 520), 70, fill=255)
    brush.ellipse((800, 240, 1100, 560), fill=170)
    image.putalpha(mask.resize(SIZE, Image.Resampling.BOX))
    return Image.composite(image, Image.new('RGBA', SIZE), image.getchannel('A').point(lambda value: 255 if value else 0))


def bgra(image):
    return np.ascontiguousarray(np.asarray(image.convert('RGBA'))[..., [2, 1, 0, 3]])


def draw(gpu, image, plan, pictures=None):
    answer = gpu.render(bgra(image).tobytes(), image.size, plan, pictures)
    assert answer is not None, gpu.error
    pixels, size = answer
    return np.frombuffer(pixels, np.uint8).reshape(size[1], size[0], 4)[..., [2, 1, 0, 3]].astype(float)


def seen(pixels):
    """What ends up on a grey canvas: colour under full transparency does not count."""
    alpha = pixels[..., 3:] / 255
    return pixels[..., :3] * alpha + 128 * (1 - alpha)


def compare(name, expected, actual):
    assert expected.shape == actual.shape, name
    first, second = seen(expected), seen(actual)
    if name in NOISY:
        assert abs(first.mean() - second.mean()) < 2.5, name
        assert abs(first.std() - second.std()) < 4, name
        return
    difference = np.abs(first - second)
    assert difference.mean() < 1.6, f'{name}: mean {difference.mean():.2f}, p99 {np.percentile(difference, 99):.0f}'


def match_layers(name, expected, actual):
    compare(name, expected, actual)
    assert expected.shape == actual.shape, name
    if name in NOISY:
        assert np.abs(expected[..., 3] - actual[..., 3]).mean() < 1.6, name
        return
    for grey in (0, 255):
        first, second = (p[..., :3] * p[..., 3:] / 255 + grey * (1 - p[..., 3:] / 255) for p in (expected, actual))
        difference = np.abs(first - second)
        assert difference.mean() < 1.6, f'{name} on {grey}: mean {difference.mean():.2f}, p99 {np.percentile(difference, 99):.0f}'


@pytest.mark.parametrize('name', [p.id for p in CATALOG.values() if p.kind == 'effect'])
def test_effect_matches_the_cpu(gpu, name):
    image, other = picture(), picture(1)
    for progress, params in ((.37, {}), (.8, {'mix': .6, 'amount': .4})):
        plan = shaders.Plan(image.size)
        history = {'before': bgra(other)} if name == 'datamosh' else None
        taken = shaders.stack_plan(plan, [dict(id=name, params=params)], progress, history='before' if history else None)
        assert taken == (0 if name in CPU_ONLY else 1), name
        if name in CPU_ONLY:
            return
        expected = engine.render_effect(name, image, progress, params, previous=other)
        compare(name, np.asarray(expected).astype(float), draw(gpu, image, plan, history))


@pytest.mark.parametrize('name', [p.id for p in CATALOG.values() if p.kind == 'transition'])
def test_transition_matches_the_cpu(gpu, name):
    for incoming in (False, True):
        for progress in (.12, .55, .9):
            image = picture(int(incoming))
            plan = shaders.Plan(image.size)
            assert shaders.transition_plan(plan, name, incoming, progress), name
            expected = engine.transition_layer(name, image, incoming, progress)
            compare(name, np.asarray(expected).astype(float), draw(gpu, image, plan))


@pytest.mark.parametrize('incoming', [False, True])
def test_the_ends_of_a_transition_show_one_side(gpu, incoming):
    image = picture()
    for progress in (0., 1.):
        plan = shaders.Plan(image.size)
        assert shaders.transition_plan(plan, 'impact_push', incoming, progress)
        shown = incoming == bool(progress)
        assert bool(plan.passes) != shown           # nothing to draw when the side is simply there
        if plan.passes:
            assert draw(gpu, image, plan)[..., 3].max() == 0


@pytest.mark.parametrize('name', [p.id for p in CATALOG.values() if p.kind == 'effect'])
def test_effect_on_a_cut_out_layer_matches_the_cpu(gpu, name):
    """Transparency too: on black, on white, and the outline itself."""
    image, other = cut_out(), cut_out(1)
    for progress, params in ((.37, {}), (.8, {'mix': .6, 'amount': .4})):
        plan = shaders.Plan(image.size, opaque=False)
        history = {'before': bgra(other)} if name == 'datamosh' else None
        if not shaders.stack_plan(plan, [dict(id=name, params=params)], progress, history='before' if history else None):
            assert name in CPU_ONLY
            return
        expected = np.asarray(engine.render_effect(name, image, progress, params, previous=other)).astype(float)
        match_layers(name, expected, draw(gpu, image, plan, history))


@pytest.mark.parametrize('name', [p.id for p in CATALOG.values() if p.kind == 'transition'])
def test_transition_of_a_cut_out_layer_matches_the_cpu(gpu, name):
    for incoming in (False, True):
        for progress in (.12, .55, .9):
            image = cut_out(int(incoming))
            plan = shaders.Plan(image.size, opaque=False)
            assert shaders.transition_plan(plan, name, incoming, progress), name
            expected = np.asarray(engine.transition_layer(name, image, incoming, progress)).astype(float)
            match_layers(name, expected, draw(gpu, image, plan))


def test_a_picture_with_holes_keeps_them(gpu):
    image = picture()
    alpha = Image.new('L', SIZE, 255)
    ImageDraw.Draw(alpha).rectangle((0, 0, 100, 179), fill=0)
    image.putalpha(alpha)
    for name in ('mono', 'slow_zoom', 'wave_warp', 'bulge', 'bloom', 'solid_color'):
        plan = shaders.Plan(image.size, opaque=False)
        assert shaders.stack_plan(plan, [dict(id=name)], .5) == 1
        compare(name, np.asarray(engine.render_effect(name, image, .5)).astype(float), draw(gpu, image, plan))


def test_a_stack_runs_in_order_and_skips_what_is_off(gpu):
    image = picture()
    entries = [dict(id='teal_orange'), dict(id='invert', enabled=False), dict(id='bloom'), dict(id='slow_zoom')]
    plan = shaders.Plan(image.size)
    assert shaders.stack_plan(plan, entries, .5) == len(entries)
    compare('stack', np.asarray(engine.render_stack(image, entries, .5)).astype(float), draw(gpu, image, plan))


def test_a_lost_process_falls_back_and_comes_back():
    session = EffectSession()
    if not session.wait():
        session.close()
        pytest.skip(session.error)
    image = picture()
    plan = shaders.Plan(image.size)
    shaders.stack_plan(plan, [dict(id='mono')], .5)
    session.process.kill()
    session.process.join(5)
    assert session.render(bgra(image).tobytes(), image.size, plan) is None
    assert session.state == 'failed' and not session.ready()
    session.failed_at -= 60
    assert session.wait() and session.render(bgra(image).tobytes(), image.size, plan) is not None
    session.close()
    assert not session.ready() and session.state == 'off'


def test_every_shader_body_is_reachable():
    from twobyteasr.playback.color_grading_engine import _grade_plan
    grade = _grade_plan(SIZE,True,'{"version": 1, "exposure": 0.3}')
    used = {row[0] for row in grade.passes}
    for preset in CATALOG.values():
        for progress in (.12, .6):
            plan = shaders.Plan(SIZE)
            if preset.kind == 'effect':
                shaders.stack_plan(plan, [dict(id=preset.id)], progress)
            else:
                shaders.transition_plan(plan, preset.id, True, progress)
            used |= {row[0] for row in plan.passes}
    assert not any(name.startswith('clear:') for name in used)      # an opaque picture runs what it always ran
    assert set(shaders.BODIES) - used <= {'copy', 'premultiply', 'solid_color'}
