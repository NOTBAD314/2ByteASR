"""Incremental burn-in on a clean, already edited CFR MP4 master.

Studio paints the timed RGBA stamps. A remote worker only receives the master
and a bounded, content-bound recipe. Each IDR starts a fresh encoder, including
on a full render. The coordinator verifies the returned video and muxes the
original continuous AAC stream(s) once. No times are rounded to milliseconds
at GOP boundaries. The normal Studio renderer owns other formats and effects.
"""
from __future__ import annotations

from base64 import b64decode, b64encode
from collections import OrderedDict
from dataclasses import asdict, dataclass, replace
from fractions import Fraction
from functools import lru_cache
from hashlib import sha256
import json
import os
from pathlib import Path
import platform
import re
from tempfile import TemporaryDirectory
import threading
from weakref import ref
import zlib

from .delta_export import fingerprint, transfer
from .export_validation import _check_cancelled

_SCHEMA = 'studio-closed-avc-v1'
_HEX = re.compile('[0-9a-f]{64}')
_MAX_RECIPE = 16 << 20
_MAX_PIXELS = 16 << 20
_MAX_FRAMES = 20_000_000
_COLORS = ('colorspace', 'color_primaries', 'color_trc', 'color_range')


def _integer(value, lower, upper):
    return type(value) is int and lower <= value <= upper


def _digest(value):
    return type(value) is str and bool(_HEX.fullmatch(value))


@dataclass(frozen=True)
class GopSettings:
    gop: int = 60
    crf: int = 18
    preset: str = 'medium'
    grade: str = 'source'

    def __post_init__(self):
        if (not _integer(self.gop, 1, 2400) or not _integer(self.crf, 1, 51)
                or self.preset not in ('ultrafast', 'superfast', 'veryfast', 'faster', 'fast', 'medium', 'slow')
                or self.grade not in ('source', 'monochrome')):
            raise ValueError('Unsupported closed GOP settings')


@dataclass(frozen=True)
class Dependency:
    """Output frames [start, stop), with handles in frames on both sides.

    Clip, effect, transition and mix identities refer to the authored program
    baked into the master or overlays. A radius includes both sides of a
    temporal filter. Unknown locality (stop=None) invalidates the whole film.
    """
    kind: str
    start: int
    stop: int | None
    identity: str
    before: int = 0
    after: int = 0
    radius: int = 0

    def __post_init__(self):
        if (self.kind not in ('clip', 'effect', 'caption', 'font', 'logo', 'glow', 'transition',
                              'temporal', 'audio_fade', 'audio_mix', 'color')
                or not isinstance(self.identity, str) or not self.identity
                or not all(_integer(x, 0, _MAX_FRAMES) for x in (self.start, self.before, self.after, self.radius))
                or (self.stop is not None and not _integer(self.stop, self.start + 1, _MAX_FRAMES))):
            raise ValueError('Invalid render dependency')

    def bounds(self, count):
        if self.stop is None or self.kind in ('audio_mix', 'color'):
            return 0, count
        return max(0, self.start - self.before - self.radius), min(count, self.stop + self.after + self.radius)


