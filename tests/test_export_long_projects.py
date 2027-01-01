# SPDX-License-Identifier: GPL-3.0-only
"""Exports of long, much-cut projects: command length, project copy, media check, progress, cancel.

These projects are built here. The 7294-second film of the original report is not on the test machine.
"""
import copy
from dataclasses import replace
from fractions import Fraction
import json
import os
from pathlib import Path
import subprocess
import threading
import time

import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from twobyteasr.exports import export_media, studio_render
from twobyteasr.exports.studio_render import RenderJob, RenderSettings, build_render_command

from twobyteasr.system.platform_media import ffmpeg_tool

FFMPEG = Path(ffmpeg_tool())
needs_ffmpeg = pytest.mark.skipif(not FFMPEG.is_file(), reason='bundled FFmpeg is not in this tree')
LONG_NAME = 'D:/' + '很长的中文素材文件夹名称/' * 14 + '直播录像 第一场（完整版）.mp4'
LIMIT = 32767


def cut_graph(source, clips, *, clip_ms=1000, step_ms=1700, music=None, fps=60, layers=0):
    """``clips`` pieces of one recording with linked sound, and one music clip under everything."""
    rows = [dict(id=f'v{i}', asset_id='film', source_in_ms=i * step_ms, source_out_ms=i * step_ms + clip_ms,
                 timeline_in_ms=i * clip_ms, timeline_out_ms=(i + 1) * clip_ms, playback_rate=1.)
            for i in range(clips)]
    sound = [dict(source_path=str(source), source_in_ms=c['source_in_ms'], source_out_ms=c['source_out_ms'],
                  timeline_in_ms=c['timeline_in_ms'], timeline_out_ms=c['timeline_out_ms'], playback_rate=1.,
                  gain_db=0., project_gain_db=0., stream_index=0, media_time_contract='timeline-content-v2')
             for c in rows]
    if music:
        sound.append(dict(sound[0], source_path=str(music), source_in_ms=0, source_out_ms=clips * clip_ms,
                          timeline_in_ms=0, timeline_out_ms=clips * clip_ms, gain_db=-12.))
    tracks = [dict(id='V1', enabled=True, clips=rows)]
    if layers:
        tracks.append(dict(id='V2', enabled=True, clips=[
            dict(rows[0], id=f'o{i}', timeline_in_ms=i * clip_ms + 300, timeline_out_ms=(i + 1) * clip_ms + 300,
                 transform=dict(position_x=.8, position_y=.2, scale_x=.25, scale_y=.25)) for i in range(layers)]))
    return dict(width=1920, height=1080, fps=fps, duration_ms=clips * clip_ms, media_time_contract='timeline-content-v2',
                media_pool=[dict(asset_id='film', canonical_source=str(source), video_metadata=dict(has_video=True))],
                video_tracks=tracks, audio_mix=sound)


def direct_job(graph, output, **settings):
    options = dict(encoder='libx264', container='mp4', fps=graph['fps'], width=graph['width'], height=graph['height'])
    options.update(settings)
    return RenderJob('', '', str(output), RenderSettings(**options), duration_seconds=graph['duration_ms'] / 1000,
                     direct_video_graph=graph)


@pytest.fixture
def no_probes(monkeypatch):
    from twobyteasr.exports import video_seek_window
    monkeypatch.setattr(studio_render, 'media_has_audio', lambda *_: True)
    monkeypatch.setattr(video_seek_window, 'video_seek_window',
                        lambda ffmpeg, job, path, source, reader=None: max(0, float(source) - 1))


