"""Exercise the production feeder and output callbacks without a native sound device."""
from __future__ import annotations

from types import SimpleNamespace
from pathlib import Path
import time
import wave

import numpy as np
import pytest
from PySide6.QtCore import Qt
from PySide6.QtMultimedia import QAudioFormat
from PySide6.QtWidgets import QApplication

from twobyteasr.playback.audio_engine import (
    AudioOutputSpec, _AudioEngineWorker, _PcmRingDevice, studio_ffmpeg_path,
)
from tests.test_transport_tempo import markers


class PcmCapture:
    """Read exactly what QAudioSink would receive. No hardware timing claims."""
    def __init__(self, worker, rate=48000, *, integer=False):
        self.worker = worker
        self.device = None
        self.gain = 1.
        self.running = False
        self.delivered = 0
        self.rate = rate
        spec = (AudioOutputSpec(rate, 2, QAudioFormat.SampleFormat.Int16, 2, 's16le') if integer
                else AudioOutputSpec(rate, 2, QAudioFormat.SampleFormat.Float, 4, 'f32le'))
        self.stride = spec.bytes_per_frame
        worker._output_spec = spec
        worker.device = _PcmRingDevice(worker, sample_format=spec.sample_format,
                                        capacity_bytes=spec.bytes_per_second)
        worker.device.data_available.connect(worker._audio_data_available, Qt.ConnectionType.QueuedConnection)
        worker._last_device_check = float('inf')
        worker.device.meter_callback = worker._publish_meter
        worker.sink = self

    def setVolume(self, gain):
        self.gain = gain

    def volume(self):
        return self.gain

    def processedUSecs(self):
        return round(self.delivered * 1e6 / self.rate)

    elapsedUSecs = processedUSecs

    def bytesFree(self):
        return self.stride * 480

    bufferSize = bytesFree

    def state(self):
        return SimpleNamespace(name='ActiveState' if self.running else 'StoppedState')

    def error(self):
        return SimpleNamespace(name='NoError')

    def start(self, device):
        self.device = device
        self.running = True

    def resume(self):
        self.running = True

    def suspend(self):
        self.running = False

    stop = suspend

    def read(self, frames):
        if not self.running or self.device is None:
            return b''
        data = self.device.readData(frames * self.stride)
        self.delivered += len(data) // self.stride
        return data

    def close(self):
        self.worker._stop_decoder()
        if self.worker._av_cache:
            self.worker._av_cache.close_all()
        self.worker.device.close()
        self.worker.deleteLater()


def sample_files(folder, sr=48000, streams=3):
    times, data = markers(sr)
    rows = []
    for k in range(streams):
        path = Path(folder) / ('lane-%s.wav' % k)
        with wave.open(str(path), 'wb') as out:
            out.setparams((2, 2, sr, 0, 'NONE', ''))
            out.writeframes(np.rint(data[:, k*2:k*2+2] * 32768).astype('<i2').tobytes())
        rows.append(dict(audio_track_id='A'+str(k), source_path=str(path), source_ms=0, source_in_ms=0,
                         source_out_ms=2400, timeline_in_ms=0, timeline_out_ms=2400, playback_rate=1.,
                         project_ms=0, gain_db=0. if k == 0 else -90.))
    return rows


def submit(worker, rows, monitor, *, paused=False, token=1):
    request = dict(rows[0], audible=True, paused=paused, transport_rate=monitor, volume=1.,
                   clip_rate=rows[0]['playback_rate'], session_generation=1, transport_generation=(token, 1))
    if len(rows) > 1:
        request['mix_layers'] = rows
    worker.synchronize(request)


def drain(app, sink, timeout=12):
    start = time.monotonic()
    parts = []
    while time.monotonic()-start < timeout:
        app.processEvents()
        block = sink.read(443)
        if block:
            parts.append(block)
        elif sink.worker.device.end_of_stream and not sink.worker.device.decoded_bytes():
            return b''.join(parts)
        else:
            time.sleep(.001)
    raise AssertionError((sink.worker._last_state, sink.worker._decoder_error))


