"""Integer ticks and rational time bases. No floats decide anything in this package.

``rescale`` is written from the definition (exact rational, then one stated rounding), so it
can judge ``av_rescale_q_rnd`` instead of repeating it.
"""
from __future__ import annotations

from fractions import Fraction
from math import gcd

Tick = int
MS = Fraction(1, 1000)
CS = Fraction(1, 100)
US = Fraction(1, 1_000_000)
MPEG = Fraction(1, 90_000)

FLOOR, CEIL, TRUNC, AWAY, NEAR_AWAY, NEAR_EVEN = 'floor', 'ceil', 'trunc', 'away', 'near_away', 'near_even'
ROUNDINGS = (FLOOR, CEIL, TRUNC, AWAY, NEAR_AWAY, NEAR_EVEN)

# The nine rates of the brief. NTSC rates are exact ratios, never 23.976 or 29.97.
RATES = {
    '23.976': Fraction(24000, 1001), '24': Fraction(24), '25': Fraction(25),
    '29.97': Fraction(30000, 1001), '30': Fraction(30), '50': Fraction(50),
    '59.94': Fraction(60000, 1001), '60': Fraction(60), '120': Fraction(120),
}
SAMPLE_RATES = (44100, 48000, 96000)


def as_fraction(value) -> Fraction:
    """Exact value of an int, Fraction, 'a/b' or decimal string; a float through its shortest text."""
    if isinstance(value, Fraction):
        return value
    if isinstance(value, bool):
        raise TypeError('a boolean is not a time')
    if isinstance(value, int):
        return Fraction(value)
    return Fraction(str(value))


def divide(numerator: int, denominator: int, rounding: str) -> int:
    """Integer division with a named rounding (denominator > 0)."""
    if denominator <= 0:
        raise ValueError('denominator must be positive')
    low, rest = divmod(numerator, denominator)
    if rest == 0 or rounding == FLOOR:
        return low
    if rounding == CEIL:
        return low + 1
    if rounding == TRUNC:
        return low + (numerator < 0)
    if rounding == AWAY:
        return low + (numerator > 0)
    twice = 2 * rest
    if twice != denominator:
        return low + (twice > denominator)
    if rounding == NEAR_AWAY:
        return low + (numerator > 0)
    if rounding == NEAR_EVEN:
        return low + (low & 1)
    raise ValueError(f'unknown rounding {rounding!r}')


def to_int(value: Fraction, rounding: str) -> int:
    return divide(value.numerator, value.denominator, rounding)


def floor(value: Fraction) -> int:
    return value.numerator // value.denominator


def ceil(value: Fraction) -> int:
    return -(-value.numerator // value.denominator)


def rescale(ticks: int, source: Fraction, target: Fraction, rounding: str = NEAR_AWAY) -> int:
    """``ticks`` of ``source`` expressed in ``target``. FFmpeg's default is ``near_away``."""
    return divide(ticks * source.numerator * target.denominator,
                  source.denominator * target.numerator, rounding)


def common_base(*bases: Fraction) -> Fraction:
    """The coarsest base in which every given base is a whole number of ticks."""
    num, den = 0, 1
    for base in bases:
        den = den * base.denominator // gcd(den, base.denominator)
    for base in bases:
        num = gcd(num, base.numerator * (den // base.denominator))
    return Fraction(num, den)


def mp4_time_base(rate: Fraction) -> Fraction:
    """FFmpeg's mov/mp4 video timescale: the rate's numerator doubled until it is at least 10000."""
    scale = rate.numerator
    while scale < 10_000:
        scale *= 2
    return Fraction(1, scale)


def as_rate(value) -> Fraction:
    """A frame rate as people and files write it: 59.94, 59.94006 and 59.94005994 all mean 60000/1001."""
    rate = as_fraction(value)
    for whole in (24, 30, 48, 60, 120, 240):
        if abs(rate - Fraction(whole * 1000, 1001)) < Fraction(1, 200):
            return Fraction(whole * 1000, 1001)
    near = Fraction(round(rate))
    return near if near and abs(rate - near) < Fraction(1, 10000) else rate.limit_denominator(100100)


def show(value: Fraction, digits: int = 6) -> str:
    """Decimal text of a rational time, with '≈' when the decimals are not the whole value."""
    scaled = divide(value.numerator * 10 ** digits, value.denominator, NEAR_EVEN)
    sign, scaled = ('-', -scaled) if scaled < 0 else ('', scaled)
    text = f'{sign}{scaled // 10 ** digits}.{scaled % 10 ** digits:0{digits}d}'
    return text if value * 10 ** digits == (scaled if not sign else -scaled) else '≈' + text