@pytest.mark.parametrize('clips', [150, 600, 1200])
def test_every_range_of_a_much_cut_film_fits_one_command(tmp_path, no_probes, clips):
    from twobyteasr.exports.command_budget import overflows, split_ranges
    from twobyteasr.system.processes import command_line_length
    assert len(LONG_NAME) >= 180
    graph = cut_graph(LONG_NAME, clips, music=LONG_NAME)
    job = direct_job(graph, tmp_path / '成片.mp4')
    whole = build_render_command('ffmpeg', job)
    assert command_line_length(whole) > LIMIT          # what CreateProcess refused with WinError 206
    assert overflows('ffmpeg', job)
    frames = round(job.duration_seconds * 60)
    parts = split_ranges(job, [(0, frames)])
    assert parts[0][0] == 0 and parts[-1][1] == frames
    assert all(a[1] == b[0] for a, b in zip(parts, parts[1:]))
    assert all(first % 60 == 0 for first, _ in parts)  # on a clip edge, never inside a clip
    for first, last in parts:
        part = replace(job, start_seconds=first / 60, duration_seconds=(last - first) / 60,
                       settings=replace(job.settings, audio_codec='none'), export_context=dict(
                           _split_command=True, _native_count=last - first, _static_first=first,
                           _native_start=str(Fraction(first, 60)), _parallel_timeline=('0', first, frames)))
        assert command_line_length(build_render_command('ffmpeg', part)) < LIMIT - 2000


def test_a_project_that_fits_keeps_its_one_command(tmp_path, no_probes, monkeypatch):
    from twobyteasr.exports import command_budget
    job = direct_job(cut_graph('D:/film.mp4', 40, music='D:/bgm.m4a'), tmp_path / 'out.mp4')
    assert not command_budget.overflows('ffmpeg', job)
    seen = []
    monkeypatch.setattr(studio_render, '_run_render_attempt', lambda ffmpeg, current, **_: seen.append(current))
    monkeypatch.setattr(command_budget, 'fitted_job', lambda *_, **__: pytest.fail('nothing to shorten'))
    studio_render.run_render_job('ffmpeg', job)
    assert '_split_command' not in seen[0].export_context
    assert seen[0].direct_video_graph['audio_mix'] == job.direct_video_graph['audio_mix']


def test_ranges_avoid_overlay_clips_and_resume_one_that_must_be_cut(tmp_path):
    from twobyteasr.exports.command_budget import split_ranges
    graph = cut_graph(LONG_NAME, 200, layers=1)
    overlay = graph['video_tracks'][1]['clips'][0]
    overlay.update(timeline_in_ms=20_300, timeline_out_ms=60_300)
    parts = split_ranges(direct_job(graph, tmp_path / 'o.mp4'), [(0, 12000)])
    assert not any(20_300 < first * 1000 / 60 < 60_300 for first, _ in parts[1:])
    overlay.update(timeline_in_ms=300, timeline_out_ms=199_300)
    parts = split_ranges(direct_job(graph, tmp_path / 'o.mp4'), [(0, 12000)])
    assert len(parts) > 1 and parts[-1][1] == 12000


@pytest.mark.skipif(os.name != 'nt', reason='Windows command-line limit')
def test_a_command_that_is_still_too_long_says_so():
    from twobyteasr.system.processes import CommandLineTooLong, popen_hidden_subprocess, run_hidden_subprocess
    command = ['cmd', '/c', 'rem', *['x' * 200] * 200]
    for launch in (popen_hidden_subprocess, run_hidden_subprocess):
        with pytest.raises(CommandLineTooLong) as caught:
            launch(command, purpose='too long')
        assert '命令太长' in str(caught.value) and '206' not in str(caught.value)


def test_new_messages_have_translations():
    root = Path(studio_render.__file__).parents[1] / 'locales'
    for language in ('en', 'ja'):
        table = json.loads((root / f'{language}.json').read_text(encoding='utf8'))
        for text in ('命令太长，系统无法启动压制程序。请把素材移到路径更短的文件夹，或分段导出后重试。',
                     '混合音轨', '检查素材', '正在检查用到的画面…', '正在分批混合音轨…', '正在混合音轨…',
                     '画面已完成，正在完成连续音轨…', '临时磁盘空间不足，无法准备混音；原成片已保留，请释放空间后重试'):
            assert table.get(text)


