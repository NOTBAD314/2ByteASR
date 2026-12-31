"""The NVIDIA (CUDA) effect export route: it draws what QPainter draws, it takes only the projects it
can draw, its FFmpeg step copies the video and mixes the audio, and every doubt lands on the CPU route."""
import hashlib
import os
import random
from dataclasses import replace
from fractions import Fraction
from pathlib import Path

import numpy as np
import pytest

from twobyteasr.exports import cuda_effect_route as route
from twobyteasr.exports.studio_render import RenderJob, RenderSettings

W, H = 320, 180


@pytest.fixture(scope='module')
def qt():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def painted_rows(local, matrix, width, height, picture_w, picture_h):
    """[left, right) of the pixels QPainter covers per row, the way effect_frames.paint draws a frame."""
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QImage, QPainter
    picture = QImage(picture_w, picture_h, QImage.Format_RGB32)
    picture.fill(Qt.white)
    canvas = QImage(width, height, QImage.Format_ARGB32_Premultiplied)
    canvas.fill(Qt.black)
    painter = QPainter(canvas)
    painter.setRenderHint(QPainter.SmoothPixmapTransform)
    painter.setTransform(matrix)
    painter.drawImage(local, picture)
    painter.end()
    covered = np.frombuffer(canvas.constBits(), np.uint8).reshape(height, width, 4)[..., 1] > 0
    any_row = covered.any(1)
    return (np.where(any_row, covered.argmax(1), 0), np.where(any_row, width - covered[:, ::-1].argmax(1), 0))


def poses(seed, count=24):
    """Every drawImage path: rotation with uniform scale, with uneven scale, scale only, mirrored,
    stretched pictures, tiny and right-angle rotations, translation only; partly off the frame."""
    from PySide6.QtCore import QRectF
    from PySide6.QtGui import QTransform
    rng = random.Random(seed)
    out = []
    for family in range(8):
        for _ in range(count):
            m, local = QTransform(), QRectF(0, 0, W, H)
            if family in (0, 1, 5, 6):
                m.translate(rng.uniform(-40, W + 40), rng.uniform(-40, H + 40))
                m.rotate({0: rng.uniform(-180, 180), 1: rng.uniform(-180, 180), 5: rng.uniform(-1, 1),
                          6: rng.choice((90, -90, 180, 270))}[family])
                scale = rng.uniform(.2, 2.5)
                m.scale(scale, rng.uniform(.2, 2) if family == 1 else scale)
                m.translate(-W / 2, -H / 2)
            elif family in (2, 3):
                m.translate(rng.uniform(-20, W), rng.uniform(-20, H))
                sign = (rng.choice((-1, 1)), rng.choice((-1, 1))) if family == 3 else (1, 1)
                m.scale(sign[0] * rng.uniform(.1, 2.5), sign[1] * rng.uniform(.1, 2.5))
            elif family == 4:
                m.translate(rng.uniform(-10, 60), rng.uniform(-10, 40))
                local = QRectF(rng.uniform(-5, 5), rng.uniform(-5, 5), W * rng.uniform(.3, 1.2), H * rng.uniform(.3, 1.2))
            else:
                m.translate(rng.uniform(-60, 60), rng.uniform(-60, 60))
            out.append((local, m))
    return out


def test_every_pose_covers_the_pixels_qpainter_covers(qt):
    modes = set()
    for local, matrix in poses(5):
        rows, _, _ = route.qt_rows(local, matrix, W, H, W, H)
        left, right = painted_rows(local, matrix, W, H, W, H)
        assert np.array_equal(rows[:, 0], left) and np.array_equal(rows[:, 1], right), (local, matrix)
        modes.add(route.placement(local, matrix, W, H, W, H)[0].mode)
    assert modes == {0, 1, 3}       # scan converter, blit, rasterizeLine / rectangle segments


