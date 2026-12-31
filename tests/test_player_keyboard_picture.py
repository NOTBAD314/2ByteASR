"""The mapped player must not expose removed pictures on the way to the next edit."""
from fractions import Fraction
from types import SimpleNamespace as NS

import pytest

from twobyteasr.studio import studio_shortcut_actions as hot
from twobyteasr.studio.studio_playback_flow import StudioPlaybackFlowMixin
from twobyteasr.timeline import caption_frame_time, studio_edit_sequence


@pytest.mark.parametrize("fps", [Fraction(60), Fraction(30), Fraction(24000, 1001), Fraction(30000, 1001)])
@pytest.mark.parametrize("direction", [-5, 5])
def test_five_picture_key_keeps_fractional_instant(monkeypatch, fps, direction):
    monkeypatch.setattr(caption_frame_time, "project_frame_rate", lambda project: fps)
    delivered = []
    page = NS(project=object(), timeline=NS(playhead_ms=1000), _seek=delivered.append)
    hot._step_frames(page, direction)
    assert delivered == [float((round(fps) + direction) / fps)]


@pytest.mark.parametrize("end", [1, 2767, 8000])
def test_jump_to_end_uses_the_closed_cursor_of_an_attached_movie(monkeypatch, end):
    monkeypatch.setattr(studio_edit_sequence, "timeline_duration_ms", lambda project: end)
    delivered = []
    page = NS(project=object(), video=NS(_media_attached=True, _media_has_video=True), _seek=delivered.append)
    hot._jump_edge(page, True)
    hot._jump_edge(page, False)
    assert delivered == [end / 1000., 0.]


@pytest.mark.parametrize("backwards,cursor,left,right,dest", [
    (True, 2000, 4., 4.0167, 1999), (True, 2017, 3.989, 4.023, 1999),
    (False, 4972, 6.971, 7.033, 5000),
    (True, 2250, 4.25, 4.27, None), (False, 2211, 4.20, 4.22, None),
])
def test_owned_step_resolves_edge_before_issuing_a_source_step(backwards, cursor, left, right, dest):
    page, got = _page(cursor, left, right)
    StudioPlaybackFlowMixin._frame_step(page, backwards)
    assert got == ([('step', backwards)] if dest is None else [('seek', dest/1000.)])


@pytest.mark.parametrize("case", ["replaced", "stale", "early", "playing", "other_mode", "gap", "unbound"])
def test_interval_of_another_source_cannot_steal_a_frame_key(case):
    page, got = _page(4972, 6.971, 7.033)
    if case == "replaced":
        page.video.controller.owns_video_picture = lambda source: False
    elif case == "stale":
        page.video._playback_clock.generation += 1
    elif case == "early":
        page.video.controller.observed_property = lambda *args: {"pts": 6.9, "end": 6.93, "generation": 3}
    elif case == "playing":
        page.video._paused = False
    elif case == "other_mode":
        page._playback_mode = "cut_preview"
    elif case == "gap":
        page._mapped_sequence_segment = lambda: None
    else:
        page.video.controller.observed_property = lambda *args: {}
    StudioPlaybackFlowMixin._frame_step(page, False)
    assert got == [('step', False)]


def _page(cursor, left, right):
    got = []
    clip = NS(id='middle', timeline_in_ms=2000, timeline_out_ms=5000, source_in_ms=4000, source_out_ms=7000,
              source_path='video.mov')
    state = {'pts': left, 'end': right, 'generation': 3}
    controller = NS(owns_video_picture=lambda path: path == 'video.mov', source_epoch=3,
                    observed_property=lambda *args: state, observed_position=lambda: {'position': (cursor+2000)/1000.})
    video = NS(controller=controller, _paused=True, _playback_clock=NS(generation=3, exact_seek_pending=False),
               frame_step=lambda direction, **kw: got.append(('step', direction)))
    page = NS(video=video, _playback_mode='mapped', _mapped_sequence_segment=lambda: clip, project=object(),
              timeline=NS(playhead_ms=cursor), _sync_play_button=lambda paused: None,
              _seek=lambda seconds: got.append(('seek', seconds)))
    return page, got