@pytest.fixture(scope='module')
def film(tmp_path_factory):
    """70 s, B-frames, moving picture and changing stereo sound; music is mono at another rate."""
    folder = tmp_path_factory.mktemp('film')
    movie, music = folder / 'film.mp4', folder / 'bgm.m4a'
    subprocess.run([str(FFMPEG), '-v', 'error', '-y', '-f', 'lavfi', '-i', 'testsrc2=s=160x90:r=30:d=70',
        '-f', 'lavfi', '-i', 'aevalsrc=.3*sin(2*PI*(200+9*t)*t)|.2*sin(2*PI*330*t):s=48000:d=70',
        '-c:v', 'libx264', '-preset', 'veryfast', '-g', '60', '-bf', '2', '-c:a', 'aac', str(movie)], check=True, timeout=60)
    subprocess.run([str(FFMPEG), '-v', 'error', '-y', '-f', 'lavfi', '-i', 'sine=f=440:r=44100:d=40',
                    '-c:a', 'aac', str(music)], check=True, timeout=60)
    return movie, music


def pcm(path):
    import numpy as np
    raw = subprocess.run([str(FFMPEG), '-v', 'error', '-i', str(path), '-map', '0:a', '-f', 'f32le', '-ac', '2', '-ar', '48000', '-'],
                         check=True, capture_output=True, timeout=60).stdout
    return np.frombuffer(raw, dtype='<f4')


@needs_ffmpeg
def test_sound_summed_in_groups_is_the_same_sound(tmp_path, film):
    import numpy as np
    from twobyteasr.exports.audio_batches import grouped_layers
    from twobyteasr.exports.audio_export import compile_audio_mix
    movie, music = film
    graph = cut_graph(movie, 90, clip_ms=333, step_ms=701, music=music, fps=30)
    for i, layer in enumerate(graph['audio_mix'][:-1]):
        layer.update(gain_db=-6. + i % 5, project_gain_db=-1.5, timeline_out_ms=layer['timeline_out_ms'] + 40 * (i % 3 == 0),
                     source_out_ms=layer['source_out_ms'] + 40 * (i % 3 == 0))
    job = replace(direct_job(graph, tmp_path / 'o.mp4'), start_seconds=.25, duration_seconds=29.)

    def render(layers, name):
        inputs, filters, label = compile_audio_mix(FFMPEG, job, layers, input_offset=0)
        target = tmp_path / name
        script = tmp_path / (name + '.ffgraph')
        script.write_text(';'.join(filters), encoding='utf8')
        subprocess.run([str(FFMPEG), '-v', 'error', '-y', *inputs, '-/filter_complex', str(script), '-map', label,
                        '-c:a', 'pcm_f32le', str(target)], check=True, timeout=60)
        return inputs.count('-i'), pcm(target)
    events = []
    before, old = render(graph['audio_mix'], 'old.wav')
    after, new = render(grouped_layers(FFMPEG, job, graph['audio_mix'], tmp_path, progress=events.append), 'new.wav')
    assert before > 80 and after <= 4
    assert len(old) == len(new) == round(29 * 48000) * 2
    assert np.abs(old - new).max() < 1e-6 and np.abs(old).max() > .05
    percents = [float(e['percent']) for e in events]
    assert percents == sorted(percents) and events[0]['stage_label'] == '混合音轨'


def frame_hashes(path):
    rows = subprocess.run([str(FFMPEG), '-v', 'error', '-i', str(path), '-map', '0:v', '-f', 'framemd5', '-'],
                          check=True, capture_output=True, text=True, timeout=60).stdout
    return [line.split(',')[-1].strip() for line in rows.splitlines() if line and not line.startswith('#')]


