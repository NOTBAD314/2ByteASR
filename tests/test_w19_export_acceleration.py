"""W19 split-command resource admission, discovery scope, mixing order and presentation."""
from concurrent.futures import ThreadPoolExecutor
from contextvars import ContextVar
from pathlib import Path
from subprocess import CompletedProcess
import threading
import time
from types import SimpleNamespace

import pytest

from twobyteasr.exports import audio_batches, export_acceleration, export_run_log, studio_render
from twobyteasr.exports.export_probes import ExportProbes
from twobyteasr.exports.parallel_export_policy import parallel_decision
from twobyteasr.exports.parallel_video_export import frame_partitions
from twobyteasr.exports.command_budget import split_ranges
from tests.test_export_long_projects import cut_graph, direct_job

GIB = 1 << 30


@pytest.fixture
def session(tmp_path, monkeypatch):
    binary = tmp_path/'ffmpeg.exe'
    binary.write_bytes(b'engine')
    probe = tmp_path/'ffprobe.exe'
    probe.write_bytes(b'probe')
    media = tmp_path/'sound.mp4'
    media.write_bytes(b'original')
    log = SimpleNamespace(probes=ExportProbes())
    calls = []
    def run(command, **kw):
        calls.append(command)
        time.sleep(.01)
        return CompletedProcess(command, 0, ' V..... h264_nvenc description' if '-encoders' in command else '1', '')
    monkeypatch.setattr(export_run_log, 'current_export_log', lambda: log)
    monkeypatch.setattr(studio_render, '_run_probe', run)
    return binary, media, log, calls


def test_one_query_across_threads_and_fresh_results_after_mutation_or_new_job(session):
    binary, media, log, calls = session
    with ThreadPoolExecutor(6) as pool:
        assert all(pool.map(lambda _: studio_render.media_has_audio(binary, media), range(12)))
    assert len(calls) == 1
    media.write_bytes(b'another file')
    assert studio_render.media_has_audio(binary, media)
    log.probes = ExportProbes()
    assert studio_render.media_has_audio(binary, media)
    assert len(calls) == 3
    log.probes.remember_pcm(media)
    assert studio_render.media_has_audio(binary, media)
    assert len(calls) == 3
    media.write_bytes(b'replaced')
    assert studio_render.media_has_audio(binary, media)
    assert len(calls) == 4


def test_capability_answers_are_bound_to_engine_version_and_export(session):
    binary, _, log, calls = session
    def scan():
        assert 'h264_nvenc' in studio_render.available_encoders(binary)
        assert studio_render.probe_encoder(str(binary), 'h264_nvenc')
    scan()
    scan()
    assert len(calls) == 2
    binary.write_bytes(b'new ffmpeg executable')
    scan()
    assert len(calls) == 4
    log.probes = ExportProbes()
    scan()
    assert len(calls) == 6


def test_probe_cancellation_and_errors_are_never_cached(session, monkeypatch):
    binary, media, _, calls = session
    with pytest.raises(InterruptedError):
        studio_render.media_has_audio(binary, media, cancelled=lambda: True)
    assert not calls
    def first_bad(command, **kw):
        calls.append(command)
        return CompletedProcess(command, 1, '', 'busy') if len(calls) == 1 else CompletedProcess(command, 0, '1', '')
    monkeypatch.setattr(studio_render, '_run_probe', first_bad)
    assert not studio_render.media_has_audio(binary, media)
    assert studio_render.media_has_audio(binary, media)
    assert len(calls) == 2
    with pytest.raises(InterruptedError):
        studio_render.media_has_audio(binary, media, cancelled=lambda: True)


def test_cancelled_waiter_does_not_cancel_the_owner(session, monkeypatch):
    binary, media, _, _ = session
    ready, release, stopped = (threading.Event() for _ in range(3))
    def wait(command, **kw):
        ready.set()
        assert release.wait(3)
        return CompletedProcess(command, 0, '1', '')
    monkeypatch.setattr(studio_render, '_run_probe', wait)
    with ThreadPoolExecutor(2) as pool:
        owner = pool.submit(studio_render.media_has_audio, binary, media)
        assert ready.wait(2)
        waiter = pool.submit(studio_render.media_has_audio, binary, media, cancelled=stopped.is_set)
        stopped.set()
        try:
            with pytest.raises(InterruptedError):
                waiter.result(1)
        finally:
            release.set()
        assert owner.result(2) and studio_render.media_has_audio(binary, media)


