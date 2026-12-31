"""The last sub-millisecond of retained video may contain a new presentation."""
from fractions import Fraction
from types import SimpleNamespace as NS

import pytest
from twobyteasr.studio.fixture_controller import FixtureController
from twobyteasr.studio.studio_playback_flow import _terminal_picture_time


@pytest.mark.parametrize('end,expected', [(2767, 83), (2766, 82), (3900, 116), (3901, 117), (3056, 91)])
def test_last_included_sample_at_a_cut(end, expected):
    stamps = tuple(Fraction(i, 30) for i in range(240))
    film = NS(starts=stamps, end=Fraction(8))
    c = NS(_transport=NS(film=film), owns_video_picture=lambda path: path=='test.mp4')
    c.final_sample_start = lambda path, stop: FixtureController.final_sample_start(c, path, stop)
    target = dict(source_path='test.mp4', source_out_ms=end, timeline_out_ms=end, mode='primary')
    assert c.final_sample_start('test.mp4', end) == float(stamps[expected])
    actual = _terminal_picture_time(c, target, end-1, (end-1)/1000.)
    assert float(stamps[expected]) <= actual < end/1000.
    assert c.final_sample_start('replaced.mp4', end) is None
    assert _terminal_picture_time(c, dict(target, mode='cut_preview'), end-1, 0.) == 0.
    assert _terminal_picture_time(c, target, end-2, 0.) == 0.


def test_vfr_instant_and_exact_out_point_are_distinct():
    film = NS(starts=(Fraction(0), Fraction(38996, 10000), Fraction(39, 10)), end=Fraction(5))
    c = NS(_transport=NS(film=film), owns_video_picture=lambda path: True)
    assert FixtureController.final_sample_start(c, 'a', 3900) == 3.8996
    assert FixtureController.final_sample_start(c, 'a', 0) is None
    assert FixtureController.final_sample_start(c, 'a', 5200) is None
