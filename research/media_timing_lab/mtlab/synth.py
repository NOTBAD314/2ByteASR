"""Test media from a recipe: exact timestamps in, one real file out.

Pictures travel to FFmpeg through a small Matroska stream written here, because it can carry
any presentation time with nanosecond resolution; no filter ever computes a timestamp.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field, replace
from fractions import Fraction
import json
from pathlib import Path
import struct
import tempfile

import numpy as np

from . import identity, sound
from .audio import AudioTrack
from .ff import ffmpeg
from .timebase import MPEG, MS, NEAR_AWAY, as_fraction, floor, mp4_time_base, to_int
from .timeline import Source
from .video import VideoTrack, from_times, vfr_times

EXTENSION = {'mp4': 'mp4', 'mov': 'mov', 'matroska': 'mkv', 'webm': 'webm', 'mpegts': 'ts', 'flv': 'flv', 'avi': 'avi',
             'fmp4': 'mp4', 'nut': 'nut'}
COLOURS = {
    'bt709': ('bt709', 'bt709', 'bt709', 'tv'), 'bt601': ('smpte170m', 'smpte170m', 'smpte170m', 'tv'),
    'bt709-full': ('bt709', 'bt709', 'bt709', 'pc'), 'pq': ('bt2020', 'smpte2084', 'bt2020nc', 'tv'),
}


@dataclass(frozen=True)
class Picture:
    """One video stream. ``rate`` for constant rate, or a named ``vfr`` pattern."""
    rate: str = '30'
    vfr: str = ''
    seed: int = 0
    seconds: str = '2'
    start: str = '0'                     # PTS of the first frame, seconds
    codec: str = 'libx264'
    gop: int = 48
    b_frames: int = 0
    pyramid: bool = False
    open_gop: bool = False
    colour: str = ''                     # '' = no colour tags at all


@dataclass(frozen=True)
class Sound:
    codec: str = 'aac'
    rate: int = 48000
    seconds: str = '2'
    start: str = '0'                     # PTS of the first programme sample, seconds
    channels: int = 1
    kbps: int = 160

    def first_tick(self) -> int:
        """The start as a whole sample number; no stream can begin between two samples."""
        return to_int(as_fraction(self.start) * self.rate, NEAR_AWAY)

    def first_time(self) -> Fraction:
        return Fraction(self.first_tick(), self.rate)


@dataclass(frozen=True)
class Recipe:
    id: str
    key: int
    container: str = 'mp4'
    video: Picture | None = field(default_factory=Picture)
    audio: tuple = (Sound(),)

    def to_dict(self):
        return dict(asdict(self), audio=[asdict(a) for a in self.audio])

    @classmethod
    def from_dict(cls, data):
        return cls(data['id'], data['key'], data.get('container', 'mp4'),
                   Picture(**data['video']) if data.get('video') else None,
                   tuple(Sound(**a) for a in data.get('audio', ())))

    # ------------------------------------------------ what the file must contain

    def times(self) -> list:
        """Exact display edges in seconds, the last frame's end included."""
        video, start = self.video, as_fraction(self.video.start)
        if video.vfr:
            return [start + t for t in vfr_times(video.vfr, video.seconds, video.seed)]
        rate = as_fraction(video.rate)
        if video.codec == 'mpeg2video':                 # its clock is the frame rate, start included
            start = Fraction(to_int(start * rate, NEAR_AWAY)) / rate
        count = max(1, to_int(as_fraction(video.seconds) * rate, NEAR_AWAY))
        return [start + i / rate for i in range(count + 1)]

    def encoder_base(self) -> Fraction:
        """A clock in which the encoder can hold these times (exactly, for constant rates)."""
        if self.video.codec == 'mpeg2video' or self.container == 'avi':
            return 1 / as_fraction(self.video.rate)
        if self.video.vfr:
            return Fraction(1, 60000) if self.video.codec == 'mpeg4' else MPEG
        base = mp4_time_base(as_fraction(self.video.rate))
        start = as_fraction(self.video.start) / base
        return base if start.denominator == 1 or self.video.codec == 'mpeg4' else base / start.denominator

    def container_base(self) -> Fraction:
        """The time base in which this container will store the pictures' PTS."""
        if self.container in ('matroska', 'webm', 'flv'):
            return MS
        if self.container == 'mpegts':
            return MPEG
        if self.container == 'avi':
            return 1 / as_fraction(self.video.rate)
        return self.encoder_base()

    def expected(self, path='') -> Source:
        """The model's own description of the file, before anything has been decoded.

        Source time starts at the earliest stream. Priming that a container cannot hide moves
        every stream alike; ``probe`` reports what really happened.
        """
        edges = self.times() if self.video else []
        starts = edges[:1] + [a.first_time() for a in self.audio]
        origin = min(starts)
        track = None
        if self.video:
            track = replace(from_times(edges, self.container_base()), origin=origin,
                            rate=None if self.video.vfr else as_fraction(self.video.rate))
        sounds = tuple(AudioTrack(a.rate, floor(as_fraction(a.seconds) * a.rate), a.first_time() - origin)
                       for a in self.audio)
        return Source(track, sounds, str(path), self.key)


