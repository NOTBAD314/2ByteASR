"""C13: the ruler sends project time. A primary canvas reports source time."""

from types import SimpleNamespace

import pytest

from twobyteasr.playback.transport_coordinator import transport_of
from twobyteasr.studio import studio_playback_flow as playback, studio_video_flow as video
from twobyteasr.timeline import studio_media_pool
from twobyteasr.timeline.studio_edit_sequence import EditSequence, VideoSegment
from twobyteasr.timeline.studio_sequence_mapper import timeline_to_source


@pytest.mark.parametrize("rate, target, report, expected, cue", [
    (2, 2510, 5.033, 2516, 2),
    (2, 4592, 9.200, 4600, 3),
    (2, 2510, 5.020, 2510, 2),
    (2, 4592, 9.184, 4592, 3),
    (1, 2510, 2.510, 2510, 1),
    (1, 4592, 4.592, 4592, 2),
])
def test_primary_observation_after_paused_ruler_seek(monkeypatch, rate, target, report, expected, cue):
    duration = 20000 // rate
    segment = VideoSegment('v1', 'synthetic.mp4', 0, 20000, 0, duration)
    sequence = EditSequence(source_duration_ms=20000, segments=[segment])
    monkeypatch.setenv('TWOBYTEASR_CUT_PREVIEW', '0')
    monkeypatch.setenv('TWOBYTEASR_ROLLING_PREVIEW', '0')
    monkeypatch.setattr(video, 'sequence_of', lambda project: sequence)
    monkeypatch.setattr(playback, 'sequence_of', lambda project: sequence)
    monkeypatch.setattr(video, 'timeline_duration_ms', lambda project: duration)
    monkeypatch.setattr(studio_media_pool, 'media_graph_duration_ms', lambda project: duration)
    observed = []
    page = SimpleNamespace(
        project=object(), video=SimpleNamespace(_paused=True, clock_domain='source'),
        _restore_nonempty_playback_state=lambda: None,
        _mapped_sequence_segment=lambda: segment,
        _restart_cue_loop_at=lambda ms: False,
        _apply_project_playhead=lambda ms, **kwargs: observed.append(ms),
    )
    video.StudioVideoFlowMixin._refresh_edit_playback_state(page)
    page._playback_mode = transport_of(page).mode
    assert timeline_to_source(sequence, target).source_ms == target * rate
    playback.StudioPlaybackFlowMixin._position_changed(page, report)
    assert observed == [expected]
    assert (cue - 1) * 4000 + 500 <= observed[0] * rate < (cue - 1) * 4000 + 3550
    assert page.video._duration == 20
    assert page._playback_mode == ('mapped' if rate == 2 else 'source')
