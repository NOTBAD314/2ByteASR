"""2026-12-06 root cause B: the live loudness strip starts no process.

The audio endpoint measures the float mix it plays; the strip only paints
those records. These tests pin the numbers against FFmpeg's ebur128 on the
same PCM and assert that playback, seeks, pause/resume and edits launch no
subprocess from the meter.
"""
from __future__ import annotations

import math
import re
import subprocess
import threading
import wave
from types import SimpleNamespace

import numpy as np
import pytest
from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QApplication, QWidget


@pytest.fixture(scope='module')
def app():
    return QApplication.instance() or QApplication([])


def _write_wav(path, pcm, rate):
    with wave.open(str(path), 'wb') as handle:
        handle.setparams((pcm.shape[1], 2, rate, 0, 'NONE', ''))
        handle.writeframes((pcm * 32767).round().astype('<i2').tobytes())
    return np.frombuffer(path.read_bytes()[44:], dtype='<i2').reshape(-1, pcm.shape[1]) / 32768.


def _ebur128(ffmpeg, path):
    text = subprocess.run([str(ffmpeg), '-hide_banner', '-nostdin', '-i', str(path), '-af', 'ebur128',
                           '-f', 'null', '-'], capture_output=True, timeout=20, check=True).stderr.decode('utf8', 'replace')
    return (float(re.findall(r'\bS:\s*([-\d.]+)', text)[-1]),
            float(re.findall(r'\bI:\s*([-\d.]+) LUFS', text)[-1]))


@pytest.mark.parametrize('rate', [48000, 44100])
def test_endpoint_meter_matches_ffmpeg_ebur128_on_same_pcm(tmp_path, rate):
    from twobyteasr.playback.audio_engine import studio_ffmpeg_path
    from twobyteasr.playback.pcm_meter import PcmLoudnessMeter
    ffmpeg = studio_ffmpeg_path()
    if not ffmpeg.is_file():
        pytest.skip('Local FFmpeg not available')
    seconds = 6
    t = np.arange(rate * seconds) / rate
    noise = np.random.default_rng(7).standard_normal(len(t))
    signal = np.column_stack((0.2 * np.sin(2 * np.pi * 60 * t) + 0.05 * noise,
                              0.1 * np.sin(2 * np.pi * 3000 * t) * (t > 2)))
    pcm = _write_wav(tmp_path / 'mix.wav', signal, rate)
    meter = PcmLoudnessMeter(rate, 2)
    for start in range(0, len(pcm), 441):      # uneven sink callback sizes
        meter.feed(pcm[start:start + 441])
    short, integrated = _ebur128(ffmpeg, tmp_path / 'mix.wav')
    assert meter.short == pytest.approx(short, abs=0.15)
    assert meter.integrated == pytest.approx(integrated, abs=0.15)


def test_meter_records_are_throttled_hold_peaks_and_skip_unchanged():
    from twobyteasr.playback.pcm_meter import PcmLoudnessMeter, record_values
    meter = PcmLoudnessMeter(48000, 2)
    block = np.zeros((480, 2)); block[100, 0] = 0.5; block[7, 1] = -0.25
    meter.feed(block)
    first = meter.take_record(now=10.0)
    assert record_values(first)[0] == pytest.approx((0.5, 0.25))
    meter.feed(np.zeros((480, 2)))
    assert meter.take_record(now=10.02) is None          # < 50 ms: no record
    silent = meter.take_record(now=10.06)
    assert record_values(silent)[0] == (0.0, 0.0)        # peaks reset per record
    meter.feed(np.zeros((480, 2)))
    assert meter.take_record(now=10.2) is None           # unchanged: no record