def test_pending_turbo_only_waits_in_worker_and_cancel_does_not_stop_shared_scan(tmp_path, monkeypatch):
    ffmpeg = tmp_path/'ffmpeg.exe'
    key = (str(tmp_path/'cache'), str(ffmpeg.resolve()))
    done, joined, cancel = (threading.Event() for _ in range(3))
    class Scan:
        def is_alive(self):
            return not done.is_set()
        def join(self, seconds):
            assert threading.current_thread() is not threading.main_thread()
            joined.set()
            done.wait(seconds)
    monkeypatch.setattr(studio_render, '_capability_cache_path', lambda: tmp_path/'cache')
    monkeypatch.setattr(studio_render, '_ENCODER_SCANS', {key: (Scan(), [])})
    monkeypatch.setattr(studio_render, 'cached_encoder_choices',
                        lambda *_: ['h264_nvenc', 'libx264'] if done.is_set() else None)
    assert not studio_render.pending_auto_nvenc(ffmpeg)
    with ThreadPoolExecutor(1) as pool:
        first = pool.submit(studio_render.pending_auto_nvenc, ffmpeg, cancel.is_set)
        assert joined.wait(2)
        cancel.set()
        with pytest.raises(InterruptedError):
            first.result(2)
        assert not done.is_set()
        joined.clear()
        second = pool.submit(studio_render.pending_auto_nvenc, ffmpeg)
        assert joined.wait(2)
        done.set()
        assert second.result(2)


def test_ineligible_packet_route_is_not_an_encoder_failure():
    from twobyteasr.exports.precise_export import FullEncodeRequired, picture_parts
    graph = cut_graph('source.mp4', 252, clip_ms=5000)
    job = direct_job(graph, 'output.mp4', encoder='h264_nvenc', preset='p2')
    job.ass_path = 'burn.ass'
    with pytest.raises(FullEncodeRequired, match='字幕烧录'):
        picture_parts(job, graph)
    job.ass_path = ''
    graph['video_tracks'][0]['clips'][3]['timeline_in_ms'] += 100
    with pytest.raises(FullEncodeRequired, match='空隙'):
        picture_parts(job, graph)


@pytest.fixture
def split(tmp_path, monkeypatch):
    import psutil
    from twobyteasr.exports import static_caption_fallback, lane_budget
    from twobyteasr.system import memory_budget
    device = dict(device='test', driver='1', free_vram_bytes=14*GIB, total_vram_bytes=16*GIB,
                  gpu_percent=1, encoder_percent=0, decoder_percent=0)
    memory = dict(available=32*GIB, commit_available=32*GIB)
    monkeypatch.setattr(lane_budget, 'settled', lambda observe, requested: device.copy())
    monkeypatch.setattr(export_acceleration, 'history_key', lambda *a: 'history')
    monkeypatch.setattr(export_acceleration, 'read_history', lambda *a: {})
    monkeypatch.setattr(psutil, 'cpu_percent', lambda **kw: 6)
    monkeypatch.setattr(psutil, 'virtual_memory', lambda: SimpleNamespace(available=32*GIB))
    monkeypatch.setattr(static_caption_fallback, 'physical_cores', lambda: 16)
    monkeypatch.setattr(memory_budget, 'memory_status', lambda: memory.copy())
    monkeypatch.setattr('shutil.disk_usage', lambda *_: SimpleNamespace(free=128*GIB))
    graph = cut_graph('C:/'+'s'*97+'.mp4', 252, clip_ms=5000, step_ms=6200)
    graph['media_pool'][0]['video_metadata'].update(width=1920, height=1080)
    job = direct_job(graph, tmp_path/'film.mp4', encoder='h264_nvenc', preset='p2')
    job.export_context.update(_split_command=True, parallel_segments=0)
    return job, memory, device


def test_new_workers_do_not_change_frame_partitions(split):
    job, _, _ = split
    decision = parallel_decision(job, 'ffmpeg')
    assert decision['segments'] == decision['split_limits']['ranges'] == 4
    old = split_ranges(job, frame_partitions(1260, 60, 2))
    assert old != frame_partitions(1260, 60, 4)
    assert old == list(decision['split_ranges'])
    assert old[0][0] == 0 and old[-1][1] == 75600
    assert all(a[1] == b[0] for a, b in zip(old, old[1:]))


@pytest.mark.parametrize('wanted', [1, 2, 3, 4, 6])
def test_respect_the_users_upper_bound(split, wanted):
    job, _, _ = split
    job.export_context['parallel_segments'] = wanted
    assert parallel_decision(job, 'ffmpeg')['segments'] == min(wanted, 4)


@pytest.mark.parametrize('case', ['ram', 'commit', 'card', 'load', 'cpu', 'history', 'no_split',
                                  'unknown_size', 'large_source', 'non_p2', 'incremental', 'masked'])
def test_conservative_capacity_with_other_workloads(split, monkeypatch, case):
    import psutil
    job, memory, device = split
    if case == 'ram':
        memory['available'] = 8*GIB
    elif case == 'commit':
        memory['commit_available'] = 6*GIB
    elif case == 'card':
        device['free_vram_bytes'] = 4*GIB
    elif case == 'load':
        device['decoder_percent'] = 72
    elif case == 'cpu':
        monkeypatch.setattr(psutil, 'cpu_percent', lambda **kw: 81)
    elif case == 'history':
        monkeypatch.setattr(export_acceleration, 'read_history', lambda *_: {'samples': {'2':[80], '4':[98]}})
    elif case == 'no_split':
        job.export_context.pop('_split_command')
    elif case == 'unknown_size':
        job.direct_video_graph['media_pool'][0]['video_metadata'].pop('width')
    elif case == 'large_source':
        job.direct_video_graph['media_pool'][0]['video_metadata'].update(width=3840, height=2160)
    elif case == 'non_p2':
        job.settings.preset = 'p4'
    elif case == 'incremental':
        job.settings.incremental = True
    elif case == 'masked':
        job.direct_video_graph['video_tracks'][0]['clips'][0]['effects'] = {'redactions': [{'enabled': True}]}
    assert 1 <= parallel_decision(job, 'ffmpeg')['segments'] <= 2


