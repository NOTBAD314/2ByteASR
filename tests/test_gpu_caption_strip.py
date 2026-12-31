"""Plain captions with the picture kept on the NVIDIA card (2026-12-08, export speed item 3; experimental, off)."""
from fractions import Fraction
from pathlib import Path
from types import SimpleNamespace

import pytest

from twobyteasr.exports import gpu_caption_strip as strip
from twobyteasr.exports.native_frame_windows import NativeRouteUnavailable
from twobyteasr.exports.studio_render import RenderJob, RenderSettings

BURN = 'ass=filename=captions.ass:fontsdir=fonts'


def job_with(tmp_path, **context):
    settings = RenderSettings(encoder='h264_nvenc', fps=60, audio_codec='none')
    return RenderJob('clip.mp4', 'captions.ass', str(tmp_path / 'out.mp4'), settings, start_seconds=0, duration_seconds=2,
                     export_context=dict(context))


def native_job(tmp_path, **spec_changes):
    source = tmp_path / 'clip.mp4'
    source.write_bytes(b'x')
    graph = dict(media_pool=[dict(asset_id='a', canonical_source=str(source))],
                 video_tracks=[dict(clips=[dict(asset_id='a')])], audio_mix={})
    spec = dict(path=str(source), decode_path=str(source), width=1920, height=1080, fps=60, offset=Fraction(0), mask=None,
                geometry=False, regular=True, shader_gpu=False, source_range=1, **spec_changes)
    return job_with(tmp_path, native_windows=spec), graph


def test_the_rectangle_grows_to_even_edges_and_stays_inside_the_frame():
    assert strip.even_rectangle((587, 966, 1332, 1047), 1920, 1080) == (582, 962, 756, 90)
    x, y, w, h = strip.even_rectangle((0, 1000, 1919, 1079), 1920, 1080)
    assert (x, y, x + w, y + h) == (0, 996, 1920, 1080)
    for box in ((587, 966, 1332, 1047), (1, 1, 2, 2), (1900, 1070, 1919, 1079), (3, 5, 7, 9)):
        x, y, w, h = strip.even_rectangle(box, 1920, 1080)
        assert not (x % 2 or y % 2 or w % 2 or h % 2) and w >= 64 and h >= 32
        assert x <= box[0] and y <= box[1] and x + w > box[2] and y + h > box[3] and x + w <= 1920 and y + h <= 1080


def test_the_switch_reads_the_job_first_then_the_environment(tmp_path, monkeypatch):
    monkeypatch.delenv(strip.SWITCH, raising=False)
    assert strip.DEFAULT_ENABLED is False and strip.enabled(job_with(tmp_path)) is False
    assert strip.enabled(job_with(tmp_path, caption_strip=False)) is False
    assert strip.enabled(job_with(tmp_path, caption_strip=True)) is True
    monkeypatch.setenv(strip.SWITCH, '0')
    assert strip.enabled(job_with(tmp_path)) is False and strip.enabled(job_with(tmp_path, caption_strip=True)) is True
    monkeypatch.setenv(strip.SWITCH, '1')
    assert strip.enabled(job_with(tmp_path)) is True


def measured(monkeypatch, text, *, samples=(0, 0, None, 3), code=0):
    from twobyteasr.exports import gpu_caption_tiles
    from twobyteasr.system import processes
    commands = []

    def run(command, **options):
        commands.append((command, Path(command[command.index('-/filter:v') + 1]).read_text(encoding='utf-8')))
        return SimpleNamespace(returncode=code, stderr=text.encode('utf8'), stdout=b'')

    monkeypatch.setattr(gpu_caption_tiles, 'samples', lambda path, start, rate, count: list(samples))
    monkeypatch.setattr(processes, 'run_hidden_subprocess', run)
    return commands


def test_the_rectangle_is_the_union_of_what_libass_draws(monkeypatch):
    commands = measured(monkeypatch, 'n:0 pts:0 pts_time:0 x1:616 x2:1303 y1:958 y2:1037 w:688 h:80\n'
                                     'n:1 pts:3 pts_time:0.05 x1:587 x2:1332 y1:970 y2:1047 w:746 h:78\n'
                                     'n:2 pts:9 pts_time:0.15\n')
    assert strip.rectangle('ffmpeg', 'captions.ass', BURN, Fraction(0), Fraction(60), 4, 1920, 1080) == (582, 954, 756, 98)
    command, graph = commands[0]
    assert command[command.index('-frames:v') + 1] == '2'                     # one frame per distinct caption picture
    assert "select='eq(n,0)+eq(n,3)'" in graph and f'{BURN}:alpha=1' in graph and graph.endswith('bbox=min_val=1')
    assert 'scale=1920:1080' in graph and 's=16x16' in ' '.join(command)      # tiny frames until one is selected


