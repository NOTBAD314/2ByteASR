"""Continuous, clip-local time mapping shared by picture, captions and audio.

All times are relative milliseconds. The project still stores whole-ms edit
boundaries. Normalize the integral once so the resulting time map closes on
both original source edges, including after an NTSC cut.
"""
from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction
from math import isfinite

from .retime_curve import Curve


@dataclass(frozen=True)
class ContinuousClock:
    span: int
    initial: Fraction
    final: Fraction
    shape: str

    def __init__(self, span, initial, final, shape):
        if type(span) is not int or span <= 0:
            raise ValueError('原片区间无效')
        try:
            first, last = Fraction(str(initial)), Fraction(str(final))
        except (ValueError, OverflowError, ZeroDivisionError) as exc:
            raise ValueError('片内变速需要两个有限的正速度') from exc
        if (shape not in ('linear', 'smooth') or not all(
                Fraction(1, 8) <= v <= 8 for v in (first, last))):
            raise ValueError('请使用线性或平滑曲线，速度范围为 0.125 至 8 倍')
        length = round(2 * span / (first + last))
        if length <= 0:
            raise ValueError('片段过短')
        factor = Fraction(2 * span, length) / (first + last)
        object.__setattr__(self, 'span', span)
        object.__setattr__(self, 'initial', first)
        object.__setattr__(self, 'final', last)
        object.__setattr__(self, 'shape', shape)
        object.__setattr__(self, 'duration', length)
        object.__setattr__(self, 'factor', factor)
        object.__setattr__(self, 'curve', Curve([(0, first * factor, shape), (length, last * factor, shape)]))

    def source(self, local):
        return self.curve.source(local)

    def project(self, offset):
        """Invert the continuous area. No rounding to frame number or whole ms."""
        return self.curve.inverse(offset).point()

    def presentation_tick(self, offset, ticks_per_ms):
        """Nearest output PTS, using integer comparisons at half-tick boundaries.

        For a full-resolution render we need only the destination time base,
        not a Fraction root to picosecond precision for every decoded frame.
        Compare the same normalized integral as Curve.source exactly. This
        also avoids rounding via a float near the end of a long timeline.
        """
        if type(ticks_per_ms) is not int or ticks_per_ms <= 0:
            raise ValueError('无效的时间基准')
        point = offset if isinstance(offset, Fraction) else Fraction(str(offset))
        if not 0 <= point <= self.span:
            raise ValueError('超出片段范围')
        low, high = 0, self.duration * ticks_per_ms
        width = 2 * high
        a = self.initial.numerator * self.final.denominator
        b = self.final.numerator * self.initial.denominator
        smooth = self.shape == 'smooth'
        degree = 4 if smooth else 2
        factor = self.span * point.denominator
        target = point.numerator * (a + b) * width**degree
        base = 2 * a * width**(degree - 1)
        while low < high:
            mid = (low+high) // 2
            z = 2*mid + 1
            area = z**3 * (2*width-z) if smooth else z*z
            mark = factor * (base*z + (b-a)*area)
            if mark < target or (mark == target and mid % 2):
                low = mid+1
            else:
                high = mid
        return low

    def speed(self, local):
        u = Fraction(str(local)) / self.duration
        if not 0 <= u <= 1:
            raise ValueError('超出片段范围')
        if self.shape == 'smooth':
            u = u*u*(3 - 2*u)
        return self.factor * (self.initial + (self.final-self.initial) * u)

    def window(self, start, end):
        return self.curve.window(start, end)

    def samples(self, sample_rate):
        """Integer centres on the audio lattice; no accumulated hop error."""
        return SampleClock(self, sample_rate)

    def describe(self):
        return dict(span=self.span, initial=str(self.initial), final=str(self.final), shape=self.shape)


class SampleClock:
    def __init__(self, clock, sample_rate):
        if type(sample_rate) is not int or not 8000 <= sample_rate <= 192000:
            raise ValueError('采样率无效')
        self.clock = clock
        self.sample_rate = sample_rate
        self.input_count = round(Fraction(clock.span * sample_rate, 1000))
        self.count = round(Fraction(clock.duration * sample_rate, 1000))
        self.start = float(clock.speed(0))
        self.end = float(clock.speed(clock.duration))
        self.max_speed = max(self.start, self.end) * max(
            1., 2. * self.input_count / (self.count * (self.start + self.end)))
        # Rounding the project duration by half a millisecond can move an
        # endpoint slightly past 8x. Do not silently drop source samples.
        if not isfinite(self.max_speed) or self.max_speed > 8.1 or min(self.start, self.end) < .12:
            raise ValueError('片段过短，取整后超出可用速度范围')

    def centers(self, indices):
        import numpy as np
        x = np.asarray(indices, dtype=float)
        u = np.minimum(x / self.count, 1.)
        weight = .5 * u**2 if self.clock.shape == 'linear' else u**3 * (1. - .5*u)
        integral = self.start * u + (self.end - self.start) * weight
        mapped = self.input_count * (2. / (self.start+self.end)) * integral
        # A final synthesis window can straddle the exclusive end. Its
        # right-hand samples are zeroes, never a neighbour's soundtrack.
        return np.rint(np.where(x < self.count, mapped,
                                self.input_count + (x - self.count) * self.end)).astype('int64')

    def output_frames(self, received):
        if received >= self.input_count:
            return self.count
        return round(self.clock.project(Fraction(received * 1000, self.sample_rate))
                     * self.sample_rate / 1000)


def recorded_window(asset, source_in_ms, source_out_ms):
    """Recover the original media clock for a cut of a rendered take.

    The receipt is advisory: corrupt or stale metadata must not reinterpret
    the timestamps of a normal file. Source offsets are in the parent file.
    """
    row = (getattr(asset, 'video_metadata', None) or {}).get('continuous_retime')
    if (not isinstance(row, dict) or not row.get('fingerprint')
            or row.get('fingerprint') != getattr(asset, 'fingerprint', None)):
        return None
    try:
        offset = row['source_in_ms']
        if type(offset) is not int or offset < 0:
            return None
        clock = ContinuousClock(row['span'], row['initial'], row['final'], row['shape'])
        if asset.duration_ms != clock.duration:
            return None
        curve = Curve([(0, clock.speed(0), clock.shape),
                       (clock.duration, clock.speed(clock.duration), clock.shape)], offset)
        return curve.window(source_in_ms, source_out_ms)
    except (ValueError, KeyError, TypeError, ArithmeticError):
        return None