@needs_ffmpeg
def test_split_export_has_the_frames_and_sound_of_one_command(tmp_path, film, monkeypatch):
    import numpy as np
    from twobyteasr.exports import audio_batches, command_budget
    movie, music = film
    graph = cut_graph(movie, 24, clip_ms=517, step_ms=2003, music=music, fps=30, layers=3)
    graph.update(width=160, height=90)
    graph['video_tracks'][1]['clips'][2].update(timeline_in_ms=4000, timeline_out_ms=11000, source_out_ms=7000)
    settings = dict(quality=1, quality_mode='cq', width=160, height=90)
    one = direct_job(graph, tmp_path / 'one.mp4', **settings)
    studio_render.run_render_job(FFMPEG, one)
    commands, events = [], []
    monkeypatch.setattr(command_budget, 'command_line_limit', lambda: 6000)
    monkeypatch.setattr(command_budget.split_ranges, '__kwdefaults__', dict(budget=1800))
    monkeypatch.setattr(audio_batches, 'GROUP_LAYERS', 6)
    split = direct_job(copy.deepcopy(graph), tmp_path / 'split.mp4', **settings)
    studio_render.run_render_job(FFMPEG, split, progress=events.append,
                                 trace=lambda name, value: commands.append(name))
    assert commands.count('parallel_video_command') >= 3
    a, b = frame_hashes(one.output_path), frame_hashes(split.output_path)
    assert len(a) == len(b) == 373          # ceil(24 * 0.517 s * 30)
    old, new = pcm(one.output_path), pcm(split.output_path)
    assert abs(len(old) - len(new)) <= 2048
    size = min(len(old), len(new)) - 4096
    assert np.abs(old[:size] - new[:size]).max() < .02
    pictures = [subprocess.run([str(FFMPEG), '-v', 'error', '-i', p, '-f', 'rawvideo', '-pix_fmt', 'gray', '-'],
                               check=True, capture_output=True, timeout=60).stdout for p in (one.output_path, split.output_path)]
    a, b = (np.frombuffer(p, dtype=np.uint8).reshape(-1, 90, 160).astype(int) for p in pictures)
    assert np.abs(a - b).mean(axis=(1, 2)).max() < 1.5      # the same picture in every frame, joins included
    from twobyteasr.exports.export_progress import ExportProgress
    meter = ExportProgress(split.duration_seconds)
    percents = [meter.update(dict(event))[0] for event in events if event.get('stage')]
    assert percents == sorted(percents)
    assert {'混合音轨', '封装文件'} <= {event.get('stage_label') for event in events}
    assert sorted(p.name for p in tmp_path.iterdir() if p.is_dir()) == []


@needs_ffmpeg
def test_sound_only_and_frame_by_frame_exports_group_their_sound_too(tmp_path, film, monkeypatch):
    from twobyteasr.exports import audio_batches, command_budget, video_export
    from twobyteasr.exports.audio_delivery import run_audio_job
    from twobyteasr.system.processes import command_line_length
    movie, music = film
    graph = cut_graph(movie, 60, clip_ms=100, step_ms=700, music=music, fps=30)
    launched, real = [], subprocess.Popen

    class Watched(real):
        def __init__(self, args, *rest, **options):
            launched.append(command_line_length(args))
            super().__init__(args, *rest, **options)
    monkeypatch.setattr(audio_batches, 'GROUP_LAYERS', 16)     # as small as the test's limit
    sounds = {}
    for limit in (None, 6000):
        if limit:
            monkeypatch.setattr(command_budget, 'command_line_limit', lambda: limit)
            monkeypatch.setattr(subprocess, 'Popen', Watched)
        settings = RenderSettings(output_kind='audio', container='wav', audio_bit_depth=32)
        target = tmp_path / f'only-{limit}.wav'
        run_audio_job(FFMPEG, RenderJob('', '', str(target), settings, duration_seconds=6.,
                                        audio_graph=dict(segments=graph['audio_mix'])))
        raster = replace(direct_job(graph, tmp_path / 'r.mp4'), direct_video_graph=None, video_graph=graph)
        track = video_export._render_audio_track(FFMPEG, raster, tmp_path / f'raster-{limit}.wav')
        sounds[limit] = Path(target), track
    assert launched and max(launched) < 6000
    monkeypatch.setattr(subprocess, 'Popen', real)
    import numpy as np
    for old, new in zip(sounds[None], sounds[6000]):
        old, new = pcm(old), pcm(new)
        assert len(old) == len(new) and np.abs(old - new).max() < 1e-4      # one step of 16-bit PCM
    assert not [p for p in tmp_path.iterdir() if p.is_dir()]


