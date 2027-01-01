"""One final encode for proven video graphs, using the shared audio mix.

Clip boundaries are quantized once on the output frame lattice, not once per
clip duration. This retains gaps, reordering, repeats, rates and nonzero ranges.

Default-geometry clips that never overlap join one concatenated timeline. Since
2026-11-19 transformed and stacked clips (picture-in-picture, scale, position,
anchor, fit mode, opacity, rotation about the centre) are composited by FFmpeg
overlays in the same paint order as the preview's QPainter compositor, instead
of a full Python raster pass plus a lossless intermediate. Blend modes, keys,
transitions and frame images keep the raster compositor.
"""
from fractions import Fraction
import math

from .cut_frames import HALF, clip_frames, frame_count, in_slices, snapped_source
from .export_preview import PREVIEW_SCALE, STATIC_PREVIEW_SCALE

# Each overlay clip is one more simultaneously open input and decoder.
DIRECT_LAYER_LIMIT = 32
_DEFAULTS = dict(anchor_x=.5, anchor_y=.5, position_x=.5, position_y=.5,
                 scale_x=1., scale_y=1., rotation=0., opacity=1., fit_mode='contain')


def overlay_pts_shift(seconds, fps, path=None):
    """Use the output frame lattice when an overlay starts on that lattice.

    A merged ``.ffconcat`` overlay is re-stamped by frame number first: its
    gap clips end half a frame early (exact frame counts), so container
    timestamps drift while frame order stays exact.
    """
    rate = Fraction(str(fps)).limit_denominator(100100)
    base = f'N/({rate}*TB)' if path is not None and str(path).endswith('.ffconcat') else 'PTS'
    frames = round(Fraction(str(seconds))*rate)
    if abs(float(Fraction(frames)/rate)-seconds) < 1e-7:
        return f'{base}+{frames}/({rate}*TB)'
    return f'{base}+{seconds:.9f}/TB'


def overlay_timing_filter(seconds, fps, path=None):
    """Timestamp filter placing an overlay input on the output frame lattice.

    Overlay times are rebuilt exactly as the timeline's ``N/(fps*TB)`` in
    AVTB is (a double, truncated): a rescaled timestamp rounds to nearest and
    can land a microsecond after its frame, showing the previous overlay.
    """
    rate = Fraction(str(fps)).limit_denominator(100100)
    frames = round(Fraction(str(seconds))*rate)
    if abs(float(Fraction(frames)/rate) - float(seconds)) >= 1e-7:
        return f'setpts={overlay_pts_shift(seconds, fps, path)}'
    # The same for every overlay on the lattice: a rescaled first frame (an
    # RLE window at 1/90000) used to land just after its output frame, so
    # each animated window lost its first frame in media-graph exports.
    index = 'N' if str(path).endswith('.ffconcat') else f'round(T*{rate})'
    return f'settb=AVTB,setpts=({index}+{frames})/({rate}*TB)'


def overlay_input_args(path):
    """Input options for an overlay file (a merged concat list needs its demuxer)."""
    return ['-f', 'concat', '-safe', '0', '-i', str(path)] if str(path).endswith('.ffconcat') else ['-i', str(path)]


def _transform(clip):
    return dict(_DEFAULTS, **(clip.get('transform') or {}))


def legacy_curves(effects):
    """True when every keyframe segment uses one of the four curves the FFmpeg expressions know.

    2026-12-04 merge: ``bezier:`` and ``hold`` keys (keyframe tools) are sampled by the raster
    compositor only; an FFmpeg expression would play them as straight lines.
    """
    from ..timeline.easing import LEGACY
    return all(len(point) < 3 or point[2] in LEGACY
               for points in ((effects or {}).get('video_keyframes') or {}).values() for point in points)


def _default_geometry(clip):
    effects = clip.get("effects") or {}
    from ..timeline.keyframe_modifiers import moves_without_keys
    if effects.get("video_keyframes") or effects.get("crop") or effects.get("parentRef") or moves_without_keys(effects):
        return False
    if effects.get("layer3d"):      # a layer in space is never "the canvas itself"
        return False
    transform = clip.get('transform') or {}
    return all(transform.get(k, v) == v for k, v in _DEFAULTS.items())


