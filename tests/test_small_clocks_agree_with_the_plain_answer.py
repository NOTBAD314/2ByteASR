"""時間軸上各種快速算法，都拿最笨但一定對的算法來對：找還沒結束的片段、片段對齊到來源格線、進出點、吸附的先後、音量曲線的每一刻、長片分段後的編號、預覽暫存什麼時候可以換上去。"""
import random
from fractions import Fraction
from types import SimpleNamespace

import pytest

from twobyteasr.playback import audio_envelope, render_cache_demand
from twobyteasr.playback.render_cache_handoff import FrameHandoff, aligned
from twobyteasr.recognition import shard_identity
from twobyteasr.timeline.interval_end_index import IntervalEndIndex
from twobyteasr.timeline.media_edit_time import asset_frame_rate, frame_time, range_point, source_at
from twobyteasr.timeline.studio_snap_policy import SnapPoint, rank


# --- 還沒結束的片段 ---------------------------------------------------------

@pytest.mark.parametrize("seed", range(6))
def test_everything_still_running_is_found(seed):
    pick = random.Random(seed)
    for _ in range(60):
        ends = [pick.randrange(20) for _ in range(pick.randrange(0, 14))]
        if pick.random() < .3:
            ends.sort()
        index = IntervalEndIndex(ends)
        for _ in range(20):
            stop, cutoff = pick.randrange(-2, 17), pick.randrange(-1, 21)
            assert index.before_with_end_after(stop, cutoff) == tuple(at for at in range(max(0, min(stop, len(ends)))) if ends[at] > cutoff)


# --- 片段與來源格線 ---------------------------------------------------------

def clip(start, end, source, source_end, rate=1.):
    return SimpleNamespace(timeline_in_ms=start, timeline_out_ms=end, source_in_ms=source, source_out_ms=source_end, playback_rate=rate)


@pytest.mark.parametrize("rate", [Fraction(25), Fraction(30000, 1001), Fraction(60)])
@pytest.mark.parametrize("row", [clip(1000, 3000, 400, 2400), clip(500, 1500, 0, 2000, 2.), clip(0, 4000, 1000, 3000, .5)])
def test_a_time_moves_to_the_nearest_picture_of_its_own_film(row, rate):
    speed = Fraction(row.source_out_ms - row.source_in_ms, row.timeline_out_ms - row.timeline_in_ms)
    for at in range(row.timeline_in_ms, row.timeline_out_ms, 37):
        moved, index = frame_time(row, at, rate)
        exact = row.source_in_ms + (at - row.timeline_in_ms) * speed
        assert source_at(row, at) == exact and abs(index - exact * rate / 1000) <= Fraction(1, 2)                                 # 剛好在兩格正中間時取哪一格都算最近
        assert abs(row.source_in_ms + (moved - row.timeline_in_ms) * speed - index * 1000 / rate) <= speed / 2
        assert frame_time(row, moved, rate) == (moved, index)                                                    # 已經在格線上的不再移動
    assert frame_time(row, 1234, None) == (1234, None)


def test_pulling_an_end_outwards_follows_the_speed_of_the_clip():
    row = clip(1000, 2000, 1000, 3000, 2.)
    assert frame_time(row, 2100, Fraction(25), extending=True) == (2100, 80) and frame_time(row, 900, Fraction(25), extending=True) == (900, 20)
    assert frame_time(row, 2109, Fraction(25), extending=True) == (2100, 80) and frame_time(row, 2111, Fraction(25), extending=True) == (2120, 81)
    whole = clip(0, 4000, 0, 8000)
    assert frame_time(clip(1000, 1001, 2000, 2001), 1005, Fraction(25), origin=whole) == (1000, 50)                                                    # 切很短的片段用原本整段的對應


@pytest.mark.parametrize("metadata, rate", [({"frame_rate": "30000/1001", "fps": 30}, Fraction(30000, 1001)), ({"frame_rate": 0, "avg_frame_rate": "25/1"}, 25), ({"frame_rate": "0/0", "fps": 24}, 24), ({"fps": "壞的"}, None), ({"fps": 5000}, None), ({"fps": -5}, None), ({}, None), (None, None)])
def test_an_unknown_frame_rate_is_not_guessed(metadata, rate):
    assert asset_frame_rate(SimpleNamespace(video_metadata=metadata)) == rate and asset_frame_rate(SimpleNamespace()) is None


