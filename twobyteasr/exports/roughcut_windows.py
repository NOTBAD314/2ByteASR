"""Plan disjoint CFR windows on one opaque track. Coordinates are relative to export In."""
from bisect import bisect_left
from contextlib import contextmanager
from dataclasses import replace
from fractions import Fraction
from math import ceil, floor
from pathlib import Path
from uuid import uuid4

from .cut_frames import GUARD, HALF, clip_frames, frame_count, frame_index, in_slices, source_offset
from .export_preview import PREVIEW_SCALE
from .native_frame_windows import candidate, prepare


def plan(job, graph, ffmpeg):
    from ..timeline.studio_transitions import transition_windows
    tracks = graph['video_tracks']
    width = job.settings.width or graph['width']
    height = job.settings.height or graph['height']
    if len(tracks) != 1 or width * graph['height'] != height * graph['width']:
        return None
    track = tracks[0]
    clips = sorted(in_slices(track['clips']), key=lambda c: c['timeline_in_ms'])
    if len(clips) < 2 or any(a['timeline_out_ms'] > b['timeline_in_ms'] for a,b in zip(clips, clips[1:])):
        return None
    start = Fraction(str(job.start_seconds or 0))
    rate = Fraction(str(job.settings.fps or graph['fps'])).limit_denominator(100100)
    count = frame_count(job.duration_seconds, rate)

    def edge(ms):
        return min(count, max(0, frame_index(Fraction(str(ms)), start, rate)))

    bounds = {0, count}
    raster = []
    entries = []
    signatures = set()
    identities = {}
    assets = {asset['asset_id']: asset for asset in graph['media_pool']}
    previous_edge = 0
    for clip in clips:
        # 2026-12-06 first-frame black: a sub-frame gap before a clip (at the
        # head, frame 0) is filled by the clip instead of a black window.
        # Its first frame is its first source frame, never a cut frame.
        a,b = clip_frames(clip, start, rate, count, previous_edge)
        if b > a:
            previous_edge = b
        effects = dict(clip.get('effects') or {})
        graded = bool(effects.pop('colorGradeV1', None) or effects.get('colorAdjustmentV1'))
        effects.pop('colorAdjustmentV1', None)
        graded |= bool(effects.pop('looksV1', None))
        asset = assets.get(clip['asset_id'])
        if asset is None:
            return None
        single = dict(graph, media_pool=[asset], video_tracks=[dict(track, clips=[dict(clip,effects=effects)])], clip_transitions=[])
        duration = clip['timeline_out_ms']-clip['timeline_in_ms']
        if duration <= 0 or clip['source_out_ms']-clip['source_in_ms'] != duration:
            return None
        probe = replace(job, start_seconds=Fraction(clip['timeline_in_ms'],1000),
                        duration_seconds=Fraction(duration,1000),
                        export_context=dict(job.export_context,_roughcut_probe=True))
        spec = candidate(probe, single, ffmpeg)
        if graded and spec and not job.ass_path and clip.get('effects', {}).get('colorGradeV1'):
            original = dict(single, video_tracks=[dict(track, clips=[clip])])
            native_grade = candidate(probe, original, ffmpeg)
            if native_grade and native_grade.get('static_grade'):
                single, spec, graded = original, native_grade, False
        if not spec or not spec['regular']:
            return None
        offset, ahead = source_offset(clip, asset, start, a, rate)
        spec = dict(spec, offset=offset, ahead=ahead)
        full = b
        if b > a:
            # A rounded last cut can lie one frame behind the file's last picture, which then stays for that frame.
            opens = floor((start+a/rate+offset+ahead-spec['video_delay'])*rate)
            b = max(a, min(b, a+spec['pictures']-opens))
        identities[spec['path']] = spec['identity']
        signatures.add((spec['color_signature'], spec['chroma_location']))
        if b < full:
            bounds.update((b,full))
            if graded:
                raster.append((b,full))
            else:
                entries.append((b,full,single,dict(spec,sample_floor=True,offset=offset-Fraction(full-b)/rate)))
        if a == b:
            continue
        if graded:
            raster.append((a,b))
        bounds.update((a,b))
        if spec.get('shader_gpu'):
            from .gpu_effect_shader import clean_runs
            origin = start+a/rate+spec['offset']
            for first,last,active in clean_runs(spec,origin,rate,b-a):
                bounds.update((a+first,a+last))
                entries.append((a+first,a+last,single,dict(spec,sample_floor=True)))
            continue
        if spec['mask']:
            for key in ('start_ms','end_ms'):
                at = Fraction(str(spec['mask'][key]))/1000 - HALF - spec['offset']
                bounds.add(max(a,min(b,ceil((at-start)*rate))))
        entries.append((a,b,single,dict(spec, sample_floor=True)))
    if len(signatures) != 1 or not entries:
        return None
    entries.sort(key=lambda entry: entry[0])
    color, _ = signatures.pop()
    # The CPU painter returns display-referred RGB. Its inverse matrix is
    # defined here for standard-definition and BT.709 SDR deliveries.
    if color[1] not in (1,2,5,6) or color[3] not in (1,2,5,6,13):
        return None
    seams = transition_windows(graph,'video')
    for clip in clips:
        window = seams.get((track['id'],clip['id']), {})
        for env in window.get('envelopes', ()):
            a,b = edge(env['start_ms']),edge(env['end_ms'])
            bounds.update((a,b))
            raster.append((a,b))
    boundaries = sorted(bounds)
    windows = {}
    clip_index = 0
    for a,b in zip(boundaries,boundaries[1:]):
        while clip_index < len(entries) and entries[clip_index][1] <= a:
            clip_index += 1
        entry = entries[clip_index] if clip_index < len(entries) and entries[clip_index][0] <= a else None
        if any(lo <= a < hi for lo,hi in raster):
            windows[a,b] = ('raster',None,None)
        elif entry:
            windows[a,b] = ('native',entry[2],entry[3])
        else:
            windows[a,b] = ('gap',None,None)
    gpu_color = any(local and local.get('shader_gpu') for _,_,local in windows.values())
    if gpu_color:
        color=(1,5 if color[1]==2 else color[1],color[2],color[3])
    return dict(windows=windows, graph=graph, identities=identities, color=color, gpu_color=gpu_color, width=spec['width'], height=spec['height'],
                geometry=False, device_key=spec['device_key'], fps=job.settings.fps or graph['fps'])


