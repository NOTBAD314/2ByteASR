"""The correction changes only the preview picture's requested source timestamp."""
import hashlib
import shutil
import subprocess
from types import SimpleNamespace

import pytest
from PySide6.QtWidgets import QApplication

from tests.test_flv_remux import sample, delivery
from tests.test_seek_hold_av_sync import _playing_canvas
from twobyteasr.exports.video_export import capture_video_graph
from twobyteasr.media.indexed_media import GLOBAL_INDEXED_MEDIA
from twobyteasr.playback.avsync import AVSyncMap
from twobyteasr.projects.studio_project import StudioMedia, SubtitleProject
from twobyteasr.studio.studio_video_flow import StudioVideoFlowMixin


@pytest.mark.parametrize('kind', ['proxy', 'source'])
def test_manual_sync_is_additive_in_preview_and_absent_from_export(monkeypatch, kind, tmp_path):
    app = QApplication.instance() or QApplication([])
    video = _playing_canvas([True])
    source = tmp_path / 'offline.flv'
    source.touch()  # No decoding in this controller-level check.
    project = SubtitleProject(StudioMedia(str(source), duration_ms=600_000, width=320, height=180))
    project.validate()
    prior = capture_video_graph(project)
    assert prior['video_tracks'][0]['clips'] and prior['audio_mix']
    sound = []
    page = SimpleNamespace(video=video, project=project,
                           audio_engine=SimpleNamespace(set_av_sync_map=sound.append),
                           _studio_trace=lambda *a, **kw: None)
    monkeypatch.setattr(GLOBAL_INDEXED_MEDIA, 'sync_map', lambda _: AVSyncMap((), source_duration_ms=600_000))
    monkeypatch.setattr(GLOBAL_INDEXED_MEDIA, 'playback_source', lambda _: ('offline.flv', kind))
    try:
        video.set_paused(True)
        project.studio_state['av_sync_overrides'] = [
            dict(at_ms=3000, offset_ms=100), dict(at_ms=5000, offset_ms=-200)]
        StudioVideoFlowMixin._maybe_apply_av_sync_map(page)
        for requested, target in ((2., 2.), (4., 4.1), (6., 5.9)):
            video.seek(requested)
            assert video.controller.calls[-1] == ('seek', target)
            assert sound[-1].content_to_source_ms(requested * 1000) == requested * 1000
        assert capture_video_graph(project) == prior
    finally:
        video.controller = None
        video.deleteLater()
        app.processEvents()


@pytest.mark.skipif(not shutil.which('ffmpeg'), reason='Synthetic FLV needs FFmpeg')
def test_flv_output_with_manual_preview_offset_is_identical_to_output_without_it(sample, tmp_path):
    """A real file and both real output streams. No external media or paid requests."""
    from twobyteasr.exports.studio_render import run_render_job

    ffmpeg = shutil.which('ffmpeg')
    project = SubtitleProject(StudioMedia(str(sample), duration_ms=6021, width=320, height=180))
    project.validate()
    project.media_pool[0].audio_metadata.update(has_audio=True, sample_rate=48000, channels=1)
    project.media_pool[0].video_metadata.update(has_video=True, fps=60)

    def export(name):
        job = delivery(tmp_path / (name + '.mp4'), [(sample, 0, 6021)])
        job.video_graph = capture_video_graph(project)
        assert job.video_graph['audio_mix'] and job.video_graph['video_tracks'][0]['clips']
        output = run_render_job(ffmpeg, job)
        decoded = []
        for stream, fmt in [('v:0', 'rawvideo'), ('a:0', 's16le')]:
            data = subprocess.run([ffmpeg, '-nostdin', '-v', 'error', '-i', str(output), '-map', '0:' + stream,
                                   '-f', fmt, '-'], check=True, capture_output=True, timeout=30).stdout
            assert data
            decoded.append((len(data), hashlib.sha256(data).hexdigest()))
        return decoded

    normal = export('normal')
    project.studio_state['av_sync_overrides'] = [dict(at_ms=1000, offset_ms=100), dict(at_ms=3000, offset_ms=-200)]
    assert export('corrected-preview') == normal
