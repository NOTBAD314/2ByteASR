"""2026-12-18 transitions (user: stiff, ugly, hard to use, flickering): camera moves, easing, a steady preview size."""
import math

import numpy as np
import pytest
from PIL import Image, ImageDraw

from twobyteasr.playback import live_effects, transition_motion as motion
from twobyteasr.playback.video_effects_catalog import CATALOG
from twobyteasr.playback.video_effects_engine import render_transition, transition_layer

SIZE = (192, 108)


def frame(colour, mark):
    image = Image.new('RGBA', SIZE, colour)
    ImageDraw.Draw(image).rectangle((60, 30, 130, 80), fill=mark)
    return image


RED, BLUE = frame((200, 60, 40, 255), (240, 240, 240, 255)), frame((30, 80, 200, 255), (20, 20, 20, 255))


def share_of_blue(image):
    pixels = np.asarray(image.convert('RGB')).astype(int)
    blue, red = (pixels[..., 2] > pixels[..., 0] + 60).sum(), (pixels[..., 0] > pixels[..., 2] + 60).sum()
    return blue / max(1, red + blue)


def test_every_preset_starts_on_one_side_and_ends_on_the_other():
    for preset in (p for p in CATALOG.values() if p.kind == 'transition'):
        assert share_of_blue(render_transition(preset.id, RED, BLUE, .001)) < .05, preset.id
        assert share_of_blue(render_transition(preset.id, RED, BLUE, .999)) > .95, preset.id


@pytest.mark.parametrize('name', sorted(motion.MOTIONS))
def test_a_camera_move_goes_one_way(name):
    """The share of the arriving picture never steps back (an older picture never comes back)."""
    shares = [share_of_blue(render_transition(name, RED, BLUE, k / 40)) for k in range(1, 40)]
    assert all(b >= a - .08 for a, b in zip(shares, shares[1:])), [round(s, 2) for s in shares]


def test_a_push_leaves_no_still_copy_behind():
    """Before 12-18 the leaving picture moved over an unmoved copy of itself; now the left part is the new one."""
    image = render_transition('impact_push', RED, BLUE, .5)
    left = np.asarray(image)[:, :SIZE[0] // 4, :3].astype(int)
    assert (left[..., 0] > left[..., 2] + 60).mean() < .02


def test_a_push_goes_straight_also_in_older_projects():
    straight = motion.pose('impact_push', False, .5, {'amount': .72, 'angle': 0.})
    saved = motion.pose('impact_push', False, .5, {'amount': .72, 'angle': motion.OLD_DEFAULT_ANGLE})
    assert saved == straight and straight.y == 0
    assert CATALOG['impact_push'].parameters[1].default == 0.
    assert motion.pose('impact_push', False, .5, {'amount': .72, 'angle': 90.}).x == pytest.approx(0, abs=1e-9)


def test_moves_ease_in_and_out():
    first = motion.pose('impact_push', False, .05, {'amount': .72}).x
    middle = motion.pose('impact_push', False, .5, {'amount': .72}).x - motion.pose('impact_push', False, .45, {'amount': .72}).x
    assert first < .02 and middle > .1
    assert motion.ease('impact_dissolve', 'optical', .1) < .1 and motion.ease('linear_wipe', 'wipe', .9) > .9
    assert motion.ease('blinds_switch', 'move', .3) == .3


def test_fast_moves_are_blurred_and_slow_ones_sharp():
    fast = motion.spec('impact_whip', False, .5, {'amount': .72}, (1920, 1080))
    slow = motion.spec('impact_push', False, .02, {'amount': .72}, (1920, 1080))
    assert fast.taps > 1 and fast.blur[0] > 0 and fast.blur[1] == 0
    assert slow.taps == 1 and slow.blur == (0., 0.)
    assert motion.spec('impact_whip', False, .5, {'amount': .72}, (320, 180)).taps == fast.taps     # the same at every size


def test_a_card_shows_what_is_behind_it():
    turned = transition_layer('flip_motion', RED, False, .45)
    assert np.asarray(turned)[:, :20, 3].max() == 0


def test_the_first_gpu_picture_of_a_transition_does_not_shrink_the_next(monkeypatch):
    live = live_effects.LiveEffects(playing=True)
    key = ('push',)
    live._measured('gpu', key, 1., live_effects.BUDGET_MS * 6, transition=True)       # setting the programs up
    assert live._choose('gpu', key) == 1.
    for _ in range(live_effects.SETTLE):
        live._measured('gpu', key, 1., 3., transition=True)
    assert live._choose('gpu', key) == 1.
    live._measured('gpu', key, 1., live_effects.BUDGET_MS * 5, transition=True)       # one slow picture half way
    assert live._choose('gpu', key) == 1.                                             # the size is kept to the end


def test_a_transition_settles_on_a_smaller_size_once_and_keeps_it():
    live = live_effects.LiveEffects(playing=True)
    key = ('zoom',)
    for _ in range(live_effects.SETTLE):
        live._measured('cpu', key, .5, live_effects.BUDGET_MS * 2, transition=True)
    kept = live._choose('cpu', key)
    live._measured('cpu', key, kept, .1, transition=True)
    assert live._choose('cpu', key) == kept