def prepare_timeline(job, graph, spec, folder):
    # Fold a single contained foreground mask into global project-time ASS.
    # The event crop is safe outside that clip only when its interval is contained.
    from .foreground_ass import guarded_ass
    windows = spec['windows']
    def guard_key(graph, local):
        if not local or not local.get('mask') or local.get('geometry') or local.get('video_delay'):
            return None
        if len(local.get('masks', ()))>1 or local.get('decode_path',local['path'])!=local['path']:
            return None
        clip=graph['video_tracks'][0]['clips'][0]
        return graph['video_tracks'][0]['id'],clip['id'],local['path']

    unique = {key:(g,s) for _,g,s in windows.values() if (key:=guard_key(g,s)) is not None}
    if job.ass_path and len(unique)==1:
        owner,(g,masked) = next(iter(unique.items()))
        clip = g['video_tracks'][0]['clips'][0]
        mask = masked['mask']
        if clip['source_in_ms'] <= mask['start_ms'] < mask['end_ms'] <= clip['source_out_ms'] and all(
                kind == 'native' for kind,_,_ in windows.values()):
            protected = guarded_ass(job.ass_path,folder,masked)
            if protected:
                job = replace(job,ass_path=protected)
                unmasked = dict(masked,mask=None,masks=[],shader_gpu=False)
                windows = {bounds:(kind,clip_graph,unmasked if guard_key(clip_graph,local)==owner else local)
                           for bounds,(kind,clip_graph,local) in windows.items()}
                if not any(local and local.get('shader_gpu') for _,_,local in windows.values()):
                    spec=dict(spec,gpu_color=False,color=masked.get('color_signature',spec['color']))
    origin = Fraction(str(job.start_seconds or 0))
    rate = Fraction(str(spec['fps'])).limit_denominator(100100)
    merged = {}
    prev = None
    for (a,b),entry in windows.items():
        kind,clip_graph,local = entry
        mask = local and local['mask']
        if mask and not local.get('shader_gpu') and mask['use']!='cutout':
            first_sample = (origin+local['offset']+HALF+a/rate)*1000
            last_sample = first_sample + (b-1-a)/rate*1000
            if last_sample < mask['start_ms'] or first_sample >= mask['end_ms']:
                local = dict(local,mask=None)
                entry = kind,clip_graph,local
        # Adjacent pieces of a single take may have identical effects, but
        # merging across a verified IDR would discard the decoder entry point.
        if (prev and local is not None and prev[2] is local and not local['mask']
                and a not in spec.get('cut_idr_boundaries', ())):
            merged.pop((first,a))
        else:
            first = a
        merged[first,b] = entry
        prev = entry
    if job.ass_path:
        from .foreground_ass import dialogue_intervals
        spans = dialogue_intervals(job.ass_path)
        if spans is not None:
            start = Fraction(str(job.start_seconds or 0))
            rate = Fraction(str(spec['fps'])).limit_denominator(100100)
            # Keep absolute ASS times. Map event Out with the same half-open
            # convention as clip Out; skip libass only for provably empty parts.
            starts = []
            ends = []
            for event_in,event_out in sorted(spans):
                # Keep one millisecond of margin for libass's integer clock.
                left = ceil((Fraction(event_in*10-1,1000)-start)*rate)
                right = ceil((Fraction(event_out*10+1,1000)-start)*rate)
                starts.append(left)
                ends.append(max(right,ends[-1]) if ends else right)
            for bounds,(kind,graph_for_clip,local) in list(merged.items()):
                if local is not None:
                    index = bisect_left(starts,bounds[1])-1
                    captions = index >= 0 and ends[index] > bounds[0]
                    merged[bounds] = kind,graph_for_clip,dict(local,captions=captions)
    spec = dict(spec,windows=merged)
    graph = dict(graph, clip_transitions=[], video_tracks=[
        dict(t, clips=[dict(c, effects={}, transform={}) for c in t['clips']])
        for t in graph['video_tracks']])
    return replace(job,video_graph=graph,settings=replace(job.settings,fps=spec['fps']),
                   export_context=dict(job.export_context,effects_prepared=True,native_windows=spec))