@pytest.mark.parametrize("points, index, value, result", [
    ((None, None), 0, 300, (300, None)), ((None, 500), 0, 700, (499, 500)), ((None, 500), 0, -5, (0, 500)), ((200, None), 1, 100, (200, 201)), ((200, 400), 1, 9999, (200, 1000)), ((999, None), 1, 0, (999, 1000)), ((1000, None), 1, 0, (1000, 1000)), ((200, 400), 0, 100, (100, 400))])
def test_in_and_out_never_cross(points, index, value, result):
    assert range_point(points, index, value, 1000) == result


# --- 吸附 -------------------------------------------------------------------

def test_the_own_lane_wins_and_a_hold_lets_go_a_little_later():
    own, other, playhead = SnapPoint(1000, "自己", ("v", "1")), SnapPoint(1000, "別軌", ("v", "2")), SnapPoint(1000, "播放頭")
    near = lambda point, value, **how: rank(point, value, ("v", "1"), 80, **how)
    assert near(own, 1080) and not near(own, 1081) and near(playhead, 1080) and near(other, 1030) and not near(other, 1031) and rank(other, 1080, None, 80)
    assert min((near(other, 1001), "別軌"), (near(own, 1060), "自己"))[1] == "自己"                                      # 別軌再近也搶不走
    held = other.guide("start")
    assert near(other, 1045, held=held, moving_edge="start") and not near(other, 1046, held=held, moving_edge="start") and not near(other, 1045, held=held, moving_edge="end") and not near(other, 1045, held=own.guide("start"), moving_edge="start")
    assert near(own, 1120, held=own.guide("start"), moving_edge="start") and not near(own, 1121, held=own.guide("start"), moving_edge="start") and near(own, 1160, held=own.guide(None), release=2)
    assert near(own, 1050, held=own.guide(None)) < near(playhead, 1010) < near(playhead, 1020)                              # 已經吸住的優先，其次看遠近


# --- 音量曲線 ---------------------------------------------------------------

@pytest.mark.parametrize("how", ["linear", "hold", "smooth"])
def test_the_volume_curve_written_for_the_encoder_is_the_curve(how):
    points = [SimpleNamespace(time_ms=at, db=db, interpolation=how) for at, db in ((0, 0.), (1000, -12.), (1500, -12.), (3000, 6.), (4000, -60.))]
    expression = audio_envelope._db_expression(SimpleNamespace(points=points))

    def wanted(at):
        left = max((point for point in points if point.time_ms <= at), key=lambda point: point.time_ms, default=points[0])
        after = [point for point in points if point.time_ms > left.time_ms]
        if not after or how == "hold":
            return left.db
        share = min(1., max(0., (at - left.time_ms) / (after[0].time_ms - left.time_ms)))
        return left.db + (after[0].db - left.db) * (share * share * (3 - 2 * share) if how == "smooth" else share)

    for at in range(0, 5000, 77):
        assert calculate(expression, at) == pytest.approx(wanted(at), abs=1e-6)


def calculate(expression, at):
    """真的算式裡，if 只算選到的那一邊，分號前後依序算。"""
    memory, position = {0: float(at)}, [0]

    def peek():
        return expression[position[0]] if position[0] < len(expression) else ""

    def take(char):
        assert peek() == char, expression[position[0]:]
        position[0] += 1

    def total():
        value = product()
        while peek() and peek() in "+-":
            sign = expression[position[0]]
            position[0] += 1
            value = value + product() if sign == "+" else value - product()
        return value

    def product():
        value = atom()
        while peek() and peek() in "*/":
            sign = expression[position[0]]
            position[0] += 1
            value = value * atom() if sign == "*" else value / atom()
        return value

    def atom():
        if peek() == "-":
            position[0] += 1
            return -atom()
        if peek() == "(":
            take("(")
            value = total()
            while peek() == ";":
                take(";")
                value = total()
            take(")")
            return value
        start = position[0]
        while peek() and (peek().isalnum() or peek() in "."):
            position[0] += 1
            if expression[position[0] - 1] == "e" and peek() == "-" and expression[start].isdigit():
                position[0] += 1
        name = expression[start:position[0]]
        if peek() != "(" or name[0].isdigit():
            return float(name)
        take("(")
        given = [total()]
        while peek() == ",":
            take(",")
            given.append(total())
        take(")")
        if name == "st":
            memory[int(given[0])] = given[1]
            return given[1]
        return {"ld": lambda slot: memory[int(slot)], "lt": lambda a, b: float(a < b), "if": lambda test, yes, no: yes if test else no, "clip": lambda v, low, high: min(high, max(low, v))}[name](*given)
    value = total()
    assert position[0] == len(expression)
    return value


