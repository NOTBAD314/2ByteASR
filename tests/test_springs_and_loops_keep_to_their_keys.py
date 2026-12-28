"""關鍵影格的回彈、彈跳、循環、抖動：只在停下來之後作用，不碰還在動的那一段；大小照設定成比例，最後一定回到使用者定的位置。"""
import math

import numpy as np
import pytest

import tests.test_motion_wiggle_loop as shaking
from tests.test_motion_wiggle_loop import at, wiggled
from twobyteasr.timeline import keyframe_modifiers as motion


def keyed(**curves):
    return {"video_keyframes": {field: [list(point) for point in points] for field, points in curves.items()}}


def looped(mode, keys=0, **curves):
    return {**keyed(**curves), motion.KEY: {"position": {**motion.default("loop"), "mode": mode, "keys": keys}}}


def moving(record, *points, group="position", field="position_x"):
    return {**keyed(**{field: points}), motion.KEY: {group: record}}


def value(effects, ms, field="position_x", **options):
    return at(effects, ms, **options)[field]


def offset(effects, ms, field="position_x"):
    return value(effects, ms, field) - value(effects, ms, field, modifiers=False)


REST = [(0, .2, "linear"), (1000, .7, "linear")]                                                                # 每秒 0.5，一秒後停在 0.7


