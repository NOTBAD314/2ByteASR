"""Feed only non-native effect windows into the final FFmpeg graph."""
from contextlib import contextmanager
from copy import deepcopy
from dataclasses import replace
from fractions import Fraction
from pathlib import Path
from functools import lru_cache
from time import monotonic
from threading import Event
from uuid import uuid4

from .cut_frames import frame_index, painted_by_cut, without_slivers
from .native_video_effects import native_mask


def has_video_effects(graph):
    if not graph:
        return False
    if any(row.get('look') for row in graph.get('clip_transitions', ()) if row.get('media')=='video'):
        from ..playback.video_effects_engine import known_seams
        if known_seams(graph['clip_transitions']):
            return True
    from ..playback.color_grading_engine import has_color
    from ..timeline.keyframe_modifiers import moves_without_keys
    keys = ('object_masks','video_keyframes','fxStack','fxLayer','crop','parentRef','layer3d','puppet','contentLayer',
            'trackMatte','matteSource')
    return any(any(effects.get(key) for key in keys) or has_color(effects) or moves_without_keys(effects)
               for track in graph.get('video_tracks', ()) for clip in track['clips']
               if (effects := clip.get('effects')))


def split_effects(graph, start, fps, count, captions):
    """Return the clean graph plus disjoint [first, last) raster windows."""
    from ..playback import color_grading_engine as color
    from ..playback.adjustment_transform import may_move
    from .export_filtergraph import direct_video_layout
    from .adjustment_masks import fold_adjustment
    from ..timeline import clip_matte
    folded = fold_adjustment(graph)
    if folded is not graph and all(native_mask(row) for row in folded['video_tracks'][0]['clips'][0]['effects']['object_masks']):
        graph = folded
    clean = deepcopy(graph)
    spans = []
    shield = False
    def add(lo, hi):
        a = max(0, frame_index(lo, start, fps))
        b = min(count, frame_index(hi, start, fps))
        if a < b:
            spans.append((a,b))
    assets = {a['asset_id']:a for a in graph['media_pool']}
    for track in clean['video_tracks']:
        keep = []
        for clip in track['clips']:
            effects = clip.get('effects') or {}
            if clip_matte.hidden(effects):
                continue        # only there to cut another layer, whose whole length is painted below
            meta = assets[clip['asset_id']].get('video_metadata') or {}
            t0, t1 = map(Fraction, (clip['timeline_in_ms'], clip['timeline_out_ms']))
            rate = Fraction(str(clip.get('playback_rate',1)))
            def add_source(row):
                low = Fraction(str(row.get('start_ms',clip['source_in_ms'])))
                high = Fraction(str(row.get('end_ms',clip['source_out_ms'])))
                add(max(t0,t0+(low-clip['source_in_ms'])/rate),
                    min(t1,t0+(high-clip['source_in_ms'])/rate))
            if effects.get('trackMatte'):
                add(t0,t1)
            cutout = False
            native = []
            for row in effects.pop('object_masks', ()):
                if native_mask(row) and meta.get('width') and meta.get('height'):
                    native.append(row)
                elif row['use'] != 'foreground' or captions:
                    add_source(row)
                    cutout |= row['use'] == 'cutout'
                    shield |= captions and (row['use']=='foreground' or row.get('above_text') and row['use']=='cutout')
            if native:
                effects['object_masks'] = native
            for row in effects.pop('fxStack', ()):
                add_source(row)
            if color.has_color(effects):
                add(t0,t1)
            adjustment = effects.get('fxLayer') == 'adjustment' or effects.get(color.ADJUSTMENT)
            if adjustment and may_move(clip):
                add(t0,t1)
            for key in (color.GRADE,color.ADJUSTMENT,color.NATIVE,color.SHADER,color.LOOKS):
                effects.pop(key,None)
            if not cutout and not adjustment:
                keep.append(clip)
        track['clips'] = keep
    from ..timeline.studio_transitions import transition_windows
    for window in transition_windows(graph,'video').values():
        for envelope in window['envelopes']:
            add(Fraction(envelope['start_ms']),Fraction(envelope['end_ms']))
    clean['clip_transitions'] = [row for row in clean.get('clip_transitions',[]) if row.get('media') != 'video']
    # Other unsupported layers are painted for their own lifetimes.
    for track in clean['video_tracks']:
        supported = []
        for clip in track['clips']:
            single = dict(clean,video_tracks=[dict(track,clips=[clip])])
            if direct_video_layout(single) is None:
                add(Fraction(clip['timeline_in_ms']),Fraction(clip['timeline_out_ms']))
            else:
                supported.append(clip)
        track['clips'] = supported
    # Keep the existing simultaneous-input budget. Only the lifetimes of
    # additional layers beyond the native budget need compositor frames.
    if direct_video_layout(clean) is None:
        for track in reversed(clean['video_tracks']):
            while track['clips'] and direct_video_layout(clean) is None:
                clip = track['clips'].pop()
                add(Fraction(clip['timeline_in_ms']),Fraction(clip['timeline_out_ms']))
            if direct_video_layout(clean) is not None:
                break
    merged = []
    for a,b in sorted(spans):
        if merged and a <= merged[-1][1]:
            merged[-1] = (merged[-1][0],max(b,merged[-1][1]))
        else:
            merged.append((a,b))
    if merged == [(0,count)]:
        clean['video_tracks'] = []
    # 画布背景 (2026-12-04 merge): every clip above was sent to the raster windows, which paint it;
    # the clean stream keeps the plain canvas so the direct route accepts it.
    clean.pop('canvas_background', None)
    return clean, merged, bool(shield)