def test_the_sampling_matrix_is_qts_inverse_with_its_rounding_offset(qt):
    from PySide6.QtCore import QRectF
    from PySide6.QtGui import QTransform
    matrix = QTransform()
    matrix.translate(100.25, 40.5)
    matrix.rotate(12)
    setup, fdx, fdy = route.placement(QRectF(0, 0, W, H), matrix, W, H, W, H)
    # QSpanData::setupMatrix: (translate(1/65536, 1/65536) * matrix).inverted()
    expected, _ = (QTransform.fromTranslate(1 / 65536, 1 / 65536) * matrix).inverted()
    assert tuple(setup.m) == (expected.m11(), expected.m12(), expected.m21(), expected.m22(), expected.dx(), expected.dy())
    assert (fdx, fdy) == (int(expected.m11() * 65536), int(expected.m12() * 65536))


def test_poses_qt_samples_in_floating_point_stay_on_the_cpu_route(qt):
    from PySide6.QtCore import QRectF
    from PySide6.QtGui import QTransform
    matrix = QTransform()
    matrix.translate(3000, 0)
    matrix.scale(.2, .2)        # the inverse moves by -15000: Qt leaves its 16.16 fetch
    with pytest.raises(route.Unsupported) as error:
        route.placement(QRectF(0, 0, W, H), matrix, W, H, W, H)
    assert error.value.code == 'geometry'


def _driver():
    try:
        from twobyteasr.exports.cuda_driver import Driver
        driver = Driver.shared()
        driver.push()
        return driver
    except Exception as error:      # noqa: BLE001 - no NVIDIA driver here
        pytest.skip(f'no CUDA driver: {error}')


def test_the_spans_kernel_writes_what_qt_rows_computes(qt):
    driver = _driver()
    from twobyteasr.exports.cuda_driver import Pointer
    from twobyteasr.exports.cuda_effect_ptx import PTX
    try:
        kernel = driver.functions(PTX, ['spans'])['spans']
        device = driver.alloc(H * 6 * 4)
        for local, matrix in poses(6, count=12):
            expected, fdx, fdy = route.qt_rows(local, matrix, W, H, W, H)
            setup, _, _ = route.placement(local, matrix, W, H, W, H)
            driver.launch(kernel, H, 1, Pointer(device), W, H, setup, block=(128, 1))
            driver.synchronize()
            assert np.array_equal(driver.download(device, np.zeros((H, 6), np.int32)), expected)
    finally:
        driver.pop()


def test_the_ptx_was_built_from_the_kernel_source():
    from twobyteasr.exports import cuda_effect_ptx
    source = (Path(route.__file__).with_name('cuda_effect_kernels.cu')).read_bytes().replace(b'\r\n', b'\n')
    assert cuda_effect_ptx.SOURCE_SHA256 == hashlib.sha256(source).hexdigest(), \
        'run python -X utf8 scripts/build_cuda_effect_ptx.py'
    assert all(f'.entry {name}(' in cuda_effect_ptx.PTX for name in route.KERNELS)


def test_the_kernel_struct_matches_placement():
    source = Path(route.__file__).with_name('cuda_effect_kernels.cu').read_text(encoding='utf-8')
    assert 'long long seg[4][6];' in source and 'double m[6];' in source
    assert 'int count, mode, ox, oy, pw, ph;' in source
    assert [name for name, _ in route.Placement._fields_] == ['seg', 'm', 'count', 'mode', 'ox', 'oy', 'pw', 'ph']


