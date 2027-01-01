"""Ordinary libass plus Qt stills, with both an overlap and an empty interval."""
from fractions import Fraction
from pathlib import Path

import pytest
from PySide6.QtGui import QFontDatabase
from PySide6.QtWidgets import QApplication

from twobyteasr.exports import static_caption_export
from twobyteasr.exports.export_request import ExportRequest
from twobyteasr.exports.smart_render import render_studio_job
from twobyteasr.exports.studio_render import RenderSettings
from twobyteasr.projects.studio_project import StudioMedia, StudioCue, SubtitleStyle, SubtitleProject
from twobyteasr.rendering.advanced_renderer import AdvancedRendererBackend
from twobyteasr.system.platform_media import ffmpeg_tool
from twobyteasr.system.processes import run_hidden_subprocess


@pytest.fixture(scope='module', autouse=True)
def app():
    app = QApplication.instance() or QApplication([])
    assert QFontDatabase.addApplicationFont(str(Path(__file__).resolve().parents[1] /
                                                'assets/fonts/SourceHanSansSC-Medium.otf')) >= 0
    return app


def source(root, width=640, height=360, fps=30):
    path = root/f'bars-{width}-{fps}.mp4'
    if not path.exists():
        run_hidden_subprocess([str(ffmpeg_tool()), '-v', 'error', '-nostdin', '-f', 'lavfi', '-i',
                               f'color=0x202020:s={width}x{height}:r={fps}:d=4',
                               '-f', 'lavfi', '-i', 'sine=frequency=511:sample_rate=48000:duration=4',
                               '-c:v', 'libx264', '-threads', '2', '-g', str(fps), '-pix_fmt', 'yuv420p',
                               '-color_range', 'tv', '-colorspace', 'bt709', '-color_trc', 'bt709',
                               '-color_primaries', 'bt709', '-ac', '2', '-c:a', 'aac', str(path)],
                              check=True, capture_output=True, timeout=45, purpose='W2 mixed synthetic source')
    return path


def mixed_request(root, name, encoder='h264_nvenc', width=640, height=360, fps=30):
    media = source(root, width, height, fps)
    styles = [SubtitleStyle(k, k, font_family='Source Han Sans SC', font_weight=500, font_size=72)
              for k in ('plain', 'gradient')]
    project = SubtitleProject(StudioMedia(str(media), duration_ms=4000, width=width, height=height),
        styles=styles, cues=[StudioCue('a', 700, 1800, 'Native 01', style_id='plain', speaker_id='a'),
                             StudioCue('b', 1400, 2500, '静态 02', style_id='gradient', speaker_id='b'),
                             StudioCue('c', 2700, 3200, 'Native 03', style_id='plain', speaker_id='a')])
    project.style_recipes['gradient'] = dict(name='Gradient', engine='remotion', motion=dict(mode='none'),
        colors=dict(fill=dict(type='linear-gradient', angle=0, stops=[
            dict(position=0, color='#FFFF0000'), dict(position=1, color='#FF00FFFF')])))
    project.validate()
    project.media_pool[0].video_metadata.update(has_video=True, fps=fps)
    project.media_pool[0].audio_metadata.update(has_audio=True, channels=2, sample_rate=48000)
    settings = RenderSettings(encoder=encoder, width=width, height=height, fps=fps, audio_codec='aac',
                              quality_mode='cq' if encoder.endswith('_nvenc') else 'crf', quality=18,
                              preset='p4' if encoder.endswith('_nvenc') else 'medium')
    return ExportRequest(project, root/(name+'.mp4'), settings, .5, 3., 3., 'full', False, True,
                         1, '', encoder)


def render(request, card=True):
    job = request.build()
    assert request.advanced and request.static_captions
    job.export_context['caption_layers'] = card

    def advanced(binary, pending, **kwargs):
        return AdvancedRendererBackend().render(request.project, binary, pending, **kwargs)
    render_studio_job(ffmpeg_tool(), job, advanced, advanced=True)
    assert job.completion_metadata.get('published_monotonic')
    return job.completion_metadata


def coverage(path):
    import av
    import numpy as np
    with av.open(str(path)) as movie:
        frames = []
        times = []
        for frame in movie.decode(video=0):
            times.append(frame.pts * frame.time_base)
            rgb = frame.to_ndarray(format='rgb24').astype('int16')
            frames.append((int(np.sum(rgb.min(axis=2) > 200)),
                           int(np.sum(rgb.max(axis=2) - rgb.min(axis=2) > 60))))
        assert len(movie.streams.audio) == 1
    return frames, times


def check_frames(path, fps=30):
    frames, times = coverage(path)
    assert times == [Fraction(i, fps) for i in range(3 * fps)]
    for i, (white, colored) in enumerate(frames):
        ms = Fraction(1000 * i, fps) + 500
        assert (white > 12) == (700 <= ms < 1800 or 2700 <= ms < 3200), (i, white, colored)
        assert (colored > 10) == (1400 <= ms < 2500), (i, white, colored)


def test_cpu_keeps_both_layers_and_the_range_clock(tmp_path):
    request = mixed_request(tmp_path, 'cpu', 'libx264')
    receipt = render(request)
    assert receipt['caption_route']['route'] == 'cpu'
    check_frames(request.output)


