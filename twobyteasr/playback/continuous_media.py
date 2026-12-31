"""Create an editable VFR MOV on the inverse clip clock, without dropping source frames.

The original file is read-only. A successful result is an ordinary media asset:
one lossless frame for every retained source picture, and one continuous
pitch-preserving float PCM track for each original programme. Validate the
decoded samples and PTS before publishing; never substitute a lossy preset.
"""
from __future__ import annotations

from contextlib import ExitStack
from fractions import Fraction
from hashlib import sha256
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Event

import numpy as np

from .av_audio_decoder import AvLane, AvSource
from .transport_tempo import TransportReader, TransportWindow


TICKS_PER_MS = 1200
TIME_BASE = Fraction(1, 1000 * TICKS_PER_MS)


class Cancelled(Exception):
    pass


def _check(stop):
    if stop.is_set():
        raise Cancelled('已取消片内变速')


def identity(path):
    stat = Path(path).stat()
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns


def _frames(file, video, start_ms, stop_ms, stop):
    """Keep the picture already on screen at a trim between two presentations."""
    origin = Fraction(file.start_time or 0, 1_000_000)
    if start_ms:
        file.seek(int((origin + Fraction(start_ms, 1000)) / video.time_base),
                  stream=video, backward=True, any_frame=False)
    prior = None
    for frame in file.decode(video):
        _check(stop)
        if frame.pts is None or frame.is_corrupt:
            raise ValueError('影片缺少有效呈现时间或有损坏画面')
        at = (frame.pts * frame.time_base - origin) * 1000
        if at >= stop_ms:
            break
        if at <= start_ms:
            prior = frame
            continue
        if prior is not None:
            yield 0, prior
            prior = None
        yield at - start_ms, frame
    if prior is not None:
        yield 0, prior


def _video_stream(file, video, first):
    fmt = first.format.name
    if fmt in ('rgb24', 'rgba'):
        codec = 'png'
    elif fmt in ('yuv420p', 'yuv422p', 'yuv444p', 'yuv420p10le', 'yuv422p10le', 'yuv444p10le'):
        codec = 'libx264'
    else:
        raise ValueError(f'暂不支持无损转换 {fmt} 画面')
    src = video.codec_context
    if (getattr(first, 'rotation', 0) or int(video.metadata.get('rotate', 0))
            or getattr(src, 'color_trc', 0) in (16, 18)
            or (video.sample_aspect_ratio and video.sample_aspect_ratio != 1)
            or getattr(first, 'interlaced_frame', False)):
        raise ValueError('含旋转、非方形像素、隔行或 HDR 的素材请保留原片')
    out = file.add_stream(codec, rate=video.average_rate or 30)
    out.width, out.height, out.pix_fmt = first.width, first.height, fmt
    out.time_base = out.codec_context.time_base = TIME_BASE
    if codec == 'libx264':
        out.options = {'qp': '0', 'preset': 'fast', 'bf': '0', 'tune': 'zerolatency'}
        for key in ('colorspace', 'color_range', 'color_primaries', 'color_trc'):
            setattr(out.codec_context, key, getattr(src, key))
    out.codec_context.thread_count = 2
    return out