# ------------------------------------------------------------------ eligibility
def _project(tmp_path, monkeypatch, *, clip=None, settings=None, shape=None, left=1, **graph_change):
    from twobyteasr.exports import chroma_siting, native_frame_windows
    source = tmp_path / 'clip.mp4'
    source.write_bytes(b'not decoded: _stream_shape is replaced')
    signature = (1, 1, 1, 1)
    fake = shape or (1920, 1080, Fraction(30), 1, Fraction(60), True, signature)
    monkeypatch.setattr(native_frame_windows, '_stream_shape', lambda *a: fake)
    monkeypatch.setattr(chroma_siting, 'left_of_film', lambda *a: left)
    monkeypatch.setattr(route, '_failed', {})
    monkeypatch.setattr(route, '_fixed_disk', lambda path: True)   # tests run from a network share too
    keys = {'rotation': [[0, 0, 'linear'], [9000, 20, 'linear']]}
    row = dict(id='clip', asset_id='asset', source_in_ms=0, timeline_in_ms=0, source_out_ms=30000,
               timeline_out_ms=30000, playback_rate=1., enabled=True, transform={},
               effects=dict(video_keyframes=keys, object_masks=[]))
    row.update(clip or {})
    graph = dict(width=1920, height=1080, fps=60, audio_mix=[], video_tracks=[dict(id='V1', clips=[row])],
                 media_pool=[dict(asset_id='asset', canonical_source=str(source))])
    graph.update(graph_change)
    job = RenderJob(str(source), '', str(tmp_path / 'out.mp4'),
                    RenderSettings(**dict(dict(encoder='h264_nvenc', fps=60, audio_codec='aac'), **(settings or {}))),
                    video_graph=graph, start_seconds=0, duration_seconds=10)
    return job, graph


def test_a_keyframed_nvenc_export_is_taken(tmp_path, monkeypatch):
    job, graph = _project(tmp_path, monkeypatch)
    spec = route.eligible(job, graph, 'ffmpeg.exe')
    assert (spec['width'], spec['height'], spec['rate'], spec['count']) == (1920, 1080, Fraction(60), 600)


@pytest.mark.parametrize('change, code', [
    (dict(settings=dict(encoder='libx264')), 'settings'),
    (dict(settings=dict(container='mkv')), 'settings'),
    (dict(clip=dict(effects=dict(video_keyframes={}, object_masks=[], mosaic={'enabled': True}))), 'effects'),
    (dict(clip=dict(transform=dict(opacity=.5))), 'effects'),
    (dict(clip=dict(playback_rate=2.)), 'effects'),
    (dict(clip=dict(effects=dict(video_keyframes={}, object_masks=[]))), 'effects'),    # nothing to draw
    (dict(shape=(1920, 1080, Fraction(30), 1, Fraction(60), True, (2, 1, 1, 1))), 'colour'),   # full range
    (dict(left=None), 'chroma'),        # colour samples where the kernel has no place for them
    (dict(shape=(1280, 720, Fraction(30), 1, Fraction(60), True, (1, 1, 1, 1))), 'source'),
    (dict(shape=(1920, 1080, Fraction(30), 1, Fraction(60), False, (1, 1, 1, 1))), 'source'),  # irregular clock
    (dict(chapter_bar={'enabled': True}), 'project'),
])
def test_projects_the_route_does_not_draw_stay_on_the_cpu_route(tmp_path, monkeypatch, change, code):
    job, graph = _project(tmp_path, monkeypatch, **change)
    with pytest.raises(route.Unsupported) as error:
        route.eligible(job, graph, 'ffmpeg.exe')
    assert error.value.code == code


def test_a_moving_mask_stays_on_the_cpu_route(tmp_path, monkeypatch):
    from twobyteasr.timeline.object_masks import ObjectMask, Shape
    mask = replace(ObjectMask.new(0, Shape.box('ellipse', (.1, .1, .4, .4)), 10000), use='grade')
    moved = ObjectMask.new(5000, Shape.box('ellipse', (.2, .1, .5, .4)), 10000)
    still = dict(video_keyframes={}, object_masks=[mask.to_dict()])
    job, graph = _project(tmp_path, monkeypatch, clip=dict(effects=still))
    assert [m.id for m in route.eligible(job, graph, 'ffmpeg.exe')['masks']] == [mask.id]
    moving = dict(video_keyframes={}, object_masks=[mask.with_keys(moved.keys).to_dict()])
    job, graph = _project(tmp_path, monkeypatch, clip=dict(effects=moving))
    with pytest.raises(route.Unsupported) as error:
        route.eligible(job, graph, 'ffmpeg.exe')
    assert error.value.code == 'mask'