def test_mixed_manifest_keeps_alpha_and_half_open_ranges(tmp_path):
    import numpy as np
    from twobyteasr.exports.mixed_static_layers import _native_layers
    from PIL import Image
    tile = np.array([[[64, 32, 0, 128], [0, 0, 0, 0], [255, 0, 0, 255]]], dtype=np.uint8)
    item = (4, 7), tile
    layers = _native_layers([None, item, item, None, item, ((2, 1), tile)], tmp_path, Fraction(30), None)
    assert [(x['first_frame'], x['last_frame']) for x in layers] == [(1, 3), (4, 5), (5, 6)]
    assert len({x['path'] for x in layers}) == 1
    assert layers[2]['bounds'] == (2, 1, 5, 2)
    with Image.open(layers[0]['path']) as image:
        assert image.getpixel((0, 0)) == (128, 64, 0, 128)
        assert image.getpixel((2, 0)) == (255, 0, 0, 255)
    with pytest.raises(InterruptedError):
        _native_layers([item], tmp_path, Fraction(30), lambda: True)


def test_mixed_fallback_never_reuses_the_combined_overlay(tmp_path, monkeypatch):
    from twobyteasr.exports import static_caption_cuda, transition_cuda
    from twobyteasr.exports.static_caption_timeline import build_caption_timeline
    from PIL import Image
    plans = []

    def see(layers, folder, **options):
        plan = build_caption_timeline(layers, folder, **options)
        plans.append(plan)
        return plan

    def decline(job, binary, sparse, *args):
        assert len(plans) == 2 and sparse is plans[-1]
        assert sparse['path'] != plans[0]['path']
        assert [(a,b) for a,b,_ in sparse['spans']] == [(6,27),(27,39),(39,60),(66,81)]
        with Image.open(sparse['spans'][1][2]) as image:
            assert image.getchannel('A').getbbox()
        job.completion_metadata['caption_route'] = dict(route='cpu', reason='memory')
        return None

    monkeypatch.setattr(static_caption_export, 'build_caption_timeline', see)
    monkeypatch.setattr('twobyteasr.exports.static_caption_timeline.build_caption_timeline', see)
    monkeypatch.setattr(transition_cuda, 'attempt', lambda *a, **kw: None)
    monkeypatch.setattr(static_caption_cuda, 'attempt', decline)
    # Do not require a hardware encoder on the host for fallback tests.
    monkeypatch.setattr('twobyteasr.exports.gpu_caption_layers.CROP_FILTERS', {'libx264': 'h264_metadata'})
    request = mixed_request(tmp_path, 'fallback', 'libx264')
    receipt = render(request)
    assert receipt['mixed_captions'] == dict(engine='cpu', fallback=True, reason='memory', combined=False)
    check_frames(request.output)


def test_timed_ass_keeps_the_original_cpu_clock(tmp_path):
    from twobyteasr.exports.mixed_static_layers import mixed_timeline
    from twobyteasr.exports.native_frame_windows import NativeRouteUnavailable
    ass = tmp_path / 'move.ass'
    ass.write_text(r'{\move(100,30,80,50)}Test', 'utf8')
    with pytest.raises(NativeRouteUnavailable, match='timed ASS'):
        mixed_timeline(ffmpeg_tool(), ass, '', [], tmp_path, 640, 360, 30, 0, 1, None)



def test_success_without_optional_device_report_is_still_success(tmp_path, monkeypatch):
    from twobyteasr.exports import static_caption_cuda, transition_cuda
    from twobyteasr.exports import gpu_caption_layers

    def deliver(*args, **kwargs):
        return request.output

    monkeypatch.setattr(gpu_caption_layers, 'CROP_FILTERS', {'libx264': 'h264_metadata'})
    monkeypatch.setattr(transition_cuda, 'attempt', deliver)
    monkeypatch.setattr(static_caption_cuda, 'attempt', deliver)
    request = mixed_request(tmp_path, 'device', 'libx264')
    job = request.build()
    job.export_context['caption_layers'] = True
    assert static_caption_export.render_static_graph(request.project, ffmpeg_tool(), job) == request.output
    assert job.completion_metadata['mixed_captions'] == dict(engine='card', fallback=False, reason='', combined=True)


def test_device_overlap_clock_when_nvenc_available(tmp_path):
    # This is a real hardware exercise. Capability failures use the CPU
    # fallback in production and have separate independent tests above.
    result = run_hidden_subprocess([str(ffmpeg_tool()), '-v', 'error', '-nostdin', '-f', 'lavfi',
        '-i', 'color=s=640x360:d=0.1', '-c:v', 'h264_nvenc', '-f', 'null', '-'],
        purpose='W2 NVENC capability', capture_output=True, timeout=12)
    if result.returncode:
        pytest.skip('requires working NVIDIA encoder')
    request = mixed_request(tmp_path, 'device')
    receipt = render(request)
    check_frames(request.output)
    assert receipt['mixed_captions']['combined'] and receipt['caption_route']['route'] == 'card'
    assert not receipt['mixed_captions']['fallback']