def test_a_spring_swings_past_the_key_and_back_at_its_own_rhythm():
    record = {**motion.default("elastic"), "frequency": 2.0, "decay": 3.0, "amplitude": 1.0}
    effects = moving(record, *REST)
    assert all(offset(effects, ms) == 0 for ms in (0, 400, 999, 1000))                                        # 還在路上不動它
    assert offset(effects, 1100) > .005 and offset(effects, 1350) < -.002 and offset(effects, 1600) > .0005  # 一來一回是 0.5 秒
    for ms in (1250, 1500, 1750):
        assert offset(effects, ms) == pytest.approx(0, abs=1e-6)
    first, second = max(offset(effects, ms) for ms in range(1000, 1250)), max(offset(effects, ms) for ms in range(1500, 1750))
    assert second / first == pytest.approx(math.exp(-3.0 * .5), rel=.01)                                       # 每半秒縮小的比例
    assert value(effects, 1000 + 7000 // 3 + 50) == pytest.approx(.7, abs=1e-12)
    for times in (2.0, .5):
        assert offset(moving({**record, "amplitude": times}, *REST), 1100) == pytest.approx(times * offset(effects, 1100))
    faster = moving(record, (0, .2, "linear"), (500, .7, "linear"))
    assert offset(faster, 600) == pytest.approx(2 * offset(effects, 1100), rel=1e-6)                         # 來得快一倍，盪得大一倍


@pytest.mark.parametrize("kind", ["elastic", "bounce"])
def test_the_swing_ends_where_the_next_movement_begins(kind):
    record = motion.default(kind)
    stays = [(0, .2, "linear"), (500, .6, "linear"), (900, .6, "linear"), (1500, .9, "linear")]
    effects = moving(record, *stays)
    assert abs(offset(effects, 600)) > .001 and (kind == "bounce" or offset(effects, 899.9) != 0)
    assert all(offset(effects, ms) == 0 for ms in (900, 1000, 1499))
    held = moving(record, (0, .2, "linear"), (500, .6, "hold"), (900, .8, "linear"), (1500, .3, "linear"))
    assert abs(offset(held, 600)) > .001 and offset(held, 1000) == 0 and abs(offset(held, 1600)) > .001
    through = moving(record, (0, .2, "linear"), (500, .6, "linear"), (900, .8, "linear"))
    assert offset(through, 600) == 0 and abs(offset(through, 1000)) > .0005                                     # 中途經過的不算停下來
    jump = moving(record, (0, .2, "hold"), (500, .6, "linear"))
    assert offset(jump, 600) == 0                                                                             # 直接跳過去沒有速度


def test_a_bounce_stays_on_its_side_and_gets_lower_every_time():
    record = {**motion.default("bounce"), "gravity": 9.0, "elasticity": .6, "jumps": 3}
    effects = moving(record, *REST)
    curve = np.array([offset(effects, 1000 + ms) for ms in range(0, 900)])
    assert curve.max() <= 1e-12 and curve.min() < -.004
    ground = [ms for ms in range(1, 899) if curve[ms] > curve[ms - 1] and curve[ms] >= curve[ms + 1] and curve[ms] > -.0005]        # 碰到地面的時刻
    tops = [-curve[a:b].min() for a, b in zip([0, *ground], ground)]
    assert len(tops) == 3 and all(low == pytest.approx(high * .36, rel=.05) for high, low in zip(tops, tops[1:]))
    assert value(effects, 1000 + math.ceil(1000 * motion.duration(motion.clean(record)))) == pytest.approx(.7, abs=1e-12)
    other_way = moving(record, (0, .7, "linear"), (1000, .2, "linear"))
    assert min(offset(other_way, 1000 + ms) for ms in range(0, 900, 5)) >= -1e-12 and offset(other_way, 1060) == pytest.approx(-offset(effects, 1060))


def test_both_directions_of_a_move_swing_along_the_same_line():
    effects = {**keyed(position_x=[[0, .2, "linear"], [1000, .8, "linear"]], position_y=[[0, .6, "linear"], [1000, .3, "linear"]]), motion.KEY: {"position": motion.default("elastic")}}
    for ms in (1060, 1200, 1400):
        assert offset(effects, ms, "position_y") == pytest.approx(-.5 * offset(effects, ms, "position_x"))


# --- 循環 -------------------------------------------------------------------

KEYS = dict(position_x=[[100, .2, "linear"], [500, .8, "linear"], [900, .4, "linear"]])


@pytest.mark.parametrize("seconds", range(4))
def test_a_loop_repeats_every_turn_exactly(seconds):
    for ms in range(100, 900, 50):
        plain = value(looped("cycle", **KEYS), ms, modifiers=False)
        turn = 900 - 100
        assert value(looped("cycle", **KEYS), ms + turn * (seconds + 1) + .001) == pytest.approx(plain, abs=1e-4)
        assert value(looped("pingpong", **KEYS), ms + 2 * turn * (seconds + 1)) == pytest.approx(plain, abs=1e-9)
        assert value(looped("pingpong", **KEYS), 2 * 900 - ms + 2 * turn * seconds) == pytest.approx(plain, abs=1e-9)      # 倒著走
    assert value(looped("cycle", **KEYS), 900) == value(looped("pingpong", **KEYS), 900) == pytest.approx(.4)                # 最後一格本身不變


@pytest.mark.parametrize("keys, first", [(0, 100), (2, 500), (3, 100), (9, 100), (1, 100)])
def test_only_the_last_keys_that_were_asked_for_repeat(keys, first):
    effects = looped("cycle", keys, **KEYS)
    assert value(effects, 900 + 60) == pytest.approx(value(effects, first + 60, modifiers=False), abs=1e-9)


def test_a_loop_of_nothing_stands_still():
    for points in ([[500, .3, "linear"]], [[500, .3, "linear"], [500, .3, "linear"]]):
        for mode in ("cycle", "pingpong", "continue"):
            assert value(looped(mode, position_x=points), 2000) == .3
    jump = looped("continue", position_x=[[100, .2, "hold"], [500, .6, "linear"]])
    assert value(jump, 3000) == .6                                                                              # 跳過去的沒有速度可以延續


# --- 抖動 -------------------------------------------------------------------

def test_shaking_is_as_strong_as_asked_and_centred_on_the_value():
    base = dict(shaking.BASE)
    times = range(0, 60000, 37)
    for group, field in (("position", "position_x"), ("rotation", "rotation")):
        weak, strong = ([value(wiggled(group, amplitude=size, frequency=3.0, seed=5), ms, field) - base.get(field, 0) for ms in times] for size in (.1, .2))
        assert np.allclose(np.array(strong), 2 * np.array(weak)) and abs(np.mean(weak)) < .01 and .06 < np.max(np.abs(weak)) <= .1


def test_scale_and_opacity_shake_relative_to_the_value():
    big, small = (value({**keyed(scale_x=[[0, size, "linear"], [1, size, "linear"]]), motion.KEY: {"scale": {**motion.default("wiggle", "scale"), "amplitude": .2, "seed": 3}}}, 777, "scale_x") for size in (2.0, 1.0))
    assert big == pytest.approx(2 * small) and small != 1.0
    for level in (0.0, .5, 1.0):
        effects = {**keyed(opacity=[[0, level, "linear"], [1, level, "linear"]]), motion.KEY: {"opacity": {**motion.default("wiggle", "opacity"), "amplitude": .4}}}
        seen = [value(effects, ms, "opacity") for ms in range(0, 20000, 61)]
        assert max(seen) <= level + 1e-12 and min(seen) >= level * .6 - 1e-12
