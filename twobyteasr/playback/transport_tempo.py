"""A short-time phase vocoder on an absolute, sample-accurate presentation clock.

One feeder owns the overlap and phase state for exactly one generation.
Input and output are packed float PCM. No file access, FFTs or allocations
from this module are needed on the device callback.
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from itertools import chain, repeat
from math import isfinite

import numpy as np


@dataclass(frozen=True)
class TransportWindow:
    speed: float
    channels: int
    samples: int | None
    lane_width: int = 2
    sample_rate: int = 48000

    def __post_init__(self):
        if (not isfinite(self.speed) or not .1 <= self.speed <= 8
                or self.lane_width <= 0 or not 0 < self.channels <= 64
                or self.channels % self.lane_width or not 8000 <= self.sample_rate <= 192000
                or self.samples is not None and self.samples < 0):
            raise ValueError('Invalid input clock or channel layout')


def window_for(layers, spec, transport, origins=None):
    """A group of lanes may share a stretch only on the same time map."""
    if not spec or not layers or spec.channels * len(layers) > 64:
        return None
    rates = [float(row.get('playback_rate', 1.)) for row in layers]
    if any(rate != rates[0] for rate in rates):
        return None
    speed = rates[0] * float(transport)
    if abs(speed - 1.) < 1e-6 or not .1 <= speed <= 8.:
        return None
    if any('playbackPitchV1' in (row.get('effects') or {}) for row in layers):
        return None
    if origins is None:
        origins = [row.get('source_ms', 0) for row in layers]
    lengths = [max(0, row['source_out_ms'] - start) for row, start in zip(layers, origins)
               if row.get('source_out_ms') is not None]
    samples = (round(max(lengths) * spec.sample_rate / 1000.)
               if len(lengths) == len(layers) else None)
    return TransportWindow(speed, spec.channels * len(layers), samples, spec.channels, spec.sample_rate)


def _energy(frames, width):
    lanes = frames.reshape(len(frames), frames.shape[1] // width, width)
    return np.einsum('tlc,tlc->l', lanes, lanes, dtype=np.float64)


class _Input:
    """Read complete interleaved frames. Never extend a short read beyond a real EOF."""
    def __init__(self, stream, window, stop, half):
        self.stream = stream
        self.window = window
        self.stop = stop
        self.start = -half
        self.received = 0
        self.eof = False
        self.buffer = np.zeros((half, window.channels), '<f4')

    def region(self, start, end):
        stride = self.window.channels * 4
        limit = self.window.samples
        target = min(end, limit) if limit is not None else end
        need = max(0, target - self.received) * stride
        buf = bytearray()
        while not self.eof and len(buf) < need and not self.stop.is_set():
            block = self.stream.read(need - len(buf))
            if not block:
                self.eof = True
                break
            buf.extend(block)
        if self.stop.is_set():
            return None
        if len(buf) % stride:
            raise ValueError('Truncated interleaved PCM')
        self.received += len(buf) // stride
        self.eof |= self.received == limit
        tail = self.buffer[start-self.start:]
        self.start = start
        frames = np.frombuffer(buf, '<f4').reshape(-1, self.window.channels)
        self.buffer = np.concatenate((tail, frames))
        if len(self.buffer) < end-start:
            return np.pad(self.buffer, ((0, end-start-len(self.buffer)), (0, 0)))
        return self.buffer


class _Attacks:
    """Separate fresh spectral content from an already sounding background.

    One broad level detector can mistake a surviving bed for a surviving
    attack. Compare each bin to the same bin one source window earlier.
    Stereo partners use one continuous mask. No transient is copied or
    triggered a second time; the two spectra sum to the original.
    """

    def __init__(self, size, width):
        self.history = deque()
        self.reference = None
        self.size, self.width = size, width

    def components(self, spectrum, magnitude, center):
        while self.history and center - self.history[0][0] >= self.size:
            _, self.reference = self.history.popleft()
        energy = (magnitude ** 2).reshape(len(spectrum), -1, self.width).sum(2)
        energy[0] *= .5
        energy[-1] *= .5
        # The initial analysis window spans leading silence. Use equal
        # exposure when this estimate later becomes a spectral reference.
        saved = energy
        if center < self.size // 2:
            h = np.hanning(self.size)
            saved = energy * ((h @ h) / (h[self.size//2-center:] @ h[self.size//2-center:]))
        self.history.append((center, saved))
        if self.reference is None:
            mask = np.zeros_like(energy)
        else:
            mask = np.maximum(0., 1. - 3. * self.reference / (energy + 1.e-10))
        rising = (spectrum.reshape(len(spectrum), -1, self.width) * mask[:, :, None]).reshape(spectrum.shape)
        attack = (energy * mask).sum(0)
        return np.stack((spectrum-rising, rising), axis=1), np.stack((energy.sum(0)-attack, attack))


def _bins(window, clock, bass):
    peak = window.speed if clock is None else clock.max_speed
    # Around 20 ms for attacks, 85 ms for fundamentals at 48 kHz.
    # The bass branch is already decimated to 8–16 kHz.
    octave = (window.sample_rate // 8000).bit_length() - 1
    size = 1024 if bass else 256 << octave
    hop = size // (16 if bass else 8)
    while hop * peak > size // 2:
        hop //= 2
    return size, hop, peak


def _grains(stream, window, stop, clock, bass):
    # Source hops never exceed half a Hann window, including 8x. All
    # positions come from the absolute frame number, not a rounded step.
    size, hop, peak = _bins(window, clock, bass)
    half = size // 2
    batch = max(1, min(8, 262144 // (size * window.channels)))
    reader = _Input(stream, window, stop, half)
    weight = np.hanning(size)[:, None]
    norm = hop / np.sum(weight ** 2)
    phase = np.ones((half + 1, window.channels), dtype=np.complex128)
    bins = 2 * np.pi / size * np.arange(half + 1)[:, None]
    attacks = _Attacks(size, window.lane_width)
    wave = np.zeros((size, 2, window.channels))
    incoming = deque()
    previous = prior = last_delta = None
    frame = 0
    while not stop.is_set():
        ticks = (frame + np.arange(batch + 1)) * hop
        centers = (np.rint(ticks * window.speed).astype('int64') if clock is None
                   else clock.centers(ticks))
        origin = int(centers[0]) - half
        block = reader.region(origin, int(centers[-2]) + half)
        if block is None:
            return
        # Until EOF all requested windows including their right half are
        # available. Only invert a non-affine clock once the tail is known.
        limit = int(ticks[-1])
        if reader.eof:
            limit = (round(reader.received / window.speed) if clock is None
                     else clock.output_frames(reader.received))
        slices = centers[:-1] - centers[0]
        analysis = block[slices[:, None] + np.arange(size)]
        samples = analysis * weight
        transforms = np.fft.rfft(samples, axis=1)
        for i, spectrum in enumerate(transforms):
            at = frame * hop - half
            if stop.is_set() or reader.eof and at >= limit:
                return
            center = int(centers[i])
            width = int(centers[i+1]) - center
            if not 0 < width <= half:
                raise ValueError('Non-monotone or undersampled tempo map')
            start = center - origin
            total = _energy(block[start:start+width], window.lane_width) * (hop/width)
            mag = np.abs(spectrum)
            if prior is not None:
                delta = center - previous
                if delta != last_delta:
                    slope = bins * delta
                    turn = np.exp(-1j * slope)
                    last_delta = delta
                cross = spectrum * prior.conj()
                advance = slope + np.angle(cross * turn)
                rotation = (hop / delta - 1.) * advance
                phase *= np.cos(rotation) + 1j * np.sin(rotation)
                phase[np.abs(cross) < 1.e-9] = 1.
                # Lock only neighbouring bins to a local peak. A shared
                # frequency estimate across tracks detunes unrelated tones.
                a, b, c = mag[:-2], mag[1:-1], mag[2:]
                phase[1:-1] = np.where((a > b) & (a >= c), phase[:-2],
                                        np.where((c > b) & (c > a), phase[2:], phase[1:-1]))
                if window.lane_width == 2:
                    # A near-mono stem must retain its phase relationship
                    # when summed. Share only the phase *correction* of
                    # coherent pairs, never the channel's actual phase.
                    left, right = samples[i, :, 0::2], samples[i, :, 1::2]
                    lr = np.einsum('tc,tc->c', left, right)
                    ll = np.einsum('tc,tc->c', left, left)
                    rr = np.einsum('tc,tc->c', right, right)
                    common = lr**2 > .985**2 * ll * rr
                    np.copyto(phase[:, 1::2], phase[:, 0::2], where=common[None, :])
            prior, previous = spectrum, center
            restored = spectrum * phase
            restored, weights = attacks.components(restored, mag, center)
            incoming.append((total, weights))
            wave += weight[:, None] * np.fft.irfft(restored, n=size, axis=0) * norm
            if at >= 0:
                count = min(hop, limit - at)
                out = wave[:count].astype('<f4')
                target, first = incoming.popleft()
                packed = out.reshape(count, -1)
                actual = _energy(packed, window.lane_width)
                # Average the two spectral observations enclosing this
                # hop. Normalize their split to the measured time-domain
                # energy, including the very first and last short hop.
                scale = first + incoming[0][1]
                goal = scale * (target / np.maximum(1.e-12, scale.sum(0)))
                summed = _energy(out[:, 0] + out[:, 1], window.lane_width)
                cross = summed - actual.reshape(2, -1).sum(0)
                yield packed, np.stack((goal.ravel(), actual, np.tile(cross, 2)))
            frame += 1
            wave[:-hop] = wave[hop:]
            wave[-hop:] = 0.


def _levels(grains, window, peak):
    # Estimate power on the same source interval as the output hop.
    # Left and right get one correction; unrelated stems never share it.
    radius = 2 if peak >= 2. else 5
    weights = np.hanning(2 * radius + 3)[1:-1]
    lanes = window.channels // window.lane_width
    shape = (3, 2*lanes)
    empty = (None, np.zeros(shape))
    recent = deque(repeat(empty, radius), maxlen=len(weights))
    for item in chain(grains, repeat(empty, radius)):
        recent.append(item)
        if len(recent) < len(weights):
            continue
        powers = np.einsum('i,ijk->jk', weights, [v[1] for v in recent])
        goal, actual = powers[:2]
        gain = np.clip(np.sqrt((goal + 1.e-10) / (actual + 1.e-10)), 0., 18.)
        gain[np.abs(gain - 1.) < .025] = 1.
        gain[goal == 0] = 0.
        # Include covariance of the components. Treating them as
        # independent raises speech level even when the RMS is correct.
        pair = gain.reshape(2, lanes)
        power = (actual * gain**2).reshape(2, lanes).sum(0)
        cross = powers[2, :lanes] * pair[0] * pair[1]
        pair *= np.sqrt((power + 1.e-9) / (np.maximum(power*.75, power+cross) + 1.e-9))
        yield recent[radius][0], gain


def _stretched(stream, window, stop, clock, *, bass=False):
    peak = window.speed if clock is None else clock.max_speed
    levels = _levels(_grains(stream, window, stop, clock, bass), window, peak)
    current = next(levels, None)
    if current is None:
        return
    previous = current[1]
    while current is not None and not stop.is_set():
        block, gain = current
        following = next(levels, None)
        later = following[1] if following else gain
        frac = np.arange(len(block), dtype=float)[:, None] / len(block)
        fade = gain + np.where(frac < .5, (previous - gain) * (.5 - frac),
                               (later - gain) * (frac - .5))
        values = block.reshape(len(block), -1, window.lane_width) * fade[:, :, None]
        values = values.reshape(len(block), 2, -1, window.lane_width).sum(1)
        yield values
        previous, current = gain, following


class _FilterBank:
    """Three views of one dry stream: residual, decimated bass and level reference.

    A centred low-pass FIR and its complement share the same sample clock.
    Keep one margin on each side across FFT blocks; at a cut the exterior
    is silence, never sound from the adjacent clip. The three consumers
    advance together, so their look-ahead is bounded independent of duration.
    """

    def __init__(self, stream, window, stop, factor, *, cutoff=540.):
        self.stream, self.window, self.stop = stream, window, stop
        self.factor = factor
        self.stride = window.channels * 4
        self.done = False
        self.remaining = window.samples
        self.waiting = (bytearray(), bytearray(), bytearray())
        sr = window.sample_rate
        h = self.margin = round(sr * .008)
        self.n = 1 << (9*h - 1).bit_length()
        self.batch = (self.n - 2*h) // factor * factor
        self.input = np.zeros((h, window.channels), '<f4')
        # Close sustained tones need the longer analysis window. Both
        # crossovers are below the lowest supported reduced Nyquist rate.
        filt = np.sinc(np.arange(-h, h+1) * (2. * cutoff / sr)) * np.hanning(2*h+1)
        taps = np.zeros(self.n)
        taps[:h+1] = filt[h:]
        taps[-h:] = filt[:h]
        self.lowpass = np.fft.rfft(taps / taps.sum())[:, None]

    def _fill(self):
        h = self.margin
        frames = self.batch + 2*h - len(self.input)
        if self.remaining is not None:
            frames = min(frames, self.remaining)
        needed = frames * self.stride
        data = bytearray()
        while len(data) < needed and not self.stop.is_set():
            part = self.stream.read(needed - len(data))
            if not part:
                break
            data.extend(part)
        if self.stop.is_set():
            return
        if len(data) % self.stride:
            raise ValueError('Truncated interleaved PCM')
        if self.remaining is not None:
            self.remaining -= len(data) // self.stride
        dry = np.frombuffer(data, '<f4').reshape(-1, self.window.channels)
        x = np.concatenate((self.input, dry))
        count = min(self.batch, len(x) - h)
        self.done = count < self.batch or (len(x) == count + h and self.remaining == 0)
        if not count:
            return
        filtered = np.fft.rfft(x, self.n, axis=0) * self.lowpass
        low = np.fft.irfft(filtered, self.n, axis=0)[h:h+count]
        valid = x[h:h+count]
        self.waiting[0].extend((valid - low).astype('<f4').tobytes())
        self.waiting[1].extend(low[::self.factor].astype('<f4').tobytes())
        self.waiting[2].extend(valid.tobytes())
        self.input = x[count:].copy()

    def band(self, number):
        pending = self.waiting[number]

        class Feed:
            def read(_, count):
                while len(pending) < count and not self.done and not self.stop.is_set():
                    self._fill()
                out = bytes(pending[:count])
                del pending[:count]
                return out

        return Feed()


class _BassClock:
    """Read the original curve at absolute instants on the reduced lattice."""

    def __init__(self, clock, factor):
        self.clock, self.factor = clock, factor
        self.max_speed = clock.max_speed

    def centers(self, ticks):
        return np.rint(self.clock.centers(ticks * self.factor) / self.factor).astype('int64')

    def output_frames(self, count):
        n = self.clock.output_frames(count * self.factor)
        return (n + self.factor - 1) // self.factor


def _multiband(stream, window, stop, clock):
    factor = 1
    while window.sample_rate // factor >= 16000:
        factor *= 2
    split = _FilterBank(stream, window, stop, factor, cutoff=960. if clock is None else 540.)
    low_count = None if window.samples is None else (window.samples + factor - 1) // factor
    low_window = TransportWindow(window.speed, window.channels, low_count,
                                 window.lane_width, window.sample_rate // factor)
    subclock = _BassClock(clock, factor) if clock is not None else None
    bass = _stretched(split.band(1), low_window, stop, subclock, bass=True)
    # Six-point centred interpolation. All full synthesis blocks are an
    # integer number of bass samples. Only the last one may need trimming.
    x = np.arange(factor) / factor
    taps = np.arange(-2, 4)
    coeffs = np.array([np.prod([(x-j)/(i-j) for j in taps if j != i], axis=0) for i in taps]).T
    low = np.zeros((2, window.channels // window.lane_width, window.lane_width))
    dry = split.band(2)
    pos = origin = 0
    for high in _stretched(split.band(0), window, stop, clock):
        wanted = (len(high) + factor - 1) // factor
        while len(low) < wanted + 5:
            more = next(bass, None)
            if stop.is_set():
                return
            if more is None:
                low = np.pad(low, ((0, wanted+5-len(low)), (0, 0), (0, 0)))
                break
            low = np.concatenate((low, more))
        groups = np.lib.stride_tricks.sliding_window_view(low[:wanted+5], 6, axis=0)
        sub = np.einsum('tlcs,ds->tdlc', groups, coeffs).reshape(-1, *high.shape[1:])
        summed = high + sub[:len(high)]
        low = low[wanted:]
        pos += len(summed)
        endpoint = int(clock.centers([pos])[0]) if clock else round(pos * window.speed)
        actual = max(0, endpoint - origin)
        origin = endpoint
        raw = dry.read(actual * split.stride)
        if stop.is_set():
            return
        target = _energy(np.frombuffer(raw, '<f4').reshape(-1, window.channels), window.lane_width)
        target *= len(summed) / max(1, actual)
        measured = _energy(summed.reshape(len(summed), window.channels), window.lane_width)
        yield summed, np.stack((target, measured))


def _balance(grains, window):
    # Reconcile the joint stereo power after recombining both bands. Use a
    # continuous gain change at block boundaries, never compress each ear.
    radius = 2
    weights = np.hanning(2*radius + 3)[1:-1]
    empty = (None, np.zeros((2, window.channels // window.lane_width)))
    recent = deque(repeat(empty, radius), maxlen=len(weights))
    previous = current = gain = None
    for item in chain(grains, repeat(empty, radius+1)):
        recent.append(item)
        if len(recent) < len(weights):
            continue
        target, measured = np.einsum('i,ijk->jk', weights, [r[1] for r in recent])
        following = np.clip(np.sqrt((target + 1.e-12) / (measured + 1.e-12)), 0., 4.)
        following[target == 0] = 0.
        if current is not None:
            fraction = np.arange(len(current), dtype=float)[:, None] / len(current)
            factors = gain + np.where(fraction < .5, (previous-gain) * (.5-fraction),
                                       (following-gain) * (fraction-.5))
            yield current * factors[:, :, None]
        previous, gain = (gain if gain is not None else following), following
        current = recent[radius][0]


def _headroom(chunks):
    """One-hop attack and release on the stretched lanes, before the live mix."""
    previous = 1.
    here = next(chunks, None)
    if here is None:
        return
    def ceiling(values):
        peak = np.max(np.abs(values), axis=(0, 2))
        return .98 / np.maximum(.98, peak)

    current = ceiling(here)
    while here is not None:
        following = next(chunks, None)
        later = ceiling(following) if following is not None else current
        if np.any(current < 1.) or np.any(previous < 1.) or np.any(later < 1.):
            u = np.arange(len(here), dtype=float)[:, None] / len(here)
            gain = (1. - u) * np.minimum(previous, current) + u * np.minimum(later, current)
            here *= gain[:, :, None]
        yield here.astype('<f4').tobytes()
        previous, current, here = current, later, following


class TransportReader:
    """Read arbitrary whole frames from one decoder, without owning its lifetime."""
    def __init__(self, stream, window, stop, *, clock=None):
        self._stop = stop
        self.native = False
        lib = None
        if (clock is None and window.sample_rate in (44100, 48000)
                and window.lane_width == 2 and window.channels in (2, 4, 6, 8)):
            from . import native_tempo
            lib = native_tempo.library()
        self._chunks = None
        if lib is not None:
            self._chunks = native_tempo.chunks(lib, _FilterBank(stream, window, stop, 4, cutoff=960.))
            self.native = self._chunks is not None
        if self._chunks is None:
            self._chunks = _headroom(_balance(_multiband(stream, window, stop, clock), window))
        self._pending = bytearray()
        self._width = window.channels * 4

    def read(self, count):
        if count <= 0 or count % self._width:
            raise ValueError('Read complete PCM frames')
        while len(self._pending) < count and not self._stop.is_set():
            chunk = next(self._chunks, None)
            if not chunk:
                break
            self._pending.extend(chunk)
        if self._stop.is_set():
            self._chunks.close()
            self._pending.clear()
            return b''
        result = bytes(self._pending[:count])
        del self._pending[:count]
        return result
