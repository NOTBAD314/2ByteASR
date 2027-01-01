"""Exercise each filtergraph through the real parser, including sparse PTS and end frames."""
from fractions import Fraction
from types import SimpleNamespace

import pytest

from twobyteasr.exports import gpu_caption_layers, gpu_caption_tiles, effect_stream
from twobyteasr.exports.ffmpeg_paths import filter_path
from twobyteasr.system.platform_media import ffmpeg_tool
from twobyteasr.system.processes import run_hidden_subprocess


pytestmark = pytest.mark.skipif(not ffmpeg_tool().is_file(), reason='requires FFmpeg')
RATE = Fraction(25)


@pytest.mark.parametrize('n', [157, 1021])
def test_sparse_effect_overlay_and_timestamp_shifts(tmp_path, n):
    spans = [(2*i+1, 2*i+2) for i in range(n)]
    job = SimpleNamespace(export_context=dict(effect_stream=dict(spans=spans, shield=False)))
    args = ['-f', 'lavfi', '-i', 'color=black:s=16x16:r=25,format=yuv444p']
    filters = []
    label = effect_stream.attach_stream(args, filters, '[0:v]', job, RATE, 16, 16)
    script = tmp_path/'effects.ffgraph'
    script.write_text(';'.join(filters), encoding='utf8')
    result = run_hidden_subprocess([str(ffmpeg_tool()), '-v', 'error', '-nostdin', *args,
                                    '-/filter_complex', str(script), '-map', label, '-frames:v', str(n*2+1),
                                    '-pix_fmt', 'gray', '-f', 'rawvideo', '-'],
                                   input=b'\xff' * (16*16*4*n), capture_output=True, check=True,
                                   purpose='W2 sparse timing and overlay', timeout=35)
    pixels = result.stdout[::256]
    assert len(pixels) == n*2+1
    assert [i for i, value in enumerate(pixels) if value > 128] == [s for s, _ in spans]


@pytest.mark.parametrize('n', [157, 1021])
def test_sparse_libass_layer_selection(tmp_path, n):
    frames = gpu_caption_layers._render(ffmpeg_tool(), 'null', Fraction(0), RATE,
        list(range(0, 2*n, 2)), 16, 16, (0, 0, 16, 16), tmp_path, (50, 80, 150), (1, 1), None)
    for i, (y, u, v) in enumerate(frames):
        assert (y[0,0], u[0,0], v[0,0]) == (50, 80, 150)
    assert i+1 == n


def stamp(frame):
    seconds, rest = divmod(frame, 25)
    return f'0:{seconds//60:02d}:{seconds%60:02d}.{rest*4:02d}'


def script_with_gaps(path, n):
    header = ('[Script Info]\nScriptType: v4.00+\nPlayResX: 64\nPlayResY: 48\n'
              '[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, '
              'OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, '
              'Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n'
              'Style: S,Arial,16,&H00FFFFFF,&H00000000,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,0,0,5,0,0,0,1\n'
              '[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n')
    events = ''.join(f'Dialogue: 0,{stamp(2*i)},{stamp(2*i+1)},S,,0,0,0,,{i}\n' for i in range(n))
    path.write_text(header + events, encoding='utf-8-sig')


@pytest.mark.parametrize('n', [157, 1021])
def test_sparse_tile_selection_keeps_every_gap(tmp_path, n):
    path = tmp_path/'sparse.ass'
    script_with_gaps(path, n)
    tiles = gpu_caption_tiles.tiles(ffmpeg_tool(), path, 'ass=filename=' + filter_path(path),
                                    Fraction(0), RATE, n*2, 64, 48, None)
    assert len(tiles) == n*2
    assert [i for i, item in enumerate(tiles) if item is not None] == list(range(0, 2*n, 2))
    assert tiles[0][1].tobytes() != tiles[-2][1].tobytes()