@needs_ffmpeg
def test_cancel_during_the_sound_groups_is_quick_and_leaves_nothing(tmp_path, film, monkeypatch):
    from twobyteasr.exports import command_budget
    movie, music = film
    graph = cut_graph(movie, 60, clip_ms=900, step_ms=1000, music=music, fps=30)
    graph.update(width=160, height=90)
    monkeypatch.setattr(command_budget, 'command_line_limit', lambda: 5000)
    stop, pressed = threading.Event(), []

    def progress(payload):
        if payload.get('stage_label') == '混合音轨' and not stop.is_set():
            pressed.append(time.monotonic())
            stop.set()
    with pytest.raises(InterruptedError):
        studio_render.run_render_job(FFMPEG, direct_job(graph, tmp_path / 'c.mp4', width=160, height=90),
                                     progress=progress, cancelled=stop.is_set)
    assert time.monotonic() - pressed[0] < 1.
    assert list(tmp_path.iterdir()) == []


@pytest.fixture
def no_disk_cache(monkeypatch):
    from twobyteasr.exports import export_index_cache
    saved = []
    monkeypatch.setattr(export_index_cache, 'restore', lambda key: None)
    monkeypatch.setattr(export_index_cache, 'save', lambda key, value: saved.append(key))
    # The packet table of the whole file answers first (test_packet_index_20261223). These
    # tests are about a file whose table was wrong once, where the pictures are decoded.
    monkeypatch.setattr(export_media, '_packet_index', lambda *args: None)
    export_media._PROBE_CACHE.clear()
    yield saved
    export_media._PROBE_CACHE.clear()


def count_decoded(monkeypatch):
    from twobyteasr.playback import video_decode_worker
    original, seen = video_decode_worker.decode_skipping_damaged, []

    def counted(*args):
        for frame in original(*args):
            seen.append(frame.pts)
            yield frame
    monkeypatch.setattr(video_decode_worker, 'decode_skipping_damaged', counted)
    return seen


@needs_ffmpeg
def test_media_check_decodes_only_what_the_export_uses(film, monkeypatch, no_disk_cache):
    movie, _ = film
    whole = export_media.probe_media(FFMPEG, movie)
    assert len(no_disk_cache) == 1
    export_media._PROBE_CACHE.clear()
    decoded, reports = count_decoded(monkeypatch), []
    part = export_media.probe_media(FFMPEG, movie, ranges=[(10., 12.), (40.5, 41.)], report=reports.append)
    assert len(decoded) < 400 < len(whole.pts) == 2100
    assert (part.pts, part.origin, part.time_base, part.fps) == (whole.pts, whole.origin, whole.time_base, whole.fps)
    assert part.last == whole.last and part.target(1000) == whole.target(1000)
    assert len(no_disk_cache) == 1      # an index proven only for these ranges never enters the disk cache
    assert reports == sorted(reports) and reports[-1] == 1.
    decoder = export_media.SequentialExportDecoder(part)
    try:
        for second in (Fraction(10), Fraction(2411, 200), Fraction(41)):
            decoder.read(second)        # refuses a picture whose time differs from the index
    finally:
        decoder.close()


