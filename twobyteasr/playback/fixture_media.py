"""Private short-film diagnostics. The real transport and user media never opt in."""
from __future__ import annotations

from bisect import bisect_right
from dataclasses import dataclass
from fractions import Fraction
from hashlib import sha256
from io import BytesIO
import math
import os
from pathlib import Path
import re
import time


PIN = 'TWOBYTEASR_AV_PREVIEW_SHA256'
MAX_INPUT = 32 << 20
MAX_RGB = 96 << 20
MAX_SECONDS = 15
MAX_FRAMES = 600


def permit(media_path):
    """Require a bounded file under the test root. Verify its digest before demux."""
    if os.getenv('TWOBYTEASR_DIAGNOSTIC_NO_PLAYER') != '1':
        return None
    digest = os.getenv(PIN, '')
    root = os.getenv('TWOBYTEASR_TEST_ROOT')
    if not root or not re.fullmatch('[a-fA-F0-9]{64}', digest):
        return None
    if not isinstance(media_path, (str, Path)):
        return None
    path, folder = Path(media_path), Path(root)
    if (not folder.is_absolute() or 'tmp' not in [p.lower() for p in folder.parts]
            or folder.drive.startswith('\\\\') or not path.is_absolute()
            or not path.is_relative_to(folder) or '..' in path.parts
            or path.suffix.lower() not in ('.mov', '.mp4')):
        return None
    try:
        resolved = path.resolve(strict=True)
        if (resolved != path or not resolved.is_relative_to(folder.resolve(strict=True))
                or not path.is_file() or not 0 < path.stat().st_size <= MAX_INPUT):
            return None
    except (OSError, RuntimeError):
        return None
    return resolved, digest.lower()


@dataclass(frozen=True)
class Film:
    starts: tuple[Fraction, ...]
    end: Fraction
    width: int
    height: int
    pixels: tuple[bytes, ...]

    def source_time(self, seconds):
        """Round-trip an exact displayed PTS through the transport's float API.

        Only the identical float representation qualifies. A predecessor float
        and an exact rational just below the boundary must stay on the left.
        """
        if not math.isfinite(seconds):
            raise ValueError('invalid source time')
        if isinstance(seconds, float):
            index = bisect_right(self.starts, seconds, key=float) - 1
            if index >= 0 and float(self.starts[index]) == seconds:
                return self.starts[index]
            if float(self.end) == seconds:
                return self.end
        return seconds if isinstance(seconds, Fraction) else Fraction(str(seconds))

    def locate(self, seconds):
        """Source intervals are half open. At EOF retain the final picture."""
        return max(0, bisect_right(self.starts, self.source_time(seconds)) - 1)

    def interval(self, index):
        end = self.starts[index+1] if index+1 < len(self.starts) else self.end
        return self.starts[index], end


def decode(ticket, cancelled):
    """Single worker, memory-only demux, no audio decoder or output."""
    import av
    source, digest = ticket
    if cancelled():
        return None
    if permit(source) != ticket:
        raise ValueError('fixture outside the private test root')
    with source.open('rb') as stream:
        payload = stream.read(MAX_INPUT+1)
    if len(payload) > MAX_INPUT or sha256(payload).hexdigest() != digest:
        raise ValueError('fixture identity changed')
    pictures, pts = [], []
    with av.open(BytesIO(payload), format='mov', options={'enable_drefs': '0'}) as container:
        if len(container.streams.video) != 1:
            raise ValueError('expected one marked video')
        video = container.streams.video[0]
        video.thread_count = 1
        width, height = video.width, video.height
        if not (0 < width <= 1920 and 0 < height <= 1080 and video.duration and video.time_base):
            raise ValueError('unsupported diagnostic geometry or duration')
        end = video.duration * video.time_base
        if not 0 < end <= MAX_SECONDS or video.frames > MAX_FRAMES:
            raise ValueError('not a short fixture')
        for frame in container.decode(video=0):
            if cancelled():
                return None
            if (frame.pts is None or (frame.width, frame.height) != (width, height)
                    or len(pts) >= MAX_FRAMES or (len(pts)+1)*width*height*3 > MAX_RGB):
                raise ValueError('invalid picture or decoded memory limit')
            start = frame.pts * frame.time_base
            if not 0 <= start < end or (not pts and start != 0) or (pts and start <= pts[-1]):
                raise ValueError('expected increasing, zero-based display timestamps')
            pts.append(start)
            pictures.append(frame.to_ndarray(format='rgb24').tobytes())
        if not pts:
            raise ValueError('empty video fixture')
    return Film(tuple(pts), end, width, height, tuple(pictures))


class Transport:
    """The decoder clock has one time anchor; frame boundaries never move that anchor."""
    def __init__(self, now=time.perf_counter_ns):
        self.now = now
        self.epoch = self.serial = 0
        self.film = None
        self.paused = True
        self.rate = Fraction(1)
        self._target = self._anchor = Fraction(0)
        self._since = now()

    def load(self, generation, seconds):
        if generation < self.epoch or not math.isfinite(seconds):
            return None
        self.serial += 1
        self.film = None
        self.paused = True
        self.epoch = max(self.epoch, generation)
        self.seek(seconds, self.epoch)
        return self.serial

    def accept(self, serial, film):
        if serial != self.serial or self.film is not None or film is None:
            return False
        self.film = film
        self._since = self.now()
        self._anchor = min(film.end, max(Fraction(0), film.source_time(self._target)))
        return True

    def position(self, at=None):
        if self.paused or self.film is None:
            return self._anchor
        elapsed = max(0, (self.now() if at is None else at) - self._since)
        return min(self.film.end, self._anchor + self.rate * Fraction(elapsed, 1_000_000_000))

    def seek(self, seconds, generation):
        if generation < self.epoch or not math.isfinite(seconds):
            return False
        self.epoch = generation
        self._target = seconds
        if self.film is None:
            self._anchor = max(Fraction(0), Fraction(str(seconds)))
        else:
            self._anchor = min(self.film.end, max(Fraction(0), self.film.source_time(seconds)))
        self._since = self.now()
        return True

    def set_transport(self, *, paused=None, rate=None):
        now = self.now()
        self._anchor = self.position(now)
        self._since = now
        if paused is not None:
            self.paused = bool(paused)
        if rate is not None:
            if not math.isfinite(rate) or not .1 <= rate <= 8:
                raise ValueError('invalid playback rate')
            self.rate = Fraction(str(rate))

    def sample(self):
        if self.film is None:
            return None
        position = self.position()
        index = self.film.locate(position)
        start, end = self.film.interval(index)
        return position, index, start, end

    def step(self, backwards):
        if self.film is None:
            return False
        self.set_transport(paused=True)
        target = self.film.locate(self._anchor) + (-1 if backwards else 1)
        if not 0 <= target < len(self.film.starts):
            return False
        return self.seek(self.film.starts[target], self.epoch)