@pytest.mark.parametrize('count', [1, 50, 51, 101, 1500])
def test_a_film_with_more_than_a_hundred_captions_is_still_one_expression(count):
    """FFmpeg 9 refuses a sum of more than a hundred terms, so these films never got their captions on the card."""
    terms = [f'eq(n,{7 * number})' for number in range(count)]
    text = strip.any_of(terms)
    assert text.replace('(eq', 'eq').count('eq(n,') == count
    asked = lambda n: eval(text, dict(eq=lambda a, b: a == b, n=n))         # noqa: S307 - our own text
    assert [n for n in range(7 * min(count, 60) + 3) if asked(n)] == [7 * number for number in range(min(count, 60) + (count > 60))]
    deepest = level = 0
    for sign in text:
        level += (sign == '(') - (sign == ')')
        deepest = max(deepest, level)
    assert deepest <= 8 and max(len(part.split('+')) for part in text.replace(')+(', '|').split('|')) <= 50
    ffmpeg = Path(__file__).resolve().parents[1] / 'tools/ffmpeg/bin/ffmpeg.exe'
    if ffmpeg.is_file():
        import subprocess
        done = subprocess.run([str(ffmpeg), '-v', 'error', '-f', 'lavfi', '-i', f'color=s=16x16:r=60:d={(7 * count + 9) / 60:.3f}', '-vf', f"select='{text}'", '-fps_mode', 'passthrough',
                               '-f', 'framemd5', '-'], capture_output=True, text=True, timeout=60)
        assert not done.returncode and len([line for line in done.stdout.splitlines() if line[:1] != '#']) == count


@pytest.mark.parametrize('text, samples, code', [
    ('', (None, None), 0),                                                    # no caption in the range
    ('x1:0 x2:1919 y1:100 y2:900', (0,), 0),                                  # most of the picture
    ('x1:616 x2:1303 y1:958 y2:1037', (0,), 1),                               # the measuring run failed
    ('x1:616 x2:1303 y1:958 y2:1037', tuple(range(strip.MAX_SAMPLES + 1)), 0),  # animated: too many pictures
    ('nothing drawn', (0,), 0),
])
def test_no_rectangle_keeps_the_previous_route(monkeypatch, text, samples, code):
    measured(monkeypatch, text, samples=samples, code=code)
    assert strip.rectangle('ffmpeg', 'captions.ass', BURN, Fraction(0), Fraction(60), len(samples), 1920, 1080) is None


def test_planning_never_raises_and_remembers_a_failed_start(tmp_path, monkeypatch):
    binary = tmp_path / 'ffmpeg.exe'
    binary.write_bytes(b'x')
    spec = dict(device_key=(str(binary), 0, 'cuda'), fps=60, width=1920, height=1080)
    calls = []
    monkeypatch.delenv(strip.SWITCH, raising=False)
    monkeypatch.setattr(strip, '_failed', {})
    monkeypatch.setattr(strip, '_filters_present', lambda path, mtime: True)
    monkeypatch.setattr(strip, 'rectangle', lambda *a: calls.append(a) or (546, 962, 836, 94))
    assert strip.planned(job_with(tmp_path), spec, BURN) is None and not calls            # off unless asked for
    monkeypatch.setenv(strip.SWITCH, '1')
    assert strip.planned(job_with(tmp_path), spec, BURN) == (546, 962, 836, 94)
    assert calls[0][3:8] == (Fraction(0), Fraction(60), 120, 1920, 1080)
    assert strip.planned(job_with(tmp_path, caption_strip=False), spec, BURN) is None and len(calls) == 1

    def unknown(*a):
        raise NativeRouteUnavailable('unrecognised ASS event clock')
    monkeypatch.setattr(strip, 'rectangle', unknown)
    assert strip.planned(job_with(tmp_path), spec, BURN) is None
    monkeypatch.setattr(strip, 'rectangle', lambda *a: calls.append(a) or (546, 962, 836, 94))
    monkeypatch.setattr(strip, '_filters_present', lambda path, mtime: False)
    assert strip.planned(job_with(tmp_path), spec, BURN) is None and len(calls) == 1
    monkeypatch.setattr(strip, '_filters_present', lambda path, mtime: True)
    strip.remember_failure(binary)
    assert strip.planned(job_with(tmp_path), spec, BURN) and len(calls) == 2
    strip.remember_failure(binary)
    assert strip.planned(job_with(tmp_path), spec, BURN) is None and len(calls) == 2


