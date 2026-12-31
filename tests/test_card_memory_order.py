"""Nothing the card draws may still be on its way to it.

The product's CUDA effect route draws a small film in which everything changes quickly: a new caption every three frames, masks,
foreground guards, moving and flickering shapes. One run waits for every transfer. In the other, each transfer is held back a few
milliseconds on the card and only the product's own waits apply. Every frame must come out the same, the first ones included.
"""
import ctypes as C
import os
import subprocess
from fractions import Fraction
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from twobyteasr.exports import cuda_effect_route as route
from twobyteasr.exports.studio_render import RenderJob, RenderSettings

W, H, COUNT = 640, 360, 36
FFMPEG = Path(__file__).resolve().parents[1] / 'tools/ffmpeg/bin/ffmpeg.exe'
pytestmark = pytest.mark.skipif(os.name != 'nt' or not FFMPEG.is_file(), reason='the card route is built for Windows and needs the bundled ffmpeg')
ASS = ('[Script Info]\nScriptType: v4.00+\nPlayResX: 640\nPlayResY: 360\n\n[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, '
       'SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, '
       'Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n'
       'Style: A,Arial,40,&H00FFFFFF,&H00FFFFFF,&H00281414,&H80000000,-1,0,0,0,100,100,0,0,1,4,2,2,20,20,20,1\n\n'
       '[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n')


@pytest.fixture(scope='module')
def qt():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


@pytest.fixture(scope='module')
def driver():
    try:
        from twobyteasr.exports.cuda_driver import Driver
        return Driver.shared()
    except Exception as error:      # noqa: BLE001 - no NVIDIA driver here
        pytest.skip(f'no CUDA driver: {error}')


@pytest.fixture(scope='module')
def film(tmp_path_factory, driver):
    path = tmp_path_factory.mktemp('film') / 'moving.mp4'
    colour = ['-colorspace', 'bt709', '-color_primaries', 'bt709', '-color_trc', 'bt709', '-color_range', 'tv']
    subprocess.run([str(FFMPEG), '-v', 'error', '-f', 'lavfi', '-i', f"testsrc2=s={W}x{H}:r=30:d=2,hue=h='17*n'", '-an', '-c:v', 'libx264', '-preset',
                    'veryfast', *colour, '-x264-params', 'colorprim=bt709:transfer=bt709:colormatrix=bt709', '-pix_fmt', 'yuv420p', str(path)], check=True, timeout=60)
    return path


class Mask:
    """What the route reads of a mask: one still alpha and the frames it applies to."""
    def __init__(self, use, box, on):
        self.use, self.box, self.on, self.replacement_color, self.keys = use, box, on, '#20c060', [SimpleNamespace(ms=0)]
        x, y, r, b = box
        yy, xx = np.mgrid[y:b, x:r]
        self.part = ((xx * 3 + yy * 5) % 256).astype(np.uint8)

    def active_at(self, ms):
        return self.on(round(float(ms) * 30 / 1000))

    def region_alpha(self, _ms, _size):
        return self.box, self.part, 0

    def alpha(self, _ms, size):
        full = np.zeros(size[::-1], np.uint8)
        x, y, r, b = self.box
        full[y:b, x:r] = self.part
        return full