@pytest.mark.parametrize('backend', ['ffmpeg', 'pyav'])
@pytest.mark.parametrize('num,clip,preview', [(1, 1., 8.), (2, 2., 2.), (3, .5, 4.), (1, 4., .5), (2, 2., .5), (1, .25, .4)])
def test_actual_decoder_output_and_no_second_speed(tmp_path, monkeypatch, backend, num, clip, preview):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setenv('TWOBYTEASR_AUDIO_PYAV', '0' if backend == 'ffmpeg' else '1')
    rows = sample_files(tmp_path, streams=num)
    for row in rows:
        row.update(playback_rate=clip, timeline_out_ms=round(2400/clip))
    engine = _AudioEngineWorker(studio_ffmpeg_path())
    sink = PcmCapture(engine, integer=True)
    try:
        submit(engine, rows, preview)
        captured = np.frombuffer(drain(app, sink), '<i2').reshape(-1, 2) / 32768.
        assert engine._decoder_backend == backend, engine._decoder_error
        speed = clip * preview
        assert len(captured) == round(115200 / speed)
        for m in [168, 465, 793, 1216, 1699, 2120]:
            center = (m+5) * 48 / speed
            radius = max(600, round(480 / speed))
            a, b = round(center)-radius, round(center)+radius
            energy = captured[max(a, 0):b, 0]**2
            assert energy.sum() * speed > 1.
            assert abs(energy @ np.arange(max(0, a), min(b, len(captured))) / energy.sum() - center) < 96
        assert not sink.read(480)
    finally:
        sink.close()