def test_the_window_keeps_the_picture_on_the_card_and_moves_only_the_rectangle(tmp_path):
    from twobyteasr.exports.native_frame_windows import compile_windows
    job, graph = native_job(tmp_path, caption_strip=(546, 962, 836, 94))
    command = compile_windows('ffmpeg', job, graph, BURN)
    text = command[command.index('-filter_complex') + 1]
    assert command[:len(strip.INPUT)] == strip.INPUT
    assert ('[0:v:0]trim=end_frame=120,settb=1/1000020,setpts=N*16667+1,split=3[cs0main][cs0seed][cs0full];'
            '[cs0seed]scale_cuda=836:94:interp_algo=nearest[cs0blank];'
            '[cs0blank][cs0full]overlay_cuda=x=-546:y=-962,hwdownload,format=nv12,pad=1920:1080:546:962,'
            f'{BURN},crop=836:94:546:962,hwupload_cuda[cs0strip];'
            # A frame of the exact size and rate, uploaded once: without it the file comes out 1088 rows high.
            'color=black:s=1920x1080:r=60,format=nv12,hwupload_cuda,loop=loop=-1:size=1:start=0,'
            'trim=end_frame=120,settb=1/1000020,setpts=N*16667+1[cs0canvas];'
            '[cs0canvas][cs0main]overlay_cuda=x=0:y=0[cs0base];'
            '[cs0base][cs0strip]overlay_cuda=x=546:y=962,setpts=PTS-STARTPTS,setpts=PTS-STARTPTS[win0]') == text
    assert text.count(BURN) == 1 and 'yuv420p' not in text and 'setparams' not in text


def test_the_live_preview_downloads_its_two_frames_a_second(tmp_path):
    from dataclasses import replace
    from twobyteasr.exports.native_frame_windows import compile_windows
    job, graph = native_job(tmp_path, caption_strip=(546, 962, 836, 94))
    command = compile_windows('ffmpeg', replace(job, preview_url='tcp://127.0.0.1:1'), graph, BURN)
    text = command[command.index('-filter_complex') + 1]
    assert '[previewin]fps=2:round=up:start_time=0:eof_action=pass,hwdownload,format=nv12,' in text


def test_without_a_rectangle_the_command_is_the_previous_one(tmp_path):
    from twobyteasr.exports.native_frame_windows import compile_windows
    job, graph = native_job(tmp_path)
    command = compile_windows('ffmpeg', job, graph, BURN)
    assert '-hwaccel' not in command
    assert command[command.index('-filter_complex') + 1] == (
        f'[0:v:0]trim=end_frame=120,settb=1/1000020,setpts=N*16667+1,{BURN},setpts=PTS-STARTPTS,format=yuv420p,'
        'setparams=range=1,setpts=PTS-STARTPTS[win0]')


def test_the_encoder_takes_the_frames_from_the_card(tmp_path, monkeypatch):
    from twobyteasr.exports import studio_render
    job, graph = native_job(tmp_path, caption_strip=(546, 962, 836, 94))
    captions = tmp_path / 'captions.ass'
    captions.write_text('[Script Info]\n', encoding='utf-8')
    from dataclasses import replace
    job = replace(job, ass_path=str(captions), direct_video_graph=graph, settings=replace(job.settings, container='mp4'))
    monkeypatch.setattr('twobyteasr.exports.timeline_media.resolve_video_graph', lambda graph, ffmpeg, **k: graph)
    command = studio_render.build_render_command(tmp_path / 'ffmpeg.exe', job)
    assert command[command.index('-pix_fmt') + 1] == 'cuda'


def test_a_failed_start_is_retried_once_on_the_previous_route(tmp_path, monkeypatch):
    from dataclasses import replace
    from twobyteasr.exports import gpu_flv_index, native_frame_windows, studio_render, timeline_media
    from twobyteasr.exports.export_failure import ExportFailure
    monkeypatch.setattr(strip, '_failed', {})
    spec = dict(geometry=False, device_key=('ffmpeg', 0, 'cuda'))
    seen = []

    def prepare(job, graph, spec, folder, cancelled):
        return replace(job, export_context=dict(job.export_context, effects_prepared=True,
                                                native_windows=dict(spec, caption_strip=(546, 962, 836, 94))))

    inner = studio_render.run_render_job

    def run(ffmpeg, job, **options):
        if not job.export_context.get('effects_prepared'):
            return inner(ffmpeg, job, **options)
        seen.append(job.export_context['native_windows'].get('caption_strip'))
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
    assert seen == [(546, 962, 836, 94), None]
    assert strip._failed                                  # another one skips the route for a while
