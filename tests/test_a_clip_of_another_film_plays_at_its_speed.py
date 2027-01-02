"""別的素材的片段變速後，預覽要照它的速度播：播放器跟著片段變快或變慢，時間軸的時鐘不變。

主影片的片段一直是對的。另一部素材的片段走工程時間，播放器以前總是一倍：兩倍的片段畫面慢了一半，半速的快了一倍，
聲音卻是對的（12-29 真實視窗：播放頭走 0.87 倍和 2 倍）。
"""
import shutil
from types import SimpleNamespace

import pytest

from twobyteasr.playback.playback_clock import PlaybackClock
from twobyteasr.studio.canvas_clock import CanvasClockMixin


class Canvas:
    _decoder_speed = CanvasClockMixin._decoder_speed
    set_source_rate_multiplier = CanvasClockMixin.set_source_rate_multiplier
    set_project_time_mapping = CanvasClockMixin.set_project_time_mapping
    _playback_rate = _source_rate_multiplier = 1.

    def __init__(self):
        self.told = []
        self.controller = SimpleNamespace(post_set_speed=lambda value: self.told.append(value) or True)
        self._playback_clock = PlaybackClock()

    def visual_position(self):
        return 3.

    def _adopt_playback_snapshot(self, snapshot, **_more):
        self._playback_rate = snapshot.playback_rate / self._source_rate_multiplier


@pytest.mark.parametrize('rate', (2., .5, 20., .01))
def test_the_player_runs_at_the_speed_of_the_clip_and_the_clock_does_not(rate):
    from twobyteasr.studio.canvas_clock import clip_decoder_rate, observed_clock_rate
    canvas = Canvas()
    canvas.set_project_time_mapping(enabled=True, timeline_in_ms=3000, source_in_ms=2000, playback_rate=rate)
    canvas.set_source_rate_multiplier(1., mapped=rate)
    assert canvas.told == [rate]
    assert canvas._playback_rate == 1. and canvas._playback_clock.snapshot().playback_rate == 1.
    assert canvas._decoder_speed(2.) == 2 * rate == clip_decoder_rate(canvas, 2.)
    assert observed_clock_rate(canvas, dict(playback_rate=rate)) == 1.       # what the player reports, on the clock
    assert observed_clock_rate(canvas, {}) == 1.
    canvas.set_source_rate_multiplier(1., mapped=rate)
    assert canvas.told == [rate]                                             # told once
    canvas.set_source_rate_multiplier(1.)
    assert canvas.told == [rate, 1.]


def test_a_gap_after_the_clip_does_not_keep_its_speed():
    canvas = Canvas()
    canvas.set_project_time_mapping(enabled=True, playback_rate=2.)
    canvas.set_source_rate_multiplier(1., mapped=2.)
    canvas.set_project_time_mapping(enabled=False)
    assert canvas._decoder_speed(1.) == 1.
    canvas.set_source_rate_multiplier(3.)                                    # a clip of the project's own film follows
    assert canvas._decoder_speed(1.) == 3. and canvas._playback_clock.snapshot().playback_rate == 3.
    assert canvas._playback_rate == 1.


def test_the_page_tells_the_player_the_speed_of_every_clip(tmp_path, monkeypatch):
    from twobyteasr.projects.studio_project import load_project, save_project
    from twobyteasr.timeline.studio_edit_sequence import VideoSegment, replace_runtime_sequence, sequence_of
    from twobyteasr.timeline.studio_media_pool import add_media_asset
    from .speed_page import LONG, write_project
    from .studio_layers import opened
    path = write_project(tmp_path)
    project = load_project(path)
    first = project.media_pool[0]
    other = shutil.copy(tmp_path / 'film.mkv', tmp_path / 'other.mkv')
    asset = add_media_asset(project, str(other), duration_ms=LONG, video_metadata=dict(first.video_metadata),
                            audio_metadata=dict(first.audio_metadata), materialize_audio=False)
    clip = project.video_tracks[0].clips[-1]                                 # the last one: 13 s to 20 s, now of the other film
    clip.asset_id, clip.playback_rate = asset.asset_id, 2.
    clip.timeline_out_ms = clip.timeline_in_ms + (clip.source_out_ms - clip.source_in_ms) // 2
    sequence = sequence_of(project)
    source = {row.asset_id: row.canonical_source for row in project.media_pool}
    sequence.segments = [VideoSegment(c.id, source[c.asset_id], c.source_in_ms, c.source_out_ms, c.timeline_in_ms, c.timeline_out_ms)
                         for c in project.video_tracks[0].clips]
    replace_runtime_sequence(project, sequence)
    save_project(project, path)
    monkeypatch.setenv('TWOBYTEASR_DIAGNOSTIC_NO_PLAYER', '1')
    with opened(path, monkeypatch, seconds=30) as page:
        clips = page.project.video_tracks[0].clips
        assert [c.playback_rate for c in clips] == [1., 1., 2.]
        page._activate_multitrack_preview(clips[2].timeline_in_ms + 500)
        assert page.video._decoder_speed(1.) == 2. and page.video._playback_rate == 1.
        page._activate_multitrack_preview(clips[0].timeline_in_ms + 500)
        assert page.video._decoder_speed(1.) == 1.
