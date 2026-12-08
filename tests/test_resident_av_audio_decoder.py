"""2026-12-06 root cause D: resident in-process (PyAV) audio decoding.

A same-file seek reuses the opened container instead of killing one FFmpeg
process and starting another. These tests pin sample accuracy against a
whole-file decode, the zero-subprocess seek path and its latency, the FFmpeg
fallback rules, handle release, hot-path telemetry and the contiguous-cut
passthrough.
"""
from __future__ import annotations

import os
import statistics
import subprocess
import threading
import time
from types import SimpleNamespace

import numpy as np
import pytest
from PySide6.QtCore import QCoreApplication

pytest.importorskip('av')


@pytest.fixture(scope='module')
def app():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


@pytest.fixture(scope='module')
def media(tmp_path_factory):
    from twobyteasr.playback.audio_engine import studio_ffmpeg_path
    ffmpeg = studio_ffmpeg_path()
    if not ffmpeg.is_file():
        pytest.skip('Local FFmpeg not available')
    folder = tmp_path_factory.mktemp('resident-av')
    made = {}
    for name, extra in (('aac44.mp4', ['-ar', '44100', '-c:a', 'aac']), ('aac48.m4a', ['-ar', '48000', '-c:a', 'aac']),
                        ('flac48.flac', ['-ar', '48000', '-c:a', 'flac'])):
        path = folder / name
        subprocess.run([str(ffmpeg), '-v', 'error', '-y', '-f', 'lavfi', '-i', 'anoisesrc=d=6:c=pink:a=0.5:seed=5',
                        '-ac', '2', *extra, str(path)], check=True, timeout=60)
        made[name] = str(path)
    return made


def _spec():
    from PySide6.QtMultimedia import QAudioFormat
    from twobyteasr.playback.audio_engine import AudioOutputSpec
    return AudioOutputSpec(48000, 2, QAudioFormat.SampleFormat.Float, 4, 'f32le')


def _read_all(lane):
    parts = []
    while True:
        block = lane.read(4096)
        if not len(block):
            break
        parts.append(block)
    return np.concatenate(parts) if parts else np.zeros((0, lane.channels), dtype=np.float32)


def _lag(a, b):
    count = min(len(a), len(b))
    corr = np.correlate(a[:count].astype(float), b[:count].astype(float), 'full')
    return int(corr.argmax()) - (count - 1)


@pytest.mark.parametrize('name', ['aac44.mp4', 'aac48.m4a', 'flac48.flac'])
def test_seek_is_sample_exact_against_whole_file_decode(media, name):
    from twobyteasr.playback.av_audio_decoder import AvLane, AvSourceCache
    cache = AvSourceCache()
    source = cache.acquire(media[name], 0)
    truth = _read_all(AvLane(source, source_ms=0, seek_ms=None, duration_ms=None, sample_rate=48000, channels=2))
    assert abs(len(truth) - 6 * 48000) < 4800
    for ms in (100, 260, 1234, 4000, 5500, 700):        # forward and backward on one container
        lane = AvLane(source, source_ms=ms, seek_ms=None if ms < 250 else ms, duration_ms=300,
                      sample_rate=48000, channels=2)
        ours = _read_all(lane)
        assert len(ours) == 14400 and lane.done()
        expected = truth[ms * 48:ms * 48 + 14400]
        assert _lag(ours[:, 0], expected[:, 0]) == 0, (name, ms)
        # After the codec's first frame the samples are the same decode.
        assert float(np.abs(ours[2400:] - expected[2400:]).mean()) < 0.02, (name, ms)
    cache.release(source)
    assert cache.opened == 1 and cache.idle_count() == 1
    cache.close_all()
    assert cache.idle_count() == 0


def test_cache_is_bounded_reuses_and_releases_file_handles(media, tmp_path):
    import shutil
    from twobyteasr.playback.av_audio_decoder import AvSourceCache
    paths = []
    for index in range(3):
        path = tmp_path / f'copy{index}.flac'
        shutil.copyfile(media['flac48.flac'], path)
        paths.append(str(path))
    cache = AvSourceCache(limit=2)
    for path in paths:
        cache.release(cache.acquire(path, 0))
    assert cache.idle_count() == 2 and cache.opened == 3
    os.remove(paths[0])                                  # evicted: handle already closed
    again = cache.acquire(paths[2], 0)
    assert cache.reused == 1
    cache.release(again)
    cache.release(cache.acquire(paths[1], 0), broken=True)
    assert cache.idle_count() == 1
    cache.close_all()
    for path in paths[1:]:
        os.remove(path)                                  # no leaked handle keeps the file locked
    with pytest.raises(Exception):
        cache.acquire(str(tmp_path / 'missing.flac'), 0)


def _worker(app):
    from twobyteasr.playback.audio_engine import _AudioEngineWorker, _PcmRingDevice, studio_ffmpeg_path
    worker = _AudioEngineWorker(studio_ffmpeg_path())
    worker._output_spec = _spec()
    worker.device = _PcmRingDevice(sample_format=worker._output_spec.sample_format,
                                   capacity_bytes=worker._output_spec.bytes_per_second)
    return worker


