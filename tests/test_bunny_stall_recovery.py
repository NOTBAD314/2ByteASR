"""Regression coverage for the real Qt raster rig's unstable gaze integrator."""
import math

import pytest

from twobyteasr.design import bunny_life, bunny_physics
from twobyteasr.design.bunny_moves import MOVES


@pytest.mark.parametrize('delay', [.016, .033, .085, .099, .101, .5, 1.0, 3.0])
def test_stalls_never_separate_parallax_layers(delay):
    life = bunny_life.BunnyLife()
    life.next_glance = math.inf
    life.gaze_target = (.8, .4)
    life.advance(0, .25, 0)
    for index in range(1, 100):
        _, _, applied, steps = life.advance(index * delay, .25, 0)
        assert 0 <= applied <= bunny_life.MAX_SIMULATION_DT
        assert steps <= bunny_life.MAX_STEPS
        assert all(math.isfinite(value) for value in life.gaze)
        assert 0 <= life.gaze[0] <= .8 + 1e-9
        assert 0 <= life.gaze[1] <= .4 + 1e-9
        depth_spread = max(bunny_physics.DEPTH.values()) - min(bunny_physics.DEPTH.values())
        assert depth_spread * life.gaze[0] * bunny_physics.GAZE_SHIFT[0] <= 23


@pytest.mark.parametrize('bad', [math.nan, math.inf, -math.inf, 1e9])
def test_invalid_model_input_never_reaches_raster(bad):
    life = bunny_life.BunnyLife()
    life.advance(1.0, .25, 0)
    life.carried = bunny_physics.Pose(x=bad)
    life.gaze[0] = bad
    life.squash.e = bad
    life.rig.parts['earL'].lift = bad
    reason, _, dt, steps = life.advance(1.02, .25, 0)
    assert reason == 'invalid_input'
    assert dt == steps == 0
    assert life.carried is None
    assert life.valid_pose(.25)
    assert life.advance(1.04, .25, 0)[0] == ''


def test_each_authored_motion_fits_model_transform_limits():
    for name, move in MOVES.items():
        for index in range(257):
            progress = index / 256
            assert move.pose(progress, progress * move.seconds).valid(), (name, progress)
