"""Resident in-process audio decoding for the Studio audio endpoint (PyAV).

2026-12-06 root cause D: every seek, clip change or play start used to
terminate one ``ffmpeg`` decoder process and launch another (589 endpoint
lifecycle events in one session); video waited 93-141 ms per seek for the
new process' first PCM. Containers are now opened once per media file inside
the audio endpoint process and kept in a small LRU; a seek on the same file is
``container.seek()`` plus decoding one or two packets.

Only the plain case runs here: rate 1.0, no volume automation, no late
stream lead, and an output channel count with an unambiguous FFmpeg default
layout. Everything else, and any file PyAV cannot open, seek or decode,
stays on the FFmpeg command path (``build_audio_decode_command``), which is
unchanged. Timing follows that path exactly: positions below 250 ms decode
from the first sample and trim by sample count (the FFmpeg ``atrim`` head);
later positions seek and drop decoded samples before the target timestamp
(FFmpeg's accurate input ``-ss``), both relative to the container start.
"""
from __future__ import annotations

from collections import OrderedDict
import threading
import time

import numpy as np

# Channel counts whose FFmpeg default layout (``-ac N``) equals PyAV's name.
_LAYOUTS = {1: 'mono', 2: 'stereo', 6: '5.1'}
CACHE_LIMIT = 4
IDLE_CLOSE_SECONDS = 120.0
# The first block is small so the sink's prebuffer starts filling at once.
FIRST_BLOCK_FRAMES = 1024
BLOCK_FRAMES = 4096
_HEAD_MS = 250
# A seek decodes this much before the target and drops it by timestamp. An AAC
# decoder swallows the first packet after a seek; seeking straight to the
# packet holding the target started the sound up to one frame (23 ms) early.
SEEK_PREROLL_SECONDS = 0.1


def pyav_available() -> bool:
    try:
        import av  # noqa: F401
    except Exception:
        return False
    return True


def output_layout(channels: int) -> str | None:
    return _LAYOUTS.get(int(channels))


class AvSource:
    """One opened container + audio stream, used by one lane at a time."""

    def __init__(self, path: str, stream_index: int) -> None:
        import av
        self.path = str(path)
        self.stream_index = int(stream_index)
        if self.stream_index < 0:
            raise ValueError('audio stream missing')
        self.container = av.open(self.path, mode='r')
        audio = self.container.streams.audio
        if self.stream_index >= len(audio):
            self.container.close()
            raise ValueError('audio stream missing')
        self.stream = audio[self.stream_index]
        start = self.container.start_time
        # Container start in seconds: FFmpeg's input -ss is relative to it.
        self.start_seconds = float(start) / 1_000_000 if start not in (None, 0) else 0.0
        self.last_used = time.monotonic()
        self.seeks = 0

    def close(self) -> None:
        try:
            self.container.close()
        except Exception:
            pass


class AvSourceCache:
    """LRU of idle opened containers keyed by (path, stream index)."""

    def __init__(self, limit: int = CACHE_LIMIT) -> None:
        self.limit = max(1, int(limit))
        self._idle: OrderedDict[tuple[str, int], AvSource] = OrderedDict()
        self._lock = threading.Lock()
        self._generation = 0
        self.opened = 0
        self.reused = 0

    def acquire(self, path: str, stream_index: int) -> AvSource:
        key = (str(path), int(stream_index))
        with self._lock:
            self._close_idle_locked(time.monotonic())
            source = self._idle.pop(key, None)
            if source is not None:
                self.reused += 1
                return source
            generation = self._generation
        source = AvSource(*key)
        source._cache_generation = generation
        with self._lock:
            self.opened += 1
        return source

    def release(self, source: AvSource | None, *, broken: bool = False) -> None:
        if source is None:
            return
        if broken:
            source.close()
            return
        source.last_used = time.monotonic()
        key = (source.path, source.stream_index)
        with self._lock:
            if source._cache_generation != self._generation:
                # A slow read or open may outlive the project's bounded join.
                # Never evict a decoder belonging to the new owner.
                evicted = [source]
            else:
                previous = self._idle.pop(key, None)
                self._idle[key] = source
                evicted = [previous] if previous is not None and previous is not source else []
                while len(self._idle) > self.limit:
                    evicted.append(self._idle.popitem(last=False)[1])
        for item in evicted:
            item.close()

    def _close_idle_locked(self, now: float) -> None:
        for key in [key for key, item in self._idle.items() if now - item.last_used > IDLE_CLOSE_SECONDS]:
            self._idle.pop(key).close()

    def close_expired(self) -> None:
        with self._lock:
            self._close_idle_locked(time.monotonic())

    def close_all(self) -> None:
        with self._lock:
            self._generation += 1
            items = list(self._idle.values())
            self._idle.clear()
        for item in items:
            item.close()

    def idle_count(self) -> int:
        with self._lock:
            return len(self._idle)