def _overlaps(clips):
    ordered = sorted(clips, key=lambda c: (c['timeline_in_ms'], c['id']))
    return any(a['timeline_out_ms'] > b['timeline_in_ms'] for a, b in zip(ordered, ordered[1:]))


def direct_video_layout(graph):
    """{'base': clips concatenated on black, 'layers': overlay clips} or None.

    Layers are listed in the raster compositor's paint order: tracks by
    (z_index, id), clips in track order.
    """
    if not graph or graph.get('audio_mix') is None or any(t.get('media') == 'video' for t in graph.get('clip_transitions', [])):
        return None
    from ..playback.canvas_background import normalized, shows
    if shows(normalized(graph.get('canvas_background'))):
        # 画布背景 (blur / colours / image) is painted by the raster compositor only.
        return None
    if graph.get('chapter_bar'):
        return None                     # so is 章节进度条 (2026-12-09)
    assets = {a['asset_id']: a for a in graph.get('media_pool', [])}
    from ..media.animated_gif import is_frame_image
    tracks = sorted(((i, t) for i, t in enumerate(graph.get('video_tracks', [])) if t.get('enabled', True)),
                    key=lambda item: (item[1].get('z_index', 0), str(item[1].get('id', '')), item[0]))
    ordered = []
    for track_index, track in tracks:
        for clip in in_slices(track.get('clips', [])):
            if not clip.get('enabled', True):
                continue
            asset = assets.get(clip['asset_id'])
            if asset is None or is_frame_image(asset.get('canonical_source', '')):
                return None
            if (asset.get('video_metadata') or {}).get('has_video') is False:
                return None
            effects = clip.get('effects') or {}
            if effects.get('blendMode', 'normal') != 'normal' or (effects.get('chromaKey') or {}).get('enabled'):
                return None
            from .native_video_effects import native_mask
            masks = effects.get('object_masks', ())
            metadata = asset.get('video_metadata') or {}
            if masks and (not metadata.get('width') or not metadata.get('height') or not all(map(native_mask, masks))):
                return None
            if effects.keys() - {'blendMode', 'chromaKey', 'redactions', 'object_masks', 'video_keyframes', 'nestedSequence'}:
                return None
            if not legacy_curves(effects):
                return None
            if float(clip.get('playback_rate', 1)) <= 0:
                return None
            transform = _transform(clip)
            if transform['fit_mode'] not in {'contain', 'cover', 'stretch'}:
                return None
            ordered.append((track_index, clip))
    clips = [clip for _, clip in ordered]
    if all(_default_geometry(c) for c in clips) and not _overlaps(clips):
        return dict(base=sorted(clips, key=lambda c: (c['timeline_in_ms'], c['id'])), layers=[])
    lowest = ordered[0][0] if ordered else None
    base = [c for track, c in ordered if track == lowest]
    if not all(_default_geometry(c) for c in base) or _overlaps(base):
        base = []
    layers = [c for c in clips if not any(c is b for b in base)]
    if len(layers) > DIRECT_LAYER_LIMIT:
        return None
    return dict(base=sorted(base, key=lambda c: (c['timeline_in_ms'], c['id'])), layers=layers)


def simple_video_clips(graph):
    """Clips of a graph the direct FFmpeg route can render, else None.

    Kept as the single route gate for callers (and tests that force the
    raster compositor by replacing it).
    """
    layout = direct_video_layout(graph)
    return None if layout is None else layout['base'] + layout['layers']