@dataclass(frozen=True)
class Overlay:
    """Compressed, straight-alpha sRGB pixels. Fade handles extend the visible interval."""
    start: int
    stop: int
    width: int
    height: int
    pixels: str
    identity: str
    x: int | None = None
    y: int | None = None
    fade_in: int = 0
    fade_out: int = 0

    def __post_init__(self):
        if (not _integer(self.start, 0, _MAX_FRAMES) or not _integer(self.stop, self.start+1, _MAX_FRAMES)
                or not _integer(self.width, 1, 8192) or not _integer(self.height, 1, 8192)
                or not all(v is None or _integer(v, 0, 8192) for v in (self.x, self.y))
                or not all(_integer(v, 0, _MAX_FRAMES) for v in (self.fade_in, self.fade_out))
                or not _digest(self.identity) or type(self.pixels) is not str or len(self.pixels) > _MAX_RECIPE):
            raise ValueError('Invalid GOP overlay')

    @classmethod
    def from_image(cls, start, stop, image, *, identity='', **geometry):
        """Freeze an image, for example a replacement logo or a Studio caption."""
        pixels = image.convert('RGBA').tobytes()
        return cls(start, stop, image.width, image.height, b64encode(zlib.compress(pixels, 3)).decode('ascii'),
                   fingerprint([identity, sha256(pixels).hexdigest()]), **geometry)

    def position(self, width, height):
        left = (width - self.width)//2 if self.x is None else self.x
        top = max(0, height - self.height - height//14) if self.y is None else self.y
        if min(left, top) < 0 or left + self.width > width or top + self.height > height:
            raise ValueError('Overlay outside the master canvas')
        return left, top

    def rgba(self):
        limit = self.width * self.height * 4
        decoder = zlib.decompressobj()
        try:
            raw = decoder.decompress(b64decode(self.pixels, validate=True), limit + 1)
        except (ValueError, zlib.error) as exc:
            raise ValueError('Invalid RGBA encoding') from exc
        if len(raw) != limit or not decoder.eof or decoder.unused_data:
            raise ValueError('Invalid RGBA length')
        return raw


def caption_overlay(start, stop, text, font, *, size=24, fill='white', stroke=1, **geometry):
    """Make a plain title with an explicit local font. Use project= for Studio styles."""
    from io import BytesIO
    from math import ceil, floor
    from PIL import Image, ImageDraw, ImageFont
    data = Path(font).read_bytes()
    face = ImageFont.truetype(BytesIO(data), size)
    layout = dict(font=face, stroke_width=stroke, align='center')
    x, y, r, b = ImageDraw.Draw(Image.new('L', (1, 1))).multiline_textbbox((0, 0), text, **layout)
    # Pillow centers odd-width lines on half-pixels. Round outwards.
    x, y, r, b = floor(x), floor(y), ceil(r), ceil(b)
    if not text.strip() or not 0 < (r-x)*(b-y) <= _MAX_PIXELS:
        raise ValueError('Empty or oversized title')
    image = Image.new('RGBA', (r-x, b-y))
    ImageDraw.Draw(image).multiline_text((-x, -y), text, fill=fill, stroke_fill='black', **layout)
    identity = [text, sha256(data).hexdigest(), size, fill, stroke]
    return Overlay.from_image(start, stop, image, identity=identity, **geometry)


@dataclass(frozen=True)
class GopTask:
    key: str
    source: Path
    recipe: Path
    output: Path
    start: int
    stop: int


@dataclass(frozen=True)
class GopResult:
    output: Path
    reused: tuple[tuple[int, int], ...]
    encoded: tuple[tuple[int, int], ...]
    reason: str
    audio_tracks: int
    mux: str = 'copy'

    @property
    def reuse_ratio(self):
        return len(self.reused) / (len(self.reused) + len(self.encoded))


def _partition(frames, settings, dependencies, overlays):
    """Index each dependency only in the windows touched by its support."""
    step = settings.gop
    if not _integer(frames, 1, _MAX_FRAMES) or frames > 100_000 * step:
        raise ValueError('Unsupported GOP count')
    parts = [(start, min(frames, start+step), [], []) for start in range(0, frames, step)]
    dependencies = tuple(dependencies)
    # A fixed look can still read changing inputs across an IDR. Bind the
    # neighbor's input identity without sending it a spurious visible stamp.
    filters = {d for d in dependencies if d.kind in ('temporal', 'transition', 'glow', 'audio_fade')
               and (d.before or d.after or d.radius)}
    # Sweep each edge outwards. At its turn a filter either intersects
    # already, or every remaining far edge is still out of reach. Sum its
    # handle once and clip the total to the connected supports. This bounds
    # all evaluation orders, including overlapping filters with no order
    # specified, without reapplying a single look until it fills the film.
    left_edges = sorted(((*d.bounds(frames), d) for d in filters if d.before or d.radius),
                        key=lambda row: -row[1])
    right_edges = sorted(((*d.bounds(frames), d) for d in filters if d.after or d.radius),
                         key=lambda row: row[0])

    def support(first, stop, item):
        if first >= stop:
            return range(0)
        audio = isinstance(item, Dependency) and item.kind in ('clip', 'audio_fade')
        low = floor = first
        budget = 0
        for a, b, effect in left_edges:
            if b <= low:
                break
            if a >= first or effect == item or (effect.kind == 'audio_fade' and not audio):
                continue
            floor = min(floor, a)
            budget += effect.before + effect.radius
            low = max(floor, first-budget)
        high = ceiling = stop
        budget = 0
        for a, b, effect in right_edges:
            if a >= high:
                break
            if b <= stop or effect == item or (effect.kind == 'audio_fade' and not audio):
                continue
            ceiling = max(ceiling, b)
            budget += effect.after + effect.radius
            high = min(ceiling, stop+budget)
        return range(low//step, (high+step-1)//step)

    for dep in dependencies:
        first, stop = dep.bounds(frames)
        token = fingerprint(asdict(dep))
        for i in support(first, stop, dep):
            parts[i][2].append(token)
    for overlay in overlays:
        first, stop = max(0, overlay.start-overlay.fade_in), min(frames, overlay.stop+overlay.fade_out)
        for i in support(first, stop, overlay):
            if parts[i][0] < stop and parts[i][1] > first:
                parts[i][3].append(overlay)
            else:
                parts[i][2].append(fingerprint(asdict(overlay)))
    return parts


def _program(base, part):
    start, stop, inputs, stamps = part
    return dict(base, start=start, stop=stop, dependencies=fingerprint(sorted(inputs)),
                layers=[asdict(p) for p in stamps])


def plan_gops(frames, source_sha256, *, settings=GopSettings(), dependencies=(), overlays=()):
    """Dry run in output frames. The encoder additionally binds the actual stream, audio and runtime."""
    if not _digest(source_sha256):
        raise ValueError('Expected source SHA-256')
    base = dict(source=source_sha256, settings=asdict(settings))
    return tuple((p[0], p[1], fingerprint(_program(base, p)))
                 for p in _partition(frames, settings, dependencies, overlays))


@lru_cache(maxsize=1)
def _engine():
    """Require matching encoder/decoder builds across the farm, not just 'h264'."""
    import av
    import numpy
    wheel = Path(av.__file__).resolve().parents[1] / 'av.libs'
    libs = sorted(p for p in wheel.glob('*') if 'x264' in p.name or 'avcodec' in p.name)
    return fingerprint([_SCHEMA, av.__version__, av.library_versions, numpy.__version__, platform.machine(),
                        transfer(__file__, None), [(p.name, transfer(p, None)) for p in libs]])


def _open(path):
    import av
    return av.open(str(Path(path).resolve()), format='mp4', timeout=30,
                   options={'protocol_whitelist': 'file', 'enable_drefs': '0', 'use_absolute_path': '0'})


def _video_spec(box, *, master=False):
    if len(box.streams.video) != 1:
        raise ValueError('A single CFR video master is required')
    stream = box.streams.video[0]
    codec, rate = stream.codec_context, stream.average_rate
    # A movie timescale of 1 kHz can round a source edit list by a fraction
    # of a millisecond even when all samples lie exactly on the NTSC lattice.
    # Check decoded input PTS independently. Our own MP4 clocks are exact.
    tolerance = Fraction(1, 1000) if master else 0
    if (codec.name != 'h264' or codec.pix_fmt != 'yuv420p' or stream.start_time != 0
            or stream.sample_aspect_ratio not in (None, 1) or not stream.frames or not stream.duration
            or not rate or abs(stream.duration*stream.time_base - stream.frames/rate) > tolerance
            or (1 / (stream.time_base * rate)).denominator != 1):
        raise ValueError('Expected zero-based CFR AVC, square pixels and 8-bit limited yuv420p')
    spec = dict(width=codec.width, height=codec.height, num=rate.numerator, den=rate.denominator,
                frames=stream.frames, **{name: getattr(codec, name) for name in _COLORS})
    _validate_video(spec)
    return spec


def _validate_video(spec):
    if (type(spec) is not dict or set(spec) != {'width', 'height', 'num', 'den', 'frames', *_COLORS}
            or not all(type(v) is int for v in spec.values())
            or not all(2 <= spec[k] <= 8192 and spec[k] % 2 == 0 for k in ('width', 'height'))
            or spec['width']*spec['height'] > _MAX_PIXELS
            or not 1 <= spec['frames'] <= _MAX_FRAMES or not 1 <= spec['den'] <= 100_100
            or not spec['den'] <= spec['num'] <= 240*spec['den']
            or spec['color_range'] not in (0, 1)
            or any(spec[k] not in (1, 2, 5, 6) for k in _COLORS[:3])):
        raise ValueError('Unsupported canvas, frame clock or SDR color configuration')


def _unique(pairs):
    row = dict(pairs)
    if len(row) != len(pairs):
        raise ValueError('Duplicate JSON key')
    return row


def _read_recipe(recipe, source_sha256):
    with Path(recipe).open('rb') as stream:
        raw = stream.read(_MAX_RECIPE + 1)
    if len(raw) > _MAX_RECIPE:
        raise ValueError('Oversized GOP recipe')
    try:
        row = json.loads(raw.decode('utf8'), object_pairs_hook=_unique)
        if (type(row) is not dict
                or set(row) != {'key', 'source', 'video', 'settings', 'engine', 'audio', 'dependencies',
                                'layers', 'start', 'stop'}
                or not all(_digest(row[k]) for k in ('key', 'source', 'engine', 'audio', 'dependencies'))
                or row['engine'] != _engine()
                or (source_sha256 is not None and row['source'] != source_sha256)):
            raise ValueError('Incompatible GOP recipe, source or encoder build')
        key = row.pop('key')
        if key != fingerprint(row):
            raise ValueError('GOP recipe content mismatch')
        spec = row['video']
        _validate_video(spec)
        settings = GopSettings(**row['settings'])
        if (asdict(settings) != row['settings'] or not _integer(row['start'], 0, spec['frames']-1)
                or row['start'] % settings.gop or not _integer(row['stop'], 1, spec['frames'])
                or row['stop'] != min(row['start'] + settings.gop, spec['frames'])
                or type(row['layers']) is not list or len(row['layers']) > 512):
            raise ValueError('Invalid GOP boundaries or layers')
        remaining = _MAX_PIXELS
        for layer in row['layers']:
            stamp = Overlay(**layer)
            remaining -= stamp.width * stamp.height
            if (remaining < 0 or asdict(stamp) != layer or stamp.start-stamp.fade_in >= row['stop']
                    or stamp.stop+stamp.fade_out <= row['start']):
                raise ValueError('Oversized or inactive pixel layer')
            stamp.position(spec['width'], spec['height'])
            stamp.rgba()
    except (TypeError, KeyError, OverflowError, RecursionError) as exc:
        raise ValueError('Invalid GOP recipe') from exc
    return key, row


def validate_recipe(recipe, *, source_sha256=None):
    """Validate the complete node contract before accepting a task."""
    return _read_recipe(recipe, source_sha256)[0]


def _rate(spec):
    return Fraction(spec['num'], spec['den'])


def _frames(box, start, spec):
    """Seek to a preceding source keyframe. Never infer an offset from decode order."""
    stream = box.streams.video[0]
    if not stream.codec_context.is_open:
        stream.codec_context.options = {'err_detect': 'explode'}
        stream.codec_context.thread_count = 1
    ticks = int(1 / (_rate(spec) * stream.time_base))
    if start:
        box.seek(start*ticks, stream=stream, backward=True)
    for frame in box.decode(stream):
        if (frame.is_corrupt or frame.pts is None or frame.pts % ticks or frame.interlaced_frame
                or frame.rotation or frame.format.name != 'yuv420p'
                or (frame.width, frame.height) != (spec['width'], spec['height'])
                or any(getattr(frame, name) != spec[name] for name in _COLORS)):
            raise ValueError('Damaged, variable, rotated or non-progressive master')
        if frame.pts >= start*ticks:
            yield frame.pts // ticks, frame


def _patch(layer, spec):
    """Precompute premultiplied luma and 2x2 alpha-weighted chroma in limited-range SDR."""
    import numpy as np
    x, y = layer.position(spec['width'], spec['height'])
    raw = np.frombuffer(layer.rgba(), np.uint8).reshape(layer.height, layer.width, 4)
    r, g, b, alpha = raw.astype(np.int32).transpose(2, 0, 1)
    if spec['colorspace'] == 1:
        luma, u, v = 47*r + 157*g + 16*b, -26*r - 87*g + 113*b, 112*r - 102*g - 10*b
    else:
        luma, u, v = 66*r + 129*g + 25*b, -38*r - 74*g + 112*b, 112*r - 94*g - 18*b

    def sub(values):
        values = np.pad(values, ((y%2, (y+layer.height)%2), (x%2, (x+layer.width)%2)))
        h, w = values.shape
        return values.reshape(h//2, 2, w//2, 2).sum(axis=(1, 3), dtype=np.int32)

    chroma = sub(alpha)
    return ((x, y, 255, alpha, (16 + ((luma+128) >> 8)) * alpha),
            (x//2, y//2, 1020, chroma, sub((128 + ((u+128) >> 8)) * alpha)),
            (x//2, y//2, 1020, chroma, sub((128 + ((v+128) >> 8)) * alpha)))


def _compose(frame, index, layers, monochrome):
    import numpy as np
    if not layers and not monochrome:
        return
    frame.make_writable()
    planes = [np.ndarray((p.height, p.width), np.uint8, buffer=p, strides=(p.line_size, 1))
              for p in frame.planes]
    if monochrome:
        for plane in planes[1:]:
            plane.fill(128)
    for layer, patch in layers:
        if not layer.start-layer.fade_in <= index < layer.stop+layer.fade_out:
            continue
        weight = 255
        if index < layer.start:
            weight = round(255*(index-layer.start+layer.fade_in+1)/(layer.fade_in+1))
        elif index >= layer.stop:
            weight = round(255*(layer.stop+layer.fade_out-index)/(layer.fade_out+1))
        for plane, (x, y, total, alpha, pixels) in zip(planes, patch):
            h, w = alpha.shape
            dst = plane[y:y+h, x:x+w]
            denom = total*255
            dst[:] = (pixels*weight + dst*(denom-alpha*weight) + denom//2)//denom


def _encode(frames, key, program, output, cancelled):
    import av
    settings = GopSettings(**program['settings'])
    spec = program['video']
    rate = _rate(spec)
    layers = [Overlay(**row) for row in program['layers']]
    patches = [(stamp, _patch(stamp, spec)) for stamp in layers]
    options = {'video_track_timescale': str(rate.numerator), 'movie_timescale': str(rate.numerator)}
    with Path(output).open('xb') as stream, av.open(stream, 'w', format='mp4', options=options) as segment:
        segment.metadata['comment'] = key
        video = segment.add_stream('libx264', rate=rate)
        video.width, video.height, video.pix_fmt = spec['width'], spec['height'], 'yuv420p'
        codec = video.codec_context
        codec.gop_size, codec.max_b_frames, codec.thread_count = settings.gop, 0, 1
        for name in _COLORS:
            setattr(codec, name, spec[name])
        video.options = {'crf': str(settings.crf), 'preset': settings.preset,
                         'x264-params': 'cpu-independent=1:open-gop=0:scenecut=0:bframes=0'}
        for i in range(program['start'], program['stop']):
            _check_cancelled(cancelled)
            stamp, frame = next(frames, (-1, None))
            if stamp != i:
                raise ValueError('Source has a missing or repeated presentation timestamp')
            _compose(frame, stamp, patches, settings.grade == 'monochrome')
            frame.time_base, frame.pts, frame.duration = 1/rate, i-program['start'], 1
            frame.pict_type = av.video.frame.PictureType.NONE
            segment.mux(video.encode(frame))
        segment.mux(video.encode(None))


def _hash(path, cancelled):
    from .render_digest import verified_digest
    return verified_digest(path, cancelled, transfer, dict(scans=0, hits=0, read_bytes=0))


def encode_gop(source, recipe, output, *, cancelled=None):
    """W14 worker entry point. No external command, path, filter or font comes from the recipe."""
    key, program = _read_recipe(recipe, _hash(source, cancelled))
    with _open(source) as box:
        if _video_spec(box, master=True) != program['video']:
            raise ValueError('Master does not match the requested GOP')
        _encode(_frames(box, program['start'], program['video']), key, program, output, cancelled)
    if _hash(source, cancelled) != program['source']:
        raise ValueError('Source changed during GOP encoding')
    return key


def _audio_streams(box, spec):
    tracks = box.streams.audio
    duration = spec['frames'] / _rate(spec)
    for track in tracks:
        if (track.codec_context.name != 'aac' or not track.frames or not track.duration
                or track.time_base * track.sample_rate != 1 or track.start_time != 0
                or abs(track.duration*track.time_base-duration) >
                max(1/_rate(spec), Fraction(1024, track.sample_rate))):
            raise ValueError('Expected continuous, zero-based AAC matching the video duration')
    return tracks


def _audio_packets(box, tracks, outputs, cancelled):
    counts = [0] * len(tracks)
    ends = [0] * len(tracks)
    locations = {track.index: i for i, track in enumerate(tracks)}
    if not tracks:
        return
    for packet in box.demux(*tracks):
        if not packet.size:
            continue
        i = locations[packet.stream.index]
        track = tracks[i]
        stamp = packet.pts
        if (packet.is_corrupt or stamp is None or stamp != packet.dts or not packet.duration
                or (counts[i] and ends[i] != stamp) or (not counts[i] and stamp > 0)
                or (counts[i]+1 < track.frames and packet.duration != track.codec_context.frame_size)):
            raise ValueError('Discontinuous AAC, use the Studio audio mix first')
        counts[i] += 1
        ends[i] = stamp + packet.duration
        if counts[i] % 1024 == 0:
            _check_cancelled(cancelled)
        packet.stream = outputs[i]
        yield packet, track.sample_rate
    if counts != [track.frames for track in tracks] or ends != [track.duration for track in tracks]:
        raise ValueError('Incomplete AAC track')


def _idr(packet):
    """Require a complete IDR as the first VCL NAL in the MP4 sample."""
    data = memoryview(packet)
    offset = 0
    while offset+4 < len(data):
        size = int.from_bytes(data[offset:offset+4], 'big')
        offset += 4
        if not 0 < size <= len(data)-offset:
            return False
        kind = data[offset] & 31
        if 1 <= kind <= 5:
            return kind == 5
        offset += size
    return False


def _copy_segment(segment, task, spec, film, output, extradata, *, verify, cancelled):
    """Verify one stamp at a time while copying compressed packets without transcoding."""
    if len(segment.streams.video) != 1:
        raise ValueError('Expected a video segment')
    video = segment.streams.video[0]
    count = task.stop-task.start
    rate = _rate(spec)
    if (len(segment.streams) != 1 or segment.metadata.get('comment') != task.key
            or _video_spec(segment) != dict(spec, frames=count)
            or video.codec_context.extradata != extradata or video.codec_context.has_b_frames
            or not extradata or len(extradata) < 5 or (extradata[4] & 3) != 3):
        raise ValueError('Incompatible AVC parameters or segment identity')
    if verify:
        video.codec_context.thread_count = 1
        video.codec_context.options = {'err_detect': 'explode'}
    packets = decoded = 0
    for packet in segment.demux(video):
        if verify:
            for frame in packet.decode():
                if frame.is_corrupt or frame.pts is None or frame.pts*frame.time_base*rate != decoded:
                    raise ValueError('Invalid returned video frame')
                decoded += 1
        if not packet.size:
            continue
        if (packet.is_corrupt or packet.pts is None or packet.pts != packet.dts
                or packet.pts != packets*rate.denominator or packet.duration != rate.denominator
                or packet.time_base != Fraction(1, rate.numerator) or packet.is_keyframe != (packets == 0)
                or (packets == 0 and not _idr(packet))):
            raise ValueError('Invalid closed GOP or presentation clock')
        if packets % 128 == 0:
            _check_cancelled(cancelled)
        if film is not None:
            packet.pts = packet.dts = (task.start+packets)*rate.denominator
            packet.stream = output
            film.mux(packet)
        packets += 1
    if packets != count or (verify and decoded != count):
        raise ValueError('Truncated GOP')


def validate_segment(task: GopTask, path, *, cancelled=None) -> str:
    """Return a verified SHA-256 for a complete, independently decodable LAN receipt.

    Verify this task's content and clock before checkpointing. The final
    stream copy also compares codec parameters across the entire sequence.
    """
    import av
    try:
        path = Path(path)
        if path.is_symlink() or not path.is_file():
            raise ValueError('Expected a regular GOP file')
        key, row = _read_recipe(task.recipe, _hash(task.source, cancelled))
        if key != task.key or (task.start, task.stop) != (row['start'], row['stop']):
            raise ValueError('Mismatched GOP task')
        digest = transfer(path, cancelled)
        with _open(path) as segment:
            if len(segment.streams.video) != 1:
                raise ValueError('Expected one video stream')
            extradata = segment.streams.video[0].codec_context.extradata
            _copy_segment(segment, task, row['video'], None, None, extradata, verify=True, cancelled=cancelled)
        if digest != transfer(path, cancelled):
            raise ValueError('GOP changed during validation')
        return digest
    except InterruptedError:
        raise
    except (OSError, av.FFmpegError, RuntimeError, IndexError, TypeError, OverflowError) as exc:
        raise ValueError('Invalid GOP receipt') from exc


def _mux(tasks, audio, spec, staged, remote, progress, cancelled):
    import av
    from math import lcm
    rate = _rate(spec)
    with _open(audio) as master:
        tracks = _audio_streams(master, spec)
        clock = lcm(rate.numerator, *(t.sample_rate for t in tracks))
        if clock > 2**31-1:
            raise ValueError('Cannot represent joint A/V clock exactly')
        options = {'video_track_timescale': str(rate.numerator), 'movie_timescale': str(clock)}
        with av.open(str(staged), 'w', format='mp4', options=options) as film:
            for index, task in enumerate(tasks):
                _check_cancelled(cancelled)
                with _open(task.output) as section:
                    if not index:
                        first = section.streams.video[0]
                        extradata = first.codec_context.extradata
                        output = film.add_stream_from_template(first)
                        sounds = [film.add_stream_from_template(t) for t in tracks]
                        for track, sound in zip(tracks, sounds):
                            sound.metadata.update(track.metadata)
                            sound.disposition = track.disposition
                        packets = _audio_packets(master, tracks, sounds, cancelled)
                        next_audio = next(packets, None)
                    _copy_segment(section, task, spec, film, output, extradata, verify=task.key in remote,
                                  cancelled=cancelled)
                while next_audio:
                    packet, sample_rate = next_audio
                    if index+1 < len(tasks) and packet.pts*rate.numerator >= task.stop*rate.denominator*sample_rate:
                        break
                    film.mux(packet)
                    next_audio = next(packets, None)
                if progress:
                    progress('mux', index+1, len(tasks))
        with _open(staged) as check:
            if (_video_spec(check) != spec or check.streams.video[0].codec_context.extradata != extradata
                    or len(check.streams.audio) != len(tracks)):
                raise ValueError('Stream copy changed video or audio configuration')
            for source, result in zip(tracks, _audio_streams(check, spec)):
                if (source.frames != result.frames or source.duration != result.duration
                        or source.time_base != result.time_base
                        or source.codec_context.extradata != result.codec_context.extradata):
                    raise ValueError('Stream copy changed AAC timing or parameters')
            entries = check.streams.video[0].index_entries
            if len(entries) != spec['frames']:
                raise ValueError('Incomplete video sample table')
            boundaries = {task.start for task in tasks}
            for i, entry in enumerate(entries):
                if entry.timestamp != i*rate.denominator or entry.is_keyframe != (i in boundaries):
                    raise ValueError('Invalid keyframe or video timestamp at mux')
    return len(tracks)


def _previous(index, base, full):
    try:
        with index.open('rb') as stream:
            raw = stream.read((32 << 20) + 1)
        if len(raw) > 32 << 20:
            raise ValueError('Oversized GOP index')
        body, checksum = json.loads(raw, object_pairs_hook=_unique)
        prior, entries = body['base'], body['entries']
        if (fingerprint(body) != checksum or not isinstance(prior, dict) or not isinstance(entries, dict)
                or len(entries) > 100_000 or not all(_digest(k) and _digest(v) for k, v in entries.items())):
            raise ValueError('Invalid GOP index')
        reason = next((label for field, label in (
            ('grade', 'global-color-changed'), ('mix', 'global-audio-mix-changed'),
            ('other', 'unbounded-dependency-changed'), ('engine', 'engine-changed'),
            ('settings', 'encoder-settings-changed'), ('source', 'source-changed'),
            ('video', 'video-configuration-changed'), ('audio', 'global-audio-mix-changed'))
                       if prior.get(field) != base[field]), '')
    except FileNotFoundError:
        entries, reason = {}, 'first-render'
    except (OSError, ValueError, TypeError, RecursionError, KeyError):
        entries, reason = {}, 'invalid-cache-index'
    return entries, 'forced-full-render' if full else reason


def _store(root, base, old, tasks, missing, proofs, reason, cancelled):
    from ..storage.atomic_files import write_text_atomic
    entries = {}
    for task in tasks:
        _check_cancelled(cancelled)
        digest = transfer(task.output, cancelled)
        if digest != proofs[task.key]:
            raise ValueError('GOP changed during export')
        entries[task.key] = digest
        if task.key in missing:
            task.output.replace(root/(task.key+'.mp4'))
    body = dict(base=base, entries=entries, reason=reason, encoded=len(missing), reused=len(tasks)-len(missing))
    write_text_atomic(root/'index.json', json.dumps([body, fingerprint(body)], separators=(',', ':')))
    for key in old.keys() - entries.keys():
        try:
            path = root/(key+'.mp4')
            if not path.is_symlink() and transfer(path, cancelled) == old[key]:
                path.unlink(missing_ok=True)
        except InterruptedError:
            raise
        except OSError:
            pass  # A held, unreferenced cache object cannot affect the index.


def _encode_missing(tasks, dispatch, progress, cancelled):
    if not tasks:
        return
    _check_cancelled(cancelled)
    if dispatch is not None:
        if callable(getattr(dispatch, 'dispatch_gops', None)):
            dispatch.dispatch_gops(tuple(tasks), cancelled=cancelled)
        else:
            dispatch(tuple(tasks))
        _check_cancelled(cancelled)
        return
    with _open(tasks[0].source) as box:
        cursor = None
        for i, task in enumerate(tasks):
            key, program = _read_recipe(task.recipe, None)
            if key != task.key:
                raise ValueError('Render input changed')
            if cursor != task.start:
                frames = _frames(box, task.start, program['video'])
            _encode(frames, task.key, program, task.output, cancelled)
            cursor = task.stop
            if progress:
                progress('encode', i+1, len(tasks))


def _prepare(root, work, base, source, settings, dependencies, overlays, full, cancelled):
    old, reason = _previous(root/'index.json', base, full)
    tasks, missing = [], {}
    program = {k: base[k] for k in ('source', 'audio', 'engine', 'settings', 'video')}
    parts = _partition(program['video']['frames'], settings, dependencies, overlays)
    for i, part in enumerate(parts):
        _check_cancelled(cancelled)
        row = _program(program, part)
        key = fingerprint(row)
        task = GopTask(key, source, work/f'{i}.json', root/(key+'.mp4'), *part[:2])
        if not reason and key in old:
            try:
                if not task.output.is_symlink() and transfer(task.output, cancelled) == old[key]:
                    tasks.append(task)
                    continue
            except InterruptedError:
                raise
            except OSError:
                pass
        data = json.dumps(dict(row, key=key), separators=(',', ':')).encode('utf8')
        if len(data) > _MAX_RECIPE:
            raise ValueError('GOP recipe too large, precompose dense layers first')
        task.recipe.write_bytes(data)
        task = GopTask(key, source, task.recipe, work/f'{i}.mp4', *part[:2])
        tasks.append(task)
        missing[key] = task
    if not reason:
        reason = ('cache-integrity-repair' if old.keys() & missing.keys() else
                  'local-change' if missing else 'unchanged')
    return old, tasks, missing, reason


def render_incremental(source, output, cache, *, project=None, ranges_ms=(), overlays=(), dependencies=(),
                       settings=GopSettings(), audio_source=None, dispatch=None, cancelled=None, progress=None,
                       overwrite=False, full=False):
    """Render and atomically publish one target, preserving the clean master.

    source must already reflect the target's crop, edits and non-caption
    effects. ranges_ms maps Studio cues to a master with those cuts baked
    in. audio_source may supply a complete replacement AAC mix. Dispatch
    receives a tuple of missing GopTask objects and must fill their output
    paths or raise. Use a distinct cache per target. full disables reuse.
    """
    from PySide6.QtCore import QLockFile
    from .finished_film import put_in_place
    source, output = Path(source).resolve(), Path(output).absolute()
    audio = source if audio_source is None else Path(audio_source).resolve()
    root = Path(cache).resolve() / _SCHEMA
    _check_cancelled(cancelled)
    if (output.suffix.lower() != '.mp4' or output.is_symlink() or root.is_symlink()
            or any(p.resolve().is_relative_to(root) for p in (source, audio, output))
            or output.resolve() in (source, audio)
            or (output.exists() and any(output.samefile(p) for p in (source, audio)))):
        raise ValueError('Use a separate MP4 output, stable master and dedicated GOP cache')
    if output.exists() and not overwrite:
        raise FileExistsError(output)
    root.mkdir(parents=True, exist_ok=True)
    output.parent.mkdir(parents=True, exist_ok=True)
    lock = QLockFile(str(root/'writer.lock'))
    lock.setStaleLockTime(0)
    if not lock.tryLock(0):
        raise RuntimeError('This target already has an active GOP render')
    try:
        inputs = {path: _hash(path, cancelled) for path in {source, audio}}
        with _open(source) as box:
            spec = _video_spec(box, master=True)
        with _open(audio) as box:
            if not _audio_streams(box, spec) and audio_source is not None:
                raise ValueError('Missing replacement AAC mix')
        if full:
            dispatch = None  # The independent reference cannot inherit node receipts.
        dependencies = tuple(dependencies)
        overlays = tuple(overlays)
        if project is not None:
            try:
                captions = tuple(studio_overlays(project, spec, ranges_ms=ranges_ms, cancelled=cancelled,
                                                 reuse_static=not full))
            except _FontChange:
                # Resolving a new face can itself register a font. Rebuild a
                # mixed pass without memoized stamps before planning any GOP.
                captions = tuple(studio_overlays(project, spec, ranges_ms=ranges_ms, cancelled=cancelled))
            overlays = (*captions, *overlays)
        elif ranges_ms:
            raise ValueError('Use ranges_ms with a Studio project on a precut master')
        global_deps = sorted((asdict(d) for d in dependencies if d.stop is None or d.kind in ('audio_mix', 'color')),
                             key=fingerprint)
        base = dict(source=inputs[source], audio=inputs[audio], engine=_engine(),
                    settings=asdict(settings), video=spec,
                    grade=fingerprint([settings.grade, [d for d in global_deps if d['kind'] == 'color']]),
                    mix=fingerprint([d for d in global_deps if d['kind'] == 'audio_mix']),
                    other=fingerprint([d for d in global_deps if d['kind'] not in ('audio_mix', 'color')]))
        with TemporaryDirectory(prefix='parts-', dir=root) as work, \
                TemporaryDirectory(prefix='.gop-', dir=output.parent) as stage:
            old, tasks, missing, reason = _prepare(root, Path(work), base, source, settings, dependencies, overlays,
                                                   full, cancelled)
            _encode_missing(list(missing.values()), dispatch, progress, cancelled)
            proofs = dict(old)
            for task in missing.values():
                if task.output.is_symlink() or not task.output.is_file():
                    raise ValueError('Expected an independent GOP file')
                proofs[task.key] = transfer(task.output, cancelled)
            staged = Path(stage)/'film.mp4'
            tracks = _mux(tasks, audio, spec, staged, missing if dispatch is not None else (), progress, cancelled)
            if any(_hash(path, cancelled) != digest for path, digest in inputs.items()):
                raise ValueError('Render source changed, keeping previous film')
            _store(root, base, old, tasks, missing, proofs, reason, cancelled)
            if any(_hash(path, cancelled) != digest for path, digest in inputs.items()):
                raise ValueError('Render source changed, keeping previous film')
            _check_cancelled(cancelled)
            put_in_place(staged, output, overwrite=overwrite, receipt={}, cancelled=cancelled)
        reused = tuple((t.start, t.stop) for t in tasks if t.key not in missing)
        encoded = tuple((t.start, t.stop) for t in missing.values())
        return GopResult(output, reused, encoded, reason, tracks)
    finally:
        lock.unlock()


class _FontChange(ValueError):
    pass


class _StaticStamps:
    """Bounded, process-local memo for fully resolved, unparented Qt captions.

    The compositor's GPU path and the independent full render never read it.
    Preserve neither live project objects nor their editable text. A font
    database change invalidates even an implicit fallback glyph.
    """

    limit = 32 << 20

    def __init__(self):
        self.lock = threading.RLock()
        self.rows = OrderedDict()
        self.size = self.generation = 0
        self.owner = None

    def _clear(self, *_):
        with self.lock:
            self.rows.clear()
            self.size = 0
            self.generation += 1

    def bind(self, app):
        from PySide6.QtCore import Qt
        with self.lock:
            if self.owner is None or self.owner() is not app:
                self._clear()
                self.owner = ref(app)
                app.fontDatabaseChanged.connect(self._clear, Qt.DirectConnection)
                app.destroyed.connect(self._clear, Qt.DirectConnection)
            return self.generation

    def get(self, key):
        with self.lock:
            row = self.rows.get(key)
            if row:
                self.rows.move_to_end(key)
            return row

    def put(self, key, row):
        with self.lock:
            if key[0] != self.generation or key in self.rows:
                return
            self.rows[key] = row
            self.size += len(row.pixels)
            while self.size > self.limit or len(self.rows) > 4096:
                self.size -= len(self.rows.popitem(last=False)[1].pixels)


_STAMPS = _StaticStamps()


def studio_overlays(project, spec, *, ranges_ms=(), cancelled=None, reuse_static=False):
    """Paint Studio's projected, bilingual static cues at actual output size.

    The caller supplies a corresponding caption-free master. A trim may occur
    more than once in a highlight reel. Map starts/ends on the cumulative
    clock, so a series of sub-frame edits cannot accumulate timing errors.
    """
    from PIL import Image
    from PySide6.QtGui import QGuiApplication, QImage
    from ..caption_style.bilingual_layout import materialize_display_project
    from ..caption_style.caption_parents import Carriers
    from ..caption_style.collision_layout import project_layout_schedule, shifted_snapshot
    from ..caption_style.visual_snapshot import build_visual_cue_snapshot
    from ..rendering.advanced_live_renderer import render_live_snapshot
    from ..rendering.alpha_geometry import alpha_metrics
    from ..rendering.caption_pose import carried_still
    from ..timeline.studio_edit_sequence import timeline_duration_ms
    from .cut_frames import frame_count, row_frames
    from .export_timeline import export_project_snapshot
    from .static_caption_contract import intentional_empty_reason, shared_static_cue
    if not isinstance(QGuiApplication.instance(), QGuiApplication):
        raise RuntimeError('Studio caption rendering requires a running Qt GUI application')
    memo = reuse_static and os.environ.get('TWOBYTEASR_NATIVE_CAPTION_FX') != '1'
    generation = _STAMPS.bind(QGuiApplication.instance()) if memo else None
    reused = False
    rate, width, height = _rate(spec), spec['width'], spec['height']
    duration = timeline_duration_ms(project)
    cuts = []
    total = 0
    for a, b in ranges_ms or [(0, duration)]:
        if not _integer(a, 0, duration-1) or not _integer(b, a+1, duration):
            raise ValueError('Invalid master edit interval')
        cuts.append((a, b, total-a))
        total += b-a
    if frame_count(Fraction(total, 1000), rate) != spec['frames']:
        raise ValueError('Studio duration does not match the clean master')
    snapshot = export_project_snapshot(project, width=width, height=height)
    shown = materialize_display_project(snapshot)
    schedule = project_layout_schedule(shown)
    hidden = shown.hidden_speaker_ids()
    parents = Carriers(shown).among(shown.cues)
    fonts = {}
    for cue in shown.cues:
        _check_cancelled(cancelled)
        if cue.speaker_id in hidden:
            continue
        for left, right, dy in schedule.get(cue.id, [(cue.start_ms, cue.end_ms, 0.)]):
            spans = [row_frames(max(left, a)+shift, min(right, b)+shift, 0, rate, spec['frames'])
                     for a, b, shift in cuts if left < b and right > a]
            spans = [(a, b) for a, b in spans if a < b]
            if not spans:
                continue
            if cue.raw_ass_override or not shared_static_cue(shown, cue):
                raise ValueError('Dynamic or raw ASS captions require the full Studio renderer')
            authored = build_visual_cue_snapshot(shown, cue.id, width=width, height=height,
                                                 fps=float(rate), resolved_cue=cue)
            visual = shifted_snapshot(authored, dy)
            if visual.onscreen_plate:
                raise ValueError('A scene plate requires the full Studio renderer')
            face = json.loads(getattr(visual.resolved_caption, 'font_face_json', '{}'))
            font = Path(face.get('file') or '')
            if font not in fonts and font.is_file():
                fonts[font] = _hash(font, cancelled)
            key = None
            if memo and cue.id not in parents:
                if not reused:
                    generation = _STAMPS.generation
                key = (generation, width, height, visual.stable_hash(), fonts.get(font))
                cached = _STAMPS.get(key)
                if cached is not None:
                    reused = True
                    for start, stop in spans:
                        yield replace(cached, start=start, stop=stop)
                    continue
            if cue.id in parents:
                image = carried_still(authored, dy, parents[cue.id], left, width=width, height=height)
            else:
                image = render_live_snapshot(visual, width=width, height=height)
            bounds, _ = alpha_metrics(image)
            if not bounds:
                if intentional_empty_reason(visual):
                    continue
                raise ValueError('Unexpected empty Studio caption raster')
            x, y, w, h = bounds
            crop = image.copy(x, y, w, h).convertToFormat(QImage.Format.Format_RGBA8888)
            stamp = Image.frombytes('RGBA', (w, h), bytes(crop.constBits()))
            # A W6 export snapshot has its own project id. The font/layout
            # identity plus painted bytes bind just the visible content.
            identity = [visual.pixel_hash(renderer_version='qt-static-v1', resolution=(width, height)),
                        fonts.get(font)]
            layer = Overlay.from_image(*spans[0], stamp, identity=identity, x=x, y=y)
            if key is not None:
                if not reused and generation != _STAMPS.generation:
                    # A lazy first draw registers the selected application font.
                    generation = _STAMPS.generation
                    key = (generation, *key[1:])
                _STAMPS.put(key, layer)
            yield layer
            for start, stop in spans[1:]:
                yield replace(layer, start=start, stop=stop)
    if reused and _STAMPS.generation != generation:
        raise _FontChange('Font database changed while drawing Studio captions')
    if any(_hash(path, cancelled) != digest for path, digest in fonts.items()):
        raise ValueError('Font changed while drawing Studio captions')
