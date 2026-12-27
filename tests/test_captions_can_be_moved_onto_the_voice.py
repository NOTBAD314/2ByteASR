"""把整軌字幕對到聲音上：平移、換影格率、兩點拉伸與自動對齊，結果必須真的對到說話的地方；對不上時要老實說。"""
import numpy as np
import pytest

from twobyteasr.subtitle_rules import subtitle_sync as sync
from twobyteasr.subtitle_rules.subtitle_sync import LinearMap


def talk(seed=3, count=60, spread=4000):
    """真正說話的時段（毫秒），長短與間隔都不規則。"""
    choose = np.random.default_rng(seed)
    result, at = [], 1500
    for _ in range(count):
        length = int(choose.integers(700, 2600))
        result.append((at, at + length))
        at += length + int(choose.integers(500, spread))
    return result


def heard(spans, *, rate=1000, tail=4000, noise=.001):
    """由說話時段做出的聲音。"""
    size = (spans[-1][1] + tail) * rate // 1000
    choose = np.random.default_rng(1)
    sound = choose.normal(0, noise, size).astype(np.float32)
    for start, end in spans:
        piece = slice(start * rate // 1000, end * rate // 1000)
        sound[piece] += np.sin(np.arange(piece.stop - piece.start) * .9).astype(np.float32) * .3
    return sound


# ---------------------------------------------------------------- 換算

def test_maps_can_be_combined_and_compared():
    first, second = LinearMap(2.0, 100.0), LinearMap(.5, -30.0)
    assert [first.then(second)(value) for value in (0, 1000, 12345)] == [second(first(value)) for value in (0, 1000, 12345)] and first.then(second)(1000) == 1020
    assert LinearMap().identity and LinearMap(1.0, .4).identity and not LinearMap(1.0, .6).identity and not LinearMap(1.0, -1).identity and not LinearMap(1.0001).identity
    assert sync.fps_map(25, 23.976)(23976) == 25000 and sync.fps_map(24, 24).identity
    for bad in ((0, 25), (25, 0), (-1, 25)):
        with pytest.raises(ValueError):
            sync.fps_map(*bad)


def test_two_known_moments_fix_everything_between():
    mapping = sync.two_point_map(1000, 3000, 11000, 14000)
    assert (mapping(1000), mapping(11000), mapping(6000), mapping(0)) == (3000, 14000, 8500, 1900)
    assert sync.two_point_map(0, 0, 1000, 500).scale == .5 and sync.two_point_map(0, 0, 1000, 2000).scale == 2.0 and sync.two_point_map(1000, 0, 1001, 1).scale == 1.0
    for bad in ((1000, 0, 1000, 500), (1000, 0, 1000.5, 500), (0, 0, 1000, 499), (0, 0, 1000, 2001), (0, 1000, 1000, 0)):
        with pytest.raises(ValueError):
            sync.two_point_map(*bad)


def test_captions_never_begin_before_the_film():
    spans = [(0, 900), (1000, 1800), (2500, 3000), (4000, 4001)]
    assert sync.retimed(spans, LinearMap(1.0, -2000)) == ([(0, 900), (0, 800), (500, 1000), (2000, 2001)], 2)
    assert sync.retimed([(1000, 2600)], LinearMap(1.0, -2000)) == ([(0, 600)], 1)             # 只剩後半句
    assert sync.retimed([(1000, 2000)], LinearMap(1.0, -2000)) == ([(0, 1000)], 1)            # 剛好整句都在前面
    assert sync.retimed(spans, LinearMap(1.0, 250)) == ([(start + 250, end + 250) for start, end in spans], 0)
    assert sync.retimed([(10, 11)], LinearMap(.5, 0)) == ([(5, 6)], 0) and sync.retimed([(2000, 2100)], LinearMap(1.0, -2000)) == ([(0, 100)], 0)


# ---------------------------------------------------------------- 哪裡有人說話

def test_sound_is_found_where_it_is():
    spans = [(1000, 2000), (3000, 3600), (5000, 7000)]
    active = sync.samples_activity(heard(spans, rate=8000), 8000)
    assert active.size == 220                                                                 # 11 秒，每格 50 毫秒
    wanted = np.zeros(220, dtype=bool)
    for start, end in spans:
        wanted[start // 50:end // 50] = True
    assert np.array_equal(active > 0, wanted)
    envelope = np.where(np.repeat(wanted, 5), .3, .001)
    assert np.array_equal(sync.envelope_activity(envelope, frame_ms=10) > 0, wanted)
    pair = np.stack([-envelope, envelope], axis=1)
    assert np.array_equal(sync.waveform_activity(pair, frame_ms=10) > 0, wanted) and np.array_equal(sync.waveform_activity(envelope, frame_ms=10) > 0, wanted)
    late = sync.waveform_activity(pair, frame_ms=10, origin_ms=1000)
    assert late.size == 240 and not late[:20].any() and np.array_equal(late[20:] > 0, wanted)


def test_short_pauses_and_clicks_are_ignored():
    active = np.zeros(100, dtype=bool)
    active[10:20] = active[26:40] = active[47:60] = True                                      # 中間停 6 格與 7 格
    active[80:82] = active[90:93] = True                                                      # 2 格的雜音、3 格的短音
    smooth = sync._smooth(active, close=6, drop=2)
    assert np.flatnonzero(smooth).tolist() == [*range(10, 40), *range(47, 60), *range(90, 93)]
    assert np.flatnonzero(active).size == 42                                                  # 原來的沒被改


@pytest.mark.parametrize("sound", [np.zeros(0), np.zeros(8000), np.full(8000, .2), np.zeros(20)], ids=["nothing", "silence", "steady hum", "too short"])
def test_nothing_to_hear_is_nothing(sound):
    assert not sync.samples_activity(sound, 8000).any()


def test_captions_become_a_picture_of_when_they_show():
    signal = sync.cue_activity([(100, 200), (225, 260), (900, 5000), (-500, 60), (400, 400)], 20)
    assert np.flatnonzero(signal).tolist() == [0, 1, 2, 3, 4, 5, 18, 19]
    assert np.flatnonzero(sync.cue_activity([(100, 200)], 20, mapping=LinearMap(2.0, 100))).tolist() == [6, 7, 8, 9]


@pytest.mark.xfail(strict=True, reason="片中有 15% 以上完全無聲（數位靜音）時，門檻被拉到極低，其餘的底噪全被當成說話，自動對齊因此找不到位置")
@pytest.mark.parametrize("muted", [.2, .4])
def test_a_muted_opening_does_not_hide_the_voice(muted):
    """片頭先靜音幾分鐘、之後才有麥克風底噪與說話，是直播錄影很常見的樣子。"""
    spans = talk()
    lead = int(spans[-1][1] * muted / (1 - muted)) // 50 * 50
    activity = sync.samples_activity(np.concatenate([np.zeros(lead, np.float32), heard(spans)]), 1000)
    real = [(start + lead, end + lead) for start, end in spans]
    found = sync.estimate(activity, [(start - 850, end - 500) for start, end in real])
    assert found.reliable and found.mapping(100_000) == pytest.approx(100_850, abs=80)


# ---------------------------------------------------------------- 自動對齊

@pytest.mark.parametrize("shift", [-7300, -1200, 0, 850, 25_000])
def test_a_shifted_track_comes_back_onto_the_voice(shift):
    spans = talk()
    activity = sync.samples_activity(heard(spans), 1000)
    moved = [(start - shift, end - shift + 350) for start, end in spans]                      # 字幕多停留一下是正常的
    found = sync.estimate(activity, moved)
    assert found.reliable and found.reason == "" and found.mapping.scale == pytest.approx(1.0, abs=2e-4)
    off = [found.mapping(start) - real for (start, _end), (real, _stop) in zip(moved, spans)]
    assert max(map(abs, off)) <= 80, (min(off), max(off))
    assert found.score > .7 and (abs(shift) < 500 or found.score > found.baseline + .2) and found.candidates


@pytest.mark.parametrize("made_for, real", [(25.0, 23.976), (23.976, 25.0), (30.0, 25.0)])
def test_a_track_made_for_another_frame_rate_is_recognised(made_for, real):
    spans = talk(seed=5, count=90)
    activity = sync.samples_activity(heard(spans), 1000)
    scale = made_for / real
    moved = [(round((start - 3000) / scale), round((end - 3000) / scale)) for start, end in spans]
    found = sync.estimate(activity, moved)
    assert found.reliable and found.mapping.scale == pytest.approx(scale, rel=3e-4)
    assert max(abs(found.mapping(start) - real_start) for (start, _end), (real_start, _stop) in zip(moved, spans)) <= 120
    fixed = sync.estimate(activity, moved, detect_rate=False)
    assert fixed.mapping.scale == 1.0 and fixed.score < found.score


def test_a_slow_drift_is_straightened_out():
    spans = talk(seed=8, count=120)
    activity = sync.samples_activity(heard(spans), 1000)
    moved = [(round(start / 1.004), round(end / 1.004)) for start, end in spans]
    found = sync.estimate(activity, moved)
    assert found.mapping.scale == pytest.approx(1.004, abs=5e-4)
    assert max(abs(found.mapping(start) - real) for (start, _end), (real, _stop) in zip(moved, spans)) <= 200


def test_a_track_that_already_fits_is_left_alone():
    spans = talk(seed=2)
    found = sync.estimate(sync.samples_activity(heard(spans), 1000), spans)
    assert abs(found.mapping(100_000) - 100_000) <= 25 and found.score == pytest.approx(found.baseline, abs=.05)


def test_it_says_so_when_there_is_nothing_to_go_by():
    spans = talk()
    activity = sync.samples_activity(heard(spans), 1000)
    few = sync.estimate(activity, spans[:2])
    assert few.reason and not few.reliable and few.mapping.identity and sync.estimate(activity, [(5, 5), (9, 3), *spans[:2]]).reason
    assert sync.estimate(np.zeros(0), spans).reason and sync.estimate(np.zeros(500), spans).reason
    another = sync.estimate(np.random.default_rng(4).integers(0, 2, activity.size).astype(np.float32), spans)
    assert not another.reliable


def test_captions_begin_when_the_talking_begins():
    """字幕結束得晚會讓相關值的峰偏掉；要以「開始說話」為準，而且只採用多數字幕都同意的修正。"""
    spans = talk(seed=6, count=30)
    activity = sync.samples_activity(heard(spans), 1000)
    late = [(start + 300, end) for start, end in spans]
    fixed = sync._refine_onsets(activity, late, LinearMap(), 50)
    assert abs(fixed.offset_ms + 300) <= 50 and fixed.scale == 1.0
    assert sync._refine_onsets(activity, [(start - 25, end) for start, end in spans], LinearMap(), 50).identity       # 小於半格不必動
    assert sync._refine_onsets(activity, [(start + 900, end) for start, end in spans[:1]] + [(500_000 + 5000 * n, 501_000 + 5000 * n) for n in range(20)], LinearMap(), 50).identity
    assert sync._refine_onsets(np.zeros(100), late, LinearMap(), 50).identity
