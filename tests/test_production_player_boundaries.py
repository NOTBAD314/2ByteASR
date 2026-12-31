"""Decoder seek coordinates, source frame intervals and PCM ownership at cuts."""
from threading import Event
from types import SimpleNamespace

import pytest

from twobyteasr.playback.audio_engine import _PcmRingDevice
from twobyteasr.studio.canvas_seek import CanvasSeekMixin
from twobyteasr.studio.studio_playback_flow import StudioPlaybackFlowMixin


def test_closed_ring_does_not_offer_old_or_new_pcm_until_publication():
    ring = _PcmRingDevice()
    stop = Event()
    old = ring.reset_stream()
    assert ring.append(b'abcd', old, stop)
    assert ring.readData(2) == b'ab'
    assert ring.quiesce_output() == 2
    assert ring.bytesAvailable() == 0 and ring.readData(2) == b''
    assert ring.decoded_bytes() == 2
    new = ring.reset_stream()
    assert not ring.append(b'late', old, stop)
    assert ring.append(b'first word', new, stop, source_start_ms=6300.)
    assert ring.bytesAvailable() == 0 and ring.readData(4) == b''
    assert ring.decoded_bytes() == 10 and ring.consumed_bytes == 0
    ring.publish_enabled = True
    assert ring.bytesAvailable() == 10 and ring.readData(10) == b'first word'
    assert ring.source_start_snapshot() == (new, 6300.)
    ring.close()


@pytest.fixture
def scene(monkeypatch):
    from twobyteasr.playback import studio_mpv
    from twobyteasr.timeline import studio_edit_sequence
    source = 'clip.mp4'
    meta = dict(start_time_ms=7508., source_start_ms=7500., fps=25)
    asset = SimpleNamespace(canonical_source=source, video_metadata=meta)
    project = SimpleNamespace(media_pool=[asset])
    piece = SimpleNamespace(timeline_in_ms=4000, timeline_out_ms=4500,
                            source_in_ms=1008, source_out_ms=2008, source_path=source)
    following = SimpleNamespace(source_in_ms=4000, source_path=source)
    runtime = SimpleNamespace(segment_at=lambda t: piece if t < piece.timeline_out_ms else following)
    monkeypatch.setattr(studio_edit_sequence, 'runtime_of', lambda p: runtime)
    monkeypatch.setattr(studio_mpv, 'MpvController', SimpleNamespace)
    page = StudioPlaybackFlowMixin()
    page._playback_mode = 'mapped'
    page.project = project
    video = page.video = SimpleNamespace(controller=SimpleNamespace(), _media_path=source, _studio_page=lambda: page)
    return SimpleNamespace(seek=lambda t, p, s=None: CanvasSeekMixin._player_target(video, t, p, s),
                           piece=piece, following=following, meta=meta, video=video)


@pytest.mark.parametrize('fps', [24000/1001, 24, 25, 30000/1001, 30, 50, 60000/1001, 60, 120])
def test_recording_tail_uses_source_pts_and_fps_instead_of_timeline_rate(scene, fps):
    scene.meta['fps'] = fps
    end = scene.piece.source_out_ms = round(8 + round(fps*2)*1000/fps)
    last = .008 + (round(fps*2)-1)/fps
    assert scene.seek((end-1)/1000, 4499) == pytest.approx(last)
    assert scene.seek(1.008, 4000) == 1.008
    assert scene.seek((end-1)/1000, 4499, 'proxy.mp4') == (end-1)/1000
    scene.following.source_in_ms = end
    assert scene.seek((end-1)/1000, 4499) == (end-1)/1000


def test_matching_presentation_interval_wins_over_average_fps(scene):
    current = dict(status='ready', path='clip.mp4', frame_info={'pts': 1.959, 'duration': .060})
    scene.video.controller.observed_frame = lambda: current
    assert scene.seek(2.007, 4499) == 1.959
    current['source_generation'] = 22
    assert scene.seek(2.007, 4499) == pytest.approx(1.968)


@pytest.mark.parametrize('duration', [1, 2, 3, 4, 5, 6, 8, 42])
def test_adjusted_edl_seek_never_enters_the_following_piece(scene, duration):
    scene.piece.timeline_out_ms = 4000 + duration
    for i in range(duration):
        target = 10. + i / 1000
        actual = scene.seek(target, 4000+i, 'new.EDL')
        assert target <= actual < 10. + duration / 1000
        if duration > 5 and i < 5:
            assert actual - .005 > 10.
