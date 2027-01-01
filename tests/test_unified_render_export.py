"""Black-box exports compared with the real follower and paused/playing compositors."""
from dataclasses import replace
from pathlib import Path
import threading

import numpy as np
import pytest
from PySide6.QtWidgets import QApplication

from twobyteasr.acceptance import unified_render as fixture
from twobyteasr.exports import smart_render, studio_render, unified_export
from twobyteasr.playback import gpu_engine, unified_render as render
from twobyteasr.playback.video_composition_worker import VideoCompositionWorker
from twobyteasr.playback.video_compositor import VideoCompositionScene
from twobyteasr.system.platform_media import ffmpeg_tool


@pytest.fixture(scope='module')
def movie(tmp_path_factory):
    app = QApplication.instance() or QApplication([])
    native = gpu_engine.module()
    if not ffmpeg_tool().is_file() or not hasattr(native, 'READBACK_CAPACITY'):
        pytest.skip('needs project FFmpeg and W8 extension')
    source = fixture.make_source(ffmpeg_tool(), tmp_path_factory.mktemp('numbered'))
    yield fixture.fixture_project(source)
    del app


def export(job):
    return smart_render.render_studio_job(ffmpeg_tool(), job, studio_render.run_render_job)


def test_same_actual_inputs_ir_and_decoded_movie(movie, tmp_path, monkeypatch):
    monkeypatch.setenv(render.SWITCH, '1')
    job = fixture.request(movie, tmp_path/'wgpu.mp4')
    submitted = []
    original = render.upload

    def capture(engine, frame, payloads, **options):
        submitted.append(frame)
        return original(engine, frame, payloads, **options)

    with monkeypatch.context() as observe:
        observe.setattr(render, 'upload', capture)
        unified, audio = fixture.decoded(export(job))
    assert job.completion_metadata['unified_wgpu']['route'] == 'wgpu'
    assert job.completion_metadata['wgpu_stream']['frames'] == len(submitted) == fixture.COUNT
    coverage = job.completion_metadata['render_coverage']
    assert coverage['engine'] == 'unified_wgpu' and not coverage['gpu_encode']
    assert coverage['gpu_composition'] == (coverage['unified_wgpu']['device_type'] != 'Cpu')
    assert coverage['wgpu_stream']['frames'] == fixture.COUNT
    assert job.completion_metadata['published_monotonic']
    assert [i for i, frame in enumerate(submitted) if frame.layers[-1].kind == 'caption'] == list(range(9, 36))
    assert max(len(frame.layers) for frame in submitted) == 4
    assert any(x.crop and x.blend == 'multiply' for x in submitted[24].layers)

    paused, played, ready = [], [], threading.Event()

    def publish(image, rect, receipt):
        if receipt.get('unified_wgpu'):
            played.append(image.copy())
            ready.set()

    worker = VideoCompositionWorker(publish)
    scene = VideoCompositionScene()
    try:
        for i, image, frame in fixture.preview_frames(ffmpeg_tool(), movie, scene):
            assert frame == submitted[i], i
            fixture.replay(worker, scene, ready)
            assert worker._unified_frame == frame, i
            assert frame.to_json() == submitted[i].to_json() == worker._unified_frame.to_json()
            assert played[-1] == image, i
            paused.append(fixture.rgb(image))
    finally:
        worker.close()
        worker.thread.join(3)
        fixture.release_scene(scene)
    assert not worker.thread.is_alive()
    assert len(played) == fixture.COUNT
    paused = np.stack(paused)

    monkeypatch.setenv(render.SWITCH, '0')
    legacy_job = fixture.request(movie, tmp_path/'legacy.mp4')
    reference, original_audio = fixture.decoded(export(legacy_job))
    assert 'unified_wgpu' not in legacy_job.completion_metadata
    assert original_audio == audio
    assert audio['tags'] == (1, 1) and audio['audio_duration'] == 1.5
    np.testing.assert_allclose(audio['pulses_ms'], fixture.PULSES, rtol=0, atol=.2)
    for pictures in (paused, unified, reference):
        assert fixture.frame_numbers(pictures) == list(range(fixture.COUNT))
        # Presence and both boundaries of the white subtitle, independently
        # of the IR event timing and of the other two pictures.
        bright = (pictures[:, 154:, :, :].min(axis=3) > 245).sum(axis=(1, 2))
        assert np.flatnonzero(bright >= 5).tolist() == list(range(9, 36))

    delta = np.abs(unified.astype('i2') - paused)
    ref = reference.astype('i2') - paused
    print('RGB mean, worst frame mean, max:', delta.mean(), delta.mean((1, 2, 3)).max(), delta.max())
    print('reference mean, max, signed RGB:', np.abs(ref).mean(), np.abs(ref).max(), ref.mean((0, 1, 2)))
    assert delta.mean((1, 2, 3)).max() <= .5 and delta.max() <= 2
    assert np.abs(ref).mean((1, 2, 3)).max() < 1.
    assert np.abs(ref.mean((0, 1, 2))).max() < .5
    # Stationary vertical registration mark, independent of the moving inset.
    for pictures in (unified, reference, paused):
        mask = pictures[:, 40:130, 280:300, 2].mean(1) > 210
        assert np.all(mask[:, 10:14]) and not mask[:, :9].any() and not mask[:, 15:].any()