MAX_BATCH_INPUTS = 12


def encoding_batches(windows, workers, *, inline_raster=False):
    """Subdivide compatible runs by frame work and decoder budget."""
    runs = []
    for (first,last),entry in windows.items():
        kind,_,local = entry
        if inline_raster and kind=='raster':
            if not runs or runs[-1][0]!='batch':
                runs.append(('batch',[]))
            spans=runs[-1][1]
            if spans and spans[-1][2]=='raster':
                first=spans.pop()[0]
            spans.append((first,last,'raster'))
        elif kind == 'gap' or (kind=='native' and not local['geometry'] and not local['mask'] and not local.get('shader_gpu')):
            if not runs or runs[-1][0]!='batch':
                runs.append(('batch',[]))
            runs[-1][1].append((first,last,local))
        elif kind=='raster' and runs and runs[-1][0]=='raster':
            runs[-1][1][-1]=(runs[-1][1][-1][0],last,entry)
        else:
            runs.append((kind,[(first,last,entry)]))

    # Allocate the worker budget across the whole timeline. Restarting the
    # division after every raster seam creates unnecessary short processes.
    sizes = {i:spans[-1][1]-spans[0][0] for i,(kind,spans) in enumerate(runs) if kind=='batch'}
    slots = {i:ceil(len(runs[i][1])/MAX_BATCH_INPUTS) for i in sizes}
    while slots and sum(slots.values())<workers:
        index = max(slots,key=lambda i:Fraction(sizes[i],slots[i]))
        if sizes[index]<=slots[index]:
            break
        slots[index]+=1

    result = {}
    for i,(kind,spans) in enumerate(runs):
        if kind!='batch':
            first,last,entry=spans[0]
            result[first,last]=entry
            continue
        target=ceil(sizes[i]/slots[i])
        pending=[]
        for first,last,local in spans:
            if local=='raster' and any(piece[2]=='raster' for piece in pending):
                result[pending[0][0],pending[-1][1]]=('batch',tuple(pending),None)
                pending.clear()
            while first<last:
                end=min(last,(pending[0][0] if pending else first)+target)
                pending.append((first,end,local))
                first=end
                if len(pending)==MAX_BATCH_INPUTS or end-pending[0][0]==target:
                    result[pending[0][0],end]=('batch',tuple(pending),None)
                    pending.clear()
        if pending:
            result[pending[0][0],pending[-1][1]]=('batch',tuple(pending),None)
    return result