def test_ring_device_meters_the_mix_it_hands_to_the_sink(app):
    from PySide6.QtMultimedia import QAudioFormat
    from twobyteasr.playback.audio_engine import AudioOutputSpec, _PcmRingDevice
    spec = AudioOutputSpec(48000, 2, QAudioFormat.SampleFormat.Float, 4, 'f32le')
    device = _PcmRingDevice(sample_format=spec.sample_format, capacity_bytes=spec.bytes_per_second)
    records = []
    device.meter_callback = records.append
    generation = device.reset_stream()
    device.configure_mix(['A1'], spec, [0.5])
    device.publish_enabled = True
    lane = np.full((4800, 2), 0.8, dtype='<f4')
    assert device.append(lane.tobytes(), generation, threading.Event())
    device.readData(4800 * spec.bytes_per_frame)
    assert records and records[0]['peaks'] == pytest.approx([0.4, 0.4])   # after the track gain
    device.reset_stream()
    assert device.meter.frames == 0 and not math.isfinite(device.meter.integrated)


def test_facade_forwards_only_current_session_meter_records():
    from twobyteasr.playback.audio_engine import StudioAudioEngine
    sent = []
    owner = SimpleNamespace(_session_generation=3, meter_changed=SimpleNamespace(emit=sent.append))
    StudioAudioEngine._capture_meter(owner, {'session_generation': 2, 'peaks': [1, 1]})
    StudioAudioEngine._capture_meter(owner, {'session_generation': 3, 'peaks': [.1, .2]})
    assert sent == [{'session_generation': 3, 'peaks': [.1, .2]}]


def test_live_strip_launches_no_process_through_play_seek_edit(app, monkeypatch):
    from twobyteasr.studio import live_audio_meter as meter_module
    launched = []
    real_popen = subprocess.Popen

    class CountingPopen(real_popen):
        def __init__(self, *args, **kwargs):
            launched.append(args[0] if args else kwargs.get('args'))
            super().__init__(*args, **kwargs)
    monkeypatch.setattr(subprocess, 'Popen', CountingPopen)

    class Video(QObject):
        playback_state_changed = Signal(bool)

    class Engine(QObject):
        meter_changed = Signal(object)

    host = QWidget(); host.video = Video(host); host.audio_engine = Engine(host)
    host.timeline = QWidget(host); host.timeline.playhead_ms = 0
    panel = meter_module.LiveAudioPanel(host)
    panel.project = object()       # bound project without runtime subscription
    try:
        for cycle in range(20):            # play, seek far/back, pause, resume
            host.video.playback_state_changed.emit(False)
            host.timeline.playhead_ms = 0 if cycle % 2 else 90_000
            host.audio_engine.meter_changed.emit({'peaks': [0.5, 0.25], 'short': -18.0, 'integrated': -19.5,
                                                  'session_generation': 0})
            panel._changed(SimpleNamespace(dirty=0))
            host.video.playback_state_changed.emit(True)
            app.processEvents()
        host.video.playback_state_changed.emit(False)
        host.audio_engine.meter_changed.emit({'peaks': [0.5, 0.25], 'short': -18.0, 'integrated': -19.5})
        assert panel.display.peaks[0] == pytest.approx(-6.0206, abs=1e-3)
        assert panel.display.short == -18.0 and panel.display.integrated == -19.5
        assert panel.stale.isActive()
        panel._fall_silent()
        assert panel.display.peaks == (-math.inf, -math.inf)
        host.video.playback_state_changed.emit(True)
        assert not panel.stale.isActive()
        assert not hasattr(panel, '_launch_live') and not hasattr(meter_module.LiveAudioPanel, 'tick')
        assert launched == []
    finally:
        panel.shutdown(); panel.close(); host.close(); app.processEvents()


def test_hidden_strip_ignores_records(app):
    from twobyteasr.studio.live_audio_meter import LiveAudioPanel

    class Video(QObject):
        playback_state_changed = Signal(bool)

    class Engine(QObject):
        meter_changed = Signal(object)

    host = QWidget(); host.video = Video(host); host.audio_engine = Engine(host)
    panel = LiveAudioPanel(host)
    try:
        panel.metering = False
        host.video.playback_state_changed.emit(False)
        host.audio_engine.meter_changed.emit({'peaks': [0.9, 0.9], 'short': -9.0, 'integrated': -9.0})
        assert panel.display.short == -math.inf
    finally:
        panel.shutdown(); panel.close(); host.close()