def test_failure_after_one_frame_restarts_the_whole_original_job(movie, tmp_path, monkeypatch):
    monkeypatch.setenv(render.SWITCH, '1')
    job = fixture.request(movie, tmp_path/'fallback.mp4')
    engine = render.export_engine()
    attempts = []

    class Failing:
        def __getattr__(self, key):
            return getattr(engine, key)

        def submit_frame(self, frame, index, **kwargs):
            attempts.append(index)
            if index == 2:
                raise gpu_engine.module().EngineError('injected device loss')
            return engine.submit_frame(frame, index, **kwargs)

    monkeypatch.setattr(render, 'export_engine', Failing)
    reference, audio = fixture.decoded(export(job))
    assert attempts == [0, 1, 2]
    assert job.completion_metadata['unified_wgpu'] == dict(route='legacy', reason='injected device loss')
    assert job.completion_metadata['render_coverage']['engine'] != 'unified_wgpu'
    assert fixture.frame_numbers(reference) == list(range(fixture.COUNT))
    assert audio['audio_duration'] == 1.5
    assert reference[20, 154:].min(axis=2).max() > 215
    assert not job.composition_resolved and job.ass_path and job.video_graph
    assert [x.name for x in tmp_path.glob('*.mp4')] == ['fallback.mp4']


def test_real_planar_stream_and_trimmed_audio(movie, tmp_path, monkeypatch):
    monkeypatch.setenv(render.SWITCH, 'auto')
    job = fixture.request(movie, tmp_path/'slice.mp4', start=.2, duration=1., pixel_format='yuv420p', quality=15)
    pictures, audio = fixture.decoded(export(job))
    assert job.completion_metadata['wgpu_stream']['pixel_format'] == 'yuv420p'
    assert fixture.frame_numbers(pictures) == list(range(6, 36))
    assert audio['tags'] == (1, 1) and audio['audio_duration'] == 1.
    np.testing.assert_allclose(audio['pulses_ms'], [0., 500.], rtol=0, atol=.5)


def test_rejects_before_driver_and_never_swallows_cancellation(movie, tmp_path, monkeypatch):
    job = fixture.request(movie, tmp_path/'no-write.mp4')
    monkeypatch.setattr(render, 'export_engine', lambda: pytest.fail('should not open a device'))
    monkeypatch.delenv(render.SWITCH, raising=False)
    assert unified_export.reason(job, job.video_graph) == 'off'
    monkeypatch.setenv(render.SWITCH, '1')
    assert unified_export.reason(replace(job, duration_seconds=.05), job.video_graph) == 'short clip'
    with pytest.raises(InterruptedError):
        unified_export.attempt(ffmpeg_tool(), job, job.video_graph, cancelled=lambda: True)
    job.video_graph['video_tracks'][1]['clips'][0]['effects']['puppet'] = {'enabled': True}
    assert unified_export.attempt(ffmpeg_tool(), job, job.video_graph) is None
    assert job.completion_metadata['unified_wgpu']['reason'] == 'puppet'
    assert not Path(job.output_path).exists()


