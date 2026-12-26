"""按下暫停（或播放）後、播放器還沒回覆就跳到別處：之後的時間要跟著新的狀態走，不能卡在舊的等待。"""
import pytest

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
