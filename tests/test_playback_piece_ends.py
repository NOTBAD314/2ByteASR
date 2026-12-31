"""Every piece has an end that the player is told, whatever else the film has."""
from pathlib import Path

import pytest


def test_the_film_that_plays_decides_whether_a_piece_has_an_end():
    from types import SimpleNamespace
    from twobyteasr.playback import playback_plan
    from twobyteasr.studio.studio_video_flow import StudioVideoFlowMixin
    stops = [(str(Path("C:/a.mp4")), [3000, 3067, 4067], [3000, 5227, 7345])]
    plan = SimpleNamespace(decoder_cut_stops=lambda project: stops[0], piece_end=lambda lane, ms: (str(Path("C:/a.mp4")), 5300, 3140) if lane == "V1" else None)
    page = SimpleNamespace(project=object(), _playback_mode="mapped")
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(playback_plan, "playback_plan", lambda project: plan)
        ask = StudioVideoFlowMixin._cut_stop_after
        assert ask(page, 3000, str(Path("C:/a.mp4")), "V1") == (5227, 3067)
        assert ask(page, 3067, str(Path("C:/a.mp4")), "V1") == (7345, 4067)
        assert ask(page, 3000, "C:/proxy.mkv", "V1") is None
        stops[0] = None                                                                             # a changed speed, a zoom, a music lane
        assert ask(page, 3000, str(Path("C:/a.mp4")), "V1") == (5300, 3140)
        assert ask(page, 3000, str(Path("C:/a.mp4")), "V2") is None and ask(page, 3000, "C:/proxy.mkv", "V1") is None
        page._playback_mode = "cut_preview"
        assert ask(page, 3000, str(Path("C:/a.mp4")), "V1") is None


def test_every_piece_of_a_lane_has_an_end_whatever_else_the_film_has():
    from types import SimpleNamespace
    from twobyteasr.playback.playback_plan import IntervalIndex, PlaybackPlan
    clip = lambda name, begin, end, source, rate=1., asset="a": SimpleNamespace(
        id=name, asset_id=asset, timeline_in_ms=begin, timeline_out_ms=end, source_in_ms=source,
        source_out_ms=source + round((end - begin) * rate), playback_rate=rate)
    def plan(clips, windows=()):
        made = PlaybackPlan.__new__(PlaybackPlan)
        made.assets = {name: SimpleNamespace(canonical_source=f"C:/{name}.mp4") for name in "ab"}
        made.windows = dict.fromkeys(windows)
        made.tracks = [(SimpleNamespace(id="V1"), IntervalIndex(clips, lambda c: c.timeline_in_ms, lambda c: c.timeline_out_ms), None)]
        return made
    clips = [clip("1", 0, 1000, 0), clip("2", 1000, 2000, 1000), clip("3", 2000, 3000, 5000, .5), clip("4", 3000, 4000, 5500),
             clip("5", 4000, 5000, 0, asset="b"), clip("6", 5500, 6000, 9000)]
    film = plan(clips)
    assert film.piece_end("V1", 0) == film.piece_end("V1", 1999) == ("C:/a.mp4", 2000, 2000)        # a razor cut is not an end
    assert film.piece_end("V1", 2000) == ("C:/a.mp4", 5500, 3000)                                    # the next goes on there, at another speed
    assert film.piece_end("V1", 3000) == ("C:/a.mp4", 6500, 4000)                                    # another recording follows
    assert [film.piece_end("V1", ms) for ms in (4500, 5200, 5600, 9000)] == [None] * 4               # an empty place follows, is there, the last one
    assert film.piece_end("V2", 0) is None
    assert plan(clips, [("V1", "3")]).piece_end("V1", 2500) is None                                  # a transition