def break_packet(source, target, seconds):
    import av
    with av.open(str(source)) as movie:
        stream = movie.streams.video[0]
        packet = next(p for p in movie.demux(stream) if p.pts and p.pts * stream.time_base >= seconds and p.is_keyframe)
        at, size = packet.pos, packet.size
    data = bytearray(Path(source).read_bytes())
    data[at + 8:at + size] = bytes((i * 73 + 41) % 256 for i in range(size - 8))
    Path(target).write_bytes(data)


@needs_ffmpeg
def test_damage_in_a_used_range_falls_back_to_the_complete_check(tmp_path, film, no_disk_cache):
    movie, _ = film
    broken = tmp_path / 'broken.mp4'
    break_packet(movie, broken, 20)
    whole = export_media.probe_media(FFMPEG, broken)
    assert whole.rejected_packets or whole.corrupt_frames
    export_media._PROBE_CACHE.clear()
    used = export_media.probe_media(FFMPEG, broken, ranges=[(20., 23.)])
    assert (used.pts, used.rejected_packets, used.corrupt_frames) == (whole.pts, whole.rejected_packets, whole.corrupt_frames)
    # The same damage outside the export is not this export's business.
    export_media._PROBE_CACHE.clear()
    clean = export_media.probe_media(FFMPEG, broken, ranges=[(50., 52.)])
    assert not clean.rejected_packets and not clean.corrupt_frames


@needs_ffmpeg
def test_media_check_stops_at_once_and_unusual_media_is_decoded_completely(tmp_path, film, monkeypatch, no_disk_cache):
    movie, _ = film
    calls = []
    with pytest.raises(InterruptedError):
        export_media.probe_media(FFMPEG, movie, ranges=[(5., 30.)], cancelled=lambda: calls.append(1) or len(calls) > 40)
    assert len(calls) < 60
    stream = tmp_path / 'film.ts'
    subprocess.run([str(FFMPEG), '-v', 'error', '-y', '-i', str(movie), '-map', '0:v', '-c', 'copy', str(stream)], check=True, timeout=30)
    decoded = count_decoded(monkeypatch)
    index = export_media.probe_media(FFMPEG, stream, ranges=[(5., 6.)])
    assert len(decoded) == len(index.pts) >= 2099


def test_export_payload_leaves_out_what_no_export_reads(tmp_path):
    import hashlib
    from twobyteasr.exports.export_timeline import export_project_snapshot
    from twobyteasr.exports.render_queue_recovery import restart_blocker
    from twobyteasr.exports.studio_render_queue import RenderSnapshot
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, detached_snapshot_payload
    project = SubtitleProject(media=StudioMedia(path=str(tmp_path / 'film.mp4'), duration_ms=9000),
                              cues=[StudioCue('c1', 0, 1000, '你好')])
    project.studio_state.update(editor_branch_journal_v1=dict(nodes=['x' * 2_000_000]), glossary_proofread_review=dict(a=1),
                                subtitle_track_visibility=dict(main=True))
    project.generation_metadata.update(independent_asr_runs=['y' * 1_000_000], speech_coverage=dict(gaps=[]),
                                       segmentation_source_spans=dict(cues=dict(c1=[0])), translations=dict(c1='hello'))
    project.asr_evidence['c1'] = dict(words=[dict(text='你', start_ms=0, end_ms=400)])
    project.edit_history.append(dict(text='z' * 1_000_000))
    payload = detached_snapshot_payload(export_project_snapshot(project))
    snapshot = RenderSnapshot(payload)
    assert len(snapshot.encoded) < 100_000
    assert payload['studio_state']['subtitle_track_visibility'] == dict(main=True)
    assert payload['asr_evidence']      # word-timed captions are drawn from it
    # Where each caption was cut from its sentence is read before the copy is made
    # (test_export_keeps_managed_20261223, 添加标点), not by anything that draws.
    assert 'segmentation_source_spans' not in payload['generation_metadata']
    assert payload['generation_metadata']['translations'] == dict(c1='hello')
    # The project itself keeps everything, and the payload still opens as a project.
    assert 'editor_branch_journal_v1' in project.studio_state and project.edit_history
    assert project.generation_metadata['independent_asr_runs']
    again = SubtitleProject.from_dict(json.loads(snapshot.encoded))
    assert [cue.id for cue in again.cues] == ['c1'] and again.edit_history == []
    revision = 'sha256:' + hashlib.sha256(snapshot.encoded).hexdigest()
    assert revision == 'sha256:' + hashlib.sha256(RenderSnapshot(copy.deepcopy(payload)).encoded).hexdigest()
    assert callable(restart_blocker)


