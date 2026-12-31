"""Opt-in H.264 smart cuts with exact local encoder provenance.

An MP4's average bitrate/name is not proof of its VBV, preset or SPS/PPS.
Bounds and preferences alone never turn a normal transcode into stream copy.
"""

import os
from bisect import bisect_left
from collections import OrderedDict
from dataclasses import dataclass, replace
from secrets import token_urlsafe
from threading import Lock
from fractions import Fraction
from hashlib import sha256
from pathlib import Path

from .export_validation import _check_cancelled


class GopUnavailable(ValueError):
    pass


_receipts = OrderedDict()
_guard = Lock()


@dataclass(frozen=True)
class Receipt:
    digest: bytes
    contract: tuple
    output: Path


@dataclass(frozen=True)
class Run:
    first: int
    stop: int
    source: int | None = None


def _contract(ffmpeg, settings):
    from .studio_render import _quality_arguments, encoder_preset

    s = settings
    tool = Path(ffmpeg).resolve().stat()
    rate = Fraction(str(s.fps)).limit_denominator(100100)
    return (
        (tool.st_size, tool.st_mtime_ns),
        s.codec,
        s.encoder,
        encoder_preset(s.encoder, s.preset),
        tuple(_quality_arguments(s.encoder, s)),
        s.profile,
        s.level,
        s.pixel_format,
        s.width,
        s.height,
        rate,
        s.gop,
        s.b_frames,
    )


def _fingerprint(path, cancelled):
    result = sha256()
    with open(path, 'rb') as file:
        for chunk in iter(lambda: file.read(1024**2), b''):
            _check_cancelled(cancelled)
            result.update(chunk)
    return result.digest()


def seal_encoded_source(path, ffmpeg, settings, cancelled=None, *, output=None):
    """Called by the owner of an actual same-setting encoder run, not a media/project parser."""
    key = token_urlsafe(24)
    receipt = Receipt(_fingerprint(path, cancelled), _contract(ffmpeg, settings), Path(output or path).resolve())
    with _guard:
        _receipts[key] = receipt
        if len(_receipts) > 32:
            _receipts.popitem(last=False)
    return key


def has_receipts():
    with _guard:
        return bool(_receipts)


def remember_output(staged, ffmpeg, job, cancelled):
    """Opt in to rereading a validated local export, before atomic publication."""
    if not (job.export_context.get('seal_smart_gop') or os.getenv('TWOBYTEASR_SMART_GOP') == '1'):
        return
    s = job.settings
    if (
        s.output_kind != 'video'
        or s.container != 'mp4'
        or s.codec != 'h264'
        or not s.width
        or not s.height
        or not s.fps
        or s.encoder == 'auto'
    ):
        return
    try:
        seal_encoded_source(staged, ffmpeg, s, cancelled, output=job.output_path)
    except InterruptedError:
        raise
    except (ValueError, OSError):
        pass  # The optional receipt must not block a verified export.


def _packet_idr(packet, length_size):
    data = bytes(packet)
    offset = 0
    while offset < len(data):
        if offset + length_size >= len(data):
            return False
        size = int.from_bytes(data[offset : offset + length_size], 'big')
        offset += length_size
        if size < 1 or offset + size > len(data):
            return False
        if data[offset] & 31 == 5:
            return True
        offset += size
    return False


def _video(mux, rate, settings=None):
    (stream,) = mux.streams.video
    codec = stream.codec_context
    config = codec.extradata
    if (
        codec.name != 'h264'
        or not config
        or len(config) < 7
        or config[0] != 1
        or not stream.time_base
        or not stream.duration
        or not stream.frames
        or stream.average_rate != rate
        or mux.start_time != 0
        or stream.start_time != 0
        or (stream.sample_aspect_ratio or 1) != 1
        or (1 / stream.time_base / rate).denominator != 1
        or stream.duration * stream.time_base * rate != stream.frames
        or (
            settings
            and (codec.width, codec.height, codec.format.name)
            != (settings.width, settings.height, settings.pixel_format)
        )
    ):
        raise GopUnavailable('container or codec clock is not the exact requested CFR H.264 stream')
    return stream, (config[4] & 3) + 1, int(1 / stream.time_base / rate)


