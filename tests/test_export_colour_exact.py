"""The preview, the painters, the card and FFmpeg's own steps show one colour for one code value, and it is the defined one.

The expected colours are worked out here from Kr and Kb (ITU-R BT.601 / BT.709 / BT.2020). No converter is asked for them.
"""
from pathlib import Path
import subprocess

import numpy as np
import pytest

from twobyteasr.exports.caption_composite_region import EXACT_GRAPH, exact_graph
from twobyteasr.exports.cuda_effect_route import conversion_integers
from twobyteasr.playback.video_decode_worker import display_bgra, exact

KR_KB = {5: (.299, .114), 1: (.2126, .0722), 9: (.2627, .0593)}
ROOT = Path(__file__).parents[1]
FFMPEG = ROOT / 'tools/ffmpeg/bin/ffmpeg.exe'


def defined(codes, matrix, full):
    """Code values -> B'G'R' on 0..255."""
    kr, kb = KR_KB[matrix]
    y, u, v = np.moveaxis(codes.astype(float), -1, 0)
    y, u, v = (y / 255, (u - 128) / 255, (v - 128) / 255) if full else ((y - 16) / 219, (u - 128) / 224, (v - 128) / 224)
    red, blue = y + 2 * (1 - kr) * v, y + 2 * (1 - kb) * u
    return (np.stack([blue, (y - kr * red - kb * blue) / (1 - kr - kb), red], -1) * 255).clip(0, 255)


def patches():
    """32 x 24 patches of 16 pixels: every grey, then colours that stay inside RGB in all three matrices."""
    rng = np.random.default_rng(3)
    colours = np.stack([rng.integers(60, 190, 512), rng.integers(100, 157, 512), rng.integers(100, 157, 512)], -1)
    greys = np.stack([np.arange(256), np.full(256, 128), np.full(256, 128)], -1)
    return np.concatenate([greys, colours]).astype(np.uint8).reshape(24, 32, 3)


def picture(codes, matrix, full, layout='yuv420p'):
    import av
    big = codes.repeat(16, 0).repeat(16, 1)
    planes = [big[..., 0], big[::2, ::2, 1], big[::2, ::2, 2]]
    if layout == 'nv12':
        planes = [planes[0], np.stack(planes[1:], -1).reshape(planes[1].shape[0], -1)]
    if layout == 'yuva420p':
        planes.append(np.full(big.shape[:2], 255, np.uint8))
    frame = av.VideoFrame(big.shape[1], big.shape[0], layout)
    for plane, data in zip(frame.planes, planes):
        padded = np.zeros((data.shape[0], plane.line_size), np.uint8)
        padded[:, :data.shape[1]] = data
        plane.update(padded)
    frame.colorspace, frame.color_range = matrix, 2 if full else 1
    return frame


def shown(frame, size=(10000, 10000)):
    width, height, pixels = display_bgra(frame, 1., size)
    return np.frombuffer(bytes(pixels), np.uint8).reshape(height, width, 4)


@pytest.mark.parametrize('layout', ['yuv420p', 'nv12', 'yuva420p'])
@pytest.mark.parametrize('full', [False, True])
@pytest.mark.parametrize('matrix', [1, 5, 9])
def test_a_shown_colour_is_the_defined_one(matrix, full, layout):
    codes = patches()
    whole = shown(picture(codes, matrix, full, layout))
    small = shown(picture(codes, matrix, full, layout), (256, 192))
    for name, got in (('whole', whole[8::16, 8::16]), ('half size', small[4::8, 4::8])):
        gap = got[..., :3] - defined(codes, matrix, full)
        assert np.abs(gap).max() <= 1.01 and np.abs(gap.mean((0, 1))).max() < .12, name
    assert (whole[..., 3] == 255).all()


@pytest.mark.parametrize('full', [False, True])
@pytest.mark.parametrize('matrix', [1, 5, 9])
def test_the_card_works_out_the_very_same_bytes(matrix, full):
    """``nv12_to_bgra`` in cuda_effect_kernels.cu, step by step, with the integers the route hands it."""
    codes = patches()
    offset, gain, red_v, green_v, green_u, blue_u = conversion_integers(matrix, 2 if full else 1)
    y, u, v = np.moveaxis(codes.astype(np.int64), -1, 0)
    base = (y * 512 - offset) * gain + (1 << 21)
    u, v = (u - 128) << 9, (v - 128) << 9
    card = np.stack([base + u * blue_u, base + v * green_v + u * green_u, base + v * red_v], -1).clip(0, (1 << 30) - 1) >> 22
    np.testing.assert_array_equal(shown(picture(codes, matrix, full))[8::16, 8::16, :3], card)


def test_painting_a_picture_again_and_again_does_not_darken_it():
    codes = patches()[:8]                   # the greys
    now = codes.copy()
    for _ in range(4):
        bgr = shown(picture(now, 1, False))[8::16, 8::16, :3].astype(float)
        now[..., 0] = np.rint(16 + .858824 * (.0722 * bgr[..., 0] + .7152 * bgr[..., 1] + .2126 * bgr[..., 2])).astype(np.uint8)
    inside = (codes[..., 0] >= 16) & (codes[..., 0] <= 235)
    np.testing.assert_array_equal(now[..., 0][inside], codes[..., 0][inside])