def source_playlist(batch, part, folder):
    """A single decoder suffices for exact keyframe cuts of one closed, non-reordered stream."""
    import av
    rate = Fraction(str(part.settings.fps)).limit_denominator(100100)
    start = Fraction(part.export_context['_native_start'])
    if any(local=='raster' for _,_,local in batch):
        return None
    paths = {local.get('decode_path',local['path']) if local else None for _,_,local in batch}
    if len(paths) != 1 or None in paths:
        return None
    path = Path(paths.pop()).resolve()
    if any(ch in str(path) for ch in "'\n\r"):
        return None
    spans = []
    for a,b,local in batch:
        first = start + (a-batch[0][0])/rate + local['offset']
        last = first + (b-a)/rate
        if any((t*rate).denominator!=1 or (t*1000000).denominator!=1 for t in (first,last)):
            return None
        spans.append((first,last))
    with av.open(str(path), timeout=4) as mux:
        video = mux.streams.video[0]
        if video.codec_context.has_b_frames:
            return None
        entries = video.index_entries
        for first,_ in spans:
            timestamp = first/video.time_base
            index = bisect_left(entries,timestamp,key=lambda e:e.timestamp)
            if index==len(entries) or entries[index].timestamp!=timestamp or not entries[index].is_keyframe:
                return None
    playlist = Path(folder)/'cuts.ffconcat'
    lines = ['ffconcat version 1.0']
    for first,last in spans:
        lines.extend([f"file '{path.as_posix()}'", f'inpoint {float(first):.6f}',f'outpoint {float(last):.6f}',
                      f'duration {float(last-first):.6f}', 'option analyzeduration 1',
                      'option probesize 32768', 'option fpsprobesize 0'])
    playlist.write_text('\n'.join(lines)+'\n',encoding='utf8')
    return str(playlist)