@pytest.mark.parametrize('phase,code', [('center', 1), ('topleft', 2)])
def test_declared_chroma_phase_survives_both_decoders(movie, tmp_path, monkeypatch, phase, code):
    from twobyteasr.system.processes import run_hidden_subprocess
    monkeypatch.setenv(render.SWITCH, '1')
    path = tmp_path/f'{phase}.mp4'
    run_hidden_subprocess([str(ffmpeg_tool()), '-nostdin', '-v', 'error', '-i', movie.media.path,
                           '-c', 'copy', '-bsf:v', f'h264_metadata=chroma_sample_loc_type={code}', str(path)],
                          check=True, capture_output=True, timeout=20, purpose='W8 chroma siting')
    project = fixture.fixture_project(path)
    job = fixture.request(project, tmp_path/'phase.mp4')
    submitted = []
    upload = render.upload

    def capture(engine, frame, payloads, **options):
        if frame.time_us == 500:
            submitted.append(frame)
        return upload(engine, frame, payloads, **options)

    monkeypatch.setattr(render, 'upload', capture)
    film, _ = fixture.decoded(export(job))
    scene = VideoCompositionScene()
    try:
        _, image, frame = next(fixture.preview_frames(ffmpeg_tool(), project, scene, [0]))
        assert len(submitted) >= 2 and submitted[0] == frame
        assert all(layer.color.chroma_location == phase for layer in frame.layers)
        error = np.abs(fixture.rgb(image).astype('i2')-film[0])
        assert error.max() <= 2 and error.mean() <= .5
    finally:
        fixture.release_scene(scene)


def test_delayed_first_video_is_held_with_real_follower(movie, tmp_path, monkeypatch):
    from twobyteasr.system.processes import run_hidden_subprocess
    monkeypatch.setenv(render.SWITCH, '1')
    path = tmp_path/'delayed.mp4'
    run_hidden_subprocess([str(ffmpeg_tool()), '-nostdin', '-v', 'error', '-itsoffset', '0.2',
                           '-i', movie.media.path, '-i', movie.media.path,
                           '-map', '0:v:0', '-map', '1:a:0', '-c', 'copy', str(path)],
                          check=True, capture_output=True, timeout=20, purpose='W8 delayed video')
    project = fixture.fixture_project(path)
    scene = VideoCompositionScene()
    try:
        _, image, _ = next(fixture.preview_frames(ffmpeg_tool(), project, scene, [0]))
        first = scene._players[scene._layers[0]['clip_id']].last_frame
        assert first.render_info['first'] and first.pts_ms == 200
        assert fixture.frame_numbers(fixture.rgb(image)[None]) == [0]
    finally:
        fixture.release_scene(scene)


@pytest.mark.parametrize('kind', ['push', 'zoom_blur'])
def test_seam_with_motion_and_incoming_colour_keys(movie, kind, tmp_path, monkeypatch):
    from twobyteasr.timeline.studio_transitions import set_transition
    monkeypatch.setenv(render.SWITCH, '1')
    project = fixture.fixture_project(Path(movie.media.path))
    project.video_tracks[1].clips[1].effects['colorGradeV1'] = {
        'keyframes': {'exposure': [[0, .15], [250, .6]]}, 'saturation': .12}
    set_transition(project, 'video', 'V2', 'inset0', 'inset1', duration_ms=300,
                   look=dict(id=kind, direction='left', intensity=.8))
    job = fixture.request(project, tmp_path/f'{kind}.mp4')
    submitted = []
    upload = render.upload

    def capture(engine, frame, payloads, **options):
        submitted.append(frame)
        return upload(engine, frame, payloads, **options)
    with monkeypatch.context() as observe:
        observe.setattr(render, 'upload', capture)
        film, _ = fixture.decoded(export(job))
    assert len(submitted) == fixture.COUNT
    assert job.completion_metadata['render_coverage']['engine'] == 'unified_wgpu'
    scene = VideoCompositionScene()
    try:
        for i, image, frame in fixture.preview_frames(ffmpeg_tool(), project, scene, (19, 21, 22, 24, 26)):
            assert frame == submitted[i]
            fx = frame.layers[-2].transition
            assert any(fx.blur) if kind == 'push' else fx.zoom_blur > 0
            error = np.abs(fixture.rgb(image).astype('i2')-film[i])
            assert error.max() <= 2 and error.mean() <= .5, (kind, i, error.max(), error.mean())
    finally:
        fixture.release_scene(scene)
