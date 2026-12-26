"""背景音樂自動讓位：有人說話時降下去、說完再回來。用逐毫秒的獨立算法核對，不能多降、少降或卡住。"""
import random

import numpy as np
import pytest

from twobyteasr.playback.audio_ducking import DuckingSettings, ducking_curve, window_power


def expected(speech, settings, length):
    """逐毫秒推算每一刻的音量變化（分貝）。speech 是 [開始, 結束) 毫秒。"""
    merged = []
    for start, end in speech:
        end += settings.hold_ms
        if merged and start <= merged[-1][1]:
            merged[-1][1] = end
        else:
            merged.append([start, end])
    out, level, previous = np.zeros(length), 0.0, None
    for start, end in merged:
        if previous is not None:
            for t in range(previous, min(start, length)):
                gone = t - previous
                out[t] = level * max(0.0, 1 - gone / settings.release_ms) if settings.release_ms else 0.0
            level = level * max(0.0, 1 - (start - previous) / settings.release_ms) if settings.release_ms else 0.0
        begin = level
        for t in range(start, min(end, length)):
            out[t] = begin + (-settings.depth_db - begin) * min(1.0, (t - start) / settings.attack_ms) if settings.attack_ms else -settings.depth_db
        level = begin + (-settings.depth_db - begin) * min(1.0, (end - start) / settings.attack_ms) if settings.attack_ms else -settings.depth_db
        previous = end
    for t in range(previous or 0, length):
        if previous is not None:
            out[t] = level * max(0.0, 1 - (t - previous) / settings.release_ms) if settings.release_ms else 0.0
    return out


def voice(speech, length, loud=0.5):
    sound = np.zeros(length, dtype=np.float32)
    for start, end in speech:
        sound[start:end] = loud
    return sound


@pytest.mark.parametrize("settings", [
    DuckingSettings(-20, 12, 40, 100, 30, 10), DuckingSettings(-20, 12, 0, 100, 30, 10), DuckingSettings(-20, 12, 40, 0, 30, 10),
    DuckingSettings(-20, 12, 0, 0, 0, 10), DuckingSettings(-20, 12, 200, 500, 0, 10), DuckingSettings(-20, 60, 70, 350, 150, 10),
], ids=["usual", "drop-at-once", "return-at-once", "switch", "slow", "deepest"])
@pytest.mark.parametrize("seed", range(4))
def test_the_level_is_right_at_every_millisecond(settings, seed):
    pick, speech, at = random.Random(seed), [], 0
    while at < 5200:
        start = at + pick.choice([10, 30, 60, 120, 300, 700])
        at = start + pick.choice([20, 50, 200, 600])
        speech.append((start, at))
    length = at + 1200
    curve = ducking_curve(voice(speech, length), 1000, settings)
    actual, wanted = np.array([curve.at(t) for t in range(length)]), expected(speech, settings, length)
    nearly = 0.001 if settings.attack_ms else settings.depth_db / (settings.release_ms or 1) + 0.001     # 立刻降下時，切換點本身佔一毫秒
    different = [(t, float(actual[t]), float(wanted[t])) for t in range(length) if abs(actual[t] - wanted[t]) > nearly and not _switching(speech, settings, t)]
    assert not different[:3]


def _switching(speech, settings, t):
    """一毫秒內切換的那一刻，前後各容許一毫秒。"""
    edges = [start for start, _end in speech] + [end + settings.hold_ms for _start, end in speech]
    return (not settings.attack_ms or not settings.release_ms) and any(abs(t - edge) <= 1 for edge in edges)


def test_the_curve_starts_at_full_volume_and_ends_at_full_volume():
    curve = ducking_curve(voice([(500, 900)], 1000), 1000, DuckingSettings(-20, 14, 70, 350, 150, 10), start_ms=2000)
    assert [curve.at(t) for t in (0, 1999, 2499, 2500)] == [0.0] * 4 and curve.at(2570) == curve.at(3050) == -14
    assert curve.at(3400) == curve.at(9_000_000) == 0.0 and curve.points[0].time_ms == 0
    first = ducking_curve(voice([(0, 400)], 1000), 1000, DuckingSettings(-20, 14, 70, 350, 150, 10))
    assert first.at(0) == 0.0 and first.at(70) == -14                                                  # 一開場就說話


