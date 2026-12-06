"""Feed only non-native effect windows into the final FFmpeg graph."""
from contextlib import contextmanager
from copy import deepcopy
from dataclasses import replace
from fractions import Fraction
import math
from pathlib import Path
from time import monotonic
from threading import Event
from uuid import uuid4

from .native_video_effects import native_mask


def has_video_effects(graph):
    if not graph:
        return False
    if any(row.get('look') for row in graph.get('clip_transitions', ()) if row.get('media')=='video'):
        from ..playback.video_effects_engine import known_seams
        if known_seams(graph['clip_transitions']):
            return True
    keys = ('object_masks','video_keyframes','fxStack','fxLayer','colorGradeV1',
            'colorAdjustmentV1','colorShadersV1','colorOfxFiltersV1')
    return any(any(effects.get(key) for key in keys)
               for track in graph.get('video_tracks', ()) for clip in track['clips']
               if (effects := clip.get('effects')))


def split_effects(graph, start, fps, count, captions):
    """Return the clean graph plus disjoint [first, last) raster windows."""
    from ..playback import color_grading_engine as color
    from .export_filtergraph import direct_video_layout
    from .adjustment_masks import fold_adjustment
    folded = fold_adjustment(graph)
    if folded is not graph and all(native_mask(row) for row in folded['video_tracks'][0]['clips'][0]['effects']['object_masks']):
        graph = folded
    clean = deepcopy(graph)
    spans = []
    shield = False
    def add(lo, hi):
        a = max(0, math.ceil((lo/1000-start)*fps))
        b = min(count, math.ceil((hi/1000-start)*fps))
        if a < b:
            spans.append((a,b))
    assets = {a['asset_id']:a for a in graph['media_pool']}
    for track in clean['video_tracks']:
        keep = []
        for clip in track['clips']:
            effects = clip.get('effects') or {}
            meta = assets[clip['asset_id']].get('video_metadata') or {}
            t0, t1 = map(Fraction, (clip['timeline_in_ms'], clip['timeline_out_ms']))
            rate = Fraction(str(clip.get('playback_rate',1)))
            def add_source(row):
                low = Fraction(str(row.get('start_ms',clip['source_in_ms'])))
                high = Fraction(str(row.get('end_ms',clip['source_out_ms'])))
                add(max(t0,t0+(low-clip['source_in_ms'])/rate),
                    min(t1,t0+(high-clip['source_in_ms'])/rate))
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
            for key in (color.GRADE,color.ADJUSTMENT,color.NATIVE,color.SHADER):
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


class WindowDecoder:
    """Seek to the preceding keyframe, then keep one current and one future PTS."""
    def __init__(self, path, cancelled, backend="cpu"):
        from ..playback.video_decode_worker import open_decoder
        self.container, self.stream, self.backend = open_decoder(path,backend)
        self.origin = Fraction(self.container.start_time or 0,1_000_000)
        self.cancelled = cancelled
        self.frames = self.current = self.future = None

    def close(self):
        self.container.close()

    def read(self, seconds, *, context):
        from ..playback.video_decode_worker import display_bgra, decode_skipping_damaged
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
            self.current, self.future = self.future, None
        picture = self.current or self.future
        if picture is None:
            raise ValueError(f"无法读取视频帧 {float(seconds):.6f}s")
        self.current = picture
        opaque = not picture.format.has_palette and not any(c.is_alpha for c in picture.format.components)
        return display_bgra(picture,float(self.stream.sample_aspect_ratio or 1),
                            (16*picture.width,16*picture.height),copy=False), dict(context, source_opaque=opaque,
                                exclusive_bgra=picture.format.name != 'bgra')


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
    clean, spans, shield = split_effects(graph,Fraction(str(start)),Fraction(str(fps)),count,bool(job.ass_path or advanced))
    from .native_mask_mattes import prepared_mattes
    if not spans:
        with prepared_mattes(clean,Fraction(str(start)),Fraction(str(fps)),count,cancelled) as mattes:
            yield replace(job,video_graph=clean,export_context=dict(job.export_context,_native_mask_mattes=mattes))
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
    plan = _composition_plan(Path(ffmpeg),replace(job,video_graph=resolved),indexes={})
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
    total = sum(b-a for a,b in spans)
    def feed(stdin):
        from contextlib import closing
        import numpy as np
        next_update = 0.
        with closing(ordered_frames(plan,graph,shield,cancelled,spans)) as frames:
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
                if progress and (now >= next_update or done == total):
                    progress(export_progress(STAGE_COMPOSE_VIDEO, percent=100*done/total,
                        frame=str(done),message=f'合成蒙版、关键帧与画面效果 {done}/{total} 帧'))
                    next_update = now+.15
    _STREAMS[token] = feed
    try:
        note_export('effect_windows',dict(frames=total,windows=spans,output_frames=count,shield=shield))
        with prepared_mattes(clean,Fraction(str(start)),Fraction(str(fps)),count,cancelled) as mattes:
            yield replace(job, video_graph=clean,settings=replace(job.settings,fps=fps),
                          export_context=dict(job.export_context,effect_stream=info,_native_mask_mattes=mattes))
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
    filters.append('[effectrgb]'+painter_yuv(job)+'format=yuv444p[opaqueeffect]')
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
