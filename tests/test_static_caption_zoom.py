"""Real card: independent lanes give the very pictures of the shared loop, zooms included, with many cuts, faults and a cancel.

A small film whose cuts jump back and forth, with zoomed, turned and half transparent clips and streamed captions, goes through the
product's own planner, decoder, kernels and NVENC. Every composited picture is read back from the card and compared byte for byte.
"""
from fractions import Fraction
import os
from pathlib import Path
import shutil
import subprocess
import threading

import numpy as np
import pytest

from twobyteasr.exports import static_caption_cuda as cuda, static_caption_lanes as lanes, static_caption_zoom as zoom
from twobyteasr.exports.studio_render import RenderJob, RenderSettings
from twobyteasr.system.platform_media import ffmpeg_tool

W, H, RATE = 640, 360, Fraction(60)
CUT, CUTS = 4, 120
COUNT = CUT * CUTS
FFMPEG = Path(ffmpeg_tool())
pytestmark = pytest.mark.skipif(os.name != 'nt' or not shutil.which(FFMPEG), reason='the card route is built for Windows and needs an ffmpeg')


@pytest.fixture(scope='module')
def card():
    from PySide6.QtWidgets import QApplication
    from twobyteasr.exports.cuda_driver import Driver
    app = QApplication.instance() or QApplication([])
    try:
        return app, Driver.shared()
    except Exception as error:      # noqa: BLE001 - no NVIDIA driver here
        pytest.skip(f'no CUDA driver: {error}')


@pytest.fixture(scope='module', params=['left', 'center', 'open'])
def film(request, card, tmp_path_factory):
    """The colour samples of H.264 lie on the even column unless the header says otherwise; swscale follows the header.
    With open groups the last pictures before a keyframe cannot be decoded from it: a cut that starts there needs the group before."""
    path = tmp_path_factory.mktemp('film') / f'{request.param}.mp4'
    tags = 'colorprim=bt709:transfer=bt709:colormatrix=bt709' + {'center': ':chromaloc=1', 'open': ':open-gop=1:keyint=30:min-keyint=30:scenecut=0:bframes=3:b-adapt=0'}.get(request.param, '')
    subprocess.run([str(FFMPEG), '-v', 'error', '-f', 'lavfi', '-i', f"testsrc2=s={W}x{H}:r=60:d=12,hue=h='7*n'", '-an', '-c:v', 'libx264', '-preset', 'veryfast',
                    '-g', '90', '-colorspace', 'bt709', '-color_primaries', 'bt709', '-color_trc', 'bt709', '-color_range', 'tv', '-x264-params', tags,
                    '-pix_fmt', 'yuv420p', str(path)], check=True, timeout=120)
    from twobyteasr.exports.export_media import probe_media
    return request.param, probe_media(FFMPEG, str(path))


def transform(number):
    if number % 6 == 2:
        return dict(scale_x=3.01, scale_y=3.01, position_x=.31, position_y=.62)
    if number % 6 == 4:
        return dict(rotation=11., scale_x=1.2, scale_y=1.2)
    if number % 24 == 9:
        return dict(opacity=.6)         # stays with Qt
    return {}


def spec_for(media, folder):
    from PIL import Image
    from twobyteasr.exports.static_caption_raster import _indexed_windows
    from twobyteasr.exports.static_caption_stream import PictureFiles
    path = str(Path(media.path).resolve())
    clips = []
    for number in range(CUTS):
        source = round(((number * 373) % 660) * 1000 / 60)
        at = Fraction(number * CUT * 1000, 60)
        clips.append(dict(id=f'c{number}', track_id='V1', asset_id='source', timeline_in_ms=at, timeline_out_ms=at + Fraction(CUT * 1000, 60),
                          source_in_ms=source, source_out_ms=source + Fraction(CUT * 1000, 60), playback_rate=1, transform=transform(number)))
    plan = dict(start=0, frame_count=COUNT, fps=60., assets={'source': dict(canonical_source=path)}, indexes={path: media}, clips=clips,
                frame_clock=dict(frame_range=[0, COUNT], duration_seconds=COUNT / 60, requested_start_seconds=0, requested_duration_seconds=COUNT / 60))
    cuts = _indexed_windows(plan, dict(video_tracks=[dict(id='V1', clips=clips)]), (W, H), RATE)
    spans = []
    for number, first in enumerate(range(3, COUNT - 9, 17)):
        picture = folder / f'{number}.png'
        noise = np.random.default_rng(number).integers(0, 256, (60, 400, 4), dtype=np.uint8)
        Image.fromarray(noise, 'RGBA').save(picture)
        spans.append((first, first + 13, picture))
    sparse = dict(spans=spans, scenes=len(spans), bounds=(120, 270, 520, 330), sparse=True, stream=PictureFiles((120, 270, 520, 330)))
    return dict(width=W, height=H, rate=RATE, count=COUNT, start=Fraction(0), path=path, source_windows=cuts, masks=[], color_signature=(1, 1, 1, 1),
                workers=4, kernels=('static_rgba', 'static_uv'), sparse=sparse)


