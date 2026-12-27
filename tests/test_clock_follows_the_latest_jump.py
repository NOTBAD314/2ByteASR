"""按下暫停（或播放）後、播放器還沒回覆就跳到別處：之後的時間要跟著新的狀態走，不能卡在舊的等待。"""
from types import SimpleNamespace

import pytest

from twobyteasr.playback import playback_clock
from twobyteasr.playback.playback_clock import PlaybackClock


def report(clock, media_ms, now, sequence, paused):
    return clock.observe(media_ms, source_generation=0, actor_sequence=sequence, observed_monotonic_ts=now,
                         playback_rate=1.0, paused=paused, seeking=False, now=now)


@pytest.mark.parametrize("asked, then", [(True, False), (False, True)], ids=["pause then play", "play then pause"])
def test_a_jump_replaces_an_unconfirmed_pause(asked, then):
    clock = PlaybackClock(now=0.0)
    clock.force_position(4000.0, paused=not asked, now=0.0, reason="fixture")
    clock.set_local_state(5000.0, paused=asked, now=1.0, reason="user")
    clock.force_position(9000.0, paused=then, now=1.1, reason="jump")
    for step in range(1, 11):
        now = 1.1 + step * 0.1
        _, accepted, reason = report(clock, 9000.0 if then else 9000.0 + step * 100, now, step, then)
        assert accepted, reason
    shown = clock.sample_presentation(now=2.6).presentation_media_ms
    assert shown == pytest.approx(9000.0 if then else 10500.0, abs=60)


def test_an_unconfirmed_pause_still_ignores_an_older_playing_report():
    clock = PlaybackClock(now=0.0)
    clock.force_position(4000.0, paused=False, now=0.0, reason="fixture")
    clock.set_local_state(5000.0, paused=True, now=1.0, reason="user")
    _, accepted, _ = report(clock, 5200.0, 1.05, 1, paused=False)
    assert not accepted
    assert clock.sample_presentation(now=1.5).presentation_media_ms == pytest.approx(5000.0, abs=1)
    _, accepted, _ = report(clock, 5010.0, 1.6, 2, paused=True)
    assert accepted


@pytest.fixture
def machine(monkeypatch):
    """Windows 的一般時鐘每 15.625 毫秒才跳一次，精細時鐘則連續走；兩者起點不同。"""
    state = SimpleNamespace(seconds=100.0)
    tick = 0.015625
    monkeypatch.setattr(playback_clock, "time", SimpleNamespace(
        monotonic=lambda: state.seconds // tick * tick, perf_counter=lambda: state.seconds + 5000.0, time=lambda: state.seconds))
    return state


@pytest.mark.parametrize("rate", [0.5, 1.0, 2.0])
def test_the_fine_clock_moves_evenly_between_coarse_ticks(machine, rate):
    clock = PlaybackClock()
    clock.force_position(4000.0, paused=False, playback_rate=rate, reason="fixture")
    seen = []
    for step in range(1, 101):
        machine.seconds = 100.0 + step * 0.001
        seen.append(clock.precise_presentation_ms())
    assert seen == pytest.approx([4000 + step * rate for step in range(1, 101)], abs=.001)


def test_the_fine_clock_agrees_after_a_jump_a_pause_and_a_hold(machine):
    clock = PlaybackClock()
    clock.force_position(4000.0, paused=False, reason="fixture")
    machine.seconds = 101.0
    assert clock.precise_presentation_ms() == pytest.approx(5000, abs=16)
    clock.sample_presentation()
    clock.set_presentation_hold(True)
    machine.seconds = 103.0
    assert clock.precise_presentation_ms() == pytest.approx(5000, abs=16), "等播放器時畫面不前進"
    clock.set_presentation_hold(False)
    machine.seconds = 103.5
    assert clock.precise_presentation_ms() == pytest.approx(5500, abs=16), "等待的兩秒不能算進去"
    clock.set_local_state(9000.0, paused=True, reason="user")
    machine.seconds = 110.0
    assert clock.precise_presentation_ms() == 9000
    clock.begin_unattached_position(2000.0, paused=False)
    machine.seconds = 110.25
    assert clock.precise_presentation_ms() == pytest.approx(2250, abs=16)


def test_a_jump_starts_the_fine_clock_from_its_target(machine):
    clock = PlaybackClock()
    clock.force_position(4000.0, paused=False, reason="fixture")
    machine.seconds = 107.0
    clock.begin_seek(20000.0)
    assert clock.precise_presentation_ms() == pytest.approx(20000, abs=16)
