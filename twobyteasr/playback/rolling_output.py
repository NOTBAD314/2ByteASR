"""One pull-based PCM clock. Revision changes discard only unconsumed samples."""
from __future__ import annotations

from collections import deque
import threading
import time

from .rolling_preview import SAMPLE_RATE


class SampleQueue:
    def __init__(self, schedule, sample):
        self.lock = threading.Lock()
        self.schedule = schedule
        self.cursor = self.end = sample
        self.total = self.misses = self.discarded = 0
        self.playing = False
        self.chunks = deque()
        self.earlier = {}
        self.starved = False
        self.on_consumed = None

    def fence(self, schedule, sample=None):
        with self.lock:
            previous = self.schedule
            self.schedule = schedule
            if sample is None:
                # The worker may already have sent a prefix for the old graph.
                # It can be retained only if every audible/picture range matches.
                if previous.first_difference(schedule, self.cursor, self.end) is None:
                    self.earlier[previous.graph.revision] = previous
                    if len(self.earlier) > 8:
                        self.earlier.pop(next(iter(self.earlier)))
                    return
                sample = self.cursor
            self.playing = False
            self.discarded += self.end-self.cursor
            self.cursor = self.end = sample
            self.chunks.clear()
            self.earlier.clear()
            self.starved = False

    def offer(self, revision, sample, payload):
        if len(payload)%8:
            raise ValueError("incomplete stereo PCM sample")
        count = len(payload)//8
        with self.lock:
            if revision != self.schedule.graph.revision:
                old = self.earlier.get(revision)
                if old is None or old.first_difference(self.schedule, sample, sample+count) is not None:
                    return False
            if sample < self.cursor or sample != self.end:
                return False
            if self.end+count-self.cursor > SAMPLE_RATE:
                raise BufferError("rolling PCM credit exceeded")
            self.chunks.append(memoryview(payload))
            self.end += count
            return True

    def available(self):
        with self.lock:
            return self.end-self.cursor

    def pull(self, count):
        with self.lock:
            start = self.cursor
            if not self.playing or count <= 0:
                return start, b""
            amount = min(count, self.end-self.cursor)
            if amount == 0:
                if not self.starved and self.cursor < self.schedule.stops[-1]:
                    self.misses += 1
                self.starved = self.cursor < self.schedule.stops[-1]
                return start, b""
            self.starved = False
            chunks = []
            remaining = amount*8
            while remaining:
                data = self.chunks[0]
                n = min(remaining, len(data))
                chunks.append(data[:n])
                remaining -= n
                if n == len(data):
                    self.chunks.popleft()
                else:
                    self.chunks[0] = data[n:]
            self.cursor += amount
            self.total += amount
            value = b"".join(chunks)
        if self.on_consumed is not None:
            self.on_consumed()
        return start, value


class QtAudioOutput:
    """An existing Qt output stays open through edits; its pull never crosses a fence."""
    def __init__(self, queue, parent):
        from PySide6.QtCore import QIODevice
        from PySide6.QtMultimedia import QAudioFormat, QAudioSink, QMediaDevices
        output = QMediaDevices.defaultAudioOutput()
        fmt = QAudioFormat()
        fmt.setSampleRate(SAMPLE_RATE)
        fmt.setChannelCount(2)
        formats = (QAudioFormat.SampleFormat.Float, QAudioFormat.SampleFormat.Int16)
        for sample_format in formats:
            fmt.setSampleFormat(sample_format)
            if not output.isNull() and output.isFormatSupported(fmt):
                break
        else:
            raise RuntimeError("no stereo 48 kHz Qt audio format")
        self.queue = queue
        self.frame_bytes = fmt.bytesPerFrame()
        integer = sample_format == formats[1]
        class Device(QIODevice):
            def readData(inner, size):
                _, pcm = queue.pull(size//self.frame_bytes)
                if pcm and integer:
                    import numpy as np
                    return np.rint(np.clip(np.frombuffer(pcm, "<f4"), -1., 1.)*32767).astype("<i2").tobytes()
                return pcm
            def writeData(inner, data):
                return -1
            def isSequential(inner):
                return True
            def bytesAvailable(inner):
                # Prebuffered frames belong to the next resume. Qt must not
                # be promised samples which a paused pull cannot supply.
                if not queue.playing or self.closed:
                    return 0
                return queue.available()*self.frame_bytes+super().bytesAvailable()
        self.closed = False
        self.device = Device(parent)
        self.device.open(QIODevice.OpenModeFlag.ReadOnly|QIODevice.OpenModeFlag.Unbuffered)
        self.sink = QAudioSink(output, fmt, parent)
        self.sink.setBufferSize(self.frame_bytes*960)
        self.started = False
        self.suspended = True

    def pause(self, value):
        if self.closed:
            return
        self.queue.playing = not value
        if value:
            if self.started and not self.suspended:
                self.sink.suspend()
            self.suspended = True
        elif self.queue.available():
            if not self.started:
                self.sink.start(self.device)
                self.started = True
            elif self.suspended:
                self.sink.resume()
            self.suspended = False
            self.device.readyRead.emit()

    def tick(self):
        if not self.closed and self.queue.playing and self.queue.available():
            if not self.started or self.suspended:
                self.pause(False)
            else:
                self.device.readyRead.emit()

    def failure(self):
        if self.closed or not self.started:
            return None
        error = self.sink.error().name
        if error in {"OpenError", "IOError", "FatalError"}:
            return f"rolling PCM output failed: {error}"
        return None

    def clock_sample(self):
        if self.closed or not self.started:
            return self.queue.cursor
        outstanding = max(0, self.queue.total-round(self.sink.processedUSecs()*SAMPLE_RATE/1_000_000))
        return max(0, self.queue.cursor-outstanding)

    def volume(self, value):
        self.sink.setVolume(max(0., min(1., value)))

    def close(self):
        if self.closed:
            return
        self.closed = True
        self.queue.playing = False
        if self.started:
            self.sink.stop()
        self.device.close()
        self.sink.deleteLater()
        self.device.deleteLater()
