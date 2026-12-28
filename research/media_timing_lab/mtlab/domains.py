"""Seven kinds of time that must never be mixed up.

An ``Instant`` carries its domain and its owner (which project, stream or file). Comparing or
subtracting two instants of different domains is an error, so a source time can only become a
project time through a mapping that says how.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from fractions import Fraction

from .timebase import as_fraction, show


class Domain(Enum):
    PROJECT = '工程時間'          # position on the editing timeline
    SOURCE = '來源時間'           # seconds since the container's presentation start
    DECODE = '解碼時間'           # DTS, in the stream's own clock
    PRESENTATION = '影格展示時間'  # PTS, in the stream's own clock
    AUDIO = '音訊取樣時間'         # sample position on the source's sample grid
    SUBTITLE = '字幕顯示時間'      # a cue edge, after the subtitle format's own rounding
    EXPORT = '匯出時間'           # output frame or sample, seconds since the export's start


class DomainError(TypeError):
    pass


@dataclass(frozen=True)
class Instant:
    domain: Domain
    owner: str
    seconds: Fraction

    def __post_init__(self):
        object.__setattr__(self, 'seconds', as_fraction(self.seconds))

    def _same(self, other):
        if not isinstance(other, Instant) or (self.domain, self.owner) != (other.domain, other.owner):
            raise DomainError(f'{self} and {other} are not on one clock')
        return other.seconds

    def __sub__(self, other):
        if isinstance(other, Instant):
            return self.seconds - self._same(other)
        return Instant(self.domain, self.owner, self.seconds - as_fraction(other))

    def __add__(self, span):
        if isinstance(span, Instant):
            raise DomainError('two instants cannot be added')
        return Instant(self.domain, self.owner, self.seconds + as_fraction(span))

    def __lt__(self, other):
        return self.seconds < self._same(other)

    def __le__(self, other):
        return self.seconds <= self._same(other)

    def __gt__(self, other):
        return self.seconds > self._same(other)

    def __ge__(self, other):
        return self.seconds >= self._same(other)

    def __str__(self):
        return f'{self.domain.value}[{self.owner}] {show(self.seconds)} s'