def _scale_expression(transform, width, height, *, sx=None, sy=None, dynamic=False):
    sx = sx or str(max(.01, float(transform['scale_x'])))
    sy = sy or str(max(.01, float(transform['scale_y'])))
    source_w = 'iw*sar'
    if transform['fit_mode'] == 'stretch':
        w, h = f'{width}*{sx}', f'{height}*{sy}'
    else:
        pick = 'max' if transform['fit_mode'] == 'cover' else 'min'
        factor = f'{pick}({width}/({source_w}),{height}/ih)'
        w, h = f'{source_w}*{factor}*{sx}', f'ih*{factor}*{sy}'
    # Quoted: the expressions contain commas.
    return f"scale=w='max(2,round({w}))':h='max(2,round({h}))':eval={'frame' if dynamic else 'init'}"


# Windows limits a whole command line to 32767 characters. Redaction tracks
# carry one command per keyframe segment, so a long graph goes into a file.
INLINE_GRAPH_LIMIT = 12000


def script_long_filtergraph(command):
    """Move an over-long ``-filter_complex`` value into a per-run script file."""
    if '-filter_complex' not in command:
        return command
    at = command.index('-filter_complex')
    if len(command[at + 1]) <= INLINE_GRAPH_LIMIT:
        return command
    import tempfile
    import time
    import uuid
    from pathlib import Path
    folder = Path(tempfile.gettempdir()) / '2ByteASR-filtergraphs'
    folder.mkdir(parents=True, exist_ok=True)
    now = time.time()
    for old in folder.glob('*.ffgraph'):
        try:
            if now - old.stat().st_mtime > 2 * 86400:
                old.unlink()
        except OSError:
            pass
    target = folder / f'{uuid.uuid4().hex}.ffgraph'
    target.write_text(command[at + 1], encoding='utf-8')
    # FFmpeg 7+: a leading slash reads the option value from the named file.
    return [*command[:at], '-/filter_complex', str(target), *command[at + 2:]]


def compile_video_filtergraph(ffmpeg, job, ass_filter, *, caption_overlays=(), caption_filter=None, video_overlays=()):
    from .video_seek_window import SeekPacketReader
    with SeekPacketReader() as reader:
        return _compile_video_filtergraph(ffmpeg, job, ass_filter, reader, caption_overlays, caption_filter, video_overlays)


def _shared_decode_options(job, workers):
    """One timeline reader, so reserve one pool rather than one per edit."""
    from .static_caption_fallback import thread_budget
    from .studio_render import video_input_acceleration

    _, threads = thread_budget(workers, 1)
    # Automatic DXVA2 transfers all decoded surfaces to the CPU even for
    # discarded gaps. With enough decode threads let libavcodec feed the
    # software filters directly. Preserve explicit choices and the encoder.
    automatic = not job.export_context.get('decode_backend')
    accel = [] if automatic and threads >= 4 else video_input_acceleration(job)
    return ['-threads', str(threads), *accel]



def _shared_cut_input(job, clips, assets, start, fps, count, size):
    """One bounded decode for nearby, forward-only cuts on a proven source grid."""
    from pathlib import Path
    from .native_frame_windows import _stream_shape

    if (job.settings.encoder != 'h264_nvenc' or fps != 60 or size != (1920, 1080)
            or not 2 <= len(clips) <= 8 or not 0 < count <= 1440
            or (count > 960 and len(clips) < 3)
            or not job.export_context.get('delivery_mode')
            or job.export_context.get('video_preroll') == 'legacy'
            or (start * fps).denominator != 1):
        return None
    asset_id = clips[0]['asset_id']
    asset = assets[asset_id]
    path = Path(asset['canonical_source'])
    if (str(path).startswith(('\\', '//')) or path.suffix.lower() != '.mp4'
            or (asset.get('video_metadata') or {}).get('generator')):
        return None
    ranges = []
    origin = int(start * fps)
    cursor = origin
    for c in clips:
        if (c['asset_id'] != asset_id or c.get('playback_rate', 1) != 1
                or any(v for k, v in (c.get('effects') or {}).items() if k not in ('blendMode', 'chromaKey'))):
            return None
        a, b, u, v = (Fraction(c[k]) * fps / 1000 for k in
                      ('timeline_in_ms', 'timeline_out_ms', 'source_in_ms', 'source_out_ms'))
        if any(n.denominator != 1 for n in (a, b, u, v)) or b - a != v - u:
            return None
        first, last = max(origin, int(a)), min(origin + count, int(b))
        if first != cursor or last <= first:
            return None
        left, right = int(u - a) + first, int(u - a) + last
        if left < 0 or (ranges and left < ranges[-1][1]):
            return None
        ranges.append((left, right))
        cursor = last
    end = ranges[-1][1]
    if cursor != origin + count or end - count > (len(ranges) - 1) * fps + fps // 2:
        return None
    try:
        st = path.stat()
        shape = _stream_shape(str(path), st.st_size, st.st_mtime_ns, infer_matrix=False)
    except (OSError, ValueError, RuntimeError, StopIteration, IndexError, ImportError):
        return None
    if not shape or shape[:2] != size or not shape[5] or shape[4] != fps or end > shape[2] * fps:
        return None
    return str(path), ranges



