import pytest
from twobyteasr.playback.playback_clock import PlaybackClock

@pytest.mark.parametrize("seeking,completed,expected", [(True,False,False),(False,False,False),(False,True,True)])
def test_seek_waits_for_decoder_even_after_timeout(seeking,completed,expected):
    c = PlaybackClock(now=0.)
    c.begin_seek(1000, now=1.)
    snap, ok, reason = c.observe(1000,source_generation=c.generation,actor_sequence=1,
        observed_monotonic_ts=5.,now=5.,playback_rate=1.,paused=True,seeking=seeking,seek_completed=completed)
    assert ok is expected
    assert snap.exact_seek_pending != expected