class AvLane:
    """Float PCM (frames, channels) from one source position to its bound."""

    def __init__(self, source: AvSource, *, source_ms: int, seek_ms: int | None, duration_ms: int | None,
                 sample_rate: int, channels: int, stream_start_ms: float = 0.,
                 require_continuous: bool = False) -> None:
        import av
        self.source = source
        self.sample_rate = int(sample_rate)
        self.channels = int(channels)
        self.remaining = (max(0, round(int(duration_ms) * self.sample_rate / 1000))
                          if duration_ms is not None else None)
        self._resampler = av.AudioResampler(format='flt', layout=_LAYOUTS[self.channels], rate=self.sample_rate)
        self._pending: list[np.ndarray] = []
        self._pending_frames = 0
        self.eof = False
        self.decode_errors = 0
        self._require_continuous = require_continuous
        self._next_sample = None
        self._first_expected = source.start_seconds + float(stream_start_ms or 0.)/1000
        stream = source.stream
        if seek_ms is None:
            # Head: decode from the first sample, trim by count (FFmpeg atrim).
            # The first sample plays at the stream's start, which may be after
            # the container's (2026-12-18); the caller pads a later start.
            self._target = None
            self._skip = round(max(0., int(source_ms) - float(stream_start_ms or 0.)) * self.sample_rate / 1000)
            if source.seeks:
                # In MP4/M4A the AAC overlap packet can have a negative PTS.
                # Seeking to zero on a reused demuxer skips it, muting the
                # start even though subsequent sample numbers still match.
                position = 0
                if (source.start_seconds == 0. and not stream.start_time
                        and stream.codec_context.name in ('aac', 'aac_fixed')
                        and 'mov' in source.container.format.name.split(',')):
                    position = -round(SEEK_PREROLL_SECONDS * av.time_base)
                source.container.seek(position, backward=True, any_frame=False)
        else:
            target = max(0, int(seek_ms)) / 1000.0 + source.start_seconds
            self._target = target
            self._skip = 0
            # Seek by stream time base so the demuxer uses this stream's index.
            preroll = max(source.start_seconds, target - SEEK_PREROLL_SECONDS)
            self._preroll = preroll
            source.container.seek(int(preroll / float(stream.time_base)), stream=stream,
                                  backward=True, any_frame=False)
        source.seeks += 1
        self._packets = source.container.demux(stream)

    def _decode_more(self) -> bool:
        """Decode until more PCM is pending; False at end of stream."""
        import av
        before = self._pending_frames
        while self._pending_frames == before:
            if self.eof:
                return False
            try:
                packet = next(self._packets)
            except StopIteration:
                packet = None
            except av.error.EOFError:
                packet = None
            frames = []
            try:
                if packet is None:
                    self.eof = True
                    try:
                        # demux() already sent its flush packet; this is a no-op
                        # unless the generator ended without one.
                        frames = [*self.source.stream.codec_context.decode(None)]
                    except (av.error.EOFError, ValueError):
                        frames = []
                    for frame in frames:
                        self._take(frame)
                    for out in self._resampler.resample(None):
                        self._append(out, None)
                    return self._pending_frames > before
                frames = packet.decode()
                self.decode_errors = 0
            except av.error.InvalidDataError:
                if self._require_continuous:
                    raise
                # A damaged packet is skipped, like FFmpeg's decoder does.
                self.decode_errors += 1
                if self.decode_errors > 50:
                    self.eof = True
                continue
            for frame in frames:
                self._take(frame)
        return True

    def _take(self, frame) -> None:
        start = None
        if frame.pts is not None and frame.time_base is not None:
            start = float(frame.pts * frame.time_base)
        if self._require_continuous:
            # A skipped packet must never move later audio into the edit.
            # Compare to a cumulative sample count, allowing only the source
            # timestamp resolution, never a fresh rounding error per block.
            if start is None or frame.is_corrupt or frame.sample_rate != self.sample_rate:
                raise ValueError('音轨损坏或取样时间不明')
            at = round(frame.pts * frame.time_base * self.sample_rate)
            tolerance = max(1, round(float(frame.time_base)*self.sample_rate))
            if self._next_sample is None:
                first = self._first_expected if self._target is None else self._target
                error = at - round(first*self.sample_rate)
                if error > tolerance or self._target is None and error < -tolerance:
                    raise ValueError('无法确认音轨入点')
                self._next_sample = at
            if abs(at - self._next_sample) > tolerance:
                raise ValueError('音轨时间戳不连续，请先检查原片')
            self._next_sample += frame.samples
        for out in self._resampler.resample(frame):
            self._append(out, start)
            start = None

    def _append(self, out, frame_start) -> None:
        values = out.to_ndarray().reshape(-1, self.channels)
        if self._target is not None:
            # First decoded frame after the seek: drop samples before target.
            # Without a timestamp it is taken to start where the seek went.
            start = frame_start if frame_start is not None else getattr(self, '_preroll', self._target)
            self._skip = max(0, round((self._target - start) * self.sample_rate))
            self._target = None
        if self._skip:
            take = min(self._skip, len(values))
            values = values[take:]
            self._skip -= take
        if len(values):
            self._pending.append(values)
            self._pending_frames += len(values)

    def read(self, frames: int) -> np.ndarray:
        """Return up to ``frames`` float32 frames; an empty array at the end."""
        wanted = int(frames)
        if self.remaining is not None:
            wanted = min(wanted, self.remaining)
        while self._pending_frames < wanted and self._decode_more():
            pass
        if wanted <= 0 or not self._pending_frames:
            return np.zeros((0, self.channels), dtype=np.float32)
        joined = self._pending[0] if len(self._pending) == 1 else np.concatenate(self._pending)
        result, rest = joined[:wanted], joined[wanted:]
        self._pending = [rest] if len(rest) else []
        self._pending_frames = len(rest)
        if self.remaining is not None:
            self.remaining -= len(result)
        return np.ascontiguousarray(result, dtype=np.float32)

    def done(self) -> bool:
        return (self.remaining is not None and self.remaining <= 0) or (self.eof and not self._pending_frames)


class AvDecodeHandle:
    """Stands in for ``subprocess.Popen`` on the PyAV route.

    ``poll()`` is None while decoding, 0 after a clean end and 1 after an
    error, so the worker's process checks keep their meaning; there is no
    pid, pipe or child process.
    """

    pid = None
    stdout = None
    stderr = None
    backend = 'pyav'

    def __init__(self) -> None:
        self.returncode: int | None = None
        self.stop = threading.Event()

    def poll(self):
        return self.returncode

    def terminate(self) -> None:
        self.stop.set()

    kill = terminate

    def wait(self, timeout=None):
        return self.returncode


__all__ = ['AvDecodeHandle', 'AvLane', 'AvSource', 'AvSourceCache', 'BLOCK_FRAMES', 'FIRST_BLOCK_FRAMES',
           'output_layout', 'pyav_available']