def test_steps_of_one_stage_never_move_its_bar_back():
    from twobyteasr.exports.export_progress import rising
    seen = []
    first, second = rising(seen.append, 0, 60), rising(seen.append, 60, 100)
    for report, values in ((first, (0, 50, 20, 100)), (second, (0, 100))):
        for value in values:
            report(dict(stage='prepare_project', percent=str(value)))
    percents = [float(row['percent']) for row in seen]
    assert percents == sorted(percents) and percents[-1] == 100 and max(percents[:4]) == 60
    assert rising(None) is None


@pytest.fixture(scope='module')
def stereo(film, tmp_path_factory):
    """The film again, tagged BT.709, with something only on the left."""
    target = tmp_path_factory.mktemp('stereo') / 'left.mp4'
    subprocess.run([str(FFMPEG), '-v', 'error', '-y', '-i', str(film[0]), '-f', 'lavfi', '-i', 'aevalsrc=.3*sin(2*PI*300*t)|0:s=48000:d=60',
                    '-map', '0:v', '-map', '1:a', '-t', '60', '-c:v', 'libx264', '-preset', 'ultrafast', '-g', '60', '-pix_fmt', 'yuv420p', '-vf',
                    'setparams=colorspace=bt709:color_primaries=bt709:color_trc=bt709:range=tv', '-c:a', 'aac', str(target)],
                   check=True, timeout=60)
    return target


@needs_ffmpeg
@pytest.mark.parametrize('mono', ['long and first', 'short and earliest in its group'])
def test_a_mono_sound_does_not_make_the_grouped_film_mono(tmp_path, film, stereo, monkeypatch, mono):
    import numpy as np
    from twobyteasr.exports import audio_batches
    from twobyteasr.exports.audio_export import compile_audio_mix
    one = tmp_path / 'mono.wav'
    subprocess.run([str(FFMPEG), '-v', 'error', '-y', '-f', 'lavfi', '-i', 'sine=f=440:r=44100:d=70', '-ac', '1', str(one)], check=True, timeout=60)
    clips, step = (140, 400) if mono == 'long and first' else (40, 900)
    graph = cut_graph(stereo, clips, clip_ms=500, step_ms=step, fps=30)
    begin, length = (0, clips * 500) if mono == 'long and first' else (4990, 400)
    graph['audio_mix'].append(dict(graph['audio_mix'][0], source_path=str(one), source_in_ms=0, source_out_ms=length,
                                   timeline_in_ms=begin, timeline_out_ms=begin + length))
    monkeypatch.setattr(audio_batches, 'GROUP_LAYERS', 10)
    job = direct_job(graph, tmp_path / 'o.mp4')
    layers = audio_batches.grouped_layers(FFMPEG, job, graph['audio_mix'], tmp_path)
    sounds = []
    for name, rows in (('old', graph['audio_mix']), ('new', layers)):
        inputs, filters, label = compile_audio_mix(FFMPEG, job, rows, input_offset=0)
        script = tmp_path / f'{name}.ffgraph'
        script.write_text(';'.join(filters), encoding='utf8')
        subprocess.run([str(FFMPEG), '-v', 'error', '-y', *inputs, '-/filter_complex', str(script), '-map', label,
                        '-c:a', 'pcm_f32le', str(tmp_path / f'{name}.wav')], check=True, timeout=90)
        sounds.append(pcm(tmp_path / f'{name}.wav').reshape(-1, 2))
    assert np.abs(sounds[0] - sounds[1]).max() < 1e-6
    left, right = np.sqrt((sounds[1] ** 2).mean(axis=0))
    assert left > right * 1.5