def project(kind, film, folder):
    from twobyteasr.projects.studio_project import normalize_clip_effects
    from twobyteasr.timeline.content_shapes import new_layer
    clip = dict(id='film', asset_id='film', source_in_ms=0, timeline_in_ms=0, source_out_ms=1200, timeline_out_ms=1200, playback_rate=1., enabled=True,
                transform={}, effects=normalize_clip_effects({}))
    tracks, pool = [dict(id='V1', z_index=0, clips=[clip])], [dict(asset_id='film', canonical_source=str(film))]
    if kind == 'masks':
        clip['effects']['video_keyframes'] = dict(rotation=[[0, 0, 'linear'], [1200, 5, 'linear']])
    else:
        pool.append(dict(asset_id='drawn', canonical_source='', video_metadata=dict(width=W, height=H, has_video=True, generator=dict(kind='shape'))))

        def shape(name, outline, start, end, keys=None, **transform):
            effects = dict(contentLayer=new_layer(W, H, outline), **({'video_keyframes': keys} if keys else {}))
            tracks.append(dict(id=f'V{len(tracks) + 1}', z_index=len(tracks), clips=[dict(clip, id=name, asset_id='drawn', timeline_in_ms=start, timeline_out_ms=end,
                          source_out_ms=end - start, transform=transform, effects=normalize_clip_effects(effects))]))
        shape('still', 'ellipse', 0, 1200, opacity=.6)
        shape('travels', 'ellipse', 0, 1200, dict(position_x=[[0, .3, 'linear'], [1200, .7, 'linear']]))
        shape('turns', 'rect', 0, 1200, dict(rotation=[[0, 0, 'linear'], [1200, 90, 'linear']]))      # drawn and sent again for every frame
        shape('flickers', 'rect', 300, 400, opacity=.5)
    graph = dict(width=W, height=H, fps=30, audio_mix=[], video_tracks=tracks, media_pool=pool)
    ass = folder / 'captions.ass'
    ass.write_text(ASS + ''.join(f'Dialogue: 0,0:00:0{n * .1:.2f},0:00:0{n * .1 + .09:.2f},A,,0,0,0,,caption {n} {"#" * (n % 5)}\n' for n in range(COUNT // 3)), encoding='utf-8')
    job = RenderJob(str(film), str(ass), str(folder / 'out.mp4'), RenderSettings(encoder='h264_nvenc', fps=30, audio_codec='aac'),
                    video_graph=graph, start_seconds=0, duration_seconds=COUNT / 30)
    spec = route.eligible(job, graph, str(FFMPEG))
    captions = route.plan_captions(FFMPEG, job, spec, folder, None)
    if kind == 'masks':
        spec['masks'] = [Mask('grade', (30, 30, 300, 200), lambda n: n % 2 == 0), Mask('replace', (330, 60, 500, 230), lambda n: n % 3 == 0),
                         *(Mask('foreground', (100 * k, 230, 100 * k + 170, 354), lambda n, k=k: n // 4 % (k + 2) == 0) for k in range(4))]
    return spec, job, captions


@pytest.mark.parametrize('kind', ['masks', 'shapes'])
def test_no_frame_shows_what_the_memory_held_before(kind, qt, driver, film, tmp_path, monkeypatch):
    if kind == 'shapes':
        from twobyteasr.playback import content_layer
        if not content_layer.available():
            pytest.skip('the engine that draws shapes has not been built')
    spec, job, captions = project(kind, film, tmp_path)
    sleep = C.cast(C.WinDLL('kernel32').Sleep, C.c_void_p)      # runs on the driver's own thread
    send, take = type(driver).upload, type(driver).alloc

    def dirty(self, size):      # or the memory may still hold the right picture from the other run
        pointer = take(self, size)
        self.check(self.cu.cuMemsetD8_v2(C.c_uint64(pointer), C.c_ubyte(0xA5), C.c_size_t(size)), 'cuMemsetD8')
        self.synchronize()
        return pointer
    monkeypatch.setattr(type(driver), 'alloc', dirty)

    def held(self, pointer, data):
        self.check(self.cu.cuLaunchHostFunc(None, sleep, C.c_void_p(4)), 'cuLaunchHostFunc')
        send(self, pointer, data)

    def careful(self, pointer, data):
        send(self, pointer, data)
        self.synchronize()

    def drawn(upload):
        kept = {}

        def look(index, lane, pointer):     # on the lane's own stream: the default stream would wait for the transfer and hide the fault
            pixels = np.empty((H * 3 // 2, lane.pump.pitch), np.uint8)
            driver.check(driver.cu.cuMemcpyDtoHAsync_v2(pixels.ctypes.data_as(C.c_void_p), C.c_uint64(pointer), C.c_size_t(pixels.nbytes), lane.stream), 'copy')
            driver.synchronize(lane.stream)
            kept[index] = pixels[:, :W].copy()
        monkeypatch.setattr(type(driver), 'upload', upload)
        with open(tmp_path / 'frames.nut', 'wb') as sink:
            route.pump_frames(spec, job, captions, sink, tmp_path, lanes=2, dump=look)
        return kept
    right, seen = drawn(careful), drawn(held)
    assert len(right) == len(seen) == COUNT
    assert [n for n in range(COUNT) if (right[n] != seen[n]).any()] == []
    assert len({frame.tobytes() for frame in right.values()}) == COUNT      # otherwise an old picture could pass for the right one