def export(media, folder, monkeypatch, *, shared=False, count=4, cancelled=None, **change):
    """(composited pictures, counters, job, frames in the files)"""
    from twobyteasr.exports import cuda_effect_route
    seen, lock = {}, threading.Lock()
    settings = RenderSettings(width=W, height=H, fps=60., encoder='h264_nvenc', preset='p4', quality_mode='cq', quality=20, profile='high', audio_codec='none')
    job = RenderJob(media.path, '', str(folder / 'out.mp4'), settings, duration_seconds=COUNT / 60)
    spec = dict(spec_for(media, folder), shared_loop=shared, **change)
    files = [folder / f'part-{shared}-{i}.mp4' for i in range(count)]

    def watched(pump):
        def run(*args, dump, **more):
            def look(index, lane, pointer):
                pixels = np.empty((H * 3 // 2, lane.pump.pitch), np.uint8)
                lane.pump.driver.download(pointer, pixels)
                with lock:
                    seen[index] = pixels[:, :W].tobytes()
            return pump(*args, dump=look, **more)
        return run
    with monkeypatch.context() as patch:
        patch.setattr(cuda, 'pump_frames', watched(cuda_effect_route.pump_frames))
        patch.setattr(lanes, 'pump_frames', watched(lanes.pump_frames))
        stats = cuda.encode(job, spec, files, cancelled, None)
    import av
    written = 0
    for file in files:
        with av.open(str(file)) as box:
            written += sum(1 for packet in box.demux(video=0) if packet.size)
    return seen, stats, job, written


@pytest.fixture
def quiet():
    """No thread of an export may outlive it."""
    before = {thread.ident for thread in threading.enumerate()}
    yield
    left = [thread.name for thread in threading.enumerate() if thread.ident not in before and 'lane' in thread.name.lower()]
    assert not left


def test_independent_lanes_draw_what_the_shared_loop_and_qt_draw(film, quiet, tmp_path, monkeypatch):
    kind, media = film
    monkeypatch.setenv(zoom.SWITCH, '0')
    old, before, _, written = export(media, tmp_path, monkeypatch, shared=True)
    assert len(old) == written == COUNT and before.get('independent') is None
    monkeypatch.delenv(zoom.SWITCH)
    new, after, job, written = export(media, tmp_path, monkeypatch)
    assert len(new) == written == COUNT and after['independent'] == 1
    assert [index for index in range(COUNT) if new[index] != old[index]] == []
    # Zooms and turns were drawn by the card, whichever way the source keeps its colour samples; only the faded clips by Qt.
    assert after['card_transform_frames'] == sum(CUT for n in range(CUTS) if n % 6 in (2, 4))
    assert 'qt_intervals' not in job.completion_metadata.get('caption_route', {})
    assert after['decoder_opens'] <= 8                  # two sessions a lane for 120 cuts
    assert job.completion_metadata['export_bottleneck']['lanes'] == 4


def test_a_context_each_and_one_for_all_give_the_same_files(film, quiet, tmp_path, monkeypatch):
    from twobyteasr.exports.cuda_driver import Driver
    kind, media = film
    own, after, _, _ = export(media, tmp_path, monkeypatch)
    files = [(tmp_path / f'part-False-{i}.mp4').read_bytes() for i in range(4)]
    one, before, _, _ = export(media, tmp_path, monkeypatch, own_contexts=False)
    assert (after['contexts'], before['contexts']) == (4, 1)
    assert [index for index in range(COUNT) if own[index] != one[index]] == []
    assert files == [(tmp_path / f'part-False-{i}.mp4').read_bytes() for i in range(4)]
    assert not Driver._late                             # nothing of FFmpeg was left in a context


def test_a_picture_let_go_after_its_context_was_closed_does_no_harm(film, card):
    """Without the count FFmpeg frees it in a context that is gone, and the program ends there."""
    import av
    from av.codec.hwaccel import HWAccel
    from twobyteasr.exports.cuda_driver import Driver
    driver = Driver.own()
    with driver.current():
        box = av.open(film[1].path, hwaccel=HWAccel('cuda', allow_software_fallback=False, is_hw_owned=True, options=dict(primary_ctx='0', current_ctx='1')))
        driver.watch(box.streams.video[0].codec_context)
        picture = next(box.decode(video=0))
        box.close()
        assert driver.close() is False and Driver._late.pop() is driver             # a thread is still inside
    assert driver.close() is False and Driver._late == [driver] and driver.context
    del picture, box
    Driver.own().close()
    assert not Driver._late and not driver.context


def test_a_pose_that_is_not_what_qt_draws_goes_back_to_qt_and_nothing_else_does(film, quiet, tmp_path, monkeypatch):
    kind, media = film
    good, _, _, _ = export(media, tmp_path, monkeypatch)
    from twobyteasr.exports import static_caption_raster
    drawn = static_caption_raster.painted

    def differs(size, clip, pixels):
        result = drawn(size, clip, pixels)
        return b'\x00' * len(result) if (clip.get('transform') or {}).get('rotation') else result
    monkeypatch.setattr(static_caption_raster, 'painted', differs)
    new, stats, job, written = export(media, tmp_path, monkeypatch)
    assert written == COUNT and [index for index in range(COUNT) if new[index] != good[index]] == []
    assert stats['card_transform_frames'] == sum(CUT for n in range(CUTS) if n % 6 == 2)
    assert len(job.completion_metadata['caption_route']['qt_intervals']) >= sum(n % 6 == 4 for n in range(CUTS))


def test_a_cancel_and_a_fault_leave_nothing_running_and_the_next_export_works(film, quiet, tmp_path, monkeypatch):
    kind, media = film
    asked = iter(range(10**6))
    with pytest.raises(InterruptedError):
        export(media, tmp_path, monkeypatch, cancelled=lambda: next(asked) > 400)
    submit = lanes.IndependentLane.submit_next

    def breaks(self):
        if self.first and self.next == self.first + 30:
            raise RuntimeError('CUDA_ERROR_UNKNOWN: unknown error')
        submit(self)
    with monkeypatch.context() as patch:
        patch.setattr(lanes.IndependentLane, 'submit_next', breaks)
        with pytest.raises(RuntimeError, match='unknown error'):
            export(media, tmp_path, monkeypatch)
    from twobyteasr.exports.cuda_driver import Driver
    assert not Driver._late
    _, stats, _, written = export(media, tmp_path, monkeypatch, count=3)
    assert written == COUNT and stats['lanes'] == 3


def test_a_plain_picture_does_not_decide_where_the_colour_samples_lie(card, monkeypatch):
    """Both conversions of a flat picture agree. The proof waits for one that tells them apart and opens no decoder meanwhile."""
    from types import SimpleNamespace
    from twobyteasr.exports import export_media, video_export
    pictures = [('flat', 'flat', 'flat'), ('flat', 'flat', None), ('L', 'C', 'L')]
    opened = []

    class Decoder:
        def __init__(self, *_args, **_named):
            opened.append(shown['row'])

        def read(self, *_args, **_named):
            return (4, 2, row_bytes(pictures[shown['row']][2])), None

        def close(self):
            pass
    shown = dict(row=0, left=1)

    def row_bytes(name):
        return {'flat': b'\x01', 'L': b'\x02', 'C': b'\x03'}[name] * 8
    monkeypatch.setattr(export_media, 'SequentialExportDecoder', Decoder)
    monkeypatch.setattr(video_export, '_painted_fit', lambda *_: (None, None))
    compared = []

    def download(pointer, array):
        if pointer == 77:           # the colour samples: only the last picture has a change along the row
            array[:] = [[128, 128, 128, 128] if shown['row'] < 2 else [90, 128, 160, 128]]
            return array
        compared.append(shown['row'])
        return np.frombuffer(row_bytes(pictures[shown['row']][0 if shown['left'] else 1]), np.uint8)
    driver = SimpleNamespace(fence=lambda _: None, synchronize=lambda _: None, download=download)
    convert = SimpleNamespace(set=lambda _index, value: shown.update(left=value), run=lambda: None)
    plane = SimpleNamespace(buffer_ptr=77, line_size=4)
    layer = SimpleNamespace(size=(4, 2), frame=SimpleNamespace(planes=[plane, plane]), convert=convert, picture=0, lane=SimpleNamespace(stream=0, halted=None),
                            cut=SimpleNamespace(path='a.mp4', clip={}, media=None, source=lambda index: index))
    proof = zoom.Proof(SimpleNamespace(driver=driver))
    found = []
    for row in range(3):
        shown['row'] = row
        found.append(proof.siting(layer, row))
    assert found == [None, None, 1] and opened == [0, 2] and compared == [0, 0, 2, 2]     # the second plain one costs one small copy
    shown['row'] = 0
    assert proof.siting(layer, 9) == 1 and opened == [0, 2]         # known from now on