def test_the_switch_and_a_recent_failure_turn_the_route_off(tmp_path, monkeypatch):
    job, graph = _project(tmp_path, monkeypatch)
    with pytest.raises(route.Unsupported, match='off'):
        route.eligible(replace(job, export_context=dict(cuda_effects=False)), graph, 'ffmpeg.exe')
    monkeypatch.setenv(route.SWITCH, '0')
    with pytest.raises(route.Unsupported, match='off'):
        route.eligible(job, graph, 'ffmpeg.exe')
    monkeypatch.delenv(route.SWITCH)
    route.remember_failure('ffmpeg.exe')
    assert route.eligible(job, graph, 'ffmpeg.exe')         # one failure may be chance
    route.remember_failure('ffmpeg.exe')
    with pytest.raises(route.Unsupported, match='recent_failure'):
        route.eligible(job, graph, 'ffmpeg.exe')


# ------------------------------------------------------------------ export integration
def test_the_final_ffmpeg_copies_the_video_and_mixes_the_audio(tmp_path, monkeypatch):
    from twobyteasr.exports import audio_export
    job, graph = _project(tmp_path, monkeypatch)
    monkeypatch.setattr(audio_export, 'compile_audio_mix',
                        lambda ffmpeg, job, mix, input_offset: (['-i', 'voice.wav'], [f'[{input_offset}:a]anull[a]'], '[a]'))
    command = route.render_command('ffmpeg.exe', job)
    assert command[command.index('-f') + 1:command.index('-f') + 4] == ['nut', '-i', 'pipe:0']
    assert command[command.index('-filter_complex') + 1] == '[1:a]anull[a]'
    assert ['-map', '0:v:0', '-map', '[a]'] == command[command.index('-map'):command.index('-map') + 4]
    assert command[command.index('-c:v') + 1] == 'copy'
    assert command[command.index('-c:a') + 1] == 'aac' and '+faststart' in command
    assert command[-1] == str((tmp_path / 'out.mp4').resolve())


def test_audio_codec_arguments_encode_a_mixed_track():
    from twobyteasr.exports.studio_render import audio_codec_arguments
    assert audio_codec_arguments(RenderSettings(audio_codec='copy'), mixed=True)[:2] == ['-c:a', 'aac']
    assert audio_codec_arguments(RenderSettings(audio_codec='copy'), mixed=False) == ['-c:a', 'copy']
    assert audio_codec_arguments(RenderSettings(audio_codec='none'), mixed=True) == ['-an']
    assert audio_codec_arguments(RenderSettings(audio_codec='copy', container='webm'), mixed=True)[:2] == ['-c:a', 'libopus']


def test_the_cpu_route_tags_its_frames_like_the_source():
    from twobyteasr.exports.native_frame_windows import painter_yuv
    job = RenderJob('a.mp4', '', 'b.mp4', RenderSettings(), export_context=dict(_roughcut_color=(1, 1, 1, 1)))
    assert painter_yuv(job) == 'scale=out_color_matrix=bt709:out_range=tv,setparams=color_primaries=1:color_trc=1,'
    job.export_context['_roughcut_color'] = (1, 6, 2, 2)
    assert painter_yuv(job) == 'scale=out_color_matrix=bt601:out_range=tv,'
    job.export_context.pop('_roughcut_color')
    assert painter_yuv(job) == ''


def test_the_export_page_names_the_cuda_route():
    assert route.route_text(None) is None
    assert route.route_text(dict(route='cpu')) is None
    assert route.route_text(dict(route='cuda')) == '画面效果：在显卡上合成（CUDA）'


def _attempt(tmp_path, monkeypatch, failure):
    from contextlib import contextmanager
    from twobyteasr.exports import export_run_log
    notes = []
    monkeypatch.setattr(export_run_log, 'note_export', lambda event, payload: notes.append((event, payload)))
    job, graph = _project(tmp_path, monkeypatch)

    @contextmanager
    def prepared(ffmpeg, job, graph, spec, folder, cancelled=None, progress=None):
        errors = [failure]
        yield replace(job, export_context=dict(job.export_context, cuda_effects_stream=dict(errors=errors)))
    monkeypatch.setattr(route, 'prepared', prepared)
    from twobyteasr.exports import studio_render

    def fails(*a, **k):
        raise RuntimeError('FFmpeg completed without a playable output file')
    monkeypatch.setattr(studio_render, '_run_render_attempt', fails)
    return route.attempt('ffmpeg.exe', job, graph), job, notes


