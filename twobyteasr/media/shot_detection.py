"""Local scene analysis in presentation order. Call from a cancellable worker."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ShotEvent:
    kind: str
    start_ms: int
    end_ms: int
    frame_count: int
    score: float


@dataclass(frozen=True)
class ScanResult:
    events: tuple[ShotEvent, ...]
    pts_ms: tuple[int, ...]
    cache_hit: bool = False
    source_stamp: tuple = ()


def _check(cancelled):
    if cancelled():
        raise InterruptedError('镜头检测已取消')


def _decode_threads(stream):
    """Frame-parallel decoding with bounded reference surfaces and UI headroom."""
    import os
    pixels = stream.width * stream.height
    if stream.codec_context.name not in {"h264", "hevc", "av1"} or pixels < 1280 * 720:
        return 4
    # Keep the same decoder and every frame (even 1-frame flashes). Avoid
    # multiplying UHD buffers by the full logical CPU count.
    cap = max(4, min(28, 28 * 1920 * 1080 // pixels))
    cpus = os.cpu_count() or 6
    normal = max(1, min(cap, cpus - 2))
    # H.264 reference dependencies block many worker threads. A deeper
    # libavcodec frame queue lets ready macroblock rows run while references
    # complete, without seeking across GOPs or changing the decode policy.
    # Limit the extra surfaces to long 8-bit HD streams on roomy machines.
    if (cpus >= 24 and pixels <= 1920 * 1080 and stream.codec_context.name == 'h264'
            and stream.codec_context.pix_fmt == 'yuv420p'
            and (stream.frames >= 1800 or (not stream.frames and stream.duration
                                           and stream.time_base and stream.duration * stream.time_base >= 30))):
        try:
            import psutil
            if psutil.virtual_memory().available >= 6 * 1024**3:
                return min(64, 2 * cpus)
        except (ImportError, OSError):
            pass
    return normal


def _decode(path, sensitivity, cancelled, progress):
    import av
    import numpy as np
    from collections import deque
    from fractions import Fraction
    from time import monotonic

    points, events = [], []
    # Last A frame, up to three intervening frames, then the current frame.
    history = deque(maxlen=4)
    black = white = None

    def end_white(end):
        # A brief white run can start/end the file or meet a black or bright
        # scene. Do not require a second colour jump to recognise it.
        if white is not None and end-white <= 3:
            if events and events[-1][:2] == ('cut', white):
                events.pop()
            events.append(('flash',white,end,1.))
            history.clear()

    last_update = monotonic()
    scale = av.video.reformatter.VideoReformatter()
    origin = None
    with av.open(str(path), options={'protocol_whitelist': 'file'}) as media:
        if not media.streams.video:
            raise ValueError('素材没有视频轨道')
        stream = media.streams.video[0]
        stream.thread_type = 'AUTO'
        stream.thread_count = _decode_threads(stream)
        duration = (float(stream.duration * stream.time_base)*1000 if stream.duration
                    else (media.duration or 0)/1000)
        for frame in media.decode(stream):
            _check(cancelled)
            if frame.pts is None or frame.is_corrupt:
                raise ValueError('画面损坏或缺少帧时间，无法可靠检测')
            tick = frame.pts * frame.time_base
            if origin is None:
                origin = tick
            ms = round((tick-origin)*1000)
            if points and ms <= points[-1]:
                raise ValueError('视频帧时间没有递增，无法定位到毫秒')
            index = len(points)
            points.append(ms)
            if duration and monotonic()-last_update >= .08:
                progress(min(.99,ms/duration))
                last_update = monotonic()
            image = scale.reformat(frame, width=80, height=48, format='rgb24',
                                   interpolation='FAST_BILINEAR').to_ndarray().astype(np.int16)
            brightness = image.mean()
            if brightness > 232 and np.count_nonzero(image > 232) >= image.size * .97:
                if white is not None:
                    history.append(image)
                    continue
                white = index
            elif white is not None:
                end_white(index)
                white = None
            if brightness < 24 and np.count_nonzero(image < 24) >= image.size * .97:
                if black is None:
                    black = index
                history.clear()
                continue
            if black is not None:
                events.append(('black',black,index,1.))
                black = None
            if history:
                prior = history[-1]
                # Mean pixel difference plus a global colour shift. A camera
                # pan may change many pixels without changing the whole palette.
                delta = image - prior
                pixel = np.abs(delta).mean()
                # |mean(delta)| <= mean(|delta|) per channel. Even a global
                # shift cannot reach the threshold on most adjacent frames.
                # Keep the full history for the next A-B-A flash comparison.
                if pixel * 1.6 < sensitivity * 255 - 1e-9:
                    history.append(image)
                    continue
                shift = np.abs(delta.mean(axis=(0, 1))).mean()
                score = min(1., float((pixel + shift * .6) / 255))
                if score >= sensitivity:
                    span = index-events[-1][1] if events and events[-1][0] == 'cut' else 0
                    if (white is None and 1 <= span <= 3 and len(history) > span and
                            np.abs(history[-1-span] - image).mean()/255 < min(.12, sensitivity*.45)):
                        # A short A-B-A excursion is a review item, not two
                        # automatic cuts. Intentional flashes look similar.
                        _, start, _, first_score = events.pop()
                        events.append(('flash',start,index,min(score,first_score)))
                    else:
                        events.append(('cut',index,index+1,score))
            history.append(image)
        _check(cancelled)
        if not points:
            raise ValueError('素材没有可解码的视频帧')
        end_white(len(points))
        if black is not None:
            events.append(('black',black,len(points),1.))
        # Prefer the last frame's own duration. Never use nominal fps for
        # intermediate frame boundaries, including variable-rate recordings.
        if frame.duration and frame.duration > 0:
            end = round((tick-origin + frame.duration*frame.time_base)*1000)
        elif stream.duration and stream.start_time is not None:
            end = round(((stream.start_time+stream.duration)*stream.time_base-origin)*1000)
        elif len(points) >= 2:
            end = 2*points[-1]-points[-2]
        else:
            end = round(Fraction(1000,1)/(stream.average_rate or 30))
        points.append(max(points[-1]+1,end))
    return tuple(ShotEvent(kind,points[a],points[b],b-a,score) for kind,a,b,score in events),tuple(points)


def change_near(path, at_s, *, reach_s=.5, patience_s=1.5):
    """When the recording itself changes to another scene near ``at_s`` (seconds in the file): the time of the first
    new picture, else None. For one place, not a whole file: it reads from the key picture before it and gives up after
    ``patience_s``. A flash and a fast pan are no change."""
    import av
    import numpy as np
    from time import monotonic
    late, seen = monotonic() + patience_s, []
    try:
        with av.open(str(path)) as container:
            stream = container.streams.video[0]
            stream.codec_context.thread_count = _decode_threads(stream)
            stream.thread_type = 'AUTO'
            origin = float((stream.start_time or 0) * stream.time_base)
            container.seek(int((max(0., at_s - reach_s) + origin) / stream.time_base), stream=stream, backward=True)
            for frame in container.decode(stream):
                now = frame.time - origin
                if now > at_s + reach_s:
                    break
                if monotonic() > late:
                    return None
                if now >= at_s - reach_s:
                    seen.append((now, frame.reformat(64, 36, 'gray').to_ndarray().astype(np.int16)))
    except (av.error.FFmpegError, OSError, IndexError, ValueError, TypeError):
        return None
    if len(seen) < 4:
        return None
    steps = [float(np.abs(old - new).mean()) for (_, old), (_, new) in zip(seen, seen[1:])]
    at = max(range(len(steps)), key=steps.__getitem__)
    others = sorted(steps[max(0, at - 6):at] + steps[at + 1:at + 7])
    before, after = seen[max(0, at - 2)][1], seen[min(len(seen) - 1, at + 3)][1]
    if steps[at] < 12 or steps[at] < 3 * others[len(others) // 2] + 3 or np.abs(before - after).mean() < 12:
        return None
    return seen[at + 1][0]


def scan_source(path, *, cancelled=lambda: False, progress=lambda ratio: None, cache_root=None,
                sensitivity=0.30) -> ScanResult:
    """Detect source-local candidates in a worker. No project edits, network, or full-frame storage."""
    from . import shot_cache
    from ..storage.storage_service import register_cache, cache_lease
    _check(cancelled)
    sensitivity = float(sensitivity)
    if not 0 < sensitivity <= 1:
        raise ValueError('镜头变化阈值须在 0 到 1 之间')
    progress(0.)
    stamp = shot_cache.source_stamp(path, cancelled=cancelled)
    entry = shot_cache.location(cache_root,stamp,sensitivity)
    with cache_lease(entry):
        _check(cancelled)
        result = shot_cache.read(entry,stamp)
        if result is None:
            events, points = _decode(path,sensitivity,cancelled,progress)
            result = ScanResult(events,points,False,stamp)
        _check(cancelled)
        if shot_cache.source_stamp(path, cancelled=cancelled) != stamp:
            raise RuntimeError('检测期间素材已改变，请重新检测')
        saved = result.cache_hit
        if not saved:
            try:
                saved = shot_cache.write(entry,result,cancelled)
            except InterruptedError:
                raise
            except OSError:
                saved = False  # Read-only or full cache does not invalidate the scan.
        if saved:
            register_cache(entry,'preview',source=stamp[0],producer='shot_detection')
    _check(cancelled)
    progress(1.)
    return result
