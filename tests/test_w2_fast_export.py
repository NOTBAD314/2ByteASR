"""The inputs here are live Studio objects, including the default linked A1."""
import os

import pytest
from PySide6.QtWidgets import QApplication

from twobyteasr.exports import smart_render
from twobyteasr.exports.export_request import ExportRequest
from twobyteasr.exports.studio_render import RenderSettings, run_render_job
from twobyteasr.projects.studio_project import StudioMedia, SubtitleProject
from twobyteasr.system.platform_media import ffmpeg_tool
from twobyteasr.system.processes import run_hidden_subprocess


@pytest.fixture(scope='module', autouse=True)
def app():
    return QApplication.instance() or QApplication([])


def request_for(source, effects=None, *, owner=False):
    project = SubtitleProject(StudioMedia(str(source), duration_ms=1000, width=320, height=180))
    project.validate()
    project.media_pool[0].video_metadata.update(has_video=True, fps=30)
    project.media_pool[0].audio_metadata.update(has_audio=True, sample_rate=48000, channels=2)
    if effects is not None:
        tracks = project.video_tracks if owner else project.audio_tracks
        tracks[0].clips[0].effects.update(effects)
    project.validate()
    settings = RenderSettings(encoder='libx264', preset='medium', quality_mode='vbr', fps=30, audio_codec='aac')
    return ExportRequest(project, source.with_name('result.mp4'), settings, 0., 1., 1., 'auto',
                         False, True, 1, '', 'libx264')


@pytest.fixture
def media(tmp_path):
    path = tmp_path/'A1.mp4'
    path.write_bytes(b'available')
    return path


@pytest.mark.parametrize('mode', [None, 'preserve', 'custom', 'natural'])
@pytest.mark.parametrize('owner', [False, True])
def test_default_or_dry_audio_survives_studio_request(media, mode, owner):
    effects = {} if mode is None else {'playbackPitchV1':dict(mode=mode, cents=0, formant=False)}
    job = request_for(media, effects, owner=owner).build()
    assert job.video_graph['audio_tracks'][0]['clips'][0]['effects'] == ({} if owner else effects)
    payload = smart_render.plan(job)
    assert payload['video'][0]['end'] == payload['audio'][0][0]['end'] == 1000
    assert payload['audio'][0][0]['gain_db'] == 0


@pytest.mark.parametrize('fx', [{'playbackPitchV1':dict(mode='custom', cents=100)},
                                 {'playbackPitchV1':dict(mode='natural', cents=0, formant=True)},
                                 {'playbackPitchV1':dict(mode='preserve', future=0)},
                                 {'future':{}}, {'blendMode':'normal'}, {'chromaKey':{}}])
def test_unknown_or_wet_audio_blocked_before_worker(media, fx, monkeypatch):
    job = request_for(media, fx).build()
    monkeypatch.setenv('TWOBYTE_RENDER_WORKER', os.sys.executable)
    monkeypatch.delenv('TWOBYTE_DISABLE_RUST_RENDER', raising=False)
    monkeypatch.setattr(smart_render, '_render_worker', lambda *_: pytest.fail('wet audio reached worker'))
    monkeypatch.setattr(smart_render, '_probe_origins', lambda *_: pytest.fail('wet audio reached probe'))
    with pytest.raises(smart_render.Incompatible):
        smart_render.plan(job)
    result = smart_render.render_studio_job.__wrapped__(os.sys.executable, job, lambda *a, **k: 'full')
    assert result == 'full'
    route = job.completion_metadata['studio_route']
    assert route['engine'] == 'native' and route['fallback'] and route['reason']
    job.export_context['delivery_mode'] = 'rust'
    with pytest.raises(ValueError, match='快速导出不可用'):
        smart_render.render_studio_job.__wrapped__(os.sys.executable, job, None)
    assert not job.completion_metadata['studio_route']['fallback']


@pytest.mark.parametrize('bad', [None, [], '', False, {'playbackPitchV1':[]},
                                  {'playbackPitchV1':dict(mode='custom', cents=False)}])
def test_corrupt_frozen_audio_is_never_assumed_neutral(media, bad):
    job = request_for(media).build()
    job.video_graph['audio_tracks'][0]['clips'][0]['effects'] = bad
    with pytest.raises(smart_render.Incompatible):
        smart_render.plan(job)


def test_old_worker_cannot_silently_replace_a_font(monkeypatch):
    from types import SimpleNamespace
    monkeypatch.setattr(smart_render, '_run_probe', lambda *args, **kwargs:
                        SimpleNamespace(stdout='{"role": "render"}', returncode=0))
    with pytest.raises(smart_render.Incompatible, match='字体'):
        smart_render._probe_origins('ffmpeg', dict(ass='Style: bundled'), None)


@pytest.mark.parametrize('burn', [False, True])
def test_real_worker_publishes_aac_and_all_frames(tmp_path, monkeypatch, burn):
    if not smart_render.worker_path().is_file() or not ffmpeg_tool().is_file():
        pytest.skip('needs matching rust-render and FFmpeg')
    import av
    monkeypatch.delenv('TWOBYTE_DISABLE_RUST_RENDER', raising=False)
    src = tmp_path/'studio.mp4'
    run_hidden_subprocess([str(ffmpeg_tool()), '-v', 'error', '-nostdin', '-f', 'lavfi', '-i',
                           'color=0x202020:size=320x180:rate=30:duration=1', '-f', 'lavfi', '-i',
                           'sine=duration=1:sample_rate=48000', '-c:v', 'libx264', '-threads', '1',
                           '-ac', '2', '-c:a', 'aac', str(src)], purpose='W2 synthetic input',
                          timeout=20, check=True, capture_output=True)
    request = request_for(src)
    if burn:
        from twobyteasr.projects.studio_project import StudioCue
        request.project.cues = [StudioCue('cue', 200, 800, '兔白字幕')]
        request.project.validate()
    job = request.build()
    output = smart_render.render_studio_job(ffmpeg_tool(), job, run_render_job)
    route = job.completion_metadata['studio_route']
    assert route['engine'] == 'rust' and not route['fallback']
    assert job.completion_metadata['published_monotonic']
    with av.open(str(output)) as movie:
        frames = list(movie.decode(video=0))
        assert len(frames) == 30
        visible = [i for i, frame in enumerate(frames) if frame.to_ndarray(format='gray').max() > 130]
        assert visible == (list(range(6, 24)) if burn else [])
    with av.open(str(output)) as movie:
        assert movie.streams.audio[0].codec_context.name == 'aac'
        assert any(frame.to_ndarray().max() > .01 for frame in movie.decode(audio=0))