def test_a_failed_cuda_export_returns_none_for_the_cpu_route_and_a_second_one_rests_ten_minutes(tmp_path, monkeypatch):
    result, job, notes = _attempt(tmp_path, monkeypatch, RuntimeError('NVENC device lost'))
    assert result is None and 'effects_route' not in job.completion_metadata
    assert notes[-1][0] == 'cuda_effects_fallback'
    assert route.eligible(job, job.video_graph, 'ffmpeg.exe')
    assert route.attempt('ffmpeg.exe', job, job.video_graph) is None
    with pytest.raises(route.Unsupported, match='recent_failure'):
        route.eligible(job, job.video_graph, 'ffmpeg.exe')


@pytest.mark.parametrize('shared', [False, True])
def test_a_cancelled_export_leaves_no_lane_for_a_later_collection(tmp_path, monkeypatch, shared):
    import gc
    import weakref
    from twobyteasr.exports import effect_lanes, video_export
    job, graph = _project(tmp_path, monkeypatch)
    spec = route.eligible(job, graph, 'ffmpeg.exe')
    lanes = []

    class Lane:
        pass

    def pump(*_args, **_named):
        lane = Lane()
        lanes.append(weakref.ref(lane))
        raise InterruptedError('render cancelled')
    spec.update(lanes=1, shared_loop=shared)
    monkeypatch.setattr(route if shared else effect_lanes, 'pump_frames', pump)
    monkeypatch.setattr(route, 'warm_up', lambda spec: None)
    monkeypatch.setattr(route, 'plan_captions', lambda *_args: None)
    collecting = gc.isenabled()
    gc.disable()
    try:
        with route.prepared('ffmpeg.exe', job, graph, spec, tmp_path) as ready:
            token = ready.export_context['cuda_effects_stream']['token']
            try:
                video_export._STREAMS[token](None)
            except InterruptedError:
                pass
        del ready
        assert lanes and lanes[0]() is None
    finally:
        if collecting:
            gc.enable()


def test_a_full_disk_does_not_keep_the_card_out_of_the_next_export(tmp_path, monkeypatch):
    """Clearing space and pressing 重试 used to mean ten minutes of the slow route."""
    import errno
    result, job, notes = _attempt(tmp_path, monkeypatch, OSError(errno.ENOSPC, 'No space left on device'))
    assert result is None and notes[-1][0] == 'cuda_effects_fallback'
    assert route.eligible(job, job.video_graph, 'ffmpeg.exe')


def test_a_frame_the_route_does_not_draw_falls_back_without_the_wait(tmp_path, monkeypatch):
    result, job, notes = _attempt(tmp_path, monkeypatch, route.Unsupported('geometry', 'floating-point fetch'))
    assert result is None and notes[-1] == ('cuda_effects_skipped', dict(reason='geometry', detail='floating-point fetch'))
    assert route.eligible(job, job.video_graph, 'ffmpeg.exe')


@pytest.mark.skipif(os.name != 'nt', reason='drive types are a Windows check')
def test_a_source_on_a_network_share_stays_on_the_cpu_route():
    assert not route._fixed_disk(Path(r'\\server\share\clip.mp4'))
    assert route._fixed_disk(Path(os.environ.get('SystemRoot', r'C:\Windows')))