def test_only_the_plain_case_decodes_in_process(app, media):
    from twobyteasr.playback.avsync import AVSyncMap
    worker = _worker(app)
    path = media['aac48.m4a']
    worker._source_path, worker._source_start_ms, worker._source_out_ms = path, 1500, 2500
    assert worker._av_lane_specs() == [dict(path=path, stream_index=0, source_ms=1500, seek_ms=1500, duration_ms=1000)]
    worker._source_start_ms = 100
    assert worker._av_lane_specs()[0]['seek_ms'] is None             # head: decode from the first sample
    worker._effective_rate = 1.5
    assert worker._av_lane_specs() is None                           # speed change -> FFmpeg atempo
    worker._effective_rate = 1.0
    worker._stream_start_ms = 3000.
    assert worker._av_lane_specs() is None                           # late stream lead -> FFmpeg adelay
    worker._stream_start_ms = 0.
    worker._av_rejected.add(path)
    assert worker._av_lane_specs() is None                           # a file PyAV failed on stays on FFmpeg
    worker._av_rejected.clear()
    worker._av_sync_map = SimpleNamespace(is_identity=False)
    assert worker._av_lane_specs() is None                           # gappy recording -> FFmpeg
    worker._av_sync_map = AVSyncMap.identity() if hasattr(AVSyncMap, 'identity') else None
    assert worker._av_lane_specs() is not None
    worker._mix_layers = ({'source_path': path, 'source_ms': 500, 'source_out_ms': 900, 'track_id': 'A1'},
                          {'source_path': media['flac48.flac'], 'source_ms': 0, 'playback_rate': 2.0, 'track_id': 'A2'})
    assert worker._av_lane_specs() is None                           # one retimed lane keeps the whole mix on FFmpeg
    worker._mix_layers = tuple({**item, 'playback_rate': 1.0} for item in worker._mix_layers)
    assert [item['duration_ms'] for item in worker._av_lane_specs()] == [400, None]


def test_unreadable_file_is_refused_and_remembered(app, tmp_path):
    worker = _worker(app)
    broken = tmp_path / 'broken.mp4'
    broken.write_bytes(os.urandom(4096))
    specs = [dict(path=str(broken), stream_index=0, source_ms=0, seek_ms=None, duration_ms=None)]
    generation = worker.device.reset_stream()
    worker.device.configure_mix(['A1'], worker._output_spec, [1.])
    assert worker._start_av_decoder(generation, specs) is False
    assert str(broken) in worker._av_rejected and worker.process is None
    assert worker._av_cache.idle_count() == 0
    broken.unlink()                                                  # nothing holds the refused file


def _wait(predicate, seconds=3.):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if predicate():
            return True
        QCoreApplication.processEvents()
        time.sleep(.002)
    return False


def test_two_lanes_fill_the_ring_and_release_their_containers(app, media):
    worker = _worker(app)
    device, spec = worker.device, worker._output_spec
    generation = device.reset_stream()
    device.configure_mix(['A1', 'A2'], spec, [1., 0.])
    device.publish_enabled = True
    worker._ring_generation = generation
    specs = [dict(path=media['flac48.flac'], stream_index=0, source_ms=1000, seek_ms=1000, duration_ms=200),
             dict(path=media['aac48.m4a'], stream_index=0, source_ms=0, seek_ms=None, duration_ms=100)]
    assert worker._start_av_decoder(generation, specs) is True
    assert worker.process.backend == 'pyav' and worker.process.pid is None
    assert _wait(lambda: worker._decoder_eof)
    worker._feeder.join(timeout=2)
    assert worker.process.poll() == 0 and worker._decoder_returncode == 0
    assert device.produced_bytes == round(.2 * spec.bytes_per_second)     # the longer lane bounds the mix
    played = np.frombuffer(device.readData(spec.bytes_per_second), dtype='<f4').reshape(-1, 2)
    from twobyteasr.playback.av_audio_decoder import AvLane
    source = worker._av_cache.acquire(media['flac48.flac'], 0)
    expected = _read_all(AvLane(source, source_ms=1000, seek_ms=1000, duration_ms=200, sample_rate=48000, channels=2))
    worker._av_cache.release(source)
    assert np.allclose(played, expected, atol=1e-6)                       # gain 1 lane only, sample for sample
    assert worker._av_cache.idle_count() == 2
    worker._av_cache.close_all()