def test_mix_with_separate_clip_speeds_and_pause(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setenv('TWOBYTEASR_AUDIO_PYAV', '1')
    rows = sample_files(tmp_path, streams=2)
    rows[0].update(playback_rate=2., timeline_out_ms=1200)
    rows[1].update(playback_rate=1., timeline_out_ms=2400, gain_db=-9.)
    engine = _AudioEngineWorker(studio_ffmpeg_path())
    sink = PcmCapture(engine)
    try:
        submit(engine, rows, 2., paused=True)
        app.processEvents()
        assert not sink.read(1440)
        submit(engine, rows, 2.)
        pcm = np.frombuffer(drain(app, sink), '<f4').reshape(-1, 2)
        assert engine._decoder_backend == 'pyav'
        assert len(pcm) == 57600
        assert np.max(np.abs(pcm[30000:])) < .07
        assert .02 < np.sqrt(np.mean(pcm[30000:]**2)) < .04
        for m in [168, 465, 793, 1216, 1699, 2120]:
            center = (m+5)*12
            assert np.max(abs(pcm[center-400:center+400])) > .1
    finally:
        sink.close()

def test_fractional_source_start_survives_two_speed_stages(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setenv('TWOBYTEASR_AUDIO_PYAV', '1')
    rows = sample_files(tmp_path, streams=2)
    for row in rows:
        row.update(playback_rate=.5, source_ms=500, project_ms=1001, timeline_out_ms=4800)
    engine = _AudioEngineWorker(studio_ffmpeg_path())
    sink = PcmCapture(engine)
    try:
        submit(engine, rows, .25)
        raw = drain(app, sink)
        assert len(raw) // 8 == (4800-1001)*48*4
        assert abs(engine._effective_rate - .125) < 1e-7
        assert 'atempo=' not in ' '.join(engine._decoder_command)
    finally:
        sink.close()


def test_reset_while_stretched_data_is_buffered_has_no_residue(tmp_path):
    app = QApplication.instance() or QApplication([])
    rows = sample_files(tmp_path, streams=2)
    engine = _AudioEngineWorker(studio_ffmpeg_path())
    sink = PcmCapture(engine)
    try:
        tone = dict(rows[1], gain_db=0.)
        submit(engine, [tone], .25, paused=True)
        assert not sink.read(960)
        prior = engine.device._generation
        submit(engine, [rows[0]], 4., token=2)
        assert engine.device._generation > prior
        y = np.frombuffer(drain(app, sink), '<f4').reshape(-1,2)
        assert len(y)==28800 and np.max(abs(y[:950])) < 1e-7
    finally:
        sink.close()


@pytest.mark.parametrize('backend', ['ffmpeg', 'pyav'])
@pytest.mark.parametrize('start', [1, 499, 501, 1001, 1002, 1003])
def test_single_clip_fractional_origin_is_not_an_extra_half_ms(tmp_path, monkeypatch, backend, start):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setenv('TWOBYTEASR_AUDIO_PYAV', '0' if backend == 'ffmpeg' else '1')
    rows = sample_files(tmp_path, streams=1)
    rows[0].update(playback_rate=.5, source_ms=round(start*.5), project_ms=start, timeline_out_ms=4800)
    engine = _AudioEngineWorker(studio_ffmpeg_path())
    sink = PcmCapture(engine, integer=True)
    try:
        submit(engine, rows, 1.)
        raw = drain(app, sink)
        assert engine._decoder_backend == backend, engine._decoder_error
        assert len(raw) // 4 == (4800-start) * 48
        # The 798 ms attack is inside every chosen window.
        y = np.frombuffer(raw, '<i2').reshape(-1, 2)[:, 0].astype(float)
        expected = (1596 - start) * 48
        energy = y[expected-1500:expected+1500] ** 2
        assert energy.sum() > 0
        assert abs(energy @ np.arange(-1500,1500) / energy.sum()) < 96
    finally:
        sink.close()


@pytest.mark.parametrize('rate', [44100, 48000])
@pytest.mark.parametrize('monitor', [1., 2., 4.])
def test_native_fallback_preserves_different_live_clocks_and_cleans_up(tmp_path, monkeypatch, rate, monitor):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setenv('TWOBYTEASR_AUDIO_PYAV', '0')
    a, bed, anti = sample_files(tmp_path)
    # The second and third rows use a different clock. Preserve the
    # original order even with nonadjacent rows in one clock group.
    a.update(playback_rate=2., timeline_out_ms=1200)
    anti.update(playback_rate=2., timeline_out_ms=1200)
    engine = _AudioEngineWorker(studio_ffmpeg_path())
    sink = PcmCapture(engine, rate=rate, integer=True)
    processes = []
    try:
        submit(engine, [a, bed, anti], monitor)
        processes = list(engine.process._processes)
        pcm = np.frombuffer(drain(app, sink), '<i2').reshape(-1, 2) / 32768.
        assert len(processes) == 2
        assert len(pcm) == round(2.4*rate/monitor)
        for tick in [173, 470, 798, 1221, 1704, 2125]:
            center = tick * rate / (2000*monitor)
            width = round(.03*rate/monitor)
            lo, hi = round(center)-width, round(center)+width
            energy = pcm[lo:hi, 0] ** 2
            assert energy.sum()*monitor > .5
            assert abs(np.arange(lo,hi) @ energy / energy.sum() - center) < .002 * rate
        assert np.max(abs(pcm[round(1.21*rate/monitor):])) < .001
        assert not engine._decoder_error
        # The children are also reaped on a reset while both are producing.
        submit(engine, [a, bed, anti], monitor, paused=True, token=2)
        processes.extend(engine.process._processes)
        submit(engine, [a], monitor, token=3)
        fresh = np.frombuffer(drain(app, sink), '<i2').reshape(-1, 2)
        assert len(fresh) == round(1.2*rate/monitor)
        assert not fresh[:round(.061*rate/monitor)].any()
    finally:
        sink.close()
    assert all(p.poll() is not None and p.stderr.closed and p.stdout.closed for p in processes)


def test_partial_clock_launch_failure_reaps_first_producer():
    from io import BytesIO
    from threading import Event
    from twobyteasr.playback.tempo_pipes import ClockedPipes

    class Process:
        stdout = BytesIO()
        stderr = BytesIO(b'first diagnostic')
        code = None

        def poll(self):
            return self.code

        def kill(self):
            self.code = -1

        def wait(self, timeout):
            assert timeout <= .35
            return self.code

    first = Process()
    def factory(num):
        if num == 1:
            return first
        raise OSError('second decoder')

    with pytest.raises(OSError, match='second decoder'):
        ClockedPipes([((0,), 1, None), ((1,), 2, None)], factory, 2, Event())
    assert first.code == -1 and first.stdout.closed and first.stderr.closed