def test_the_export_page_warms_up_only_for_projects_the_route_draws(monkeypatch):
    from types import SimpleNamespace
    from twobyteasr.projects.studio_project import VideoClip, VideoTransform
    started = []
    monkeypatch.setattr(route.threading, 'Thread', lambda **kw: SimpleNamespace(start=lambda: started.append(kw['name'])))
    plain = VideoClip(id='c', asset_id='a', source_out_ms=1000, timeline_out_ms=1000)
    project = SimpleNamespace(video_tracks=[SimpleNamespace(clips=[plain])])
    assert route.prewarm('ffmpeg.exe', project) is None
    moved = replace(plain, transform=replace(VideoTransform(), scale_x=1.2, scale_y=1.2))
    keyed = replace(plain, effects=dict(video_keyframes={'rotation': [[0, 0, 'linear']]}))
    for clip in (moved, keyed):
        project = SimpleNamespace(video_tracks=[SimpleNamespace(clips=[clip])])
        if os.name == 'nt':
            assert route.prewarm('ffmpeg.exe', project) is not None
    monkeypatch.setenv(route.SWITCH, '0')
    assert route.prewarm('ffmpeg.exe', project) is None
    assert started == (['cuda-effect-prewarm'] * 2 if os.name == 'nt' else [])


def test_default_validated_effects_allow_cuda_but_authored_blend_and_key_do_not(tmp_path,monkeypatch):
    from twobyteasr.projects.studio_project import normalize_clip_effects
    job,graph=_project(tmp_path,monkeypatch)
    clip=graph['video_tracks'][0]['clips'][0]
    clip['effects']=normalize_clip_effects(clip['effects'])
    assert route.eligible(job,graph,'ffmpeg.exe')
    clip['effects']['chromaKey']['enabled']=True
    with pytest.raises(route.Unsupported,match='effects'):
        route.eligible(job,graph,'ffmpeg.exe')
    clip['effects']['chromaKey']['enabled']=False
    clip['effects']['blendMode']='multiply'
    with pytest.raises(route.Unsupported,match='effects'):
        route.eligible(job,graph,'ffmpeg.exe')


def test_4k_cuda_feeder_allocation_failure_retries_with_one_lane(tmp_path, monkeypatch):
    from contextlib import contextmanager
    from twobyteasr.exports import studio_render
    job, graph = _project(tmp_path, monkeypatch, width=3840, height=2160,
                          shape=(3840, 2160, Fraction(30), 1, Fraction(60), True, (1, 1, 1, 1)))
    calls = []
    @contextmanager
    def prepare(ffmpeg, job, graph, spec, folder, cancelled, progress):
        spec.setdefault('lanes', 2)
        calls.append(spec['lanes'])
        errors = [RuntimeError('cuMemAlloc: CUDA_ERROR_OUT_OF_MEMORY')] if len(calls) == 1 else []
        yield replace(job, export_context=dict(cuda_effects_stream=dict(errors=errors)))
    def encode(*args, **kwargs):
        if len(calls) == 1:
            raise RuntimeError('no packets from feeder')
        return job.output_path
    monkeypatch.setattr(route, 'prepared', prepare)
    monkeypatch.setattr(studio_render, '_run_render_attempt', encode)
    assert route.attempt('ffmpeg.exe', job, graph) == job.output_path
    assert calls == [2, 1]


@pytest.mark.parametrize('spot', ['caption', 'guard', 'masks'])
def test_uploads_have_landed_before_a_lane_may_read_them(spot):
    """The lanes' streams are non-blocking, so nothing makes them wait for an upload that is still on its way."""
    import threading
    from types import SimpleNamespace
    events = []
    pump = route.Pump.__new__(route.Pump)
    pump.lock = threading.Lock()
    pump.driver = SimpleNamespace(synchronize=lambda: events.append('wait'))
    pump.buffers = SimpleNamespace(upload=lambda array: events.append('upload') or len(events))
    if spot == 'caption':
        picture = np.zeros((4, 4), np.uint8)
        pump.captions, pump.caption_memory = dict(mapping=[None, 7], pictures={7: (picture, picture)}), {}
        read = lambda: pump.caption(1)
    elif spot == 'guard':
        mask = SimpleNamespace(active_at=lambda ms: True)
        pump.guards, pump.guard_memory, pump.guard_ranges = [(mask, np.zeros((4, 4), np.uint8))], {}, None
        read = lambda: pump.guard(0, 0)
    else:
        mask = SimpleNamespace(use='grade', keys=[SimpleNamespace(ms=0)],
                               region_alpha=lambda ms, size: ((0, 0, 4, 4), np.zeros((4, 4), np.uint8), 0))
        read = lambda: pump._masks(dict(width=8, height=8, masks=[mask]))
    first = read()
    assert 'upload' in events and events[-1] == 'wait'
    if spot in ('caption', 'guard'):      # kept memory is not sent, nor waited for, again
        sent = len(events)
        assert read() == first and len(events) == sent


