"""Integrated speed mapping. No project codec or playback dependency.

Knots are (project ms, d(source ms)/d(project ms), outgoing interpolation).
Source is the integral of speed. Nonnegative rates allow a true flat interval.
Spans own [start, end); evaluation also accepts the terminal boundary for cuts.
Run with python -m twobyteasr.timeline.retime_curve for a small example.
"""
from bisect import bisect_left, bisect_right
from dataclasses import dataclass
from fractions import Fraction

MAX_WIDTH = Fraction(1, 10**9)  # project ms; forward evaluation is exact


def _number(value):
    return Fraction(str(value))


@dataclass(frozen=True)
class Inverse:
    """A single root enclosed by [lo, hi], or the *entire* closed level set of a hold."""
    lo: Fraction
    hi: Fraction
    hold: bool = False

    def point(self):
        if self.hold:
            raise ValueError('freeze has no unique project instant')
        return (self.lo + self.hi) / 2


@dataclass(frozen=True)
class _Span:
    start: Fraction
    end: Fraction
    initial: Fraction
    final: Fraction
    shape: str

    def integral(self, time):
        width = self.end - self.start
        u = (time - self.start) / width
        # Integral from 0 to u of x, or of smoothstep 3x² - 2x³.
        weight = u**2 / 2 if self.shape == 'linear' else u**3 - u**4 / 2
        return width * (self.initial * u + (self.final - self.initial) * weight)


class Curve:
    """Continuous speed, monotone source position. No interpolation across a clip join."""

    def __init__(self, knots, source_start=0):
        points = [(_number(t), _number(rate), shape) for t, rate, shape in knots]
        self.times = tuple(t for t, _, _ in points)
        if len(points) < 2 or any(t < 0 or rate < 0 or mode not in ('linear', 'smooth')
                                  for t, rate, mode in points):
            raise ValueError('need two or more nonnegative knots with known interpolation')
        self.spans = tuple(_Span(a, b, r, s, shape)
                           for (a, r, shape), (b, s, _) in zip(points, points[1:]))
        if any(piece.end <= piece.start for piece in self.spans):
            raise ValueError('project times must increase strictly')
        prefix = [_number(source_start)]
        if prefix[0] < 0:
            raise ValueError('negative source start')
        for piece in self.spans:
            prefix.append(prefix[-1] + piece.integral(piece.end))
        self.sources = tuple(prefix)

    def source(self, time):
        t = _number(time)
        if not self.times[0] <= t <= self.times[-1]:
            raise ValueError('outside project interval')
        if t == self.times[-1]:
            return self.sources[-1]
        i = bisect_right(self.times, t) - 1
        return self.sources[i] + self.spans[i].integral(t)

    def inverse(self, source):
        s = _number(source)
        if not self.sources[0] <= s <= self.sources[-1]:
            raise ValueError('outside source interval')
        j = bisect_left(self.sources, s)
        if s == self.sources[j]:
            last = bisect_right(self.sources, s) - 1
            return Inverse(self.times[j], self.times[last], j != last)
        piece = self.spans[j - 1]
        offset = s - self.sources[j - 1]
        if piece.initial == piece.final:
            t = piece.start + offset / piece.initial
            return Inverse(t, t)
        lo, hi = piece.start, piece.end
        while hi - lo > MAX_WIDTH:
            mid = (lo + hi) / 2
            area = piece.integral(mid)
            if area == offset:
                return Inverse(mid, mid)
            if area < offset:
                lo = mid
            else:
                hi = mid
        return Inverse(lo, hi)

    def window(self, start, end):
        """Cut without fitting a new smoothstep. Local project time starts at zero."""
        a, b = _number(start), _number(end)
        if not self.times[0] <= a < b <= self.times[-1]:
            raise ValueError('invalid cut')
        return Window(self, a, b)


@dataclass(frozen=True)
class Window:
    parent: Curve
    start: Fraction
    end: Fraction

    def source(self, local):
        t = self.start + _number(local)
        if not self.start <= t <= self.end:
            raise ValueError('outside cut')
        return self.parent.source(t)

    def inverse(self, source):
        s = _number(source)
        if not self.parent.source(self.start) <= s <= self.parent.source(self.end):
            raise ValueError('source not retained')
        match = self.parent.inverse(s)
        a = max(self.start, match.lo)
        b = min(self.end, match.hi)
        return Inverse(a - self.start, b - self.start, match.hold and a < b)


def durations_at_cuts(lengths, initial, final, shape):
    """Bake the integrated curve only at existing cuts, keeping the project format constant-rate.

    Derive the total time from the exact area of a unit-width profile. Round cumulative
    boundaries, not the duration of each cell, to avoid a long run of one-ms errors.
    """
    lengths = tuple(lengths)
    a, b = map(_number, (initial, final))
    if len(lengths) < 2 or any(type(n) is not int or n <= 0 for n in lengths):
        raise ValueError('请至少选择两个连续片段')
    if not all(Fraction(1, 8) <= r <= 8 for r in (a, b)):
        raise ValueError('曲线起止速度须在 0.125 至 8 倍之间')
    if shape not in ('linear', 'smooth'):
        raise ValueError('未知的速度曲线')
    unit = Curve([(0, a, shape), (1, b, shape)])
    width = sum(lengths) / unit.source(1)
    clock = Curve([(0, a, shape), (width, b, shape)])
    durations = []
    here = total = 0
    for length in lengths:
        total += length
        end = round(clock.inverse(total).point())
        duration = end - here
        if duration < 1 or not Fraction(1, 8) <= Fraction(length, duration) <= 8:
            raise ValueError('片段太短，切点取整后超出速度范围，请调整曲线端点')
        durations.append(duration)
        here = end
    return durations


if __name__ == '__main__':
    demo = Curve([(0, 1, 'smooth'), (800, 0, 'linear'), (1200, 0, 'smooth'), (2000, 1, 'linear')])
    for ms in (0, 300, 800, 1000, 1200, 1800, 2000):
        at = demo.source(ms)
        print(f'{ms} ms -> {at} source ms -> {demo.inverse(at)}')