@pytest.mark.parametrize("release", [100, pytest.param(0, marks=pytest.mark.xfail(strict=True, reason="已知缺陷：恢復時間設 0 時，短促的一聲（不長於下降時間）會讓最低點被恢復點蓋掉，音樂完全沒有降"))])
def test_a_very_short_word_still_lowers_the_music(release):
    curve = ducking_curve(voice([(280, 290)], 1000), 1000, DuckingSettings(-20, 12, 40, release, 30, 10))
    assert curve.at(300) == pytest.approx(-6) and curve.at(280) == 0 and curve.at(600) == 0


@pytest.mark.parametrize("sound", [np.zeros(1000, np.float32), np.full(1000, 0.01, np.float32), np.zeros(0, np.float32)], ids=["silence", "quiet", "nothing"])
def test_nothing_happens_when_nobody_speaks(sound):
    assert ducking_curve(sound, 1000, DuckingSettings(-20)).points == ()


def test_no_depth_means_no_change():
    assert ducking_curve(voice([(100, 500)], 900), 1000, DuckingSettings(-20, 0)).points == ()


def test_the_threshold_is_the_loudness_the_person_chose():
    for level_db, ducks in ((-31.9, True), (-32.1, False)):
        sound = np.full(1000, 10 ** (level_db / 20), np.float32)
        assert bool(ducking_curve(sound, 1000, DuckingSettings()).points) is ducks


@pytest.mark.parametrize("rate, channels, kind", [(48000, 2, np.int16), (44100, 1, np.float32), (16000, 6, np.int32)])
def test_the_same_voice_gives_the_same_curve_in_any_format(rate, channels, kind):
    plain = voice([(300, 800), (1400, 1600)], 2500)
    rows = np.repeat(np.interp(np.arange(rate * 5 // 2) * 1000 / rate, np.arange(2500), plain, right=0)[:, None], channels, axis=1)
    sound = rows.astype(kind) if kind is np.float32 else (rows * np.iinfo(kind).max).astype(kind)
    settings = DuckingSettings(-20, 12, 40, 100, 30, 10)
    first, second = ducking_curve(plain, 1000, settings), ducking_curve(sound, rate, settings)
    assert max(abs(first.at(t) - second.at(t)) for t in range(0, 2500, 5)) <= 12 * 11 / 40                   # 最多差一個 10 毫秒視窗


@pytest.mark.parametrize("good", [dict(threshold_db=-100), dict(threshold_db=0), dict(depth_db=0), dict(depth_db=60), dict(attack_ms=0, release_ms=0, hold_ms=0, window_ms=1),
                                  dict(attack_ms=60000, release_ms=60000, hold_ms=60000, window_ms=60000)])
def test_every_value_the_panel_offers_is_accepted(good):
    settings = DuckingSettings(**good)
    assert {name: getattr(settings, name) for name in good} == good


@pytest.mark.parametrize("bad", [dict(threshold_db=-100.5), dict(threshold_db=0.5), dict(threshold_db=float("nan")), dict(depth_db=-1), dict(depth_db=61), dict(depth_db=float("inf")),
                                 dict(attack_ms=-1), dict(release_ms=60001), dict(hold_ms=-1), dict(window_ms=0), dict(attack_ms=1.5)])
def test_an_impossible_value_is_refused(bad):
    with pytest.raises(ValueError):
        DuckingSettings(**bad)


@pytest.mark.parametrize("pcm, window", [(np.zeros((10, 2, 2)), 5), (np.zeros((10, 0)), 5), (np.zeros(10), 0), (np.zeros(10, np.uint8), 5)])
def test_sound_that_cannot_be_measured_is_refused(pcm, window):
    with pytest.raises(ValueError):
        window_power(pcm, window)