def _with_chapter_bar(graph, count, split):
    """``split(graph)`` without the 章节进度条 (2026-12-09); with one, every frame carries it and is painted."""
    clean, merged, shield = split({key: value for key, value in graph.items() if key != 'chapter_bar'})
    if graph.get('chapter_bar'):
        clean['video_tracks'] = []
        merged = [(0, count)] if count else []
    return clean, merged, shield


# PyAV 17 ties a frame whose side data has been read (``display_bgra`` reads its display matrix) to the side-data
# container it keeps, so only the cycle collector frees the picture. Pictures on their way to the painters outlive a few
# young collections and reach the oldest generation, which Python seldom collects: a 4K export decoded on the CPU grew
# past 16 GB, and a hardware decoder ran out of surfaces (2026-12-13). Collect after so many decoded bytes instead.
_UNCOLLECTED_BYTES = 1 << 30
_uncollected = 0


def _count_decoded(picture):
    global _uncollected
    _uncollected += picture.width * picture.height * 2
    if _uncollected >= _UNCOLLECTED_BYTES:
        _uncollected = 0
        import gc
        gc.collect()


class WindowDecoder:
    """Seek to the preceding keyframe, then keep one current and one future PTS."""
    def __init__(self, path, cancelled, backend="cpu"):
        from ..playback.video_decode_worker import open_decoder
        self.container, self.stream, self.backend = open_decoder(path,backend)
        self.origin = Fraction(self.container.start_time or 0,1_000_000)
        self.cancelled = cancelled
        self.frames = self.current = self.future = self.cursor = None
        self.path=path

    def close(self):
        self.container.close()

    def read(self, seconds, *, context):
        from ..playback.video_decode_worker import display_bgra, decode_skipping_damaged
        shared=getattr(self.cancelled,'shared_source_picture',None)
        stamp=(self.path,seconds,context.get('timeline_frame_index'))
        if shared and shared[0]==stamp:
            _,self.current,pixels,opaque=shared
            return pixels,dict(context,source_opaque=opaque,exclusive_bgra=False)
        target = seconds + self.origin
        if self.frames is None:
            # Some recording indexes overshoot the requested keyframe. Verify
            # the first decoded PTS, retrying earlier only on an actual overshoot.
            for preroll in (0,2,10,None):
                seek = self.origin if preroll is None else max(self.origin,target-preroll)
                self.container.seek(int(seek/self.stream.time_base), stream=self.stream, backward=True)
                self.frames = decode_skipping_damaged(self.container,self.stream,[])
                self.future = next(self.frames,None)
                if seek == self.origin or (self.future is not None and self.future.pts*self.future.time_base <= target):
                    break
                if self.cancelled and self.cancelled():
                    raise InterruptedError('已取消画面合成')
        while True:
            if self.cancelled and self.cancelled():
                raise InterruptedError('已取消画面合成')
            if self.future is None:
                self.future = next(self.frames,None)
            if self.future is None or self.future.pts*self.future.time_base > target:
                break
            self.cursor, self.future = self.future, None
        picture = self.cursor or self.future
        if picture is None:
            raise ValueError(f"无法读取视频帧 {float(seconds):.6f}s")
        self.current = picture
        _count_decoded(picture)
        opaque = not picture.format.has_palette and not any(c.is_alpha for c in picture.format.components)
        pixels=display_bgra(picture,float(self.stream.sample_aspect_ratio or 1),
                            (16*picture.width,16*picture.height),copy=False)
        if shared is not None:
            shared[:]=[stamp,picture,pixels,opaque]
        return pixels,dict(context,source_opaque=opaque,exclusive_bgra=shared is None and picture.format.name!='bgra')


