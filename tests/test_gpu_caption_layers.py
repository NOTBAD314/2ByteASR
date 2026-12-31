"""Plain captions laid on the picture on the NVIDIA card, each distinct caption picture drawn once (2026-12-09)."""
from dataclasses import replace
from fractions import Fraction
import math
from pathlib import Path
from types import SimpleNamespace

import av
import numpy as np
import pytest

from twobyteasr.exports import gpu_caption_layers as layers
from twobyteasr.exports.studio_render import RenderJob, RenderSettings

BURN = 'ass=filename=captions.ass:fontsdir=fonts'
BOX = (100, 200, 64, 32)
# 120 frames at 60 fps: blank, picture A from 10, B from 40, blank from 60, C from 80.
MAPPING = [None] * 10 + [10] * 30 + [40] * 20 + [None] * 20 + [80] * 40
CHANGES = [0, 10, 40, 60, 80]


def drawn(index, background):
    """libass on a flat background: a square whose place tells the picture apart."""
    x, y, w, h = BOX
    alpha = np.zeros((h, w))
    left = {10: 0, 40: 16, 80: 32}[index]
    alpha[8:24, left:left + 16] = 1
    by, bu, bv = background
    luma = by * (1 - alpha) + 200 * alpha
    block = alpha.reshape(h // 2, 2, w // 2, 2).mean(axis=(1, 3))
    return luma, bu * (1 - block) + 90 * block, bv * (1 - block) + 160 * block


@pytest.fixture
def plan(tmp_path, monkeypatch):
    from twobyteasr.exports import gpu_caption_strip, gpu_caption_tiles
    monkeypatch.setattr(gpu_caption_tiles, 'samples', lambda path, start, rate, count: list(MAPPING))
    monkeypatch.setattr(gpu_caption_strip, 'rectangle', lambda *a: BOX)
    monkeypatch.setattr(layers, '_render', lambda binary, ass_filter, start, rate, unique, width, height, box, folder,
                        background, signature, cancelled: (drawn(i, background) for i in unique))
    job = SimpleNamespace(ass_path='captions.ass', start_seconds=0, duration_seconds=2)
    spec = dict(fps=60, width=1920, height=1080, color_signature=(1, 1, 1, 1))
    return layers.build('ffmpeg', job, spec, BURN, str(tmp_path))


def pictures(path):
    """(first frame shown, alpha plane bytes) for each picture in an overlay stream, at 60 fps."""
    shown = []
    with av.open(path) as source:
        stream = source.streams.video[0]
        for packet in source.demux(stream):
            for frame in packet.decode():
                start = math.ceil(frame.pts * frame.time_base * 60)
                shown.append((start, bytes(frame.planes[3])))
    return shown


def test_the_overlay_stream_changes_picture_on_the_frames_the_captions_change(plan):
    shown = pictures(plan['path'])
    assert [start for start, _ in shown] == CHANGES
    blank = shown[0][1]
    assert shown[3][1] == blank and len({alpha for _, alpha in shown}) == 4
    assert plan['box'] == BOX and plan['width'] == 1920 and plan['height'] == 1088 and plan['distinct'] == 3


def test_a_part_of_the_export_starts_with_the_picture_shown_at_its_first_frame(plan, tmp_path):
    whole = dict(pictures(plan['path']))
    part = pictures(layers.segment_stream(plan, 50, 40, str(tmp_path)))
    assert [start for start, _ in part] == [0, 10, 30]          # B (from 40), blank from 60, C from 80
    assert [alpha for _, alpha in part] == [whole[40], whole[60], whole[80]]
    assert layers.segment_stream(plan, 0, 120, str(tmp_path)) == plan['path']


def test_the_double_size_layer_gives_libass_s_result_on_any_picture():
    """libass blends an outline and then a body; chroma uses each layer's 2x2 average alpha."""
    rng = np.random.default_rng(7)
    h, w = 32, 48
    up = lambda a: np.repeat(np.repeat(a, 2, 0), 2, 1)
    down = lambda a: a.reshape(a.shape[0] // 2, 2, a.shape[1] // 2, 2).mean(axis=(1, 3))
    soft = lambda: np.clip(rng.normal(.5, .6, (h, w)), 0, 1)
    outline, body = soft(), soft() * (rng.random((h, w)) > .4)
    first, second = rng.uniform(16, 235, 3), rng.uniform(16, 235, 3)

    def libass(by, bu, bv):
        def blend(plane, a1, a2, k):
            return (plane * (1 - a1) + first[k] * a1) * (1 - a2) + second[k] * a2
        return (blend(by, outline, body, 0), blend(bu, down(outline), down(body), 1),
                blend(bv, down(outline), down(body), 2))

    def flat(background):
        return libass(*[np.full(shape, value, float) for shape, value in
                        zip(((h, w), (h // 2, w // 2), (h // 2, w // 2)), background)])

    ly, lu, lv, la = (p.astype(float) for p in layers.layer_planes(flat(layers.BACKGROUNDS[0]), flat(layers.BACKGROUNDS[1])))
    # One alpha per pixel copy limits chroma: a fully transparent luma pixel gives no chroma alpha at all.
    ay = 1 - (1 - outline) * (1 - body)
    ac = 1 - (1 - down(outline)) * (1 - down(body))
    reachable = (ac <= down(np.clip(4 * ay, 0, 1)) + 1e-9) & (ac >= down(np.clip(4 * ay - 3, 0, 1)) - 1e-9)
    assert reachable.mean() > .85            # random noise; real glyph edges are far smoother
    alpha = la / 255
    reader = alpha[0::2, 0::2]                           # overlay_cuda: chroma takes the top-left luma alpha
    for _ in range(5):
        y, u, v = rng.uniform(16, 235, (h, w)), rng.uniform(16, 240, (h // 2, w // 2)), rng.uniform(16, 240, (h // 2, w // 2))
        want_y, want_u, want_v = libass(y, u, v)
        assert np.abs(down(up(y) * (1 - alpha) + ly * alpha) - want_y).max() <= 1.5
        for plane, layer, want in ((u, lu, want_u), (v, lv, want_v)):
            got = down(up(plane) * (1 - reader) + layer * reader)
            assert np.abs(got - want)[reachable].max() <= 2.5


def test_the_encoder_s_padding_is_cropped_in_the_bitstream():
    plan = dict(width=1920, height=1088)
    assert layers.bitstream_filter('h264_nvenc', plan, 1920, 1080) == ['-bsf:v', 'h264_metadata=crop_bottom=8']
    assert layers.bitstream_filter('hevc_nvenc', dict(width=1280, height=736), 1270, 720) == [
        '-bsf:v', 'hevc_metadata=crop_right=10:crop_bottom=16']
    assert layers.bitstream_filter('h264_nvenc', dict(width=1280, height=1024), 1280, 1024) == []


def job_with(tmp_path, encoder='h264_nvenc', **context):
    settings = RenderSettings(encoder=encoder, fps=60, audio_codec='none')
    return RenderJob('clip.mp4', 'captions.ass', str(tmp_path / 'out.mp4'), settings, start_seconds=0, duration_seconds=2,
                     export_context=dict(context))


@pytest.mark.parametrize('encoder, spec_change, reason, code', [
    ('av1_nvenc', {}, 'cannot be cropped', 'encoder'),
    ('h264_nvenc', dict(regular=False), 'irregular frame clock', 'source'),
    ('h264_nvenc', dict(color_signature=(2, 1, 1, 1)), 'full-range', 'source'),
])
def test_planning_keeps_the_usual_route_where_the_card_cannot_do_it(tmp_path, monkeypatch, encoder, spec_change, reason, code):
    from twobyteasr.exports import export_run_log
    notes = []
    monkeypatch.setattr(export_run_log, 'note_export', lambda event, payload: notes.append((event, payload)))
    monkeypatch.setattr(layers, '_failed', {})
    monkeypatch.delenv(layers.SWITCH, raising=False)
    monkeypatch.setattr(layers, 'build', lambda *a: pytest.fail('nothing is drawn when the route cannot run'))
    binary = tmp_path / 'ffmpeg.exe'
    binary.write_bytes(b'')
    spec = dict(dict(device_key=(str(binary),), regular=True, color_signature=(1, 1, 1, 1)), **spec_change)
    job = job_with(tmp_path, encoder)
    assert layers.planned(job, spec, BURN, str(tmp_path)) is None
    assert notes[-1][0] == 'caption_layers_skipped' and reason in notes[-1][1]['reason']
    assert job.completion_metadata['caption_route'] == dict(route='cpu', reason=code)    # the export page says why


def test_planning_never_raises_and_honours_the_switch(tmp_path, monkeypatch):
    from twobyteasr.exports import export_run_log
    notes = []
    monkeypatch.setattr(export_run_log, 'note_export', lambda event, payload: notes.append((event, payload)))
    monkeypatch.setattr(layers, '_failed', {})
    monkeypatch.setattr(layers, '_tools_present', lambda path, mtime: True)
    binary = tmp_path / 'ffmpeg.exe'
    binary.write_bytes(b'')
    spec = dict(device_key=(str(binary),), regular=True, color_signature=(1, 1, 1, 1))

    def broken(*a):
        raise RuntimeError('PyAV could not write the stream')

    monkeypatch.setattr(layers, 'build', broken)
    monkeypatch.delenv(layers.SWITCH, raising=False)
    assert layers.planned(job_with(tmp_path), spec, BURN, str(tmp_path)) is None
    assert 'PyAV could not write' in notes[-1][1]['reason']
    monkeypatch.setattr(layers, 'build', lambda *a: dict(path='x.nut', box=BOX, changes=[0], frames=120))
    monkeypatch.setenv(layers.SWITCH, '0')
    assert layers.planned(job_with(tmp_path), spec, BURN, str(tmp_path)) is None
    monkeypatch.setenv(layers.SWITCH, '1')
    job = job_with(tmp_path)
    assert layers.planned(job, spec, BURN, str(tmp_path))['path'] == 'x.nut'
    assert job.completion_metadata['caption_route'] == dict(route='card')
    layers.remember_failure(binary)
    assert layers.planned(job_with(tmp_path), spec, BURN, str(tmp_path))['path'] == 'x.nut'
    layers.remember_failure(binary)
    assert layers.planned(job_with(tmp_path), spec, BURN, str(tmp_path)) is None
    assert 'recent start' in notes[-1][1]['reason']


PLAN = dict(path='layers.nut', box=(546, 962, 836, 94), rate='60', frames=120, changes=[0], width=1920, height=1088,
            distinct=1, start='0')


def native_job(tmp_path, **spec_changes):
    source = tmp_path / 'clip.mp4'
    source.write_bytes(b'x')
    graph = dict(media_pool=[dict(asset_id='a', canonical_source=str(source))],
                 video_tracks=[dict(clips=[dict(asset_id='a')])], audio_mix={})
    spec = dict(path=str(source), decode_path=str(source), width=1920, height=1080, fps=60, offset=Fraction(0), mask=None,
                geometry=False, regular=True, shader_gpu=False, source_range=1, color_signature=(1, 1, 1, 1),
                folder=str(tmp_path), **spec_changes)
    return job_with(tmp_path, native_windows=spec), graph


def test_the_window_lays_the_captions_on_the_picture_on_the_card(tmp_path):
    from twobyteasr.exports.native_frame_windows import compile_windows
    job, graph = native_job(tmp_path, caption_layers=PLAN)
    command = compile_windows('ffmpeg', job, graph, BURN)
    text = command[command.index('-filter_complex') + 1]
    assert command[:len(layers.INPUT)] == layers.INPUT
    assert command[command.index('-i') + 3] == 'layers.nut'
    assert ('[0:v:0]setparams=colorspace=bt709:range=tv,trim=end_frame=120,settb=1/60,setpts=N*1+0,scale_cuda=format=yuv420p,pad_cuda=w=1920:h=1088:x=0:y=0,'
            'scale_cuda=w=3840:h=2176:interp_algo=nearest:use_filters=0[cl0big];'
            '[1:v:0]setparams=colorspace=bt709:range=tv,hwupload[cl0layer];'
            '[cl0big][cl0layer]overlay_cuda=x=1092:y=1924:eval=init,'
            'scale_cuda=w=1920:h=1088:interp_algo=bilinear:use_filters=0') in text
    assert BURN not in text and 'hwdownload' not in text


def test_the_live_preview_shows_the_picture_without_the_padding(tmp_path):
    from twobyteasr.exports.native_frame_windows import compile_windows
    job, graph = native_job(tmp_path, caption_layers=PLAN)
    command = compile_windows('ffmpeg', replace(job, preview_url='tcp://127.0.0.1:1'), graph, BURN)
    text = command[command.index('-filter_complex') + 1]
    assert '[previewin]fps=2:round=up:start_time=0:eof_action=pass,hwdownload,format=yuv420p,crop=1920:1080:0:0,' in text


def test_the_encoder_takes_the_frames_from_the_card_and_crops_the_padding(tmp_path, monkeypatch):
    from twobyteasr.exports import studio_render
    job, graph = native_job(tmp_path, caption_layers=PLAN)
    captions = tmp_path / 'captions.ass'
    captions.write_text('[Script Info]\n', encoding='utf-8')
    job = replace(job, ass_path=str(captions), direct_video_graph=graph, settings=replace(job.settings, container='mp4'))
    monkeypatch.setattr('twobyteasr.exports.timeline_media.resolve_video_graph', lambda graph, ffmpeg, **k: graph)
    command = studio_render.build_render_command(tmp_path / 'ffmpeg.exe', job)
    assert command[command.index('-pix_fmt') + 1] == 'cuda'
    assert command[command.index('-bsf:v') + 1] == 'h264_metadata=crop_bottom=8'


def test_a_failed_start_is_retried_once_with_libass_on_the_cpu(tmp_path, monkeypatch):
    from twobyteasr.exports import gpu_flv_index, native_frame_windows, studio_render, timeline_media
    from twobyteasr.exports.export_failure import ExportFailure
    monkeypatch.setattr(layers, '_failed', {})
    spec = dict(geometry=False, device_key=('ffmpeg', 0, 'cuda'))
    seen = []

    def prepare(job, graph, spec, folder, cancelled):
        return replace(job, export_context=dict(job.export_context, effects_prepared=True,
                                                native_windows=dict(spec, caption_layers=PLAN)))

    inner = studio_render.run_render_job

    def run(ffmpeg, job, **options):
        if not job.export_context.get('effects_prepared'):
            return inner(ffmpeg, job, **options)
        seen.append(bool(job.export_context['native_windows'].get('caption_layers')))
        if seen[-1]:
            raise ExportFailure('Impossible to convert between the formats supported by the filter',
                                stage='encode', category='ffmpeg')
        return Path(job.output_path)

    monkeypatch.setattr(native_frame_windows, 'candidate', lambda job, graph, ffmpeg: spec)
    monkeypatch.setattr(native_frame_windows, 'prepare', prepare)
    monkeypatch.setattr(gpu_flv_index, 'sources_to_index', lambda job, graph: [])
    monkeypatch.setattr(timeline_media, 'export_range_graph', lambda graph, start, duration: graph)
    monkeypatch.setattr(studio_render, 'run_render_job', run)
    job = replace(job_with(tmp_path), video_graph=dict(video_tracks=[]))
    assert inner('ffmpeg', job) == Path(job.output_path)
    assert seen == [True, False]
    assert layers._failed                                 # another one skips the route for a while
    assert job.completion_metadata['caption_route'] == dict(route='cpu', reason='start_failed')


@pytest.mark.parametrize('frames, sessions', [(1802, 1), (3602, 2), (14400, 2)])
def test_captions_on_the_card_split_only_long_exports(tmp_path, monkeypatch, frames, sessions):
    import psutil
    import shutil
    from twobyteasr.exports import export_acceleration as acceleration
    from twobyteasr.exports.parallel_export_policy import parallel_decision
    device = dict(device='uuid', driver='driver', free_vram_bytes=8 * 1024 ** 3, total_vram_bytes=12 * 1024 ** 3,
                  gpu_percent=5, encoder_percent=0, decoder_percent=0)
    monkeypatch.setattr(acceleration, 'device_observation', lambda: dict(device))
    monkeypatch.setattr(acceleration, 'history_key', lambda *a: 'workload')
    monkeypatch.setattr(acceleration, 'read_history', lambda *a: {})
    monkeypatch.setattr(psutil, 'virtual_memory', lambda: SimpleNamespace(available=32 * 1024 ** 3))
    monkeypatch.setattr(shutil, 'disk_usage', lambda p: SimpleNamespace(free=200 * 1024 ** 3))
    job, _ = native_job(tmp_path, caption_layers=PLAN)
    assert parallel_decision(replace(job, duration_seconds=frames / 60), 'ffmpeg')['segments'] == sessions


ASS = '''[Script Info]
ScriptType: v4.00+
PlayResX: 1920
PlayResY: 1080

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,Arial,48,&H00FFFFFF,&H000000FF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,2,0,2,10,10,10,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
Dialogue: 0,0:00:06.20,0:00:07.90,Default,,0,0,0,,first
Dialogue: 0,0:00:08.20,0:00:09.90,Default,,0,0,0,,second
'''


def test_caption_pictures_change_exactly_on_the_edges_libass_used_to_miss(tmp_path, monkeypatch):
    """Frame 474 is exactly 7.90 s and frame 3132 exactly 52.20 s; truncated float times once made them a millisecond early."""
    from twobyteasr.exports import gpu_caption_strip
    captions = tmp_path / 'captions.ass'
    captions.write_text(ASS, encoding='utf-8')
    monkeypatch.setattr(gpu_caption_strip, 'rectangle', lambda *a: BOX)
    monkeypatch.setattr(layers, '_render', lambda binary, ass_filter, start, rate, unique, width, height, box, folder, background,
                        signature, cancelled: (drawn(10, background) for i in unique))
    job = SimpleNamespace(ass_path=str(captions), start_seconds=0, duration_seconds=10)
    spec = dict(fps=60, width=1920, height=1080, color_signature=(1, 1, 1, 1))
    assert [start for start, _ in pictures(layers.build('ffmpeg', job, spec, BURN, str(tmp_path))['path'])] == [0, 372, 474, 492, 594]
    captions.write_text(ASS.replace('0:00:06.20,0:00:07.90', '0:00:52.20,0:00:53.90'), encoding='utf-8')
    job.duration_seconds = 60
    assert [start for start, _ in pictures(layers.build('ffmpeg', job, spec, BURN, str(tmp_path))['path'])][-3:] == [594, 3132, 3234]


def test_the_export_page_names_the_caption_route_and_why_the_card_was_not_used():
    assert layers.route_text(None) is None
    assert layers.route_text(dict(route='card')) == '字幕：在显卡上叠加'
    assert layers.route_text(dict(route='cpu', reason='encoder')) == '字幕：CPU 绘制（所选编码器不支持在显卡上叠加）'
    assert layers.route_text(dict(route='cpu', reason='start_failed')) == '字幕：CPU 绘制（显卡叠加没有启动成功，已改用 CPU 重新压制）'
    for code in ('off', 'recent_failure', 'source', 'ffmpeg', 'pictures', 'layout', 'error', 'something new'):
        text = layers.route_text(dict(route='cpu', reason=code))
        assert text.startswith('字幕：CPU 绘制（') and text.endswith('）') and len(text) > 12


@pytest.mark.parametrize('code, reason', [
    ('mask', '工程有蒙版或前景遮挡'),
    ('geometry', '工程有关键帧或画面变换'),
    ('cut', '工程剪成了多段'),
])
def test_the_export_page_names_project_features_that_keep_captions_on_the_cpu(code, reason):
    assert layers.route_text(dict(route='cpu', reason=code)) == f'字幕：CPU 绘制（{reason}）'


def _effects_spec(**change):
    return dict(dict(geometry=None, mask=None, masks=[], regular=True, fps=60, width=1920, height=1080,
                     color_signature=(1, 1, 1, 1), device_key=('ffmpeg.exe',), path='clip.mp4'), **change)


def test_a_captioned_project_with_keyframes_records_why_the_card_overlay_was_not_used(tmp_path, monkeypatch):
    from twobyteasr.exports import native_frame_windows
    monkeypatch.setattr(layers, 'planned', lambda *a, **k: pytest.fail('keyframed pictures never reach the overlay'))
    job = job_with(tmp_path)
    graph = dict(video_tracks=[dict(clips=[dict(effects={}, transform={})])])
    prepared = native_frame_windows.prepare(job, graph, _effects_spec(geometry=dict(scale=1.2)), str(tmp_path), None)
    assert prepared.completion_metadata['caption_route'] == dict(route='cpu', reason='geometry')


def test_a_cut_project_records_why_the_card_overlay_was_not_used(tmp_path, monkeypatch):
    from twobyteasr.exports import native_frame_windows, roughcut_windows
    monkeypatch.setattr(roughcut_windows, 'prepare_timeline', lambda job, *a: job)
    job = job_with(tmp_path)
    native_frame_windows.prepare(job, {}, dict(windows={}), str(tmp_path), None)
    assert job.completion_metadata['caption_route'] == dict(route='cpu', reason='cut')


def test_a_project_without_captions_gets_no_caption_line(tmp_path, monkeypatch):
    from twobyteasr.exports import native_frame_windows
    job = replace(job_with(tmp_path), ass_path='')
    graph = dict(video_tracks=[])
    prepared = native_frame_windows.prepare(job, graph, _effects_spec(geometry=dict(scale=1.2)), str(tmp_path), None)
    assert 'caption_route' not in prepared.completion_metadata


@pytest.mark.parametrize('shape', [(2, 2), (6, 2), (2, 24), (138, 1288)])
def test_sparse_chroma_is_identical_to_full_frame_calculation(shape):
    h, w = shape
    rng = np.random.default_rng(220)
    y = rng.random(shape)
    y[:h//2, :w//2] = rng.integers(0, 2, size=(h//2, w//2))
    c = rng.random((h//2, w//2))
    original = y.copy()
    lo, hi = np.clip(4*y-3, 0, 1), np.clip(4*y, 0, 1)
    def blocks(values):
        return values.reshape(h//2, 2, w//2, 2)
    def up(values):
        return values.repeat(2, axis=0).repeat(2, axis=1)
    expected = np.clip(y + up(c - blocks(y).mean(axis=(1, 3))), lo, hi)
    for _ in range(6):
        need = up(c - blocks(expected).mean(axis=(1, 3)))
        room = np.where(need > 0, hi - expected, expected - lo)
        total = up(blocks(room).sum(axis=(1, 3)))
        expected = np.clip(expected + np.where(total > 1e-9, need*4*room / np.maximum(total, 1e-9), 0), lo, hi)
    np.testing.assert_array_equal(layers._chroma_alpha(y, c), expected)
    np.testing.assert_array_equal(y, original)


@pytest.mark.parametrize('route', ['layers', 'effects'])
def test_a_cancelled_drawing_leaves_no_program_behind(tmp_path, monkeypatch, route):
    """Only one of the two libass programs ended; the other stayed as long as the error was kept."""
    from twobyteasr.exports import cuda_effect_route, gpu_caption_strip, gpu_caption_tiles
    from twobyteasr.exports.studio_render import native_ass_filter
    from twobyteasr.system import processes
    from tests.test_untagged_colour import ASS, FFMPEG
    if not FFMPEG.is_file():
        pytest.skip('bundled ffmpeg required')
    ass = tmp_path / 'captions.ass'
    ass.write_text(ASS + 'Dialogue: 0,0:00:00.00,0:00:09.00,A,,0,0,0,,{\\fad(4000,4000)}.\n', encoding='utf8')
    monkeypatch.setattr(gpu_caption_tiles, 'samples', lambda path, start, rate, count: list(range(count)))
    monkeypatch.setattr(gpu_caption_strip, 'rectangle', lambda *a: (0, 0, 640, 360))
    started, start = [], processes.popen_hidden_subprocess
    monkeypatch.setattr(processes, 'popen_hidden_subprocess', lambda *a, **k: started.append(start(*a, **k)) or started[-1])
    job = RenderJob('source.mp4', str(ass), str(tmp_path / 'film.mp4'), RenderSettings(fps=30), start_seconds=0, duration_seconds=6)
    spec = dict(fps=30, start=Fraction(0), rate=Fraction(30), count=180, width=1280, height=720, color_signature=(1, 1, 1, 1))
    both = lambda: len(started) == 2
    with pytest.raises(InterruptedError) as kept:
        if route == 'layers':
            layers.build(FFMPEG, job, spec, native_ass_filter(job), str(tmp_path), both)
        else:
            cuda_effect_route.plan_captions(FFMPEG, job, spec, str(tmp_path), both)
    assert kept.value and len(started) == 2 and all(process.poll() is not None for process in started)