@needs_ffmpeg
def test_recordings_with_different_colour_tags_can_be_split(tmp_path, film, stereo, monkeypatch):
    import numpy as np
    from twobyteasr.exports import command_budget
    graph = cut_graph(stereo, 24, clip_ms=500, step_ms=900, fps=30)
    graph.update(width=160, height=90)
    graph['media_pool'].append(dict(asset_id='plain', canonical_source=str(film[0]), video_metadata=dict(has_video=True)))
    for clip in graph['video_tracks'][0]['clips'][12:]:
        clip['asset_id'] = 'plain'
    settings = dict(quality=1, quality_mode='cq', width=160, height=90, audio_codec='none')
    one = direct_job(graph, tmp_path / 'one.mp4', **settings)
    studio_render.run_render_job(FFMPEG, one)
    monkeypatch.setattr(command_budget, 'command_line_limit', lambda: 4000)
    monkeypatch.setattr(command_budget.split_ranges, '__kwdefaults__', dict(budget=1800))
    commands = []
    split = direct_job(copy.deepcopy(graph), tmp_path / 'new folder' / 'split.mp4', **settings)
    studio_render.run_render_job(FFMPEG, split, trace=lambda name, value: commands.append(name))
    assert commands.count('parallel_video_command') >= 2
    pictures = [np.frombuffer(subprocess.run([str(FFMPEG), '-v', 'error', '-i', p, '-f', 'rawvideo', '-pix_fmt', 'yuv420p', '-'],
                check=True, capture_output=True, timeout=60).stdout, dtype=np.uint8).reshape(-1, 90 * 160 * 3 // 2).astype(int)
                for p in (one.output_path, split.output_path)]
    assert np.abs(pictures[0] - pictures[1]).mean(axis=1).max() < 1.5
    import av
    tags = []
    for path in (one.output_path, split.output_path):
        with av.open(str(path)) as file:
            codec = file.streams.video[0].codec_context
            tags.append((codec.color_range, codec.colorspace, codec.color_primaries, codec.color_trc))
    assert tags[0] == tags[1]


def test_effects_are_drawn_before_the_length_of_their_command_is_judged():
    from twobyteasr.exports.command_budget import overflows
    graph = cut_graph('D:/' + 'x' * 60 + '.mp4', 150)
    for clip in graph['video_tracks'][0]['clips']:
        clip['effects'] = dict(blur=dict(enabled=True))
    assert not overflows('ffmpeg', direct_job(graph, 'o.mp4'))



def test_wide_mix_groups_even_when_external_graph_alone_would_fit(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from twobyteasr.exports import command_budget, audio_batches
    job = SimpleNamespace(output_path=str(tmp_path / 'movie.mp4'))
    rows = [dict(source_path=f'input-{i}.mp4', playback_rate=1.) for i in range(150)]
    def build(layers):
        args = [part for layer in layers for part in ('-i', layer['source_path'])]
        return ['ffmpeg', *args, '-filter_complex', 'anull,' * 6000 + 'anull']
    monkeypatch.setattr(command_budget, 'command_line_limit', lambda: 32767)
    monkeypatch.setattr(audio_batches, 'grouped_layers', lambda *a, **kw: rows[:2])
    with command_budget.fitted_command(FFMPEG, job, build, rows) as compact:
        assert compact.count('-i') == 2
        assert Path(compact[-1]).is_file()
    assert not Path(compact[-1]).exists()
