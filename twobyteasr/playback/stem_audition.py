"""Listening to separated stems before they go on the timeline (2026-12-17, draft B 「波形上直接框、直接聽」).

The stems of one separation are the same length to the sample, so they are mixed here from their files, one
short block at a time, into one output: a solo or a mute is heard about a tenth of a second later, and the
stems cannot drift apart as several players would.
"""
from __future__ import annotations

import mmap

import numpy as np
from PySide6.QtCore import QObject, QTimer, Signal

from ..media.vocal_studio_bridge import RATE, _pcm_layout

BUFFER_MS = 120
FILL_MS = 15


class _Stem:
    """One 24-bit stereo WAV, read where it lies."""

    def __init__(self, path):
        (rate, channels, bits, self.frames), self.start, _length = _pcm_layout(path)
        if (rate, channels, bits) != (RATE, 2, 24):
            raise ValueError('分轨格式不对')
        self.file = open(path, 'rb')
        self.data = mmap.mmap(self.file.fileno(), 0, access=mmap.ACCESS_READ)

    def read(self, frame, count):
        raw = np.frombuffer(self.data, np.uint8, count * 6, self.start + frame * 6).reshape(-1, 3)
        wide = np.zeros((len(raw), 4), np.uint8)
        wide[:, 1:] = raw           # the sign sits in the top byte
        return wide.view('<i4').reshape(-1, 2).astype(np.float32) / 2147483648.0

    def close(self):
        self.data.close()
        self.file.close()


class _Output:
    """The default device, written to from the GUI thread."""

    def __init__(self, parent):
        from PySide6.QtMultimedia import QAudioFormat, QAudioSink, QMediaDevices
        device = QMediaDevices.defaultAudioOutput()
        form = QAudioFormat()
        form.setSampleRate(RATE)
        form.setChannelCount(2)
        for self.sample in (QAudioFormat.SampleFormat.Float, QAudioFormat.SampleFormat.Int16):
            form.setSampleFormat(self.sample)
            if not device.isNull() and device.isFormatSupported(form):
                break
        else:
            raise RuntimeError('找不到可以播放的声音设备')
        self.integer = self.sample == QAudioFormat.SampleFormat.Int16
        self.frame_bytes = form.bytesPerFrame()
        self.sink = QAudioSink(device, form, parent)
        self.sink.setBufferSize(self.frame_bytes * RATE * BUFFER_MS // 1000)
        self.stream = self.sink.start()
        if self.stream is None:
            raise RuntimeError('找不到可以播放的声音设备')

    def room(self):
        return self.sink.bytesFree() // self.frame_bytes

    def waiting(self):
        return max(0, self.sink.bufferSize() // self.frame_bytes - self.room())

    def write(self, samples):
        samples = np.clip(samples, -1.0, 1.0)
        data = (samples * 32767).astype('<i2') if self.integer else samples.astype('<f4')
        self.stream.write(data.tobytes())

    def close(self):
        self.sink.reset()
        self.sink.deleteLater()


class StemAudition(QObject):
    moved = Signal(int)             # ms since the stems' first sample
    playing_changed = Signal(bool)
    failed = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.stems = {}
        self.audible = frozenset()
        self.frames = 0
        self.frame = 0              # the next one to hand over
        self.output = None
        self.open_output = lambda: _Output(self)
        self.timer = QTimer(self)
        self.timer.setInterval(FILL_MS)
        self.timer.timeout.connect(self._fill)

    @property
    def playing(self):
        return self.output is not None

    def load(self, files):
        self.unload()
        self.stems = {role: _Stem(path) for role, path in files.items()}
        self.frames = min((stem.frames for stem in self.stems.values()), default=0)
        self.audible = frozenset(self.stems)

    def unload(self):
        """Also lets go of the files."""
        self.pause()
        for stem in self.stems.values():
            stem.close()
        self.stems, self.frames, self.frame = {}, 0, 0

    def hear(self, roles):
        self.audible = frozenset(roles)

    def position_ms(self):
        waiting = self.output.waiting() if self.output is not None else 0
        return round(max(0, self.frame - waiting) * 1000 / RATE)

    def seek(self, milliseconds):
        playing = self.playing
        self.pause()
        self.frame = max(0, min(self.frames, round(milliseconds * RATE / 1000)))
        self.moved.emit(self.position_ms())
        if playing:
            self.play()

    def play(self):
        if self.playing or not self.stems:
            return
        if self.frame >= self.frames:
            self.frame = 0
        try:
            self.output = self.open_output()
        except RuntimeError as error:
            self.failed.emit(str(error))
            return
        self._fill()
        self.timer.start()
        self.playing_changed.emit(True)

    def pause(self):
        if self.output is None:
            return
        self.timer.stop()
        self.frame = round(self.position_ms() * RATE / 1000)        # what was handed over but not heard
        output, self.output = self.output, None
        output.close()
        self.playing_changed.emit(False)

    def mix(self, frame, count):
        total = np.zeros((count, 2), np.float32)
        for role, stem in self.stems.items():
            if role in self.audible:
                total += stem.read(frame, count)
        return total

    def _fill(self):
        count = min(self.output.room(), self.frames - self.frame)
        if count > 0:
            self.output.write(self.mix(self.frame, count))
            self.frame += count
        elif self.frame >= self.frames and not self.output.waiting():
            self.pause()
            self.frame = 0
        self.moved.emit(self.position_ms())