class _SourcePcm:
    """A dry, bounded input. Missing material outside the stream is true silence."""
    def __init__(self, stack, path, index, offset, clock):
        source = AvSource(str(path), index)
        stack.callback(source.close)
        track = source.stream
        self.rate = track.codec_context.sample_rate
        self.width = track.codec_context.channels
        if self.width not in (1, 2):
            raise ValueError('片内变速暂时仅支持单声道或立体声音轨，不自动缩混')
        self.clock = clock.samples(self.rate)
        self.left = self.clock.input_count
        first = ((float(track.start_time * track.time_base) - source.start_seconds) * 1000
                 if track.start_time is not None else 0.)
        self.delay = min(self.left, max(0, round((first-offset)*self.rate/1000)))
        self.lane = AvLane(source, source_ms=offset,
                           seek_ms=offset if offset >= 250 and not self.delay else None,
                           duration_ms=clock.span, sample_rate=self.rate, channels=self.width,
                           stream_start_ms=first, require_continuous=True)
        self.required = self.clock.input_count
        self.known_end = track.duration is not None
        if self.known_end:
            end = first + 1000 * float(track.duration * track.time_base)
            self.required = min(self.left, max(0, round((end-offset)*self.rate/1000)))

    def read(self, size):
        frames = min(self.left, size // (4 * self.width))
        silence = min(self.delay, frames)
        self.delay -= silence
        block = self.lane.read(frames - silence)
        if len(block) < frames - silence:
            available = self.clock.input_count - self.left + silence + len(block)
            if self.required > available + self.rate // 500:
                raise ValueError('音轨比预期提前结束，已停止生成')
        if self.lane.decode_errors or not np.isfinite(block).all():
            raise ValueError('音轨存在损坏或无效取样')
        self.left -= frames
        return (bytes(silence*self.width*4) + block.tobytes()
                + bytes((frames - silence - len(block)) * self.width * 4))


class _Audio:
    def __init__(self, stack, src, index, container, clock, offset, stop):
        pcm = _SourcePcm(stack, src, index, offset, clock)
        self.stream = container.add_stream('pcm_f32le', rate=pcm.rate)
        self.stream.layout = 'mono' if pcm.width == 1 else 'stereo'
        self.stride, self.rate = pcm.width * 4, pcm.rate
        self.stream.time_base = Fraction(1, self.rate)
        spec = TransportWindow(float((clock.initial + clock.final)/2), pcm.width, pcm.clock.input_count,
                               pcm.width, pcm.rate)
        self.reader = TransportReader(pcm, spec, stop, clock=pcm.clock)
        self.at, self.end = 0, pcm.clock.count
        self.digest = sha256()

    def advance(self, mux, until, stop):
        import av
        while self.at < min(self.end, until):
            _check(stop)
            count = min(4096, self.end-self.at)
            raw = self.reader.read(count * self.stride)
            _check(stop)
            if len(raw) != count*self.stride:
                raise ValueError('音轨变速未到片尾')
            self.digest.update(raw)
            frame = av.AudioFrame.from_ndarray(np.frombuffer(raw, '<f4').reshape(1, -1),
                                               format='flt', layout=self.stream.layout.name)
            frame.sample_rate = self.rate
            frame.time_base, frame.pts = Fraction(1, self.rate), self.at
            for packet in self.stream.encode(frame):
                mux.mux(packet)
            self.at += count


def _record(digest, pts, frame):
    digest.update(int(pts).to_bytes(8, 'little'))
    digest.update(frame.format.name.encode('ascii'))
    digest.update(frame.to_ndarray().tobytes())


def _encode(source, target, start, clock, stop, progress):
    import av
    with ExitStack() as stack:
        src = stack.enter_context(av.open(str(source)))
        if len(src.streams.video) != 1:
            raise ValueError('片内变速需要一个视频流')
        video, = src.streams.video
        frames = _frames(src, video, start, start + clock.span, stop)
        slot, first = next(frames, (None, None))
        if slot != 0:
            raise ValueError('无法确认片段起点的原始画面')
        dst = stack.enter_context(av.open(str(target), 'w', format='mov',
                                           options={'video_track_timescale': str(TIME_BASE.denominator)}))
        track = _video_stream(dst, video, first)
        audio = [_Audio(stack, source, i, dst, clock, start, stop) for i in range(len(src.streams.audio))]
        digest = sha256()
        n = pts = 0
        frame = first
        while frame is not None:
            _check(stop)
            offset, following = next(frames, (None, None))
            next_pts = (clock.duration * TICKS_PER_MS if following is None
                        else clock.presentation_tick(offset, TICKS_PER_MS))
            if next_pts <= pts or (frame.width, frame.height, frame.format.name) != (
                    track.width, track.height, track.pix_fmt):
                raise ValueError('分辨率或格式变化，或相邻画面时间戳无法区分')
            _record(digest, pts, frame)
            frame.pts, frame.time_base = pts, TIME_BASE
            frame.pict_type = 0
            packets = track.encode(frame)
            if len(packets) != 1 or packets[0].pts != pts:
                raise ValueError('无损编码器无法保持逐帧时间')
            packets[0].duration = next_pts - pts
            dst.mux(packets[0])
            for layer in audio:
                layer.advance(dst, (next_pts*layer.rate + TIME_BASE.denominator-1)//TIME_BASE.denominator, stop)
            n += 1
            frame, pts = following, next_pts
            progress(.8 * pts / (TICKS_PER_MS * clock.duration))
        if track.encode():
            raise ValueError('无损编码器存在额外尾帧')
        for layer in audio:
            if layer.at != layer.end or layer.stream.encode():
                raise ValueError('音轨未完整写入')
        return dict(frames=n, video=digest.hexdigest(), duration_ms=clock.duration, shape=clock.describe(),
                    audio=[dict(rate=v.rate, frames=v.at, sha256=v.digest.hexdigest()) for v in audio])


def _verify(path, result, stop, progress):
    import av
    frames, digest = 0, sha256()
    with av.open(str(path)) as src:
        v = src.streams.video[0]
        if (len(src.streams.audio) != len(result['audio']) or v.duration is None
                or abs(v.duration * v.time_base * 1000 - result['duration_ms']) > .001):
            raise ValueError('变速素材轨道或时长校验失败')
        for frame in src.decode(v):
            _check(stop)
            _record(digest, round(frame.pts * frame.time_base / TIME_BASE), frame)
            frames += 1
            progress(.8 + .15*frames/result['frames'])
    if frames != result['frames'] or digest.hexdigest() != result['video']:
        raise ValueError('无损画面或呈现时间校验失败')
    for index, wanted in enumerate(result['audio']):
        digest, count = sha256(), 0
        with av.open(str(path)) as src:
            for frame in src.decode(audio=index):
                _check(stop)
                if frame.sample_rate != wanted['rate'] or round(frame.pts * frame.time_base * frame.sample_rate) != count:
                    raise ValueError('音轨取样时间不连续')
                digest.update(frame.to_ndarray().tobytes())
                count += frame.samples
        if count != wanted['frames'] or digest.hexdigest() != wanted['sha256']:
            raise ValueError('变速音轨校验失败')


def render_continuous(source, destination, start_ms, clock, *, stop=None, progress=lambda fraction: None):
    """Publish a new, verified, lossless file. Neither input nor existing output is replaced."""
    stop = stop or Event()
    _check(stop)
    if type(start_ms) is not int or start_ms < 0:
        raise ValueError('原片入点无效')
    source, destination = Path(source).resolve(strict=True), Path(destination).absolute()
    if destination.suffix.lower() != '.mov' or destination.exists() or destination.is_symlink():
        raise ValueError('请为变速素材选择一个新的 .mov 文件名')
    original = identity(source)
    with NamedTemporaryFile(dir=destination.parent, suffix='.partial.mov', delete=False) as tmp:
        work = Path(tmp.name)
    try:
        result = _encode(source, work, start_ms, clock, stop, progress)
        _verify(work, result, stop, progress)
        _check(stop)
        if identity(source) != original:
            raise ValueError('生成过程中原片已改变，请重新选择')
        if os.name == 'nt':
            work.rename(destination)  # fails if someone created the destination meanwhile
        else:
            os.link(work, destination)
        return result
    finally:
        work.unlink(missing_ok=True)
