"""Sound on a clock: sample positions, codec delay, resampling and the edges of a cut.

Sample ``i`` of a stream sits at ``start + i / rate``. Coded sound also contains samples that
are not programme: *priming* before it (encoder delay) and *padding* after it.
"""
from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction

from .timebase import NEAR_AWAY, as_fraction, ceil, divide, floor, to_int

# Samples per packet and priming at the codec's own rate. The values are the ones the software
# encoders used here report (``initial_padding``); other encoders differ, see ``PRIMING_KNOWN``.
PACKET = {'aac': 1024, 'opus': 960, 'mp3': 1152, 'pcm': 1}
PRIMING = {'aac': 1024, 'opus': 312, 'mp3': 1105, 'pcm': 0, 'flac': 0}
PRIMING_KNOWN = {
    'aac': {'FFmpeg aac': 1024, 'libfdk_aac': 2048, 'Apple AAC': 2112, 'Media Foundation / HE-AAC': 'varies'},
    'opus': {'libopus 20 ms': 312, 'pre-skip in the header rules': 'any'},
    'mp3': {'LAME': 1105},
}


@dataclass(frozen=True)
class AudioTrack:
    rate: int
    samples: int                      # programme samples, without priming and padding
    start: Fraction = Fraction(0)     # source time of programme sample 0
    priming: int = 0
    padding: int = 0
    tick: Fraction = Fraction(0)      # clock of the container: a position read after a seek is no finer

    def __post_init__(self):
        object.__setattr__(self, 'start', as_fraction(self.start))
        object.__setattr__(self, 'tick', as_fraction(self.tick))

    @property
    def stop(self) -> Fraction:
        return self.start + Fraction(self.samples, self.rate)

    def time(self, sample) -> Fraction:
        return self.start + Fraction(sample) / self.rate

    def position(self, source: Fraction) -> Fraction:
        """Exact (fractional) programme sample at a source time."""
        return (source - self.start) * self.rate

    def window(self, begin: Fraction, end: Fraction):
        """Programme samples inside the half-open range [begin, end), clipped to the stream."""
        low = min(max(0, ceil(self.position(begin))), self.samples)
        high = min(max(0, ceil(self.position(end))), self.samples)
        return low, max(low, high)

    def coded_position(self, sample: int) -> int:
        """Index of a programme sample in the raw decoder output, priming included."""
        return sample + self.priming

    def unsignalled_shift(self) -> Fraction:
        """How late the programme sounds when a player does not know about the priming."""
        return Fraction(self.priming, self.rate)


def coded(track: AudioTrack, codec: str) -> AudioTrack:
    """The same programme after an encoder added its priming and filled the last packet."""
    priming, packet = PRIMING.get(codec, 0), PACKET.get(codec, 1)
    total = track.samples + priming
    return AudioTrack(track.rate, track.samples, track.start, priming, -total % packet)


def resampled_count(samples: int, source_rate: int, target_rate: int, rounding: str = 'ceil') -> int:
    return divide(samples * target_rate, source_rate, rounding)


def sample_at(seconds: Fraction, rate: int, rounding: str = NEAR_AWAY) -> int:
    return to_int(seconds * rate, rounding)


def samples_of_frames(frame: int, fps: Fraction, rate: int) -> Fraction:
    """Exact sample position of a picture edge. Only a whole number where the rates divide."""
    return Fraction(frame) * rate / fps


def packet_grid(track: AudioTrack, packet: int):
    """[(first programme sample, count)] of every packet; the first may start before the programme."""
    out, position = [], -track.priming
    while position < track.samples:
        out.append((position, packet))
        position += packet
    return out


def packets_touching(track: AudioTrack, packet: int, begin: Fraction, end: Fraction):
    """Whole packets a stream copy must keep for [begin, end): (first packet, last + 1)."""
    low, high = track.window(begin, end)
    return floor(Fraction(low + track.priming, packet)), ceil(Fraction(high + track.priming, packet))