def test_the_preview_cache_keeps_the_brightness_of_an_old_standard_film():
    """A BT.601 film is kept as BT.709 blocks; that step alone took 1.6 levels off."""
    from av.video.reformatter import VideoReformatter
    from types import SimpleNamespace
    from twobyteasr.playback.rolling_preview import VideoCursor
    codes = patches()
    frame = picture(codes, 5, False)
    frame.color_trc = frame.color_primaries = 1
    kept = VideoCursor._scale(SimpleNamespace(sar=1, reformatter=VideoReformatter()), frame, frame.width, frame.height)
    luma = np.frombuffer(bytes(kept.planes[0]), np.uint8).reshape(kept.height, -1)[8::16, 8:frame.width:16].astype(float)
    bgr = defined(codes, 5, False)
    want = 16 + .858824 * (.0722 * bgr[..., 0] + .7152 * bgr[..., 1] + .2126 * bgr[..., 2])
    inside = ((bgr > 0) & (bgr < 255)).all(-1)
    assert abs(float((luma - want)[inside].mean())) < .1


def test_a_cover_and_a_still_have_the_defined_colour_too():
    from twobyteasr.cover.cover_frame_picker import _picture
    from twobyteasr.playback.video_effects_engine import _rgb_display
    from types import SimpleNamespace
    codes = patches()
    frame, want = picture(codes, 1, False), defined(codes, 1, False)
    cover = np.asarray(_picture(frame))[8::16, 8::16, 2::-1]
    still = np.frombuffer(bytes(_rgb_display(frame, SimpleNamespace(sample_aspect_ratio=1), (10000, 10000))[2]), np.uint8).reshape(frame.height, frame.width, 4)[8::16, 8::16, :3]
    for got in (cover, still):
        assert np.abs((got - want).mean((0, 1))).max() < .12


@pytest.mark.parametrize('height,matrix', [(1080, 'ITU709'), (480, 'ITU601')])
def test_a_film_without_a_tag_is_read_by_its_size(height, matrix):
    import av
    frame = av.VideoFrame(640, height, 'yuv420p')
    frame.colorspace = 2
    assert exact(frame)['src_colorspace'] == matrix
    frame.colorspace = 1
    assert 'src_colorspace' not in exact(frame)


def test_only_a_graph_that_passes_through_rgb_is_changed():
    plain = '[0:v]scale=1280:720,format=yuv420p[out]'
    assert exact_graph(plain) == plain
    for step in ('format=gbrp', 'format=rgba', 'overlay=0:0:format=auto'):
        graph = f'[0:v]{step}[out]'
        assert exact_graph(graph) == EXACT_GRAPH + graph == exact_graph(exact_graph(graph))


@pytest.mark.skipif(not FFMPEG.is_file(), reason='bundled ffmpeg required')
@pytest.mark.parametrize('steps', ['format=gbrp', 'format=rgba', 'format=rgba,format=yuv420p,format=gbrp', 'format=gbrp,format=yuv420p,format=rgba,format=yuv420p,format=gbrp'])
def test_masks_and_opacity_give_the_picture_back_as_it_was(steps):
    big = patches()[:8].repeat(16, 0).repeat(16, 1)
    raw = b''.join(part.tobytes() for part in (big[..., 0], big[::2, ::2, 1], big[::2, ::2, 2]))
    size = big.shape[0] * big.shape[1]
    graph = exact_graph(f'[0:v]setparams=colorspace=bt709:range=tv,{steps},format=yuv420p[out]')
    done = subprocess.run([str(FFMPEG), '-v', 'error', '-f', 'rawvideo', '-pix_fmt', 'yuv420p', '-s', f'{big.shape[1]}x{big.shape[0]}', '-i', '-',
                           '-filter_complex', graph, '-map', '[out]', '-f', 'rawvideo', '-'], input=raw, capture_output=True, timeout=60,
                          creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    assert not done.returncode, done.stderr.decode(errors='replace')
    luma = np.frombuffer(done.stdout, np.uint8)[:size]
    inside = (big[..., 0] >= 16) & (big[..., 0] <= 235)
    np.testing.assert_array_equal(luma.reshape(big.shape[:2])[inside], big[..., 0][inside])


def test_the_picture_shown_during_an_export_is_exact_and_leaves_the_film_alone():
    """The film of a graph without RGB must not change because somebody watches it."""
    from twobyteasr.exports.export_preview import PREVIEW_SCALE, STATIC_PREVIEW_SCALE
    for scale in (PREVIEW_SCALE, STATIC_PREVIEW_SCALE):
        assert scale.endswith('flags=bicubic+accurate_rnd+full_chroma_int,format=pix_fmts=bgra')
        graph = '[0:v]null,split=2[out][shown];[shown]' + scale + '[exportpreview]'
        assert exact_graph(graph) == graph


@pytest.mark.skipif(not FFMPEG.is_file(), reason='bundled ffmpeg required')
def test_the_picture_shown_during_an_export_has_the_defined_colours():
    from twobyteasr.exports.export_preview import PREVIEW_SCALE
    codes = patches()
    big = codes.repeat(16, 0).repeat(16, 1)
    raw = b''.join(part.tobytes() for part in (big[..., 0], big[::2, ::2, 1], big[::2, ::2, 2]))
    done = subprocess.run([str(FFMPEG), '-v', 'error', '-f', 'rawvideo', '-pix_fmt', 'yuv420p', '-s', f'{big.shape[1]}x{big.shape[0]}', '-i', '-', '-filter_complex',
                           f'[0:v]setparams=colorspace=bt709:range=tv,{PREVIEW_SCALE}[seen]', '-map', '[seen]', '-c:v', 'rawvideo', '-pix_fmt', 'bgra', '-f', 'rawvideo', '-'],
                          input=raw, capture_output=True, timeout=60, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    assert not done.returncode, done.stderr.decode(errors='replace')
    seen = np.frombuffer(done.stdout, np.uint8).reshape(big.shape[0], big.shape[1], 4)[8::16, 8::16, :3]
    gap = seen - defined(codes, 1, False)
    assert np.abs(gap).max() <= 1.01 and np.abs(gap.mean((0, 1))).max() < .12