def index_gops(mux, rate, settings, cancelled):
    """Read in decode order, validate IDR and presentation coverage per GOP."""
    video, length, step = _video(mux, rate, settings)
    boundaries, pts = [], []
    previous_dts = None

    def close_gop(end):
        if sorted(pts) != list(range(boundaries[-1], end)):
            raise GopUnavailable('GOPs cross in presentation order or have a missing frame')

    for i, packet in enumerate(mux.demux(video)):
        if i % 128 == 0:
            _check_cancelled(cancelled)
        if not packet.size:
            continue
        if (
            packet.pts is None
            or packet.dts is None
            or packet.pts % step
            or packet.duration != step
            or (previous_dts is not None and packet.dts != previous_dts + step)
        ):
            raise GopUnavailable('video packet clock is incomplete or irregular')
        previous_dts = packet.dts
        frame = packet.pts // step
        if packet.is_keyframe and _packet_idr(packet, length):
            if boundaries:
                close_gop(frame)
            boundaries.append(frame)
            pts.clear()
        if not boundaries or boundaries[0] != 0:
            raise GopUnavailable('first presented frame is not a closed IDR')
        pts.append(frame)
        if len(pts) > 4096:
            raise GopUnavailable('GOP is outside the bounded re-encode window')
    if not boundaries:
        raise GopUnavailable('no complete IDR GOP')
    close_gop(video.frames)
    return boundaries + [video.frames]


def runs(boundaries, first, stop):
    """Encode the edges; copy only complete, independently decodable GOPs."""
    if not 0 <= first < stop <= boundaries[-1]:
        raise GopUnavailable('requested source interval is outside indexed video')
    return timeline_runs(boundaries, [(0, stop - first, first)], ())


def copy_run(path, target, index, count, rate, cancelled):
    """Remux packets unchanged; PTS and DTS shift by the same integer ticks."""
    import av

    with av.open(str(path), timeout=4) as source:
        stream, length, step = _video(source, rate)
        lo, hi = index * step, (index + count) * step
        if lo:
            source.seek(lo, stream=stream, backward=True)
        with av.open(str(target), 'w') as dest:
            result = dest.add_stream_from_template(stream)
            result.time_base = stream.time_base
            start = False
            seen = set()
            for serial, packet in enumerate(source.demux(stream)):
                if serial % 128 == 0:
                    _check_cancelled(cancelled)
                if not packet.size:
                    continue
                if packet.is_keyframe and packet.pts == hi:
                    break
                if not start:
                    if not (packet.is_keyframe and packet.pts == lo and _packet_idr(packet, length)):
                        continue
                    start = True
                if not lo <= packet.pts < hi or packet.pts in seen:
                    raise GopUnavailable('copy would cross the closed GOP or repeat a frame')
                seen.add(packet.pts)
                packet.pts -= lo
                packet.dts -= lo
                packet.stream = result
                dest.mux(packet)
            if len(seen) != count:
                raise GopUnavailable('not every expected frame was copied')


def timeline_runs(boundaries, intervals, effects, cancelled=None):
    """Only IDR-to-IDR spans wholly inside unchanged picture ranges are reusable."""
    result = []
    cursor = 0
    for left, right, source in intervals:
        if source < 0 or source + right - left > boundaries[-1]:
            raise GopUnavailable('trim outside source')
        _check_cancelled(cancelled)
        for i in range(bisect_left(boundaries, source), len(boundaries) - 1):
            if i % 128 == 0:
                _check_cancelled(cancelled)
            a, b = boundaries[i], boundaries[i + 1]
            first, stop = left + a - source, left + b - source
            if stop > right:
                break
            if any(x < stop and first < y for x, y in effects):
                continue
            if first > cursor:
                result.append(Run(cursor, first))
            if result and result[-1].source is not None and result[-1].source + first - result[-1].first == a:
                result[-1] = replace(result[-1], stop=stop)
            else:
                result.append(Run(first, stop, a))
            cursor = stop
    if not result:
        raise GopUnavailable('no complete unchanged GOP')
    if cursor < intervals[-1][1]:
        result.append(Run(cursor, intervals[-1][1]))
    if len(result) > 128:
        raise GopUnavailable('too many isolated windows')
    return result