# --- 長片分段後的編號 -------------------------------------------------------

def part(index, count=3):
    segments = [SimpleNamespace(segment_id=at + 1, start=index * 100. + at * 10, end=index * 100. + at * 10 + 8) for at in range(count)]
    cues = [SimpleNamespace(cue_id=(index + 1) * 1_000_000 + at + 1, source_spans=[dict(source_id=str(at + 1), source_segment_id=at + 1, text="2")], forced_alignment={"units": [{"segment_id": at + 1}]}) for at in range(count)]
    return SimpleNamespace(index=index, segments=segments, cues=cues, reviews=[{"source_id": "1", "note": "1", "source_id_other": 1}], grouping_pending=[dict(source_segment_ids=[1, 2], batch_id="b1")])


def test_numbers_from_different_parts_never_meet():
    parts = [part(0), part(1)]
    assert all(shard_identity.namespace_result(item) for item in parts) and not any(shard_identity.namespace_result(item) for item in [SimpleNamespace(**{**vars(parts[0]), "grouping_pending": None})])
    assert [segment.segment_id for item in parts for segment in item.segments] == [1_000_001, 1_000_002, 1_000_003, 2_000_001, 2_000_002, 2_000_003]
    second = parts[1]
    assert second.cues[1].source_spans == [dict(source_id=2_000_002, source_segment_id=2_000_002, text="2")] and second.cues[2].forced_alignment == {"units": [{"segment_id": 2_000_003}]}
    assert second.reviews == [{"source_id": 2_000_001, "note": "1", "source_id_other": 1}] and second.grouping_pending == [dict(source_segment_ids=[2_000_001, 2_000_002], batch_id="r002-b1")]
    twice = part(0)
    twice.segments[1].segment_id = 1
    with pytest.raises(ValueError):
        shard_identity.namespace_result(twice)
    far = part(0)
    far.segments[0].segment_id = 5_000_001
    with pytest.raises(ValueError):
        shard_identity.namespace_result(far)


def test_an_old_unfinished_run_is_put_in_order_only_when_it_is_certain():
    first, second = part(0), part(1)
    asked = {"0": dict(start=0, end=100), "1": dict(start=100, end=200, request_index=1), "舊": dict(note="沒有範圍")}
    segments, cues = [*first.segments, *second.segments], [*first.cues, *second.cues]
    assert shard_identity.repair_terminal(segments, cues, asked) is True
    assert [segment.segment_id for segment in segments] == [1_000_001, 1_000_002, 1_000_003, 2_000_001, 2_000_002, 2_000_003] and cues[4].source_spans[0]["source_id"] == 2_000_002
    assert shard_identity.repair_terminal(segments, cues, asked) is False                                       # 整理過就不再動
    for ranges in ({"0": dict(start=0, end=110), "1": dict(start=100, end=200)}, {"0": dict(start=0, end=100)}):
        first, second = part(0), part(1)
        with pytest.raises(ValueError):
            shard_identity.repair_terminal([*first.segments, *second.segments], [], ranges)
    edge = part(1, 1)
    edge.segments[0].start, edge.segments[0].end = 99., 101.                                                  # 正中間落在交界：屬於後一段
    other = part(0, 1)
    shard_identity.repair_terminal([other.segments[0], edge.segments[0]], [], asked)
    assert edge.segments[0].segment_id == 2_000_001


# --- 預覽暫存 ---------------------------------------------------------------

class Runtime:
    epoch = generation = 1

    def __init__(self):
        self._epoch, self._seek_token, self.last_frame, self.asked, self.frame_age_ms = 1, 7, None, [], 0

    def set_preview_size(self, *_size):
        pass

    def prepare(self, _path):
        pass

    def request_frame(self, target, **how):
        self.asked.append((target, how))

    def show(self, pts, end=0, **other):
        self.last_frame = SimpleNamespace(**{**dict(epoch=1, generation=1, path="片.mp4", pts_ms=pts, frame_end_ms=end), **other})


def scene(runtime):
    return SimpleNamespace(_layers=[], _warm_ids=set(), _preview_scale=1., width=lambda: 100, height=lambda: 50, _player_for=lambda *_: runtime)


