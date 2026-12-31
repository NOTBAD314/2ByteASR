"""Join independently clocked, bounded FFmpeg fallback lanes before the existing PCM ring.

The resident PyAV feeder already pulls each clip independently. FFmpeg's
amerge can only do that for equal input clocks. Buffering the difference
between, say, 0.5x and 8x stems from one pipe would grow with film length.
Group by rate, not track. The output has one read cursor and still carries
all original channels, in their original order, for the existing live mix.
"""
from __future__ import annotations

import threading
import time

import numpy as np

from .audio_diagnostics import AudioStderr
from .transport_tempo import TransportReader


def grouped(layers, monitor, spec):
    """Only use extra fallback decoders for different, bounded plain clocks."""
    if (len(layers) < 2 or spec is None or len(layers)*spec.channels > 64
            or any(row.get('source_out_ms') is None or 'playbackPitchV1' in (row.get('effects') or {})
                   for row in layers)):
        return ()
    groups = {}
    for index, layer in enumerate(layers):
        speed = float(layer.get('playback_rate') or 1.) * monitor
        if not .1 <= speed <= 8.:
            return ()
        groups.setdefault(speed, []).append(index)
    # Bound simultaneous native decoders. Larger mixes keep the original
    # FFmpeg graph, never an unbounded per-track fanout.
    return tuple(map(tuple, groups.values())) if 1 < len(groups) <= 4 else ()


class ClockedPipes:
    """A single feeder handle. It owns all the children, readers and diagnostics."""

    def __init__(self, sources, launch, width, stop):
        self._processes = []
        self._diagnostics = []
        self._lanes = []
        self._stop = stop
        self._width = width
        self._tracks = sum(len(indices) for indices, _, _ in sources)
        self.stdout, self.stderr = self, None
        try:
            for indices, command, window in sources:
                process = launch(command)
                self._processes.append(process)
                monitor = AudioStderr()
                drain = threading.Thread(target=monitor.drain, args=(process.stderr,),
                                         name='studio-track-errors', daemon=True)
                drain.start()
                self._diagnostics.append((monitor, drain))
                reader = process.stdout if window is None else TransportReader(process.stdout, window, stop)
                self._lanes.append((indices, reader))
            self.pid = self._processes[0].pid
        except BaseException:
            self.kill()
            try:
                self.wait(timeout=.35)
            finally:
                self.close()
            raise

    def diagnostics(self):
        for _, thread in self._diagnostics:
            thread.join()
        return ' '.join(m.text() for m, _ in self._diagnostics).strip()

    def read(self, size):
        try:
            return self._read(size)
        except (OSError, ValueError, RuntimeError):
            self.terminate()
            raise

    def _read(self, size):
        frames, rest = divmod(size, self._tracks * self._width * 4)
        if rest:
            raise ValueError('Read complete frames')
        joined = np.zeros((frames, self._tracks, self._width), '<f4')
        taken = 0
        for lanes, reader in self._lanes:
            stride = len(lanes)*self._width*4
            block = reader.read(stride*frames)
            if self._stop.is_set():
                return b''
            if len(block) % stride:
                raise ValueError('Truncated audio lane')
            if block:
                part = np.frombuffer(block, '<f4').reshape(-1, len(lanes), self._width)
                joined[:len(part), lanes, :] = part
                taken = max(taken, len(part))
        if any(process.poll() not in (None, 0) for process in self._processes):
            raise OSError('An audio decoder failed')
        return joined[:taken].tobytes()

    def poll(self):
        codes = [p.poll() for p in self._processes]
        return None if None in codes else next((v for v in codes if v), 0)

    def _stop_all(self, method):
        for p in self._processes:
            if p.poll() is None:
                try:
                    getattr(p, method)()
                except OSError:
                    pass

    def terminate(self):
        self._stop_all('terminate')

    def kill(self):
        self._stop_all('kill')

    def wait(self, timeout=None):
        end = time.monotonic()+timeout if timeout is not None else None
        for p in self._processes:
            p.wait(timeout=max(0., end-time.monotonic()) if end is not None else None)
        return self.poll()

    def close(self):
        for p in self._processes:
            for stream in (p.stdout, p.stderr):
                try:
                    stream.close()
                except OSError:
                    pass
        for _, thread in self._diagnostics:
            thread.join(timeout=.1)
        self.stdout = None