def _intervals(graph, clips, job, rate):
    from .export_filtergraph import _DEFAULTS, _transform

    paths = {a['asset_id']: Path(a['canonical_source']) for a in graph['media_pool']}
    start = Fraction(str(job.start_seconds or 0))
    end = start + Fraction(str(job.duration_seconds))
    intervals = []
    path = None
    cursor = start
    for clip in clips:
        origin = Fraction(clip['timeline_in_ms'], 1000)
        left = max(start, origin)
        right = min(end, Fraction(clip['timeline_out_ms'], 1000))
        if left >= right:
            continue
        current = paths[clip['asset_id']].resolve()
        effects = clip.get('effects') or {}
        if (
            left != cursor
            or (path and current != path)
            or _transform(clip) != _DEFAULTS
            or float(clip.get('playback_rate', 1)) != 1
            or any(v for k, v in effects.items() if k not in {'blendMode', 'chromaKey'})
        ):
            raise GopUnavailable('gap, different media, visual processing or retiming')
        path = current
        source = left - origin + Fraction(clip['source_in_ms'], 1000)
        clocks = ((left - start) * rate, (right - start) * rate, source * rate)
        if any(x.denominator != 1 for x in clocks):
            raise GopUnavailable('trim does not lie on the exact source frame grid')
        intervals.append(tuple(map(int, clocks)))
        cursor = right
    if not intervals or cursor != end:
        raise GopUnavailable('picture timeline does not cover output')
    return path, intervals


def caption_windows(job, rate):
    """Reserve every frame that can contain a libass event, in export frame coordinates."""
    from math import ceil
    from .foreground_ass import dialogue_intervals
    if not job.ass_path:
        return ()
    start = Fraction(str(job.start_seconds or 0)) * rate
    count = Fraction(str(job.duration_seconds)) * rate
    # For these exact rates a centisecond ASS edge is either on a frame
    # or at least 1/300 s from it, beyond the libass clock adjustment.
    if rate not in (30, 60) or start.denominator != 1 or count.denominator != 1:
        raise GopUnavailable('unsupported caption clock')
    intervals = dialogue_intervals(job.ass_path)
    if intervals is None or not intervals:
        raise GopUnavailable('unverified ASS event coverage')
    ranges = []
    for lo, hi in sorted(intervals):
        if lo < 0 or hi <= lo:
            raise GopUnavailable('invalid ASS event range')
        first = max(0, ceil(Fraction(lo, 100) * rate - start))
        stop = min(int(count), ceil(Fraction(hi, 100) * rate - start))
        if first >= stop:
            continue
        if ranges and first <= ranges[-1][1]:
            ranges[-1] = (ranges[-1][0], max(stop, ranges[-1][1]))
        else:
            ranges.append((first, stop))
    return tuple(ranges)


def try_caption_delivery(ffmpeg, job, graph, progress, cancelled, trace):
    """Only an identified earlier local encode can supply unchanged picture GOPs."""
    from .effect_stream import has_video_effects
    if (not job.ass_path or job.export_context.get('force_video_encode')
            or job.export_context.get('delivery_mode') not in ('auto', 'smart')
            or not has_receipts() or has_video_effects(graph)
            or job.settings.audio_codec not in ('aac', 'none') or job.settings.encoder == 'auto'):
        return None
    # Project dimensions and rate are the actual output when set to 'source'.
    s = job.settings
    settings = replace(s, width=s.width or graph.get('width'), height=s.height or graph.get('height'),
                       fps=s.fps or graph.get('fps'))
    direct = replace(job, video_graph=None, direct_video_graph=graph, settings=settings)
    return attempt(ffmpeg, direct, progress=progress, cancelled=cancelled, trace=trace)