def test_same_file_seeks_start_no_process_and_reach_first_pcm_fast(app, media, monkeypatch):
    from PySide6.QtMultimedia import QMediaDevices
    if QMediaDevices.defaultAudioOutput().isNull():
        pytest.skip('No audio output device')
    from twobyteasr.playback.audio_engine import _AudioEngineWorker, studio_ffmpeg_path
    from twobyteasr.system import processes
    launched = []
    real = processes.popen_hidden_subprocess
    monkeypatch.setattr(processes, 'popen_hidden_subprocess',
                        lambda *args, **kwargs: (launched.append(args[0]), real(*args, **kwargs))[1])
    worker = _AudioEngineWorker(studio_ffmpeg_path())
    path = media['aac44.mp4']
    payloads = []
    worker.telemetry.connect(payloads.append)
    try:
        def seek(index, ms, paused=False):
            worker.synchronize(dict(source_path=path, source_ms=ms, audible=True, paused=paused, transport_rate=1.,
                                    clip_rate=1., volume=0., session_generation=1, track_id='A1',
                                    transport_generation=(index, 0)))
        def first_pcm():
            device = worker.device
            return (device is not None and device.source_start_snapshot()[0] == worker._ring_generation
                    and device.has_produced_pcm())
        seek(0, 0)
        assert _wait(first_pcm) and worker._decoder_backend == 'pyav'
        elapsed = []
        for index, ms in enumerate((3200, 900, 5100, 260, 4100, 2000, 120, 3600), start=1):
            started = time.perf_counter()
            seek(index, ms)
            assert first_pcm()                      # the first block is decoded inside synchronize()
            elapsed.append((time.perf_counter() - started) * 1000)
            assert worker.device.source_start_snapshot()[1] == pytest.approx(ms)
            _wait(lambda: False, .03)
        assert launched == []                       # no FFmpeg for play, seek or re-seek
        assert worker._av_cache.opened == 1         # one container served every seek
        assert statistics.median(elapsed) < 25, elapsed
        assert worker._drain_timer is None          # the drain timer exists only while draining
        # Steady states repeat as partial records; merged they keep every field.
        from twobyteasr.playback.audio_engine import merge_telemetry
        payloads.clear()
        for _ in range(3):
            seek(8, 3600)
        states = [(item['state'], bool(item.get('telemetry_partial'))) for item in payloads]
        assert ('SYNCED', True) in states
        partial = next(item for item in payloads if item.get('telemetry_partial'))
        assert len(partial) < 35 and 'decoder_command' not in partial
        full = dict(state='SYNCED', session_generation=1, source_generation=partial['source_generation'],
                    decoder_command=['pyav'], output_format={'bytes_per_second': 384000})
        merged = merge_telemetry(full, partial)
        assert merged['decoder_command'] == ['pyav'] and merged['clock_sequence'] == partial['clock_sequence']
        assert 'telemetry_partial' not in merged
        # Speed change falls back to the FFmpeg command without any caller change.
        worker.synchronize(dict(source_path=path, source_ms=1000, audible=True, paused=True, transport_rate=2.,
                                clip_rate=1., volume=0., session_generation=1, track_id='A1',
                                transport_generation=(99, 0)))
        assert worker._decoder_backend == 'ffmpeg' and len(launched) == 1
        # A project switch (new session) closes every cached container.
        worker.synchronize(dict(source_path='', audible=False, paused=True, session_generation=2))
        assert worker._av_cache.idle_count() == 0 and worker.process is None
    finally:
        worker._stop_decoder()
        if worker.sink is not None:
            worker.sink.stop()


def test_merge_telemetry_never_mixes_owners():
    from twobyteasr.playback.audio_engine import merge_telemetry
    full = {'state': 'PLAYING', 'session_generation': 1, 'source_generation': 4, 'decoder_command': ['x']}
    other = {'state': 'SYNCED', 'session_generation': 1, 'source_generation': 5, 'telemetry_partial': True}
    assert merge_telemetry(full, other) == other                 # another decoder: nothing inherited
    assert merge_telemetry(None, other) == other
    assert merge_telemetry(full, {'state': 'DECODING', 'session_generation': 1, 'source_generation': 4}) == {
        'state': 'DECODING', 'session_generation': 1, 'source_generation': 4}


def test_contiguous_same_source_cut_keeps_the_transport_generation():
    """``source_out == next.source_in`` inside one decoder span is not a seek."""
    from twobyteasr.playback.audio_engine import StudioAudioEngine
    sent = []
    engine = SimpleNamespace(
        _output_suppressed=False, _av_sync_map_payload=None, _draining=False, _last_source_request=None,
        _request_generation=0, _session_generation=1, _shutdown_requested=False, _worker=None, _pending_sync=None,
        _last_payload={}, _last_transition=None, parent=lambda: None)
    engine._flush_sync = lambda: sent.append(engine._pending_sync)
    span = ('A1', 'a.mp4', 1000, 9000)
    def play(clip, source_ms, source_out, **extra):
        StudioAudioEngine.synchronize(engine, dict(source_path='a.mp4', track_id='A1', clip_id=clip, source_ms=source_ms,
                                                   source_out_ms=source_out, **extra),
                                      audible=True, paused=False, transport_rate=1., volume=1.)
        return sent[-1]
    first = play('c1', 3990, 4000, decoder_span=span)
    second = play('c2', 4000, 9000, decoder_span=span)           # crossed the razor cut
    assert first['transport_generation'] == second['transport_generation']
    assert first['source_out_ms'] == second['source_out_ms'] == 9000   # the decoder reads through the cut
    jumped = play('c3', 20000, 30000)                            # a different piece: a real discontinuity
    assert jumped['transport_generation'] != second['transport_generation']
