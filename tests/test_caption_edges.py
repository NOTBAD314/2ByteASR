"""A burned caption is on exactly the frames from its start up to its end, on every CPU way of exporting. Real FFmpeg."""
from fractions import Fraction
from pathlib import Path
import re
import subprocess

import numpy as np
import pytest

from twobyteasr.exports.native_frame_windows import _caption_clock
from twobyteasr.exports.studio_render import RenderJob, RenderSettings, build_render_command

FFMPEG = Path(__file__).resolve().parents[1] / 'tools/ffmpeg/bin/ffmpeg.exe'
SECONDS = 12
ASS = """[Script Info]
ScriptType: v4.00+
PlayResX: 64
PlayResY: 64

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: A,Arial,60,&H00FFFFFF,&H00FFFFFF,&H00FFFFFF,&H00FFFFFF,-1,0,0,0,100,100,0,0,3,20,0,5,0,0,0,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""


@pytest.mark.parametrize('fps', [Fraction(24), Fraction(25), Fraction(30), Fraction(60), Fraction(30000, 1001), Fraction(60000, 1001)])
@pytest.mark.parametrize('start', [Fraction(0), Fraction(283, 1000), Fraction(7201234, 1000)])
def test_libass_gets_the_exact_millisecond_of_every_frame(fps, start):
    ticks, step, first = map(int, re.match(r'settb=1/(\d+),setpts=N\*(\d+)\+(\d+)$', _caption_clock(start, fps)).groups())
    base = 1 / float(ticks)
    assert [n for n in range(int(1200*fps)) if int((n*step + first) * base * 1000) != (start + n/fps) * 1000 // 1] == []


@pytest.mark.skipif(not FFMPEG.is_file(), reason='bundled ffmpeg required')
@pytest.mark.parametrize('fps', [30, 60])
@pytest.mark.parametrize('route', ['whole', 'range', 'cuts'])
def test_a_caption_is_on_exactly_its_own_frames(tmp_path, fps, route):
    source, captions = tmp_path/'black.mp4', tmp_path/'captions.ass'
    subprocess.run([FFMPEG, '-v', 'error', '-f', 'lavfi', '-i', f'color=black:s=64x64:r={fps}:d={SECONDS}', '-c:v', 'libx264',
                    '-preset', 'ultrafast', source], check=True, timeout=60)
    first = 2*fps if route == 'range' else 0            # the export starts two seconds in
    edges = list(range(first + 6*fps//10, SECONDS*fps - fps, 3*fps//10))[:30]
    shown = [(a, a + fps//10) for a in edges]
    stamp = lambda frame: f'0:00:{frame/fps:05.2f}'
    captions.write_text(ASS + ''.join(f'Dialogue: 0,{stamp(a)},{stamp(b)},A,,0,0,0,,X\n' for a, b in shown), encoding='utf8')
    job = RenderJob(str(source), str(captions), str(tmp_path/'film.mp4'),
                    RenderSettings(encoder='libx264', preset='ultrafast', width=64, height=64, fps=fps, audio_codec='none'),
                    start_seconds=first/fps, duration_seconds=SECONDS - first/fps)
    if route == 'cuts':
        middle = SECONDS*500
        clip = lambda name, a, b: dict(id=name, asset_id='a', timeline_in_ms=a, timeline_out_ms=b, source_in_ms=a, source_out_ms=b,
                                       playback_rate=1, effects={}, transform={})
        job.direct_video_graph = dict(width=64, height=64, fps=fps, duration_ms=SECONDS*1000, audio_mix=[], clip_transitions=[],
                                      media_pool=[dict(asset_id='a', canonical_source=str(source), video_metadata=dict(has_video=True))],
                                      video_tracks=[dict(id='V1', enabled=True, clips=[clip('one', 0, middle), clip('two', middle, SECONDS*1000)])])
    subprocess.run(build_render_command(FFMPEG, job), check=True, capture_output=True, timeout=60)
    raw = subprocess.run([FFMPEG, '-v', 'error', '-i', job.output_path, '-f', 'rawvideo', '-pix_fmt', 'gray', '-'],
                         check=True, capture_output=True, timeout=60).stdout
    lit = np.frombuffer(raw, np.uint8).reshape(-1, 64, 64)[:, 32, 32] > 127
    assert len(lit) == SECONDS*fps - first
    assert np.flatnonzero(lit).tolist() == [frame - first for a, b in shown for frame in range(a, b)]