# ---------------------------------------------------------------- a Matroska pipe for raw pictures

def _size(value: int) -> bytes:
    return struct.pack('>Q', 1 << 56 | value)


def _element(name: int, body: bytes) -> bytes:
    raw = name.to_bytes((name.bit_length() + 7) // 8, 'big')
    return raw + _size(len(body)) + body


def _number(name: int, value: int) -> bytes:
    return _element(name, value.to_bytes(max(1, (value.bit_length() + 7) // 8), 'big'))


def raw_stream(frames, times, width=identity.WIDTH, height=identity.HEIGHT, rate=None, durations=True):
    """Matroska bytes: uncompressed yuv420p pictures at exact ``times`` (seconds, >= 0).

    Give one more time than pictures to state how long the last one lasts.

    Without ``durations`` no picture says how long it lasts, as with many screen recorders.
    ``rate`` only announces the nominal rate, which encoders such as MPEG-2 insist on.
    """
    yield _element(0x1A45DFA3, _number(0x4286, 1) + _number(0x42F7, 1) + _number(0x42F2, 4) + _number(0x42F3, 8)
                   + _element(0x4282, b'matroska') + _number(0x4287, 4) + _number(0x4285, 2))
    yield bytes.fromhex('18538067') + b'\x01' + b'\xff' * 7
    yield _element(0x1549A966, _number(0x2AD7B1, 1) + _element(0x4D80, b'mtlab') + _element(0x5741, b'mtlab'))
    picture = _number(0xB0, width) + _number(0xBA, height) + _element(0x2EB524, b'I420')
    yield _element(0x1654AE6B, _element(0xAE, _number(0xD7, 1) + _number(0x73C5, 1) + _number(0x83, 1)
                                        + _number(0x9C, 0) + (_number(0x23E383, to_int(1_000_000_000 / rate, NEAR_AWAY)) if rate else b'')
                                        + _element(0x86, b'V_UNCOMPRESSED') + _element(0xE0, picture)))
    stamps = [to_int(as_fraction(t) * 1_000_000_000, NEAR_AWAY) for t in times]
    for i, data in enumerate(frames):
        block = _element(0xA1, b'\x81\x00\x00\x00' + data)
        if durations and i + 1 < len(stamps):                         # one more time than pictures: the last one's end
            block += _number(0x9B, stamps[i + 1] - stamps[i])
        yield _element(0x1F43B675, _number(0xE7, stamps[i]) + _element(0xA0, block))


# ---------------------------------------------------------------- encoder options

def video_options(video: Picture) -> list:
    g, b, name = video.gop, video.b_frames, video.codec
    if name == 'libx264':
        return ['-preset', 'ultrafast', '-crf', '20', '-x264-params',
                f'keyint={g}:min-keyint={1 if video.open_gop else g}:scenecut=0:bframes={b}:b-adapt=0:'
                f'b-pyramid={"normal" if video.pyramid else "none"}:open-gop={int(video.open_gop)}:'
                'ref=4:weightp=0:rc-lookahead=0:sync-lookahead=0:mbtree=0']
    if name == 'libx265':
        return ['-preset', 'ultrafast', '-crf', '22', '-x265-params',
                f'keyint={g}:min-keyint={1 if video.open_gop else g}:scenecut=0:bframes={b}:b-adapt=0:'
                f'b-pyramid={int(video.pyramid)}:open-gop={int(video.open_gop)}:pools=none:frame-threads=1:log-level=error']
    if name == 'libvpx-vp9':
        return ['-deadline', 'realtime', '-cpu-used', '8', '-b:v', '0', '-crf', '30', '-g', str(g),
                '-auto-alt-ref', '1' if b else '0', '-lag-in-frames', '16' if b else '0']
    if name == 'libsvtav1':
        return ['-preset', '12', '-crf', '20', '-g', str(g), '-svtav1-params', 'lp=1']
    if name in ('mpeg4', 'mpeg2video'):
        return ['-q:v', '3', '-g', str(g), '-bf', str(b), '-sc_threshold', '1000000000', '-b_strategy', '0',
                *([] if video.open_gop else ['-flags', '+cgop'])]
    if name == 'ffv1':
        return ['-level', '3', '-g', '1']
    if name == 'prores_ks':
        return ['-profile:v', '0', '-pix_fmt', 'yuv422p10le']
    if name.endswith('_nvenc'):
        return ['-preset', 'p1', '-rc', 'constqp', '-qp', '22', '-g', str(g), '-bf', str(b), '-forced-idr', '1',
                '-no-scenecut', '1']
    return ['-g', str(g)]


def colour_options(name: str) -> list:
    if not name:
        return []
    primaries, transfer, matrix, spread = COLOURS[name]
    return ['-color_primaries', primaries, '-color_trc', transfer, '-colorspace', matrix, '-color_range', spread]


def audio_options(index: int, item: Sound) -> list:
    codec = 'libopus' if item.codec == 'opus' else 'libmp3lame' if item.codec == 'mp3' else item.codec
    out = [f'-c:a:{index}', codec, f'-ar:a:{index}', str(item.rate), f'-ac:a:{index}', str(item.channels)]
    if not codec.startswith('pcm') and codec != 'flac':
        out += [f'-b:a:{index}', f'{item.kbps}k']
    if codec == 'libopus':
        out += [f'-application:a:{index}', 'audio']
    return out


def muxer(container: str, base: Fraction | None) -> list:
    if container in ('mp4', 'mov', 'fmp4'):
        out = ['-f', 'mov' if container == 'mov' else 'mp4']
        if base:
            out += ['-video_track_timescale', str(base.denominator)]
        return out + (['-movflags', 'frag_keyframe+empty_moov+delay_moov'] if container == 'fmp4' else [])
    if container == 'mpegts':
        return ['-f', 'mpegts', '-muxdelay', '0', '-muxpreload', '0']
    return ['-f', container]


def encode(path, frames, times, video: Picture | None, sounds, container: str, base: Fraction | None,
           extra=(), timeout=300) -> Path:
    """Encode exact pictures and exact samples. ``sounds``: ``[(Sound, float array)]``.

    ``times`` holds one more entry than there are pictures: the end of the last one. Without it
    MP4/MOV may give the last picture no duration, and players then drop it.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=path.parent) as folder:
        args, maps = ['-copyts', '-threads', '1'], []
        announced = as_fraction(video.rate) if video and video.codec == 'mpeg2video' else None
        if video:
            args += ['-f', 'matroska', '-i', 'pipe:0']
            maps += ['-map', '0:v:0']
        for i, (item, data) in enumerate(sounds):
            raw = Path(folder) / f'{i}.f32'
            np.asarray(data, np.float32).repeat(item.channels).tofile(raw)
            args += ['-f', 'f32le', '-ar', str(item.rate), '-ac', str(item.channels), '-i', str(raw)]
            # Stamp by sample number: an offset given in seconds passes through microseconds.
            maps += ['-map', f'{i + bool(video)}:a:0', f'-filter:a:{i}',
                     f'asettb=1/{item.rate},asetpts=N+{item.first_tick()}']
        args += maps + ['-map_metadata', '-1', '-fflags', '+bitexact', '-threads', '1']
        if video:
            args += ['-fps_mode', 'passthrough', '-enc_time_base:v', f'{base.numerator}:{base.denominator}']
            args += ['-c:v', video.codec] + (['-pix_fmt', 'yuv420p'] if video.codec != 'prores_ks' else [])
            args += video_options(video) + colour_options(video.colour)
        for i, (item, _) in enumerate(sounds):
            args += audio_options(i, item)
        args += muxer(container, base if video else None) + list(extra) + [str(path)]
        ffmpeg(*args, data=b''.join(raw_stream(frames, times, rate=announced)) if video else None, timeout=timeout)
    return path


def build(recipe: Recipe, folder, *, force=False) -> Path:
    """The file of a recipe, generated once per folder. The recipe is kept beside it."""
    path = Path(folder) / f'{recipe.id}.{EXTENSION[recipe.container]}'
    note = path.with_suffix(path.suffix + '.json')
    text = json.dumps(recipe.to_dict(), sort_keys=True)
    if not force and path.exists() and note.exists() and note.read_text('utf8') == text:
        return path
    sounds = [(item, sound.programme(sound.stream_key(recipe.key, i), item.seconds, item.rate))
              for i, item in enumerate(recipe.audio)]
    times, base = [], None
    if recipe.video:
        times, base = recipe.times(), recipe.encoder_base()
    encode(path, (identity.picture(recipe.key, i) for i in range(len(times) - 1)), times, recipe.video, sounds,
           recipe.container, base)
    note.write_text(text, 'utf8')
    return path
