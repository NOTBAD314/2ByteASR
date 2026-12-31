"""A live W to EOF and a later paused edit must not bring back removed sound."""
from types import SimpleNamespace
from unittest.mock import Mock

from tests.test_play_over_an_edit import studio
from twobyteasr.playback.audio_engine import _AudioEngineWorker
from twobyteasr.studio import caption_seek_preparation


def test_w_to_end_stops_sound_and_keeps_the_last_included_picture(studio, monkeypatch):
    studio.play_from(43_000)
    # This is the live transport-first path. Without an active scene the
    # fixture's immediate seek happens to pause playback at the end.
    wait_for_frame = Mock(return_value=True)
    with monkeypatch.context() as patch:
        patch.setattr(caption_seek_preparation, 'coordinate_caption_seek', wait_for_frame)
        studio.cut(43_000, 50_000)
        studio.turn(.15)
    wait_for_frame.assert_not_called()
    assert not studio.video.playback_intended
    assert studio.video._paused and studio.video.at_eof
    assert studio.sound.get('paused') is True
    assert not studio.video._seek_hold_active
    assert not getattr(studio.page._caption_seek_preparation, 'pending', None)
    assert 42_999 <= studio.page.timeline.playhead_ms <= 43_000
    expected = 42.999 if studio.player.path.endswith('.edl') else 47.999
    assert abs(studio.player.at - expected) < .0001, (studio.player.path, studio.player.asked)
    studio.page._toggle_playback()
    studio.turn(.3)
    assert not studio.video._paused
    assert studio.player.at < .1


def test_pause_then_seek_never_wakes_a_suspended_windows_buffer():
    sink = Mock()
    device = SimpleNamespace(publish_enabled=False, quiesce_output=lambda: 8448)
    worker = SimpleNamespace(sink=sink, device=device, _sink_held=False,
                             _output_resident=True, _sink_started=True, _paused=True,
                             _processed_origin_us=0, _output_spec=SimpleNamespace(bytes_per_second=192000))
    worker._hold_sink = lambda: _AudioEngineWorker._hold_sink(worker)
    worker._run_sink = lambda: _AudioEngineWorker._run_sink(worker)
    _AudioEngineWorker._pause_sink(worker, False)
    assert not worker._sink_held
    sink.suspend.assert_not_called()
    _AudioEngineWorker._quiesce_output(worker)
    assert worker._retire_until_us == 44000
    assert not device.publish_enabled
    sink.reset.assert_not_called()


def test_video_lead_holds_the_queue_until_pause_or_recovery():
    sink = Mock()
    worker = SimpleNamespace(sink=sink, _paused=False, _sink_held=False)
    worker._hold_sink = lambda: _AudioEngineWorker._hold_sink(worker)
    worker._run_sink = lambda: _AudioEngineWorker._run_sink(worker)
    _AudioEngineWorker._pause_sink(worker, False)
    assert worker._sink_held
    sink.suspend.assert_called_once()
    worker._paused = True
    _AudioEngineWorker._pause_sink(worker, False)
    assert not worker._sink_held
    sink.resume.assert_called_once()


def test_paused_decoder_frame_does_not_move_the_first_pcm_sample(studio):
    studio.play_from(24_000)
    studio.page._toggle_playback()
    cut = studio.page._cut_preview
    cut.abandon()
    cut.ready = None
    studio.page._seek(40.)
    assert studio.page._playback_mode == 'mapped'
    studio.arrive(45009)
    studio.page._position_changed(45.009)
    assert studio.page.timeline.playhead_ms == 40_000
    assert studio.sound['source_ms'] == 45_000
    studio.page._seek(40.012)
    studio.arrive(45012)
    studio.page._position_changed(45.012)
    assert studio.page.timeline.playhead_ms == 40_012


def test_last_clip_uses_last_included_pts_even_without_a_successor():
    from twobyteasr.studio.studio_playback_flow import StudioPlaybackFlowMixin
    page = StudioPlaybackFlowMixin()
    page.video = SimpleNamespace(controller=None)
    page.project = SimpleNamespace(media_pool=[])
    page._source_frame_ms = lambda segment: 1000 / 60
    # W in the real 60 fps clip. Seeking to 24.181 returned frame 1451
    # (24.183...) despite the film ending at 24.182.
    for project_end, source_end, picture in ((8853, 24182, 1450), (8973, 24221, 1453)):
        piece = SimpleNamespace(timeline_out_ms=project_end, source_in_ms=23979,
                                source_out_ms=source_end, source_path='film.mp4')
        for following in (piece, None):
            runtime = SimpleNamespace(segment_at=lambda stamp: following)
            target = page._recording_seek_target(runtime, piece, piece.source_path, (source_end-1)/1000)
            assert abs(target * 60 - picture) < .00001
            assert target * 1000 < source_end <= (picture+1) * 1000 / 60