@pytest.mark.skipif(os.name != 'nt', reason='the wait is made with a Windows function')
def test_a_fence_makes_a_lane_wait_for_the_default_stream():
    """A copy on a non-blocking stream does not wait for the default stream, where FFmpeg writes decoded pictures."""
    import ctypes as C
    driver = _driver()
    sleep, size = C.cast(C.WinDLL('kernel32').Sleep, C.c_void_p), 1 << 16
    lane, memory = driver.stream(), driver.alloc(size)
    try:
        def seen(new, fence):
            """What the lane reads after ``new`` was sent to the default stream behind a wait of 150 ms."""
            out = np.empty(size, np.uint8)
            driver.check(driver.cu.cuLaunchHostFunc(None, sleep, C.c_void_p(150)), 'cuLaunchHostFunc')
            driver.check(driver.cu.cuMemsetD8Async(C.c_uint64(memory), C.c_ubyte(new), C.c_size_t(size), None), 'cuMemsetD8Async')
            if fence:
                driver.fence(lane)
            driver.check(driver.cu.cuMemcpyDtoHAsync_v2(out.ctypes.data_as(C.c_void_p), C.c_uint64(memory), C.c_size_t(size), lane), 'copy')
            driver.synchronize(lane)
            driver.synchronize()
            return set(out.tolist())
        driver.upload(memory, np.zeros(size, np.uint8))
        driver.synchronize()
        without = seen(7, fence=False)
        assert seen(9, fence=True) == {9}
        if without == {7}:
            pytest.skip('this card keeps the two streams in order by itself')
    finally:
        driver.free(memory)
        driver.pop()


@pytest.mark.parametrize('kind', ['effect', 'static'])
def test_a_lane_fences_a_decoded_picture_before_its_first_kernel(kind, monkeypatch):
    from types import SimpleNamespace
    from twobyteasr.exports import static_caption_cuda
    events = []

    class Called(Exception):
        pass

    class Call:
        def set(self, *_):
            pass

        def run(self):
            events.append('kernel')
            raise Called
    pump = SimpleNamespace(driver=SimpleNamespace(fence=lambda stream: events.append(('fence', stream))),
                           spec=dict(width=8, height=4), edits=[], captions=dict(bounds=(0, 0, 0, 0)), pitch=8)
    plane = SimpleNamespace(buffer_ptr=1, line_size=8)
    if kind == 'effect':
        lane = route.Lane.__new__(route.Lane)
        lane.overlays, lane.prepared, lane.calls = [], None, dict(convert=Call())
        lane.pump, lane.stream = pump, 'mine'
        with pytest.raises(Called):
            lane.submit(SimpleNamespace(planes=(plane, plane)), 0, Fraction(0), None, None)
    else:
        lane = static_caption_cuda.StaticLane.__new__(static_caption_cuda.StaticLane)
        lane.pump, lane.stream, lane.next, lane.painted, lane.stats = pump, 'mine', 3, None, {}
        lane.calls, lane.shape_windows, lane.shape_bound = (Call(), Call()), [], False
        for name, value in dict(_window=lambda index: SimpleNamespace(), _direct=lambda window: True, slot=lambda: 1,
                                _decoded_surface=lambda window, index: events.append('picture') or (1, 2, 8), _png=lambda index: 0).items():
            monkeypatch.setattr(lane, name, value, raising=False)
        with pytest.raises(Called):
            lane.submit_next()
        assert events.pop(0) == 'picture'
    assert events == [('fence', 'mine'), 'kernel']