def compile_batch(job, batch, burn):
    from .native_frame_windows import _caption_clock, encoder_colour
    fps = Fraction(str(job.settings.fps)).limit_denominator(100100)
    start = Fraction(job.export_context['_native_start'])
    width,height = job.settings.width or job.direct_video_graph['width'],job.settings.height or job.direct_video_graph['height']
    args = ['-init_hw_device','cuda=cutgpu:0,primary_ctx=1','-filter_hw_device','cutgpu']
    chains, labels = [], []
    color = job.export_context.get('_roughcut_color')
    colour = encoder_colour(job)
    tag = (f',setparams=range=tv:colorspace={color[1]}' if job.export_context.get('_gpu_color_tag') else ','+colour if colour else '')
    index = 0
    native = job.export_context['native_windows']
    playlist = native.get('playlist')
    layers = native.get('caption_layers')
    if playlist:
        args += ['-hwaccel_device','cutgpu','-hwaccel','cuda','-hwaccel_output_format','cuda','-threads','1',
                 '-copyts','-f','concat','-auto_convert','0','-safe','0','-segment_time_metadata','1','-i',playlist]
        chain = '[0:v:0]select=concatdec_select'
        if burn != 'null' or job.preview_url:
            chain += ',hwdownload,format=nv12'
    for a,b,clip in (() if playlist else batch):
        count = b-a
        if clip=='raster':
            from .native_frame_windows import painter_yuv
            args += ['-f','rawvideo','-pix_fmt','bgra','-s',f'{width}x{height}','-framerate',str(fps),'-i','pipe:0']
            stream=f'[{index}:v:0]{painter_yuv(job)}format=yuv444p,format=yuv420p,format=nv12,hwupload,'
            index+=1
        elif clip is None:
            stream = f'color=c=black:s={width}x{height}:r={fps},format=nv12,hwupload,'
        else:
            clock = start + (a-batch[0][0])/fps + clip['offset']
            seek = floor((clock + clip.get('ahead', GUARD))*fps)/fps
            args += ['-hwaccel_device','cutgpu','-hwaccel','cuda','-hwaccel_output_format','cuda',
                     '-threads','1','-analyzeduration','1','-probesize','32768','-fpsprobesize','0',
                     '-ss',f'{float(seek):.9f}','-t',f'{float((count+2)/fps):.9f}','-i',clip.get('decode_path',clip['path'])]
            stream = f'[{index}:v:0]'
            index += 1
        label = f'[cut{len(labels)}]'
        # The decoders share a device, but each owns a different frame pool.
        # Download on the input pad when a software filter needs the pixels.
        download = ',hwdownload,format=nv12' if not layers and (burn != 'null' or job.preview_url) else ''
        chains.append(f'{stream}trim=end_frame={count},setpts=PTS-STARTPTS{download}{label}')
        labels.append(label)
    if playlist and not job.preview_url:
        # A single decoder feeds the encoder. An ordinary -vf graph avoids
        # a complex scheduler and needs no graph-level stream mapping.
        filters = chain.removeprefix('[0:v:0]') + ',' + _caption_clock(start,fps)
        if burn != 'null':
            filters += f',{burn},format=nv12'
        return args+['-filter_threads','2','-map','0:v:0','-an','-vf',filters+tag+',setpts=PTS-STARTPTS',
                     '-frames:v',str(job.export_context['_native_count'])]
    if not playlist:
        chain = ''.join(labels)+f'concat=n={len(labels)}:v=1:a=0'
    if layers:
        # Concatenate only hardware surfaces. The sparse, local-time bitmap
        # stream is the sole upload; framesync holds each image to its next PTS.
        from .gpu_caption_layers import chain as layer_chain
        from .native_frame_windows import _frame_clock
        chains.append(chain + '[cutmain]')
        args += ['-i', native['layer_path']]
        extra, chain = layer_chain(index, layers, job.export_context['_native_count'],
                                   color, _frame_clock(Fraction(0), fps),
                                   primary='[cutmain]', overlay=f'[{index}:v:0]')
        chains.extend(extra)
    elif burn != 'null':
        chain += f',{_caption_clock(start,fps)},{burn},format=nv12'
    chain += tag+f',settb=1/({fps}),setpts=N'
    if job.preview_url:
        chains.append(chain+'[joined]')
        chains.append('[joined]split[encoded][monitor]')
        download = f'hwdownload,format=yuv420p,crop={width}:{height}:0:0,' if layers else ''
        chains.append('[monitor]fps=2:round=up:start_time=0:eof_action=pass,'+download+PREVIEW_SCALE+'[exportpreview]')
    else:
        chains.append(chain+'[encoded]')
    return args+['-filter_complex_threads','2','-filter_complex',';'.join(chains),
                 '-map','[encoded]','-an','-frames:v',str(job.export_context['_native_count'])]