def attempt(ffmpeg, job, *, progress=None, cancelled=None, trace=None):
    from .export_run_log import note_export
    from .export_filtergraph import direct_video_layout
    from .parallel_video_export import render_parallel_native, requested_segments, SourceChanged

    key = job.export_context.get('smart_gop_receipt')
    try:
        import av

        graph = job.direct_video_graph
        s = job.settings
        if (
            not graph
            or any(t.get('media') == 'video' for t in graph.get('clip_transitions', ()))
            or graph.get('chapter_bar')
            or job.export_context.get('force_video_encode')
            or job.preview_callback
            or job.preview_url
            or job.edit_segments
            or job.composition_resolved
            or job.video_graph
            or not job.duration_seconds
            or s.container != 'mp4'
            or s.codec != 'h264'
            or any(
                job.export_context.get(k)
                for k in (
                    'static_cpu',
                    'static_cuda',
                    'static_ffmpeg',
                    'native_windows',
                    'raw_video_input',
                    'transition_cuda',
                )
            )
        ):
            raise GopUnavailable('visual processing or output type prevents packet reuse')
        layout = direct_video_layout(graph)
        info = job.export_context.get('effect_stream') or {}
        if (
            not layout
            or layout['layers']
            or not s.fps
            or (info and (not info.get('sliceable') or info.get('shield') or not info.get('spans')))
        ):
            raise GopUnavailable('requires opaque cuts and independent effect windows')
        rate = Fraction(str(s.fps)).limit_denominator(100100)
        path, intervals = _intervals(graph, layout['base'], job, rate)
        with _guard:
            if key:
                receipt = _receipts.get(key) if isinstance(key, str) else None
            else:
                receipt = next((r for r in reversed(_receipts.values()) if r.output == path), None)
        if receipt is None:
            raise GopUnavailable('no trusted local encoder receipt')
        if receipt.contract != _contract(ffmpeg, s):
            raise GopUnavailable('source encoder settings, bitrate, or binary differ')
        dirty = tuple(info.get('spans', ()))
        caption_id = None
        if job.ass_path:
            caption_file = Path(job.ass_path).resolve()
            before = caption_file.stat()
            caption_id = (str(caption_file), before.st_size, before.st_mtime_ns)
            expected = job.export_context.get('ass_sha256')
            if expected and expected != _fingerprint(caption_file, cancelled).hex():
                raise SourceChanged('字幕文件与导出快照不一致')
            dirty += caption_windows(job, rate)
        stat = path.stat()
        if receipt.digest != _fingerprint(path, cancelled):
            raise GopUnavailable('source bytes do not match the encoder receipt')
        with av.open(str(path), timeout=4) as source:
            bounds = index_gops(source, rate, s, cancelled)
        spans = timeline_runs(bounds, intervals, dirty, cancelled)
        decision = dict(
            segments=min(len(spans), requested_segments(job) or 2),
            reason='closed IDR GOP copy with compatible encoded edges',
        )
        note_export(
            'smart_gop_selection',
            dict(
                copied_frames=sum(r.stop - r.first for r in spans if r.source is not None),
                encoded_frames=sum(r.stop - r.first for r in spans if r.source is None),
            ),
        )
        ctx = dict(
            job.export_context,
            smart_gop=dict(path=path, spans=spans, identity=(stat.st_size, stat.st_mtime_ns),
                           caption_identity=caption_id),
            parallel_decision=decision,
        )
        result = render_parallel_native(
            ffmpeg, replace(job, export_context=ctx), progress=progress, cancelled=cancelled, trace=trace
        )
        job.completion_metadata['gop_windows'] = [
            dict(first=r.first, stop=r.stop, source=r.source) for r in spans]
        return result
    except (InterruptedError, SourceChanged):
        raise
    except Exception as exc:
        if job.completion_metadata.get('published_monotonic') or (cancelled and cancelled()):
            raise
        note_export('smart_gop_fallback', dict(reason=str(exc)[:400]))
        return None