def ordered_frames(plan, graph, shield, cancelled, spans):
    """Decode each span sequentially and overlap painting with encoder input."""
    from queue import Queue, Empty, Full
    from threading import Thread
    from .effect_frames import keyed_frames
    bytes_per_pair = plan['width'] * plan['height'] * (8 if shield else 4)
    pending = Queue(maxsize=max(1, min(2, (32*1024**2)//bytes_per_pair)))
    stop = Event()
    finished = object()

    def stopped():
        return stop.is_set() or (cancelled and cancelled())

    def send(item):
        while not stop.is_set():
            try:
                pending.put(item, timeout=.05)
                return True
            except Full:
                continue
        return False

    def produce():
        try:
            for first, last in spans:
                for pair in keyed_frames(plan, graph, shield, stopped, range(first, last)):
                    if not send(pair):
                        return
        except BaseException as error:
            send(error)
        finally:
            send(finished)

    producer = Thread(target=produce, name='effect-window', daemon=True)
    producer.start()
    try:
        while True:
            if stopped():
                raise InterruptedError('已取消画面合成')
            try:
                item = pending.get(timeout=.05)
            except Empty:
                continue
            if item is finished:
                break
            if isinstance(item, BaseException):
                raise item
            yield item
    finally:
        stop.set()
        producer.join()


def _source_color(plan):
    """Keep a common source matrix; sources with different matrices share a BT.709 output."""
    paths = {plan['assets'][clip['asset_id']]['canonical_source'] for clip in plan['clips']}
    reference = None
    for path in paths:
        try:
            stat = Path(path).stat()
            current = _input_color(str(path), stat.st_size, stat.st_mtime_ns)
        except (OSError, ValueError, StopIteration, IndexError):
            current = (1, 1, 1, 1)
        if reference is not None and reference != current:
            return (1, 1, 1, 1)
        reference = current
    return reference or (1, 1, 1, 1)


@lru_cache(maxsize=128)
def _input_color(path, size, mtime):
    import av
    from ..playback.video_decode_worker import sdr_matrix
    with av.open(path, timeout=4) as container:
        codec = container.streams.video[0].codec_context
        if codec.format is not None and not codec.format.is_rgb:
            matrix = sdr_matrix(codec.colorspace, codec.height)
            if matrix in (1, 5, 6) and codec.color_range in (0, 1, 2):
                return (1, int(matrix), int(codec.color_primaries), int(codec.color_trc))
    return (1, 1, 1, 1)


def untagged_color(path):
    """setparams text for a film that does not say its matrix, '' for one that does (and for pictures).

    The painter reads such a film by its height (``sdr_matrix``) and tags what it paints. FFmpeg does not know the
    film's matrix: where painted frames are laid over it, it converts one of the two, and the film's colours shift."""
    try:
        stat = Path(path).stat()
        return _untagged_color(str(path), stat.st_size, stat.st_mtime_ns)
    except (OSError, ValueError, StopIteration, IndexError):
        return ''


@lru_cache(maxsize=128)
def _untagged_color(path, size, mtime):
    import av
    from ..playback.video_decode_worker import sdr_matrix
    with av.open(path, timeout=4) as container:
        codec = container.streams.video[0].codec_context
        if codec.format is None or codec.format.is_rgb or codec.colorspace != 2:
            return ''
        matrix = 'bt709' if sdr_matrix(codec.colorspace, codec.height) == 1 else 'bt470bg'
        return 'setparams=' + ('range=tv:' if codec.color_range == 0 else '') + f'colorspace={matrix}'


@contextmanager
def prepared_effect_job(ffmpeg, job, *, cancelled, progress, advanced=False, ranged=None, resolve_clean=False):
    from .timeline_media import export_range_graph, resolve_video_graph
    from .video_export import _video_frame_clock, _composition_plan, _STREAMS
    from .studio_render import STAGE_COMPOSE_VIDEO, export_progress
    from ..playback.video_effects_engine import portrait_output_settings
    from .export_run_log import note_export
    if cancelled and cancelled():
        raise InterruptedError('已取消画面合成')
    graph = ranged if ranged is not None else export_range_graph(job.video_graph, job.start_seconds, job.duration_seconds)
    job = replace(job, video_graph=graph, settings=portrait_output_settings(job.settings, graph),
                  export_context=dict(job.export_context or {}, effects_prepared=True))
    if not has_video_effects(graph):
        yield replace(job,export_context=dict(job.export_context,effects_prepared=False))
        return
    fps, start, _, count = _video_frame_clock(Path(ffmpeg),job)
    graph = without_slivers(graph, Fraction(str(start)), Fraction(str(fps)))
    job = replace(job, video_graph=graph)
    clean, spans, shield = _with_chapter_bar(graph, count, lambda bare: split_effects(
        bare,Fraction(str(start)),Fraction(str(fps)),count,bool(job.ass_path or advanced)))
    if job.export_context.get('damage_recovery'):
        spans = [(0, count)]
        clean['video_tracks'] = []
    from .native_mask_mattes import prepared_mattes
    if not spans:
        with prepared_mattes(clean,Fraction(str(start)),Fraction(str(fps)),count,cancelled) as mattes:
            context = dict(job.export_context, _native_mask_mattes=mattes)
            # No painter frames or mattes and no residual effect means the
            # unchanged clean graph is eligible for the normal GPU paths.
            # Retain the recursion guard for still-active native effects.
            if not mattes and not has_video_effects(clean) and not clean.get('clip_transitions'):
                context.pop('effects_prepared', None)
            yield replace(job, video_graph=clean, export_context=context)
        return
    if progress:
        progress(export_progress(STAGE_COMPOSE_VIDEO,message='准备合成蒙版、关键帧与画面效果…', concurrent_encode='1'))
    resolved = resolve_video_graph(graph,ffmpeg,cancelled=cancelled)
    # Both graphs use the same ranged media. Preserve the resolved source paths
    # and audio clock while keeping the clean graph's reduced clips and effects.
    if resolve_clean:
        for key in ('media_pool','audio_mix','media_time_contract','media_timebases'):
            if key in resolved:
                clean[key] = resolved[key]
    indexed_job = replace(job, video_graph=resolved)
    if job.export_context.get('damage_recovery'):
        from .video_export import preflight_video_job
        indexes = preflight_video_job(ffmpeg, indexed_job, cancelled=cancelled, progress=progress)
    else:
        indexes = {}
    plan = painted_by_cut(_composition_plan(Path(ffmpeg), indexed_job, indexes=indexes), resolved)
    backend = job.export_context.get('decode_backend')
    # A short painter window pays the hardware download and decoder setup
    # without amortising either. Preserve an explicit decode preference.
    if (job.settings.encoder.endswith('_nvenc') and backend != 'software' and
            (backend in ('cuda','hardware') or sum(b-a for a,b in spans)>=600)):
        plan['window_decode_backend'] = 'auto'
    if shield and job.ass_path and not advanced:
        from .foreground_ass import dialogue_intervals
        events = dialogue_intervals(job.ass_path)
        if events is not None:
            merged = []
            for low, high in sorted(events):
                if merged and low <= merged[-1][1]:
                    merged[-1] = (merged[-1][0], max(merged[-1][1], high))
                else:
                    merged.append((low, high))
            plan['caption_ranges'] = merged
    # Pre-existing indexed GIF decoding preserves variable image durations.
    from ..media.animated_gif import is_frame_image
    from .export_media import probe_media
    for clip in plan['clips']:
        path = str(Path(plan['assets'][clip['asset_id']]['canonical_source']).resolve())
        if is_frame_image(path) and path not in plan['indexes']:
            plan['indexes'][path] = probe_media(ffmpeg,path,cancelled=cancelled)
    token = uuid4().hex
    info = dict(token=token, spans=spans, width=plan['width'],height=plan['height'],fps=fps,shield=shield)
    # Only use the recording sample clock for plain two-sided edits. A
    # virtual handle at the source boundary may intentionally hold a frame.
    info['plain_transition'] = (
        any(c.get('envelopes') for c in plan['clips'])
        and not any(c.get('hold_tail') or c['source_in_ms'] < 0 for c in plan['clips'])
        and not has_video_effects(dict(graph, clip_transitions=[])))
    color = _source_color(plan)
    total = sum(b-a for a,b in spans)
    def feed(stdin, *, section=None, stop=None, metadata=None, sharing=1):
        from contextlib import closing
        import numpy as np
        next_update = 0.
        selected=spans if section is None else clip_spans(spans,*section)
        stopped=lambda: bool((cancelled and cancelled()) or (stop and stop()))
        fallback_count = puppet_count = 0
        def missed():
            nonlocal fallback_count
            fallback_count += 1
        def puppet_missed():
            nonlocal puppet_count
            puppet_count += 1
        with closing(ordered_frames(dict(plan, source_clocks=info.get('_sample_clocks'), picture_fallback=missed, puppet_fallback=puppet_missed, crew=sharing),
                                    graph,shield,stopped,selected)) as frames:
            for done,(picture,guard) in enumerate(frames,1):
                if cancelled and cancelled():
                    raise InterruptedError('已取消画面合成')
                if shield:
                    shape = plan['height'],plan['width'],4
                    data = np.frombuffer(picture.bits(),np.uint8).reshape(shape)
                    data[:,:,3] = (np.frombuffer(guard.constBits(),np.uint8).reshape(shape)[:,:,3]
                                   if guard is not None else 0)
                stdin.write(picture.constBits())
                now = monotonic()
                if section is None and progress and (now >= next_update or done == total):
                    progress(export_progress(STAGE_COMPOSE_VIDEO, percent=100*done/total,
                        frame=str(done),message=f'合成蒙版、关键帧与画面效果 {done}/{total} 帧'))
                    next_update = now+.15
        receipt = job.completion_metadata if metadata is None else metadata
        receipt["picture_fallback_frames"] = fallback_count
        receipt["puppet_fallback_frames"] = puppet_count
    _STREAMS[token] = feed
    try:
        note_export('effect_windows',dict(frames=total,windows=spans,output_frames=count,shield=shield))
        with prepared_mattes(clean,Fraction(str(start)),Fraction(str(fps)),count,cancelled) as mattes:
            info['sliceable'] = independent_sections(plan,mattes)
            # Keep the original stream registered until the accelerated export succeeds.
            # This alternative is valid only when only non-overlapping shape clips were removed.
            if (advanced and not mattes and not shield and not job.export_context.get('damage_recovery')
                    and not has_video_effects(clean) and not graph.get('clip_transitions')
                    and not graph.get('chapter_bar') and not graph.get('canvas_background')):
                from .cuda_shape_layers import sequential_stack
                parts = sequential_stack(graph, plan['width'], plan['height'])
                if parts:
                    info['shape_stack'] = parts
            yield replace(job, video_graph=clean,settings=replace(job.settings,fps=fps),
                          export_context=dict(job.export_context,effect_stream=info,_native_mask_mattes=mattes,
                                              **({'_roughcut_color': color} if color else {})))
    finally:
        _STREAMS.pop(token,None)


def independent_sections(plan,mattes):
    from ..timeline.layer3d import enabled
    # Concurrent 3D composers would share texture names in the same engine pool.
    return not mattes and not any(enabled(c.get('effects')) for c in plan['clips'])


def clip_spans(spans,first,last):
    return [(max(first,a),min(last,b)) for a,b in spans if max(first,a)<min(last,b)]


@contextmanager
def section_stream(part,first,last,cancelled):
    """An independent encoder input, on the original painter clock with local FFmpeg gates."""
    from .video_export import _STREAMS
    info = part.export_context['effect_stream']
    if not info.get('sliceable'):
        raise ValueError('当前效果流不支持分段')
    ctx=dict(part.export_context)
    spans=clip_spans(info['spans'],first,last)
    if not spans:
        ctx.pop('effect_stream')
        yield replace(part,export_context=ctx)
        return
    original=_STREAMS[info['token']]
    token=uuid4().hex
    # A part that continues a film of clips, and is itself painted from end to end, draws its captions on the same
    # kind of picture as the film did.
    among_clips = (bool((ctx.get('smart_gop') or {}).get('last_film'))
                   and sum(b-a for a,b in info['spans']) < ctx['_parallel_timeline'][2])
    ctx['effect_stream']=dict(info,token=token,spans=[(a-first,b-first) for a,b in spans],among_clips=among_clips)
    _STREAMS[token]=lambda stdin:original(stdin,section=(first,last),stop=cancelled,metadata=part.completion_metadata,
                                           sharing=max(1,int(ctx.get('_workers') or 1)))
    try:
        yield replace(part,export_context=ctx)
    finally:
        _STREAMS.pop(token,None)


def attach_stream(inputs, filters, timeline, job, fps, width, height):
    """BGRA carries the opaque composited picture and an independent text guard in A."""
    info = job.export_context['effect_stream']
    index = inputs.count('-i')
    inputs.extend(['-f','rawvideo','-pixel_format','bgra','-video_size',f'{width}x{height}',
                   '-framerate',str(fps),'-i','pipe:0'])
    shifts, gates = [], []
    previous = packed = 0
    for a,b in info['spans']:
        shifts.append(f'{a-previous}*gte(N,{packed})')
        gates.append(f'gte(n,{a})*lt(n,{b})')
        packed += b-a
        previous = b
    gate = '+'.join(gates)
    timing = f"settb=1/({fps}),setpts='N+{'+'.join(shifts)}',settb=AVTB"
    filters.append(f'[{index}:v]{timing}' + (',split[effectrgb][effectalpha]' if info['shield'] else '[effectrgb]'))
    from .native_frame_windows import painter_yuv
    filters.append('[effectrgb]'+painter_yuv(job)+'format=yuv444p'+(',format=yuv420p,setsar=1' if info.get('among_clips') else '')+'[opaqueeffect]')
    overlay = f"overlay=eof_action=pass:format=auto:enable='{gate}'"
    if timeline is None:
        if not info['shield']:
            return '[opaqueeffect]'
        filters.append('[effectalpha]alphaextract,format=gbrp[textguard]')
        filters.append('[opaqueeffect]split[unlettered][effecttext]')
        return '[effecttext]'
    filters.append(f'{timeline}[opaqueeffect]{overlay}[effectpicture]')
    if info['shield']:
        filters.append('[effectalpha]alphaextract,format=gbrp[guardalpha]')
        filters.append(f'color=c=black:s={width}x{height}:r={fps},format=gbrp[guardbase]')
        filters.append(f"[guardbase][guardalpha]{overlay}[textguard]")
        filters.append('[effectpicture]split[unlettered][effecttext]')
        return '[effecttext]'
    return '[effectpicture]'