@contextmanager
def prepared_part(part, window, original, folder, ffmpeg, cancelled):
    from .native_frame_windows import NativeRouteUnavailable
    batch_job = part
    kind, graph, spec = window
    context = dict(part.export_context)
    timeline = context.pop('native_windows')
    context['_roughcut_color'] = timeline['color']
    context['_roughcut_part'] = True
    context['_gpu_color_tag'] = timeline.get('gpu_color',False)
    blank = dict(part.direct_video_graph, video_tracks=[], audio_mix=[],clip_transitions=[])
    part = replace(part, export_context=context, direct_video_graph=blank)
    if kind == 'batch':
        paths = {Path(a['canonical_source']).resolve() for a in blank['media_pool']}
        if any(Path(local['path']).resolve() not in paths for _,_,local in graph if isinstance(local,dict)):
            raise NativeRouteUnavailable('resolved batch source changed')
        captions = bool(part.ass_path and any(local is None or local.get('captions',True) for _,_,local in graph))
        layers = timeline.get('caption_layers') if timeline.get('cut_parallel') else None
        context['native_windows'] = dict(batch=graph, playlist=None if layers else source_playlist(graph,part,folder),
                                         geometry=False, caption_hwdecode=bool(not layers and (captions or part.preview_url)))
        if layers:
            from .gpu_caption_layers import segment_stream
            first = context['_static_first']
            layer_path = segment_stream(layers, first, context['_native_count'], folder)
            context['native_windows'].update(caption_layers=layers, layer_path=layer_path,
                                             width=timeline['width'], height=timeline['height'])
        batch_part=replace(part,ass_path=part.ass_path if captions else '')
        raster=next(((a,b) for a,b,local in graph if local=='raster'),None)
        if raster is None:
            yield batch_part
        else:
            a,b=raster
            rate=Fraction(str(part.settings.fps)).limit_denominator(100100)
            start=Fraction(context['_native_start'])+(a-graph[0][0])/rate
            raster_job=replace(batch_job,start_seconds=float(start),duration_seconds=float((b-a)/rate),
                               export_context=dict(batch_job.export_context,_native_start=str(start),_native_count=b-a))
            with prepared_part(raster_job,('raster',None,None),original,folder,ffmpeg,cancelled) as painted:
                context['effect_stream']=painted.export_context['effect_stream']
                yield batch_part
    elif kind == 'native':
        # Each encoder owns its ASS/matte files and its private graph.
        graph = dict(graph, video_tracks=[dict(graph['video_tracks'][0],
                     clips=[dict(graph['video_tracks'][0]['clips'][0])])])
        resolved = next(a for a in part.direct_video_graph['media_pool']
                        if a['asset_id']==graph['video_tracks'][0]['clips'][0]['asset_id'])
        if Path(resolved['canonical_source']).resolve() != Path(spec['path']).resolve():
            raise NativeRouteUnavailable('resolved source differs from probed input')
        if not spec.get('captions',True):
            part = replace(part,ass_path='')
        local = prepare(part, graph, spec, folder, cancelled)
        graph.update(media_time_contract=part.direct_video_graph.get('media_time_contract'),audio_mix=[])
        yield replace(local, video_graph=None,direct_video_graph=graph)
        if spec.get('shader_gpu'):
            from .gpu_shader_cache import retain_programs
            retain_programs(ffmpeg,folder)
    elif kind == 'gap':
        yield part
    else:
        from .video_export import _composition_plan, _STREAMS
        from .effect_frames import keyed_frames
        resolved = dict(original, media_pool=blank['media_pool'])
        composition = _composition_plan(Path(ffmpeg),replace(part, video_graph=resolved),indexes={})
        composition.update(start=Fraction(context['_native_start']),
                           fps=Fraction(str(part.settings.fps)).limit_denominator(100100))
        count = context['_native_count']
        shield = bool(part.ass_path and any(m.get('use') == 'foreground' or m.get('above_text')
                      for t in original['video_tracks'] for c in t['clips']
                      for m in (c.get('effects') or {}).get('object_masks', ())))
        sharing = max(1, int(context.get('_workers') or 1))
        def feed(stdin):
            import numpy as np
            fallback_count = puppet_count = 0
            def missed():
                nonlocal fallback_count
                fallback_count += 1
            def puppet_missed():
                nonlocal puppet_count
                puppet_count += 1
            for picture,guard in keyed_frames(dict(composition, picture_fallback=missed, puppet_fallback=puppet_missed, crew=sharing),
                                              resolved,shield,cancelled,range(count)):
                if guard is not None:
                    shape = composition['height'], composition['width'], 4
                    np.frombuffer(picture.bits(),np.uint8).reshape(shape)[:,:,3] = np.frombuffer(
                        guard.constBits(),np.uint8).reshape(shape)[:,:,3]
                stdin.write(picture.constBits())
            part.completion_metadata["picture_fallback_frames"] = fallback_count
            part.completion_metadata["puppet_fallback_frames"] = puppet_count
        token = uuid4().hex
        _STREAMS[token] = feed
        try:
            info = dict(token=token, spans=[(0,count)],width=composition['width'],
                        height=composition['height'],fps=part.settings.fps,shield=shield)
            context['effect_stream'] = info
            if not shield and not part.preview_url:
                context['native_windows'] = dict(raster_pipe=True,geometry=False)
            yield part
        finally:
            _STREAMS.pop(token,None)