def test_batch_workers_keep_order_context_master_gain_and_monotonic_progress(tmp_path, monkeypatch):
    from twobyteasr.exports import audio_export
    from twobyteasr.rendering import advanced_renderer
    monkeypatch.setattr(audio_batches, 'GROUP_LAYERS', 1)
    monkeypatch.setattr(audio_batches, '_batch_workers', lambda *a: 2)
    monkeypatch.setattr(audio_batches, 'mix_layout', lambda *a, **k: 'stereo')
    monkeypatch.setattr(audio_export, 'compile_audio_mix', lambda *a, **k: ([], ['anull'], '[out]'))
    job = direct_job(cut_graph('sound.mp4', 4), tmp_path/'test.mp4')
    layers = job.direct_video_graph['audio_mix']
    for layer in layers:
        layer['project_gain_db'] = -4.
    mark = ContextVar('test')
    mark.set('H')
    main = threading.current_thread()
    release = threading.Event()
    events, order = [], []
    def process(cmd, *, on_line, cancelled, purpose):
        assert mark.get() == 'H' and purpose == 'export audio batch'
        number = int(Path(cmd[-1]).stem[-4:])
        if number == 1:
            assert release.wait(2)
        on_line('out_time_us=600000')
        on_line('out_time_us=200000')
        order.append(number)
        if number == 2:
            release.set()
        return 0, ''
    def progress(row):
        assert threading.current_thread() is main
        events.append(float(row['percent']))
    monkeypatch.setattr(advanced_renderer, '_run_streaming_process', process)
    result = audio_batches.grouped_layers('ffmpeg', job, layers, tmp_path, progress=progress)
    assert order[0] == 2 and sorted(order) == [1, 2, 3, 4]
    assert [item['timeline_in_ms'] for item in result] == [0, 1000, 2000, 3000]
    assert all(item['project_gain_db'] == -4 and item['channel_layout'] == 'stereo' for item in result)
    assert events == sorted(events) and events[-1] == 100.


def test_audio_worker_failure_stops_other_children_and_propagates_the_cause(tmp_path, monkeypatch):
    from twobyteasr.exports import audio_export
    from twobyteasr.rendering import advanced_renderer
    monkeypatch.setattr(audio_batches, 'GROUP_LAYERS', 1)
    monkeypatch.setattr(audio_batches, '_batch_workers', lambda *a: 2)
    monkeypatch.setattr(audio_batches, 'mix_layout', lambda *a, **k: 'mono')
    monkeypatch.setattr(audio_export, 'compile_audio_mix', lambda *a, **k: ([], ['anull'], '[out]'))
    started, stopped = threading.Event(), threading.Event()
    def process(cmd, *, cancelled, **kw):
        if cmd[-1].endswith('0001.w64'):
            assert started.wait(2)
            raise OSError('batch one failed')
        started.set()
        until = time.monotonic()+2
        while not cancelled() and time.monotonic() < until:
            time.sleep(.01)
        if cancelled():
            stopped.set()
        return 1, 'late'
    monkeypatch.setattr(advanced_renderer, '_run_streaming_process', process)
    job = direct_job(cut_graph('example.mp4', 2), tmp_path/'output.mp4')
    with pytest.raises(OSError, match='batch one failed'):
        audio_batches.grouped_layers('ffmpeg', job, job.direct_video_graph['audio_mix'], tmp_path)
    assert stopped.is_set()


def test_large_audio_batches_respect_commit_and_drive_type(monkeypatch, tmp_path):
    from twobyteasr.system import memory_budget
    from twobyteasr.exports import cuda_effect_route
    meta = dict(available=32*GIB, commit_available=32*GIB)
    monkeypatch.setattr(memory_budget, 'memory_status', lambda: meta)
    monkeypatch.setattr('os.cpu_count', lambda: 16)
    monkeypatch.setattr(cuda_effect_route, '_fixed_disk', lambda _: True)
    groups = [[{'source_path': str(tmp_path/'in.mp4')}]*48]*6
    assert audio_batches._batch_workers(groups, tmp_path, GIB//4) == 4
    meta['commit_available'] = 2*GIB
    assert audio_batches._batch_workers(groups, tmp_path, GIB//4) == 1
    meta['commit_available'] = 32*GIB
    monkeypatch.setattr(cuda_effect_route, '_fixed_disk', lambda _: False)
    assert audio_batches._batch_workers(groups, tmp_path, GIB//4) == 1
