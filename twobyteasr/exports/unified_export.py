"""Full-frame, opt-in wgpu compositor. Reuse the Studio encoder, PCM and publication transaction."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, ExitStack
from dataclasses import replace
from fractions import Fraction
import json
import logging
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory
import time

from ..playback import unified_render as render
from ..playback.render_frame_ir import ColorSpec, deferred_effects
from . import cut_frames

log = logging.getLogger(__name__)
_TIMED_ASS = re.compile(r'\\(?:t\(|fad[e]?\(|move\(|k[oft]?\d)|,(?:Banner|Scroll)\s*;', re.I)


def timed_ass(path):
    text = Path(path).read_text(encoding='utf-8-sig')
    # The Effect column can animate a whole line without an override tag.
    return bool(_TIMED_ASS.search(text) or any(
        line.partition(':')[2].split(',', 9)[8].strip() for line in text.splitlines()
        if line.strip().lower().startswith('dialogue:') and line.count(',') >= 9))


def reason(job, graph):
    """The native worker, copy and device-only routes have already had first refusal."""
    if not render.enabled():
        return 'off'
    ctx = job.export_context
    if job.completion_metadata.get('hdr_sources') or ctx.get('preserve_audio_streams'):
        return 'HDR or separate audio tracks'
    if (job.composition_resolved or job.settings.incremental or job.direct_video_graph or
            any(ctx.get(key) for key in ('effects_prepared', 'damage_recovery', 'native_windows',
                                         'advanced_display', 'effect_stream', '_short_command', '_matte_feeder'))):
        return 'reserved or already prepared route'
    if not graph.get('video_tracks') or graph.get('canvas_background') or graph.get('chapter_bar'):
        return 'no picture or custom canvas'
    if job.settings.pixel_format not in ('yuv420p', 'yuv444p', 'nv12'):
        return 'unsupported delivery format'
    duration = job.duration_seconds or (graph.get('duration_ms', 0)/1000 - (job.start_seconds or 0))
    rate = job.settings.fps or graph.get('fps')
    if not rate or duration <= 0:
        return 'unknown frame clock'
    width, height = job.settings.width or graph.get('width'), job.settings.height or graph.get('height')
    if (cut_frames.frame_count(duration, Fraction(str(rate))) < 12
            or duration <= .5 and width and height and width*height <= 1920*1080):
        return 'short clip'
    for track in graph['video_tracks']:
        if not track.get('enabled', True):
            continue
        for clip in track.get('clips', ()):
            if not clip.get('enabled', True):
                continue
            try:
                unsupported = deferred_effects(clip.get('effects') or {})
            except (TypeError, ValueError, KeyError):
                return 'unknown effect parameters'
            if unsupported:
                return ','.join(sorted(unsupported))
            if (clip.get('transform') or {}).get('camera'):
                return 'camera'
    for seam in graph.get('clip_transitions', ()):
        if seam.get('media') == 'video' and seam.get('look'):
            look = seam['look']
            if not isinstance(look, dict) or look.get('id') not in ('cross_dissolve', 'push', 'zoom_blur', 'whip', 'stretch'):
                return 'unsupported transition'
    if job.ass_path:
        try:
            if timed_ass(job.ass_path):
                return 'timed ASS'
        except UnicodeError:
            return 'unsupported ASS encoding'
    return ''


def record(job, trace, route, detail, **data):
    from .export_run_log import note_export
    decision = dict(route=route, reason=detail, **data)
    job.completion_metadata['unified_wgpu'] = decision
    note_export('unified_wgpu', decision)
    if trace:
        trace('unified_wgpu', decision)


def attempt(ffmpeg, job, graph, *, progress=None, cancelled=None, trace=None):
    """Retry only a rejected frame path, with the original media graph and ASS intact."""
    from .studio_render import run_render_job, validate_export_config, select_encoder
    from .video_export import prepared_video_job, check_raster_sources, composed_stream_feeder
    skip = reason(job, graph)
    if skip:
        if skip != 'off':
            record(job, trace, 'legacy', skip)
        return None
    validate_export_config(job)
    if cancelled and cancelled():
        raise InterruptedError('render cancelled before wgpu preflight')
    if not job.overwrite_existing and Path(job.output_path).exists():
        raise FileExistsError(job.output_path)
    if (sys.platform == 'darwin' and job.settings.codec in ('h264', 'hevc')
            and job.export_context.get('requested_encoder') == 'auto'
            and job.settings.pixel_format == 'yuv420p'):
        apple = replace(job.settings, encoder=job.settings.codec + '_videotoolbox')
        try:
            select_encoder(ffmpeg, apple)
        except RuntimeError:
            pass  # preserve the already selected working encoder
        else:
            job = replace(job, settings=apple)
    try:
        # Device creation and the existing source preflight are independent.
        # One owner joins the opener on success, cancellation and fallback.
        with ExitStack() as resources:
            opener = resources.enter_context(ThreadPoolExecutor(max_workers=1, thread_name_prefix='wgpu-open'))
            opening = opener.submit(render.export_engine)
            prepared = resources.enter_context(prepared_video_job(
                ffmpeg, job, cancelled=cancelled, progress=progress, stream=True, unified_engine=opening))
            feed = composed_stream_feeder(prepared)
            record(job, trace, 'wgpu', 'supported full-frame graph', **feed.details)
            try:
                return run_render_job(ffmpeg, prepared, progress=progress, cancelled=cancelled, trace=trace)
            except render.Unavailable:
                check_raster_sources(feed)
                raise
    except render.Unavailable as failure:
        if cancelled and cancelled():
            raise InterruptedError('render cancelled') from failure
        if job.completion_metadata.get('published_monotonic'):
            raise
        log.warning('unified_wgpu fallback: %s', failure)
        record(job, trace, 'legacy', str(failure)[:500])
        return None


def caption_tiles(ffmpeg, job, start, rate, count, size, cancelled):
    """Rasterize static ASS once per distinct picture, on the composition clock."""
    if not job.ass_path:
        return None
    from .gpu_caption_layers import MAX_STATES
    from .gpu_caption_tiles import samples, tiles
    from .native_frame_windows import NativeRouteUnavailable
    from .studio_render import native_ass_filter
    if count > 1_500_000 or size[0]*size[1] > 4096*2160:
        raise render.Unavailable('static caption preparation budget')
    try:
        mapping = samples(job.ass_path, start, rate, count)
        if len(set(mapping) - {None}) > MAX_STATES:
            raise render.Unavailable('too many caption pictures')
        # libass draws this tile over RGB, not over the encoded limited-range
        # film. Keep the original script intact for retries and verification.
        from ..rendering.ass_compiler import for_rgb_picture
        with TemporaryDirectory(prefix='wgpu-static-') as folder:
            ass = Path(folder)/'rgba.ass'
            ass.write_text(for_rgb_picture(Path(job.ass_path).read_text('utf-8-sig')), 'utf-8-sig')
            rgb_job = replace(job, ass_path=str(ass))
            return tiles(ffmpeg, ass, native_ass_filter(rgb_job), start, rate, count, *size,
                         cancelled, mapping=mapping)
    except InterruptedError:
        raise
    except (NativeRouteUnavailable, OSError, ValueError) as error:
        raise render.Unavailable(f'caption raster: {error}') from error


def _premultiplied(decoded):
    (width, height, pixels), receipt = decoded
    if receipt['source_opaque']:
        return width, height, pixels
    from PySide6.QtGui import QImage
    straight = QImage(pixels, width, height, width*4, QImage.Format_ARGB32)
    converted = straight.convertToFormat(QImage.Format_ARGB32_Premultiplied)
    return width, height, bytes(converted.constBits())


def decoded_frames(plan, graph, cancelled):
    """Decode one frame ahead. Each active clip has at most one outstanding read."""
    from .export_media import SequentialExportDecoder
    from ..playback.unified_planes import location, pack
    rate = Fraction(str(plan['fps']))
    paths = {key: str(Path(asset['canonical_source']).resolve()) for key, asset in plan['assets'].items()}
    locations = {}
    for path, index in plan['indexes'].items():
        if index.animation_duration_ms:
            continue
        video = next((s for s in json.loads(index.probe_json).get('streams', ()) if s.get('codec_type') == 'video'), {})
        locations[path] = location(video)
        if locations[path] not in ('left', 'center', 'topleft'):
            raise render.Unavailable('unknown chroma location')
    origins = {(t['id'], c['id']): c['timeline_in_ms'] for t in graph['video_tracks'] for c in t['clips']}
    clips = [dict(clip, grade_origin_ms=origins[clip['track_id'], clip['id']]) for clip in plan['clips']]
    pending = iter(sorted(enumerate(clips), key=lambda pair: pair[1]['timeline_in_ms']))
    following = next(pending, None)
    active, decoders = {}, {}

    def request(index):
        nonlocal following
        if cancelled and cancelled():
            raise InterruptedError('render cancelled')
        clock = plan['start'] + index/rate
        stamp = clock * 1000
        for order, clip in tuple(active.items()):
            if clip['timeline_out_ms'] <= stamp:
                decoders.pop(order).close()
                del active[order]
        while following and following[1]['timeline_in_ms'] <= stamp:
            order, clip = following
            following = next(pending, None)
            if clip['timeline_out_ms'] > stamp:
                active[order] = clip
                path = paths[clip['asset_id']]
                decoders[order] = SequentialExportDecoder(plan['indexes'][path], cancelled=cancelled)
        rows, reads = [], []
        for order in sorted(active):
            clip = active[order]
            cut = plan['cut_clocks'][clip['track_id'], clip['id']]
            context = dict(clip_id=clip['id'], timeline_frame_index=index, timeline_pts=str(clock),
                           clip_in=clip['source_in_ms'], clip_out=clip['source_out_ms'])
            reads.append(pool.submit(decoders[order].read, cut.stamp(index), context=context, planes=pack))
            rows.append(clip)
        return stamp, rows, reads

    try:
        with ThreadPoolExecutor(max_workers=4, thread_name_prefix='wgpu-decode') as pool:
            upcoming = request(0)
            for index in range(plan['frame_count']):
                stamp, rows, reads = upcoming
                pictures = [_premultiplied(future.result()) for future in reads]
                from ..playback.video_decode_worker import sdr_matrix
                for n, order in enumerate(sorted(active)):
                    source = getattr(decoders[order], 'current', None)
                    if source is not None:
                        rows[n] = render.source_colour(rows[n], dict(
                            matrix=sdr_matrix(source.colorspace, source.height), full=source.color_range == 2,
                            chroma_location=locations[paths[rows[n]['asset_id']]]))
                if index+1 < plan['frame_count']:
                    upcoming = request(index+1)
                yield index, stamp, rows, pictures
    finally:
        for decoder in decoders.values():
            decoder.close()


def stream_feeder(ffmpeg, job, plan, *, cancelled=None, opening=None):
    """A rawvideo stdin writer. The only blocking GPU read is for the oldest submitted frame."""
    from .effect_stream import _source_color
    from .video_export import check_raster_sources
    from ..playback import gpu_engine
    graph = job.video_graph
    plan = cut_frames.painted_by_cut(plan, graph)
    size = plan['width'], plan['height']
    count = plan['frame_count']
    rate = Fraction(str(plan['fps']))
    tiles = caption_tiles(ffmpeg, job, plan['start'], rate, count, size, cancelled)
    if cancelled and cancelled():
        raise InterruptedError('render cancelled before GPU composition')
    engine = render.export_engine() if opening is None else opening.result()
    adapter = engine.adapter()
    capacity = gpu_engine.module().READBACK_CAPACITY
    matrix = _source_color(plan)[1]
    if matrix not in (1, 5, 6):
        raise render.Unavailable('unsupported output matrix')
    color = ColorSpec('bt709' if matrix == 1 else 'bt601')
    fmt = job.settings.pixel_format
    if fmt == 'yuv420p' and job.settings.encoder.endswith(('_nvenc', '_qsv', '_amf', '_mf', '_videotoolbox')):
        fmt = 'nv12'
    if fmt == 'yuv444p':
        fmt = 'bgra'  # Preserve 4:4:4 chroma. Do not round-trip through the 4:2:0 shader.
    if fmt != 'bgra' and (size[0] % 2 or size[1] % 2):
        raise render.Unavailable('unaligned 4:2:0 canvas')
    expected_bytes = size[0]*size[1]*(8 if fmt == 'bgra' else 3)//2

    def feed(stdin):
        started = time.perf_counter()
        sent = 0
        pipe_seconds = 0.

        def deliver():
            nonlocal sent, pipe_seconds
            if cancelled and cancelled():
                raise InterruptedError('render cancelled')
            try:
                item = engine.take_frame()
            except gpu_engine.module().EngineError as error:
                raise render.Unavailable(str(error)) from error
            if item is None or item[0] != sent or len(item[1]) != expected_bytes:
                raise render.Unavailable('out-of-order or incomplete GPU frame')
            before = time.perf_counter()
            if stdin.write(item[1]) != len(item[1]):
                raise OSError('short write to encoder')
            pipe_seconds += time.perf_counter()-before
            sent += 1

        check_raster_sources(feed)
        with closing(decoded_frames(plan, graph, cancelled)) as frames:
            for index, stamp, rows, pictures in frames:
                if cancelled and cancelled():
                    raise InterruptedError('render cancelled')
                captions = (tiles[index],) if tiles and tiles[index] is not None else ()
                try:
                    frame, payloads = render.prepare(size, stamp, rows, pictures, captions=captions, color=color)
                    # This engine belongs only to this transaction. Frame
                    # serials are unique per texture even across a cut.
                    render.upload(engine, frame, payloads, serial=index+1)
                    depth = engine.submit_frame(frame.to_json(), index, pixel_format=fmt)
                except (gpu_engine.module().EngineError, ValueError, TypeError, KeyError) as error:
                    raise render.Unavailable(str(error)) from error
                if depth == capacity:
                    deliver()
        while sent < count:
            deliver()
        check_raster_sources(feed)
        job.completion_metadata['wgpu_stream'] = dict(frames=sent, seconds=time.perf_counter()-started,
                                                      pipe_seconds=pipe_seconds, pixel_format=fmt)

    feed.details = dict(backend=adapter['backend'], adapter=adapter['name'], device_type=adapter['device_type'], frames=count,
                        pixel_format=fmt, capacity=capacity, captions=tiles is not None)
    return feed

# W15 is tried on the original, immutable job before any raster/ASS splitting.
# All legacy routes keep their original encoder settings and source graph.
def _runtime_rate(cfg):
    # Mirror _quality_arguments for H.264 NVENC, including the explicit
    # zero bitrate in CQ mode. Do not convert a quality target to CBR.
    mode = cfg.quality_mode
    if mode in ("crf", "cq"):
        if type(cfg.quality) is int and 1 <= cfg.quality <= 51:
            return dict(rate_control="cq", quality=cfg.quality, bitrate=0, max_bitrate=0)
        return None
    if mode not in ("cbr", "vbr", "limited", "target"):
        return None
    peak = cfg.max_bitrate_kbps if mode in ("vbr", "limited") else 0
    if not all(type(k) is int and 0 <= k <= 4294967 for k in (cfg.bitrate_kbps, peak)):
        return None
    if not cfg.bitrate_kbps or (mode in ("vbr", "limited") and peak < cfg.bitrate_kbps):
        return None
    return dict(rate_control="cbr" if mode == "cbr" else "vbr", quality=0,
                bitrate=cfg.bitrate_kbps * 1000, max_bitrate=peak * 1000)


def _runtime_reason(job, graph):
    cfg, ctx = job.settings, job.export_context
    if sys.platform != "win32" or not graph or not job.export_project_data:
        return "missing Windows Studio snapshot"
    if (cfg.output_kind != "video" or cfg.container != "mp4" or cfg.codec != "h264"
            or cfg.encoder not in ("h264_nvenc", "auto") or not _runtime_rate(cfg)
            or cfg.pixel_format not in ("yuv420p", "nv12") or cfg.preset not in ("", "medium", "p4")
            or cfg.profile not in ("", "high") or cfg.level or cfg.b_frames not in (-1, 0)
            or cfg.font_directory):
        return "requires compatible H.264 NVENC settings"
    if (job.start_seconds or cfg.incremental or job.composition_resolved or job.direct_video_graph
            or job.completion_metadata.get("hdr_sources") or ctx.get("delivery_mode") not in (None, "", "full", "auto")
            or any(ctx.get(k) for k in ("effects_prepared", "damage_recovery", "native_windows",
                                        "effect_stream", "preserve_audio_streams", "raw_video_input",
                                        "_short_command", "_matte_feeder", "caption_overlays", "video_overlays"))
            or graph.get("canvas_background") or graph.get("chapter_bar")):
        return "reserved route, range or unsupported layer"
    if job.ass_path:
        # Only Studio's own exact snapshot ASS can be replaced by its source
        # W12 scene. Preserve external scripts and any manually changed ASS.
        from hashlib import sha256
        if (not ctx.get("studio_engine_v2") or not ctx.get("ass_sha256")
                or sha256(Path(job.ass_path).read_bytes()).hexdigest() != ctx["ass_sha256"]):
            return "external or changed ASS"
    return ""


def _runtime_job(job, graph, cancelled):
    from ..playback.native_media_runtime import compile_edl
    from ..playback.native_plan import encode
    from ..projects.studio_project import SubtitleProject
    from .caption_integrity import require_confirmed_empty_sources
    from .video_export import capture_video_graph
    from .export_validation import verify_source_versions
    from .mp4_source_ranges import truncation_check
    verify_source_versions(job)
    project = SubtitleProject.from_dict(job.export_project_data)
    require_confirmed_empty_sources(project, start_ms=0, end_ms=None)
    original = capture_video_graph(project)
    # Never remap a prepared or edited graph back onto stale snapshot media.
    for key in ("video_tracks", "clip_transitions", "audio_mix", "duration_ms", "width", "height"):
        if original.get(key) != graph.get(key):
            # Tuple/list and dictionary insertion order can differ across queue serialisation.
            if json.loads(encode(original.get(key))) != json.loads(encode(graph.get(key))):
                raise render.Unavailable(f"unmatched snapshot {key}")
    rate = Fraction(str(job.settings.fps or graph["fps"])).limit_denominator(1001)
    duration = graph["duration_ms"] / 1000.
    if not rate or (job.duration_seconds and abs(duration - job.duration_seconds) > .000001):
        raise render.Unavailable("only a complete project can use this session")
    if job.settings.gop and job.settings.gop != -(-(2 * rate.numerator) // rate.denominator):
        raise render.Unavailable("custom GOP")
    size = job.settings.width or graph["width"], job.settings.height or graph["height"]
    if any(x % 2 or not 2 <= x <= 4096 for x in size):
        raise render.Unavailable("incompatible NV12 output dimensions")
    if cancelled and cancelled():
        raise InterruptedError("cancelled before projection")
    try:
        edl = compile_edl(project, size=size, fps=rate)
    except (ValueError, TypeError, KeyError, RuntimeError, AttributeError, ArithmeticError) as exc:
        raise render.Unavailable(f"unsupported project projection: {exc}") from exc
    if edl["duration_ms"] != graph["duration_ms"] or edl["fps"] != [rate.numerator, rate.denominator]:
        raise render.Unavailable("inconsistent project time base")
    projected = {(c["track_id"], c["id"]): Path(c["path"]).resolve() for c in edl["video"]}
    paths = {a["asset_id"]: Path(a["canonical_source"]).resolve()
             for a in graph["media_pool"] if a.get("canonical_source")}
    expected = {(t["id"], c["id"]): paths[c["asset_id"]] for t in graph["video_tracks"]
                if t.get("enabled", True) for c in t["clips"] if c.get("enabled", True)}
    if not expected or projected != expected:
        raise render.Unavailable("media and scene do not match")
    missing = truncation_check(graph, job)
    sources = set(projected.values()) | {Path(a["source_path"]).resolve() for a in graph.get("audio_mix", ())}
    if job.export_context.get("project_path"):
        project_path = Path(job.export_context["project_path"]).resolve()
        target = Path(job.output_path).resolve()
        if target == project_path or (target.exists() and project_path.exists() and target.samefile(project_path)):
            raise ValueError("不能覆盖输入素材或工程")
    if job.ass_path:
        sources.add(Path(job.ass_path).resolve())
    output = Path(job.output_path).resolve()
    identities = {}
    for path in sources:
        if path == output or (output.exists() and output.samefile(path)):
            raise ValueError("不能覆盖输入素材")
        if missing(str(path)):
            raise render.Unavailable("truncated media")
        info = path.stat()
        identities[path] = (info.st_size, info.st_mtime_ns)
    frames = cut_frames.frame_count(duration, rate)
    return edl, rate, duration, frames, identities


def _mux_command(ffmpeg, job, folder, rate, duration, target):
    from .audio_export import compile_audio_mix
    from .studio_render import audio_codec_arguments
    cfg = job.settings
    num, den = rate.numerator, rate.denominator
    command = [str(ffmpeg), "-hide_banner", "-loglevel", "error", "-nostdin", "-xerror", "-y",
               "-r", f"{num}/{den}", "-f", "h264", "-i", str(folder / "video.h264")]
    layers = job.video_graph.get("audio_mix", ())
    if cfg.audio_codec != "none" and layers:
        inputs, filters, label = compile_audio_mix(ffmpeg, job, layers, input_offset=1)
        if not label:
            raise render.Unavailable("no mixed audio for the requested sources")
        command.extend(inputs)
        if filters:
            command += ["-filter_complex_threads", "1", "-filter_complex", ";".join(filters)]
        command += ["-map", "0:v:0", "-map", label, *audio_codec_arguments(cfg, mixed=True)]
    else:
        command += ["-map", "0:v:0", "-an"]
    # The D3D12 encoder emits Annex B without B pictures. Give each packet
    # the exact project tick instead of relying on a guessed raw-input timebase.
    return command + ["-c:v", "copy", "-bsf:v", f"setts=pts=N*{den}:dts=N*{den}:duration={den}:time_base=1/{num}",
                      "-video_track_timescale", str(num), "-t", f"{duration:.9f}", "-movflags", "+faststart",
                      "-progress", "pipe:1", "-nostats", str(target)]


def _identity(job, edl_text):
    from hashlib import sha256
    project = str(job.export_project_data.get("project_id") or job.media_path)
    revision = str(job.export_context.get("project_revision") or "edl:" + sha256(edl_text.encode()).hexdigest())
    def token(label):
        return int.from_bytes(sha256(label.encode()).digest()[:8], "big")
    return dict(project=token(project), revision=token(revision), revision_key=revision)


def _check_runtime_receipt(result, identity, job, rate, frames, written):
    graph = job.video_graph
    expected = dict(identity, api=1, frames=frames, packets=frames, diagnostic_bytes=0,
                    video_uploads=0, diagnostic_readbacks=0, compressed_bytes=written,
                    width=job.settings.width or graph["width"], height=job.settings.height or graph["height"],
                    **_runtime_rate(job.settings))
    fence = result.get("output_fence")
    if (type(fence) is not int or fence < frames or written <= 0 or result.get("backend") != "Dx12"
            or result.get("fps") != [rate.numerator, rate.denominator]
            or any(type(result.get(k)) is not type(v) or result[k] != v for k, v in expected.items())):
        raise render.Unavailable("invalid hardware completion receipt")


def _check_muxed_video(metadata, result, rate, frames):
    try:
        video = next(s for s in metadata["streams"] if s["codec_type"] == "video")
        if (int(video.get("nb_frames", 0)) != frames or video.get("codec_name") != "h264"
                or video.get("pix_fmt") not in ("yuv420p", "nv12")
                or Fraction(str(video["avg_frame_rate"])) != rate
                or (video["width"], video["height"]) != (result["width"], result["height"])):
            raise render.Unavailable("unexpected muxed frame count, codec, rate or size")
    except (StopIteration, KeyError, ValueError, TypeError, ArithmeticError) as error:
        raise render.Unavailable("missing or malformed output stream metadata") from error


def attempt_runtime(ffmpeg, job, *, progress=None, cancelled=None, trace=None):
    """Returns a published file or declines the entire route. No partial stream reuse."""
    from ..playback.native_media_runtime import artifact_dir, enabled
    if not enabled() or job.completion_metadata.get("media_runtime") or not job.video_graph:
        return None
    from ..playback.native_plan import encode
    from ..rendering.advanced_renderer import _run_streaming_process
    from .export_scratch import temporary_artifact
    from .export_validation import publish_output, validate_output, output_validation_options
    from .studio_render import validate_export_config
    if cancelled and cancelled():
        raise InterruptedError("cancelled before media runtime selection")
    graph = job.video_graph
    validate_export_config(job)
    if _runtime_reason(job, graph):
        return None
    output = Path(job.output_path).resolve()
    if output.exists() and not job.overwrite_existing:
        raise FileExistsError(output)
    worker = artifact_dir() / "tb_media_export.exe"
    started = time.monotonic()

    def confirm():
        if cancelled and cancelled():
            raise InterruptedError("media runtime cancelled")

    def source_guard():
        for path, identity in identities.items():
            now = path.stat()
            if (now.st_size, now.st_mtime_ns) != identity:
                from .parallel_video_export import SourceChanged
                raise SourceChanged("素材在压制期间发生变化，已停止发布。")

    def execute(command, **options):
        try:
            status, details = _run_streaming_process(command, cancelled=cancelled, **options)
        except InterruptedError:
            raise
        except (OSError, RuntimeError) as exc:
            confirm()
            raise render.Unavailable(str(exc)) from exc
        confirm()
        if status:
            raise render.Unavailable(f"{options['purpose']} {status}: {str(details)[-480:]}")

    def notify(line):
        if progress and line.strip().isdecimal():
            count = int(line.strip())
            progress(dict(stage="encode", frame=str(count), encoder="h264_nvenc",
                          out_time_ms=str(round(count * 1_000_000 / rate)),
                          percent=min(99, round(100 * count / frames)), indeterminate="0",
                          message="正在编码视频…"))

    try:
        if not worker.is_file():
            raise render.Unavailable("tb_media_export.exe unavailable")
        try:
            edl, rate, duration, frames, identities = _runtime_job(job, graph, cancelled)
        except (KeyError, AttributeError, TypeError, ArithmeticError) as exc:
            raise render.Unavailable(f"unsupported project projection: {exc}") from exc
        output.parent.mkdir(parents=True, exist_ok=True)
        with temporary_artifact(output, ".media-runtime-") as folder, temporary_artifact(output, "partial") as staged:
            manifest = folder / "job.json"
            edl_text = encode(edl)
            identity = _identity(job, edl_text)
            manifest.write_text(encode(dict(version=1, edl=edl_text, ffmpeg=str(ffmpeg), **identity,
                                             frames=frames, **_runtime_rate(job.settings))),
                                encoding="utf-8")
            confirm()
            command = [str(worker), str(manifest)]
            if trace:
                trace("command_created", command)
            execute(command, on_line=notify, stall_timeout=30, purpose="W15 D3D12 NVENC")
            try:
                result = json.loads((folder / "receipt.json").read_text("utf-8"))
                if not isinstance(result, dict):
                    raise ValueError("malformed completion receipt")
                written = (folder / "video.h264").stat().st_size
            except (OSError, ValueError) as exc:
                raise render.Unavailable(str(exc)) from exc
            _check_runtime_receipt(result, identity, job, rate, frames, written)
            if trace:
                trace("media_runtime", result)
                with (folder / "frames.jsonl").open(encoding="utf-8") as stream:
                    for line in stream:
                        trace("media_runtime_frame", json.loads(line))
            source_guard()
            command = _mux_command(ffmpeg, job, folder, rate, duration, staged)
            if trace:
                trace("command_created", command)
            execute(command, stall_timeout=45, purpose="ffmpeg mux D3D12 encoded video and Studio audio")
            if progress:
                progress(dict(stage="validate", message="检查成片…"))
            metadata = validate_output(ffmpeg, staged, duration=duration, fps=float(rate), cancelled=cancelled,
                                       preview_path=job.completion_preview_path, **output_validation_options(job))
            _check_muxed_video(metadata, result, rate, frames)
            confirm()
            source_guard()
            metadata["actual_encoder"] = "h264_nvenc"
            metadata["media_runtime"] = dict(result, route="D3D12-NVENC", pipeline_seconds=time.monotonic()-started)
            from .precise_export import audio_plan
            metadata["audio_plan"] = audio_plan("mix" if any(s["codec_type"] == "audio" for s in metadata["streams"]) else "none", graph)
            # Publication errors must propagate: retrying the original graph
            # after a successful encode could overwrite an already kept file.
            publish_output(staged, output, job, metadata, cancelled=cancelled)
            return output
    except InterruptedError:
        raise
    except render.Unavailable as failure:
        confirm()
        if job.completion_metadata.get("published_monotonic"):
            raise
        job.completion_metadata["media_runtime"] = dict(route="legacy", reason=str(failure)[:500])
        record(job, trace, "legacy", str(failure)[:500])
        log.warning("media runtime fallback: %s", failure)
        return None