LAYER = dict(clip_id="a", source_path="片.mp4", source_ms=1000, source_out_ms=5000)


@pytest.mark.parametrize("change, fits", [({}, True), (dict(pts=1000), True), (dict(pts=1001), False), (dict(pts=960), False), (dict(pts=961), True), (dict(pts=950, end=1000), False), (dict(pts=950, end=1001), True), (dict(epoch=2), False), (dict(generation=2), False), (dict(path="別支.mp4"), False)])
def test_only_the_picture_of_this_very_moment_fits(change, fits):
    runtime = Runtime()
    runtime.show(**{"pts": 990, **change})
    assert aligned(runtime.last_frame, runtime, LAYER, 7, 25) is fits
    assert not aligned(runtime.last_frame, runtime, LAYER, 8, 25) and not aligned(None, runtime, LAYER, 7, 25)


def test_the_prepared_picture_takes_over_only_when_it_is_ready_and_steps_back_when_it_falls_behind():
    runtime, hand = Runtime(), FrameHandoff()
    stage = lambda paused=False, layer=LAYER, token=7, rate=1.: hand.stage(scene(runtime), layer, token, paused, rate, 25)
    runtime.show(990)
    assert stage(paused=True) is None and stage() is None and runtime.asked[-1][0] == 1080 and runtime.asked[-1][1]["audio_output_enabled"] is False      # 停住時那張舊畫面不算；先多讀兩格
    runtime.show(990)
    assert stage() is LAYER and stage() is LAYER and runtime.asked[-1][0] == 1000                                 # 接手後照實際時間讀
    runtime.frame_age_ms = 66
    runtime.show(700)
    assert stage() is None                                                                                       # 跟不上就退回原本的畫面
    runtime.frame_age_ms = 0
    runtime.show(990)
    assert stage() is LAYER and stage(layer=None) is None and stage() is LAYER and stage(rate=0) is None and stage(layer=dict(LAYER, source_out_ms=1050)) is not None
    runtime.show(990, generation=9)
    assert stage() is None and stage(paused=True) is None
    fresh, runtime.asked = FrameHandoff(), []
    fresh.stage(scene(runtime), dict(LAYER, source_out_ms=1050), 7, False, 2., 25)
    assert runtime.asked == [(1049, runtime.asked[0][1])]                                                        # 不讀到片段外面


@pytest.mark.parametrize("estimate, slow, fast, needed", [(10, set(), set(), False), (17, set(), set(), True), (1000 / 60, set(), set(), False), (0, {12}, {10, 11, 13}, True), (99, set(), {10, 11, 12}, False), (99, set(), {10, 11}, True), (99, {9, 15}, {10, 11, 12}, False)])
def test_what_was_seen_counts_more_than_the_estimate(estimate, slow, fast, needed):
    assert render_cache_demand.needed(10, 5, estimate, slow, fast) is needed


def test_slow_moments_are_remembered_until_the_picture_changes():
    seen, live = render_cache_demand.Observations(), SimpleNamespace(quality_losses=0)
    sample = lambda ms, took, end, **more: dict(project_ms=ms, composition_ms=took, compose_end=end, **more)
    worker = SimpleNamespace(live=live, samples=[sample(0, 5, 1), sample(40, 30, 2), sample(80, 1000 / 60, 3), sample(120, 5, 4, space_scale=.5), dict(compose_end=5, render_chunk=True, project_ms=160), dict(compose_end=6)])
    assert seen.collect(worker, 25) and seen.sets() == ({1, 3}, {0, 2}) and not seen.collect(worker, 25)
    worker.samples = [*worker.samples, sample(40, 1, 7), sample(200, 1, 8)]
    live.quality_losses = 1
    assert seen.collect(worker, 25) and seen.sets() == ({1, 3, 5}, {0, 2})                                        # 慢過就是慢；最後一格掉了畫質也算慢
    seen.invalidate(1, 2)
    assert seen.sets() == ({3, 5}, {0})
    rows = [({"effects": {"layer3d": {"enabled": True}, "fxStack": [{"id": "模糊"}, {"id": "關", "enabled": False}]}}, None), ({"transform": {"space": 1}}, None), ({}, None)]
    assert render_cache_demand.estimated_cost(rows, {("模糊",): 3.}) == 3 + 2 * 8.5
