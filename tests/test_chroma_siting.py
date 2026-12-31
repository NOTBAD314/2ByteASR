"""The card route puts a film's colour samples where swscale, so the processor route, puts them."""
import subprocess

import numpy as np
import pytest

from tests.test_card_memory_order import FFMPEG
from twobyteasr.exports import chroma_siting
from twobyteasr.exports.cuda_effect_route import conversion_integers
from twobyteasr.playback.video_decode_worker import display_bgra


def film(folder, name, *header, codec='libx264'):
    path = folder / f'{name}.mp4'
    subprocess.run([str(FFMPEG), '-v', 'error', '-f', 'lavfi', '-i', 'testsrc2=s=320x180:r=30:d=0.4', '-pix_fmt', 'yuv420p', '-c:v', codec, *header,
                    '-colorspace', 'bt709', '-color_range', 'tv', str(path)], check=True, timeout=60, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    return path


def asked(path):
    stat = path.stat()
    return chroma_siting.left_of_film(str(path), stat.st_size, stat.st_mtime_ns)


@pytest.mark.skipif(not FFMPEG.is_file(), reason='bundled ffmpeg required')
@pytest.mark.parametrize('header, left', [((), 1), (('-chroma_sample_location', 'left'), 1), (('-chroma_sample_location', 'center'), 0),
                                          (('-chroma_sample_location', 'topleft'), None)])
def test_a_film_is_read_as_swscale_reads_its_header(tmp_path, header, left):
    assert asked(film(tmp_path, 'film', *header)) == left


@pytest.mark.skipif(not FFMPEG.is_file(), reason='bundled ffmpeg required')
@pytest.mark.parametrize('place, left', [('left', 1), ('center', 0)])
def test_a_whole_real_picture_has_the_very_same_bytes(tmp_path, place, left):
    import av
    with av.open(str(film(tmp_path, place, '-chroma_sample_location', place))) as box:
        frame = next(box.decode(video=0))
    planes = [np.frombuffer(plane, np.uint8).reshape(plane.height, plane.line_size)[:, :plane.width] for plane in frame.planes]
    want = np.frombuffer(display_bgra(frame, 1., (320, 180))[2], np.uint8).reshape(180, 320, 4)[..., :3]
    drawn = {side: chroma_siting.converted(*planes, conversion_integers(1, 1), side, 180) for side in (1, 0)}
    np.testing.assert_array_equal(drawn[left], want)
    assert np.abs(drawn[1 - left].astype(int) - want).max() > 8       # what the wrong place costs at an edge


@pytest.mark.parametrize('left', [1, 0])
def test_the_kernel_is_the_arithmetic_the_answer_was_found_with(left):
    from twobyteasr.exports import cuda_effect_ptx
    from twobyteasr.exports.cuda_driver import Driver, Launch, Pointer
    try:
        driver = Driver.shared()
        kernels = driver.functions(cuda_effect_ptx.PTX, ('nv12_to_bgra',))
    except Exception as error:      # noqa: BLE001 - no card here
        pytest.skip(str(error))
    w, h = 320, 180
    rng = np.random.default_rng(left)
    luma, u, v = rng.integers(0, 256, (h, w), np.uint8), *rng.integers(0, 256, (2, h // 2, w // 2), np.uint8)
    nv12 = np.concatenate([luma, np.stack([u, v], -1).reshape(h // 2, w)]).copy()
    with driver.current():
        source, drawn = driver.alloc(nv12.nbytes), driver.alloc(w * h * 4)
        try:
            driver.upload(source, nv12)
            Launch(driver, kernels['nv12_to_bgra'], w, h, (Pointer(source), Pointer(source + w * h), w, Pointer(drawn), w, h, *conversion_integers(1, 1), left)).run()
            driver.synchronize()
            card = driver.download(drawn, np.empty((h, w, 4), np.uint8))
        finally:
            driver.free(source)
            driver.free(drawn)
    np.testing.assert_array_equal(card[..., :3], chroma_siting.converted(luma, u, v, conversion_integers(1, 1), left, h))


def test_every_lane_hands_the_films_place_to_the_kernel(monkeypatch):
    from types import SimpleNamespace
    from twobyteasr.exports import cuda_driver, cuda_effect_route as route
    monkeypatch.setattr(cuda_driver, 'Launch', lambda _driver, function, _w, _h, args, **_k: (function, args))
    kernels = {name: name for name in route.KERNELS}
    picture = SimpleNamespace(format=SimpleNamespace(name='cuda'), colorspace=1, height=180, color_range=1)
    for left in (1, 0):
        pump = SimpleNamespace(kernels=kernels, spec=dict(width=320, height=180, chroma_left=left), pitch=320, driver=None, edits=[])
        lane = SimpleNamespace(pump=pump, stream=None, bgra=0, rows=0, scratch_u=0, scratch_v=0)
        name, args = route.Lane._calls(lane, picture)['convert']
        assert name == 'nv12_to_bgra' and args[12] == left
