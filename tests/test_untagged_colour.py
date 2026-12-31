"""A film without colour tags keeps its colours through every export on the card. Real NVENC.

ffmpeg puts a scaler wherever two sides name different colours. It cannot take frames that stay on the card, and it
changes the colours of the others.
"""
from dataclasses import replace
from pathlib import Path
import subprocess

import numpy as np
import pytest

from twobyteasr.exports.export_failure import ExportFailure
from twobyteasr.exports.studio_render import RenderJob, RenderSettings, run_render_job
from twobyteasr.timeline.object_masks import ObjectMask, Shape
from tests.test_caption_edges import ASS

FFMPEG = Path(__file__).resolve().parents[1]/'tools/ffmpeg/bin/ffmpeg.exe'


def planes(path, width, height):
    raw = subprocess.run([FFMPEG, '-v', 'error', '-i', path, '-pix_fmt', 'yuv420p', '-f', 'rawvideo', '-'], check=True, capture_output=True, timeout=120).stdout
    size = width*height
    return [tuple(int(np.median(part)) for part in (frame[:size], frame[size:size*5//4], frame[size*5//4:]))
            for frame in np.frombuffer(raw, np.uint8).reshape(-1, size*3//2)]


def source_film(folder, tags):
    """Six seconds of one colour. ``tags`` is '' or what setparams should say."""
    if not FFMPEG.is_file():
        pytest.skip('bundled ffmpeg required')
    source = folder/'source.mp4'
    subprocess.run([FFMPEG, '-v', 'error', '-f', 'lavfi', '-i', 'color=c=0x3C78C8:s=1280x720:r=30:d=6',
                    '-vf', 'scale=out_color_matrix=bt709:out_range=tv,format=yuv420p,setparams=' + (tags or 'colorspace=unknown:range=unknown'),
                    '-c:v', 'libx264', '-preset', 'ultrafast', '-g', '15', source], check=True, timeout=60)
    if subprocess.run([FFMPEG, '-v', 'error', '-hwaccel', 'cuda', '-hwaccel_output_format', 'cuda', '-i', source, '-frames:v', '2', '-c:v', 'h264_nvenc',
                       '-f', 'null', '-'], capture_output=True, timeout=60).returncode:
        pytest.skip('no NVIDIA encoder here')
    return source


def check(source, job, frames):
    want, got = planes(source, 1280, 720)[0], planes(job.output_path, 1280, 720)
    assert len(got) == frames
    wrong = {i: colour for i, colour in enumerate(got) if max(abs(a-b) for a, b in zip(colour, want)) > 2}
    assert not wrong, (want, sorted(wrong)[0], sorted(wrong)[-1], next(iter(wrong.values())))


@pytest.mark.parametrize('tags', ['', 'colorspace=bt709:color_primaries=bt709:color_trc=bt709:range=tv'], ids=['untagged', 'tagged'])
@pytest.mark.parametrize('route', ['layers', 'strip', 'libass'])
def test_an_uncut_film_with_burned_captions(tmp_path, tags, route):
    source, ass = source_film(tmp_path, tags), tmp_path/'captions.ass'
    ass.write_text(ASS+'Dialogue: 0,0:00:00.20,0:00:02.60,A,,0,0,0,,.\n', encoding='utf8')
    job = RenderJob(str(source), str(ass), str(tmp_path/'film.mp4'),
                    RenderSettings(encoder='h264_nvenc', width=1280, height=720, fps=30, audio_codec='none'), start_seconds=0, duration_seconds=3,
                    video_graph=dict(video_tracks=[dict(id='V1', clips=[dict(id='0', asset_id='a', timeline_in_ms=0, timeline_out_ms=6000, source_in_ms=0,
                                                                             source_out_ms=6000, playback_rate=1., effects={}, transform={})])],
                                     fps=30, width=1280, height=720, duration_ms=6000, clip_transitions=[], audio_mix=[],
                                     media_pool=[dict(asset_id='a', canonical_source=str(source), duration_ms=6000, video_metadata=dict(has_video=True))]),
                    export_context=dict(caption_layers=route == 'layers', caption_strip=route == 'strip'))
    run_render_job(FFMPEG, job)
    check(source, job, 90)
    if route == 'layers':
        assert job.completion_metadata['caption_route']['route'] == 'card'      # it did not fail there first and start again


@pytest.mark.parametrize('captions', [False, True])
@pytest.mark.parametrize('middle', ['plain', 'turned', 'blurred'])
def test_every_piece_has_the_colour_of_the_source(tmp_path, middle, captions):
    width, height = 1280, 720
    source, ass = source_film(tmp_path, ''), tmp_path/'captions.ass'
    ass.write_text(ASS+'Dialogue: 0,0:00:00.20,0:00:02.60,A,,0,0,0,,.\n', encoding='utf8')
    clips = [dict(id=str(i), asset_id='a', timeline_in_ms=i*1000, timeline_out_ms=(i+1)*1000, source_in_ms=i*1500, source_out_ms=i*1500+1000,
                  playback_rate=1., effects={}, transform={}) for i in range(3)]
    if middle == 'turned':
        clips[1]['transform'] = dict(rotation=4)
    elif middle != 'plain':
        mask = replace(ObjectMask.new(0, Shape.box('ellipse', (.45, .45, .55, .55)), 1000), use='blur')
        clips[1]['effects'] = dict(object_masks=[mask.to_dict()])
    graph = dict(video_tracks=[dict(id='V1', clips=clips)], fps=30, width=width, height=height, duration_ms=3000, clip_transitions=[], audio_mix=[],
                 media_pool=[dict(asset_id='a', canonical_source=str(source), duration_ms=6000, video_metadata=dict(has_video=True))])
    job = RenderJob(str(source), str(ass) if captions else '', str(tmp_path/'film.mp4'),
                    RenderSettings(encoder='h264_nvenc', width=width, height=height, fps=30, audio_codec='none'),
                    start_seconds=0, duration_seconds=3, video_graph=graph, export_context={})
    try:
        run_render_job(FFMPEG, job)
    except ExportFailure as error:
        if 'cuImportExternalMemory' in str(error):
            pytest.skip('Vulkan and CUDA cannot share memory on this computer')
        raise
    check(source, job, 90)