def _compile_video_filtergraph(ffmpeg, job, ass_filter, reader, caption_overlays, caption_filter, video_overlays):
    from .audio_export import compile_audio_mix
    from ..timeline.clip_time_mapper import project_to_source_exact
    from .timeline_media import resolve_video_graph
    from .studio_render import video_input_acceleration
    graph = resolve_video_graph(job.direct_video_graph, ffmpeg)
    if job.export_context.get('native_windows'):
        from .native_frame_windows import compile_windows
        return compile_windows(ffmpeg, job, graph, ass_filter)
    layout = direct_video_layout(graph)
    if layout is None:
        raise ValueError('Unsupported direct video graph')
    fps = Fraction(str(job.settings.fps or graph.get('fps') or 30)).limit_denominator(100100)
    start = Fraction(str(job.export_context.get('_native_start', job.start_seconds or 0)))
    duration = Fraction(str(job.duration_seconds or graph['duration_ms']/1000))
    count = job.export_context.get('_native_count') or frame_count(duration, fps)
    width = int(job.settings.width or graph['width'])
    height = int(job.settings.height or graph['height'])
    static_cpu = job.export_context.get('static_cpu')
    if static_cpu:
        from .static_caption_timeline import caption_section
        offset = job.export_context['_static_first']
        caption_overlays = [caption_section(static_cpu['sparse'], offset, count, fps)]
        if static_cpu['native_filter']:
            caption_filter = static_cpu['native_filter']
    if caption_filter:
        from .native_frame_windows import _caption_clock
        caption_filter = f'{_caption_clock(start + HALF, fps)},{caption_filter},setpts=PTS-STARTPTS'     # project time
    from .static_caption_fallback import thread_budget
    filter_threads, decoder_threads = thread_budget(job.export_context.get('_workers', 1),
                                                    len(layout['base']) + len(layout['layers']))
    assets = {a['asset_id']: a for a in graph['media_pool']}
    inputs, filters, pieces = [], [], []
    cursor = 0
    input_count = 0

    # Ranges of a split export carry the colours that one command for the whole film would have (joined_color).
    joined = job.export_context.get('_split_color')
    color = (''.join(f':{name}={value}' for name, value, unknown in zip(('out_range', 'out_color_matrix'), joined, (0, 2))
                     if value != unknown) if joined else '')

    def blank(frames):
        label = f'piece{len(pieces)}'
        filters.append(f'color=c=black:s={width}x{height}:r={fps},trim=end_frame={frames},setpts=N/({fps}*TB)[{label}]')
        pieces.append(f'[{label}]')

    def frame_window(clip, *, base=True):
        # 2026-12-06 first-frame black: a clip that starts a fraction of a
        # frame after the previous boundary (1-15 ms from grid rounding or a
        # razor split) used to leave a whole black frame there, at frame 0
        # for the first clip. A gap shorter than one frame is not a visible
        # gap: the clip's first frame fills it.
        return clip_frames(clip, start, fps, count, cursor if base else None)

    # A worker that begins inside a clip continues from the frame the clip began on.
    partition = job.export_context.get('_parallel_timeline')
    begun = {}
    if partition and partition[1]:
        graph_origin, split_frame, full_count = Fraction(partition[0]), *partition[1:]
        previous = 0
        for clip in layout['base']:
            edge, end = clip_frames(clip, graph_origin, fps, full_count, previous)
            if end > edge:
                if edge < split_frame < end:
                    begun[id(clip)] = graph_origin + edge/fps
                previous = end

    def clip_input(clip, first, last):
        """Add one exact source window; return the timed filter prefix."""
        nonlocal input_count
        rate = Fraction(str(clip.get('playback_rate') or 1))
        # Decode preroll before the exact trim. In indexed FLV, seeking a few
        # milliseconds from zero can skip the first keyframe; fps would then
        # duplicate the next keyframe over the missing beginning. Omit zero
        # seeks, and retain timestamps relative to the common container origin.
        source_path = assets[clip['asset_id']]['canonical_source']
        # FLV keyframe indexes can land after the requested timestamp. Decode
        # from the head for this container, including late/range exports; this
        # trades extra decode for correct content instead of hiding lost frames.
        cut = (job.export_context.get('_sample_clocks') or {}).get(clip['id'])
        if cut is not None:
            # Accurate input seeking drops the preceding GOP up to the
            # midpoint between two real samples. Do not run fps=up again.
            frame = first + job.export_context.get('_static_first', 0)
            at = cut.stamp(frame)
            seek = (at + cut.stamp(frame-1))/2 if cut.source + frame > cut.first else 0
            inputs.extend(['-threads', str(decoder_threads), *video_input_acceleration(job),
                           '-ss', f'{float(seek):.9f}', '-i', source_path])
            input_count += 1
            color_tag = ''
            if job.export_context.get('effect_stream') or job.export_context.get('_transition_matrix'):
                from .effect_stream import untagged_color
                tag = untagged_color(source_path)
                color_tag = tag + ',' if tag else ''
            return (f'[{input_count-1}:v:0]{color_tag}trim=end_frame={last-first},'
                    f'settb=1/({fps}),setpts=N')
        # The picture on screen when the first frame starts: the last one that begins by ``shown + ahead``.
        shown, ahead = snapped_source(clip, assets[clip['asset_id']], start + first/fps, fps, rate, begun.get(id(clip)))
        source = shown
        from .video_seek_window import video_seek_window
        aligned = None
        if caption_overlays and rate == 1 and any(item.get('sparse') for item in caption_overlays):
            from .static_caption_fallback import cfr_source
            aligned = cfr_source(source_path, shown, fps)
            if aligned and abs(aligned[0]-shown) > HALF:
                aligned = None      # a cut inside a frame keeps showing that frame
            if aligned:
                source = aligned[0]
        # Match the native rough-cut sample_floor clock when MP4 presentation
        # tables prove strict CFR. A trim between samples followed by fps=up
        # otherwise discards the predecessor, then shows its successor twice.
        if (job.export_context.get('delivery_mode') and not aligned and rate == 1
                and not layout['layers'] and not caption_overlays
                and not any(val for key, val in (clip.get('effects') or {}).items()
                            if key not in ('blendMode', 'chromaKey'))
                and not job.export_context.get('effect_stream')):
            from .precise_clock import aligned_stamp
            selected = aligned_stamp(source_path, shown + ahead, fps)
            if selected is not None:
                aligned = (selected,)
                source = selected
        seek = Fraction(str(video_seek_window(ffmpeg, job, source_path, source, reader=reader)))
        still = bool((assets[clip['asset_id']].get('video_metadata') or {}).get('generator'))
        if still:
            # A matte or a freeze frame is one frame at time zero that lasts the whole file: an
            # input seek past zero drops it and leaves no frame at all (seen 2026-12-08 with a
            # freeze frame dragged out beyond ten seconds). Reading from the head costs nothing.
            seek = Fraction(0)
        # MP4 and Matroska both carry display PTS. The sample already on
        # screen may start before the exact cut. Keep it in the fps filter's
        # input. Whole-second seeks avoid a second rounding to decoder ticks.
        sample_floor = (job.export_context.get('delivery_mode') and not aligned and not still
                        and str(source_path).lower().endswith(('.mp4', '.mkv')))
        if sample_floor:
            seek = Fraction(math.floor(seek))
        trim = source - seek
        source_window = trim + (last-first)/fps*rate + 2/fps
        inputs.extend(['-threads', str(decoder_threads)])
        inputs.extend(video_input_acceleration(job))
        if seek > 0:
            inputs.extend(['-ss', f'{float(seek):.9f}'])
        inputs.extend(['-t', f'{float(source_window):.9f}', '-i', source_path])
        index = input_count
        input_count += 1
        stream = f'[{index}:v:0]'
        from ..media.redaction import active_redactions, ffmpeg_redaction_filters
        boxes = active_redactions(clip.get('effects'))
        if boxes:
            # 2026-11-30: boxes are drawn on the source frames, in source time
            # (the input's timestamps start at the seek point), before trim,
            # retime and fit: the same chain mpv draws in the preview.
            metadata = assets[clip['asset_id']].get('video_metadata') or {}
            # A picture that starts just before the stored start of its box is still covered.
            boxes = [dict(box, start_ms=box['start_ms']-.5) for box in boxes]
            filters.extend(ffmpeg_redaction_filters(
                boxes, int(metadata.get('width') or graph['width']), int(metadata.get('height') or graph['height']),
                in_label=f'{index}:v:0', out_label=f'redacted{index}', tag=f'r{index}x', time_offset_s=float(seek)))
            stream = f'[redacted{index}]'
        if job.export_context.get('effect_stream') or job.export_context.get('_transition_matrix'):
            from .effect_stream import untagged_color
            told = untagged_color(source_path)
            stream += told and told + ','
        # A container/clip can outlast its video stream while real audio and
        # captions remain. Hold this input's last decoded frame before trimming
        # so a range starting in that tail still has a frame. The finite window
        # and exact end_frame bound each isolated piece; no frame can spill into
        # a gap or the next source, and an input with no frames still fails.
        prefix = (f'{stream}tpad=stop_mode=clone:stop_duration={float(source_window):.9f},'
                f'settb=AVTB,setpts=(PTS-{float(shown+ahead-seek):.9f}/TB)/({rate}),fps={fps}:round=up:start_time=0')
        if sample_floor:
            # fps(round=up) emits the last sample at or before each project
            # frame. Keep sub-frame phase when converting PTS to integer ticks,
            # including 1001-based rates and negative preroll timestamps.
            ticks = math.lcm(fps.numerator, 1_000_000)
            if ticks > 2**31 - 1:
                ticks = 1_000_000_000
            offset = (trim + ahead) * ticks
            prefix = (f'{stream}tpad=stop_mode=clone:stop_duration={float(source_window):.9f},'
                      f'settb=1/{ticks},setpts=ceil((PTS-({offset}))/({rate})),'
                      f'fps={fps}:round=up:start_time=0')
        if aligned:
            # The input seek is represented in microseconds. Trim between
            # samples, then restore the exact CFR lattice from frame numbers.
            edge = max(0, trim - Fraction(1, 2)/fps)
            prefix = (f'{stream}tpad=stop_mode=clone:stop_duration={float(source_window):.9f},'
                      f'trim=start={float(edge):.9f},settb=1/({fps}),setpts=N,fps={fps}:start_time=0')
        if still:
            # The one frame is the picture at every moment of the clip. Trimming to a window that
            # starts later found no frame after it (a range export from the middle of a long freeze
            # came out black, 2026-12-08): repeat the frame at the output rate instead.
            prefix = (f'{stream}loop=loop=-1:size=1:start=0,setpts=N/({fps})/TB,'
                      f'trim=end_frame={last-first+2},fps={fps}:round=up:start_time=0')

        from .native_video_effects import apply_masks
        shown = aligned[0] if aligned else shown
        return apply_masks(filters, prefix, clip, assets[clip['asset_id']], shown, fps, last-first, f'input{index}',
                           mattes=job.export_context.get('_native_mask_mattes'))

    shared = None
    if (not layout['layers'] and not begun and not color and not caption_overlays
            and not video_overlays and not static_cpu and not job.export_context.get('effect_stream')
            and not job.export_context.get('_split_command') and not graph.get('clip_transitions')):
        shared = _shared_cut_input(job, layout['base'], assets, start, fps, count, (width, height))
    if shared:
        source_path, ranges = shared
        keep = '+'.join(f'between(pts,{a},{b-1})' for a, b in ranges)
        inputs.extend([*_shared_decode_options(job, job.export_context.get('_workers', 1)),
                       '-t', f'{float((ranges[-1][1]+2)/fps):.9f}', '-i', source_path])
        input_count = 1
        filters.append(f"[0:v:0]settb=1/({fps}),select='{keep}',setpts=N,setsar=1,settb=AVTB[piece0]")
        pieces.append('[piece0]')
        cursor = count
    for clip in (() if shared else layout['base']):
        first, last = frame_window(clip)
        if last <= first:
            continue
        if first > cursor:
            blank(first-cursor)
        label = f'piece{len(pieces)}'
        filters.append(clip_input(clip, first, last) + ','
                       f'scale={width}:{height}:force_original_aspect_ratio=decrease{color},'
                       f'pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,setsar=1,'
                       f'tpad=stop_mode=clone:stop_duration=0.1,trim=end_frame={last-first},'
                       f'settb=1/({fps}),setpts=N,settb=AVTB[{label}]')
        pieces.append(f'[{label}]')
        cursor = last
    info = job.export_context.get('effect_stream')
    complete_raster = bool(info and info['spans'] == [(0, count)] and not pieces and not layout['layers'])
    if cursor < count and not complete_raster:
        blank(count-cursor)
    if not complete_raster:
        filters.append(''.join(pieces)+f'concat=n={len(pieces)}:v=1:a=0,settb=1/({fps}),setpts=N,settb=AVTB[timeline0]')
    timeline = None if complete_raster else '[timeline0]'
    for i, clip in enumerate(layout['layers']):
        first, last = frame_window(clip, base=False)
        if last <= first:
            continue
        transform = _transform(clip)
        from .native_video_effects import layer_steps
        steps, x, y = layer_steps(clip, transform, width, height, project_to_source_exact(clip, max(start+first/fps, Fraction(clip['timeline_in_ms'], 1000))),
                                  first, fps, f'opacity{i}')
        steps.insert(0, clip_input(clip, first, last))
        steps.append(f'tpad=stop_mode=clone:stop_duration=0.1,trim=end_frame={last-first},'
                     f'settb=1/({fps}),setpts=N+{first},settb=AVTB')
        filters.append(','.join(steps) + f'[layer{i}]')
        # Anchor point lands on the position (rotation only about the centre).
        # AVTB rounds fractional frame timestamps to microseconds. Use the frame
        # number to preserve the exact first and excluded last frame.
        blend_format = 'yuv420' if job.settings.pixel_format == 'yuv420p' and (clip.get('effects') or {}).get('video_keyframes') else 'auto'
        # A 4:2:0 overlay can land only on even coordinates. Round the
        # animated axes before overlay truncates to the lower chroma cell.
        if blend_format == 'yuv420':
            keys = clip['effects']['video_keyframes']
            if keys.get('position_x'):
                x = f'2*round(({x})/2)'
            if keys.get('position_y'):
                y = f'2*round(({y})/2)'
        filters.append(f"{timeline}[layer{i}]overlay=x='{x}':y='{y}':eof_action=pass:format={blend_format}:"
                       f"enable='gte(n,{first})*lt(n,{last})'[stack{i}]")
        timeline = f'[stack{i}]'
    if info:
        from .effect_stream import attach_stream
        timeline = attach_stream(inputs, filters, timeline, job, fps, width, height)
        input_count += 1
    if joined:
        timeline += (f'scale={color[1:]},' if color else '') + 'setparams=range={}:colorspace={}:color_primaries={}:color_trc={},'.format(*joined)
    if info and info['shield']:
        timeline += 'format=yuv444p,'
    from .native_frame_windows import _caption_clock
    filters.append(f'{timeline}{_caption_clock(start,fps)},{ass_filter},setpts=PTS-STARTPTS[vout]')
    audio_label = None
    if job.settings.audio_codec != 'none':
        from .precise_export import intact_audio
        source = intact_audio(job, graph)
        if source:
            audio_label = f'{input_count}:a:0'
            inputs += ['-i', source]
        else:
            audio_inputs, audio_filters, audio_label = compile_audio_mix(
                ffmpeg, job, graph['audio_mix'], input_offset=input_count)
            inputs += audio_inputs
            filters += audio_filters
    video_label='[vout]'
    if any(item.get('sparse') for item in caption_overlays):
        # AVTB rounds 1/60 s to integer microseconds. Framesync must see
        # identical ticks on both pads at a caption change.
        filters.append(f'{video_label}settb=1/({fps}),setpts=N[staticclock]')
        video_label = '[staticclock]'
    if caption_filter:
        filters.append(f'{video_label}{caption_filter}[captionnative]');video_label='[captionnative]'
    # Static caption rasters join the existing timeline/audio graph, so adding
    # one gradient does not force a full-film Python media raster pass.
    image_offset=inputs.count('-i')
    for i,layer in enumerate(caption_overlays):
        from .static_caption_timeline import caption_input, caption_filter
        inputs += caption_input(layer)
        x,y,*_=layer['bounds']
        pre,label=caption_filter(layer,f'[{image_offset+i}:v]',fps)
        enable='' if layer.get('sparse') else f":enable='gte(t,{layer['start']:.9f})*lt(t,{layer['end']:.9f})'"
        if pre: filters.append(pre.rstrip(';'))
        from .caption_composite_region import append_region_overlay
        video_label=append_region_overlay(filters,video_label,label,bounds=layer['bounds'],
            width=width,height=height,pixel_format=job.settings.pixel_format,tag=f'static{i}',enable=enable.lstrip(':'))
    for i, (start, end, path) in enumerate(video_overlays):
        # Half a frame of margin: output frame times are truncated microseconds.
        half = .5/float(fps)
        window = f'gte(t,{start-half:.9f})*lt(t,{end-half:.9f})'
        index = inputs.count('-i')
        inputs += overlay_input_args(path)
        filters.append(f'[{index}:v]{overlay_timing_filter(start, fps, path)}[movingpixels{i}]')
        from .caption_composite_region import append_region_overlay
        bounds=(job.export_context.get('overlay_alpha_bounds') or {}).get(str(path)) or (0,0,width,height)
        video_label=append_region_overlay(filters,video_label,f'[movingpixels{i}]',bounds=bounds,
            width=width,height=height,pixel_format=job.settings.pixel_format,tag=f'moving{i}',
            eof_action='pass',enable=f"enable='{window}'",full_canvas=True)
    if info and info['shield']:
        filters.append(f'{video_label}format=gbrp[lettered];[unlettered]format=gbrp[original];'
                       '[lettered][original][textguard]maskedmerge[shielded]')
        video_label='[shielded]'
    if job.preview_url:
        filters.append(f'{video_label}split=2[vfinal][previewfull]')
        scale = STATIC_PREVIEW_SCALE if static_cpu else PREVIEW_SCALE
        filters.append('[previewfull]fps=2:round=up:start_time=0:eof_action=pass,'+scale+'[exportpreview]')
        video_label='[vfinal]'
    from .caption_composite_region import exact_graph
    args = inputs + ['-filter_complex_threads', str(filter_threads), '-filter_complex', exact_graph(';'.join(filters)), '-map', video_label]
    args += ['-map', audio_label] if audio_label else ['-an']
    return args + ['-t', f'{float(duration):.9f}']
