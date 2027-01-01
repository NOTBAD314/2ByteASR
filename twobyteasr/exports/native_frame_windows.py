"""Compile equal-size opaque video into bounded native effect windows."""
from dataclasses import replace
from fractions import Fraction
from functools import lru_cache
from pathlib import Path
import math
import time
import os
import tempfile

from .cut_frames import GUARD, HALF, frame_count, source_offset
from .export_preview import PREVIEW_SCALE
from .ffmpeg_paths import filter_path
from .export_filtergraph import _DEFAULTS, _transform


@lru_cache(maxsize=32)
def _stream_shape(path, size, mtime, *, infer_matrix=True, recording=False, revision=None):
    """A revision in the cache key also separates same-size, same-mtime replacements."""
    import av
    with av.open(path,timeout=4) as mux:
        video = mux.streams.video[0]
        if (video.codec_context.name not in {'h264','hevc'}
                or (not recording and (video.start_time != 0 or mux.start_time != 0))
                or not video.duration or not video.frames or not video.time_base
                or (video.sample_aspect_ratio or 1) != 1):
            return None
        frame = next(mux.decode(video))
        if (frame.pts is None or (not recording and frame.pts != 0) or frame.format.name != 'yuv420p' or frame.color_range not in (0,1)
                or any(side.type.name == 'DISPLAYMATRIX' for side in frame.side_data)):
            return None
        from .mp4_frame_clock import sample_grid
        rate = video.average_rate
        grid = sample_grid(path,size,rate,video.frames,recording=recording)
        regular = bool(grid is not None and (recording or video.duration*video.time_base*rate==video.frames))
        if recording and regular:
            from .static_caption_clock import Presentation
            grid = Presentation(*grid, frame.pts*frame.time_base, Fraction(mux.start_time or 0, 1_000_000))
        from ..playback.video_decode_worker import sdr_matrix
        matrix = sdr_matrix(frame.colorspace, frame.height) if infer_matrix else frame.colorspace
        signature = (frame.color_range, matrix, video.codec_context.color_primaries, video.codec_context.color_trc)
        shape = frame.width, frame.height, video.duration*video.time_base, frame.color_range, rate, regular, signature
        return (*shape, grid) if recording else shape


OPENCL_DEVICE = 'opencl=geom:,platform_vendor=NVIDIA'
_unavailable = {}


def remember_device_failure(spec, error):
    if 'windows' in spec:
        return  # The worker records the failing device for its own window.
    message = str(error).lower()
    if any(text in message for text in ('no matching devices','no such filter','device creation failed',
                'failed to get number of','invalid device','no device available','cannot load nvcuda',
                'failed to initialise opencl','failed to initialize opencl','cuimportexternalmemory',
                'vulkan is not supported','more than one matching device','could not derive cuda device')):
        _unavailable[spec['device_key']] = time.monotonic()+60


def _chroma_location(ffmpeg,path,identity):
    import subprocess
    try:
        return _read_chroma_location(ffmpeg,path,identity)
    except (OSError,subprocess.SubprocessError,UnicodeError):
        return None         # not remembered: a probe that was too slow once may answer for the next film


@lru_cache(maxsize=32)
def _read_chroma_location(ffmpeg,path,identity):
    from ..system.processes import run_hidden_subprocess
    probe = Path(ffmpeg).with_name('ffprobe.exe' if os.name=='nt' else 'ffprobe')
    result = run_hidden_subprocess([str(probe),'-v','error','-select_streams','v:0',
        '-show_entries','stream=chroma_location','-of','default=nw=1:nk=1',path],
        purpose='native source chroma siting',capture_output=True,check=True,timeout=3)
    return result.stdout.decode().strip()


def legacy_device_spec(spec):
    """On a driver without Vulkan Video, retain previously verified native routes."""
    from .export_filtergraph import legacy_curves
    masks=spec['masks']
    if (spec.get('static_grade') or spec.get('underlay') or spec.get('video_delay') or spec.get('decode_path')!=spec['path']
            or len(masks)>1 or (masks and spec['geometry']) or
            (spec['geometry'] and (spec['curves'].get('rotation') or spec['transform']['rotation'] or
             spec['effects'].get('video_keyframe_modifiers') or not legacy_curves(spec['effects']) or
             any(len(points)>64 for points in spec['curves'].values())))):
        return None
    binary,mtime,_=spec['device_key']
    key=binary,mtime,OPENCL_DEVICE if spec['geometry'] else 'cuda'
    if time.monotonic()<_unavailable.get(key,0):
        return None
    return dict(spec,shader_gpu=False,device_key=key)


def candidate(job, graph, ffmpeg, *, static_clock=None):
    fps = job.settings.fps or graph.get('fps')
    if (job.export_context.get('native_windows_disabled') or job.export_context.get('effects_prepared')
            or job.export_context.get('decode_backend') == 'software' or job.settings.pixel_format != 'yuv420p'
            or job.settings.container not in {'mp4','mov'} or not job.settings.encoder.endswith('_nvenc') or not job.duration_seconds or not fps
            or graph.get('audio_mix') is None):
        return None
    from ..playback.canvas_background import normalized, shows
    if shows(normalized(graph.get('canvas_background'))) or graph.get('chapter_bar'):
        return None                     # 画布背景 and 章节进度条 are painted by the raster compositor only
    from .adjustment_masks import fold_adjustment
    graph = fold_adjustment(graph)
    clips = [c for t in graph.get('video_tracks',()) for c in t['clips']]
    if len(clips) > 1:
        tracks = sorted(graph['video_tracks'],key=lambda track:(track.get('z_index',0),track['id']))
        if len(tracks)==2 and all(len(track['clips'])==1 for track in tracks) and not graph.get('clip_transitions'):
            base, top = (track['clips'][0] for track in tracks)
            base_fx = base.get('effects') or {}
            same_clock = all(base.get(key)==top.get(key) for key in
                             ('asset_id','source_in_ms','source_out_ms','timeline_in_ms','timeline_out_ms'))
            plain = (_transform(base)==_DEFAULTS and float(base.get('playback_rate',1))==1 and
                     not (base_fx.keys()-{'blendMode','chromaKey','redactions','object_masks'}) and
                     base_fx.get('blendMode','normal')=='normal' and not (base_fx.get('chromaKey') or {}).get('enabled') and
                     not base_fx.get('redactions') and not any(m.get('use')!='none' for m in base_fx.get('object_masks',())))
            if plain and same_clock and any(m.get('use')=='cutout' for m in (top.get('effects') or {}).get('object_masks',())):
                spec = candidate(job,dict(graph,video_tracks=[tracks[1]]),ffmpeg)
                if spec and spec.get('shader_gpu'):
                    return dict(spec,underlay=True)
        from .roughcut_windows import plan
        return plan(job, graph, ffmpeg)
    if len(clips) != 1 or graph.get('clip_transitions'):
        return None
    clip = clips[0]
    effects = clip.get('effects') or {}
    masks = effects.get('object_masks', ())
    curves = effects.get('video_keyframes', {})
    grade = effects.get('colorGradeV1')
    if grade:
        from ..playback.color_grading_engine import grade_spec
        grade = grade_spec(grade)
        if grade.get('keyframes') or masks or job.ass_path or curves or _transform(clip) != _DEFAULTS:
            return None
    if (float(clip.get('playback_rate',1)) != 1 or effects.keys() - {'colorGradeV1','object_masks','video_keyframes','video_keyframe_modifiers','blendMode','chromaKey','redactions'}
            or effects.get('blendMode','normal') != 'normal' or (effects.get('chromaKey') or {}).get('enabled')
            or effects.get('redactions') or curves.keys()-set(_DEFAULTS)):
        return None
    transform = _transform(clip)
    from ..timeline.keyframe_modifiers import moves_without_keys
    geometry = bool(curves or transform != _DEFAULTS or moves_without_keys(effects))
    if transform['fit_mode'] not in {'contain','cover','stretch'}:
        return None
    masks = [dict(row,start_ms=row.get('start_ms',0),end_ms=row.get('end_ms',2**31-1))
             for row in masks if row.get('use') != 'none']
    binary = Path(ffmpeg).resolve()
    binary_stat = binary.stat()
    for row in masks:
        keys = row.get('keys') or []
        if not keys or (row['use'] not in {'mosaic','blur','cover','replace','grade','foreground','cutout'}
                        and not (row['use'] == 'adjust' and row.get('_grade_table'))):
            return None
    asset = next((a for a in graph['media_pool'] if a['asset_id']==clip['asset_id']),None)
    if not asset:
        return None
    path = Path(asset['canonical_source'])
    if os.name=='nt':
        import ctypes
        if not path.anchor or ctypes.windll.kernel32.GetDriveTypeW(path.anchor)!=3:
            return None
    index = job.export_context.get('_gpu_input_indexes', {}).get(str(path.resolve()))
    shader_gpu = bool(grade or geometry or masks or index)
    device_key = (str(binary),binary_stat.st_mtime_ns,'vulkan-cuda' if shader_gpu else 'cuda')
    unavailable = time.monotonic() < _unavailable.get(device_key,0)
    if unavailable and not shader_gpu:
        return None
    vulkan = 0
    if shader_gpu and not unavailable and not job.export_context.get('_legacy_gpu_effects'):
        from .gpu_vulkan_device import vulkan_index, missing_reason
        vulkan = vulkan_index(binary)
        if vulkan is None:
            # No Vulkan device belongs to the NVIDIA card: the shader route cannot start here.
            unavailable = True
            job.export_context['gpu_effects_notice'] = missing_reason(binary)
    decode_path = Path(index['path']) if index else path
    if decode_path.suffix.lower() not in {'.mov','.mp4'}:
        return None
    start = Fraction(str(job.start_seconds or 0))
    end = start + Fraction(str(job.duration_seconds))
    if start*1000 < clip['timeline_in_ms'] or end*1000 > clip['timeline_out_ms']:
        return None
    width = job.settings.width or graph['width']
    height = job.settings.height or graph['height']
    try:
        stat = path.stat()
        if index and index['identity'] != (stat.st_size,stat.st_mtime_ns):
            return None
        indexed_stat = decode_path.stat()
        shape = _stream_shape(str(decode_path), indexed_stat.st_size, indexed_stat.st_mtime_ns,
                              **({'recording': True, 'infer_matrix': False} if static_clock else {}))
    except (ImportError, OSError, ValueError, StopIteration, IndexError):
        return None
    rate = Fraction(str(fps)).limit_denominator(100100)
    offset, ahead = source_offset(clip, asset, start, 0, rate)
    if static_clock is not None:
        static_clock(shape, start + offset, end - start)
    elif not shape or shape[:2] != (width,height) or start+offset < 0 or shape[4] != rate:
        return None
    else:
        delay = index['delay'] if index else 0
        if not shape[5]:
            beyond = end+offset > shape[2]+delay
        else:
            # A rounded last cut may ask for one picture more than the file has. A rough cut shows the last one again.
            wanted = math.floor((start+offset+ahead-delay)*rate) + frame_count(end-start, rate)
            beyond = wanted > shape[2]*rate + bool(job.export_context.get('_roughcut_probe'))
        if beyond:
            return None
    if shader_gpu and (shape[6][1] not in (1,2,5,6) or shape[6][3] not in (1,2,5,6,13)):
        return None
    location = _chroma_location(str(binary),str(decode_path),(indexed_stat.st_size,indexed_stat.st_mtime_ns)) if shader_gpu or job.export_context.get('_roughcut_probe') else 'left'
    if location not in {'left','center'}:
        return None
    spec = dict(vulkan_index=vulkan or 0, static_grade=grade, chroma_location=location, color_signature=shape[6], path=str(path), fps=fps, left_chroma=location=='left', regular=shape[5], device_key=device_key, offset=offset, ahead=ahead, pictures=int(shape[2]*shape[4]), width=width, height=height, mask=masks[0] if masks else None,
                curves=curves, transform=transform, geometry=geometry, shader_gpu=shader_gpu, masks=masks,
                effects={key: effects[key] for key in ('video_keyframes','video_keyframe_modifiers') if key in effects},
                decode_path=str(decode_path), video_delay=index['delay'] if index else 0, source_range=shape[3], identity=(stat.st_size,stat.st_mtime_ns))
    if shader_gpu and (not shape[5] or unavailable or job.export_context.get('_legacy_gpu_effects')):
        return legacy_device_spec(spec)
    return spec


@lru_cache(maxsize=128)
def has_sample(path, identity, timestamp):
    """An average rate alone cannot prove a cut is on a source presentation sample."""
    import av
    with av.open(path,timeout=4) as mux:
        stream = mux.streams.video[0]
        trial_pts = timestamp/stream.time_base
        if trial_pts.denominator != 1:
            return False
        mux.seek(int(trial_pts),stream=stream,backward=True)
        for index, packet in enumerate(mux.demux(stream)):
            if packet.pts == trial_pts:
                return True
            if index >= 512 or (packet.dts is not None and packet.dts > trial_pts):
                break
    return False


def verified_source(spec, path):
    if spec and 'windows' in spec:
        return any(verified_source(local,path) for _,_,local in spec['windows'].values() if local)
    if not spec or str(path) != spec['path']:
        return False
    stat = Path(path).stat()
    identity = stat.st_size,stat.st_mtime_ns
    decode_path = Path(spec.get('decode_path',path))
    checked = decode_path.stat()
    return identity == spec['identity'] and bool(_stream_shape(str(decode_path),checked.st_size,checked.st_mtime_ns))


def prepare(job, graph, spec, folder, cancelled):
    if 'windows' not in spec:
        from .cut_sessions import single_windows
        spec = single_windows(job, graph, spec, cancelled) or spec
    if 'windows' in spec:
        from .roughcut_windows import prepare_timeline
        if job.ass_path:
            from .gpu_caption_layers import note_cpu_route
            note_cpu_route(job, 'cut')
        prepared = prepare_timeline(job, graph, spec, folder)
        from .cut_sessions import prepare_layers
        timeline = prepared.export_context.get('native_windows')
        if timeline and timeline.get('windows'):
            prepare_layers(prepared, timeline, folder, cancelled)
        return prepared
    spec = dict(spec, folder=folder, cancel_check=cancelled)
    if (spec.get('shader_gpu') and not spec['geometry'] and len(spec['masks'])==1
            and job.ass_path and not spec.get('video_delay') and spec.get('decode_path')==spec['path']):
        # Keep the inexpensive libass rectangular clip for ordinary foreground text.
        from .foreground_ass import guarded_ass
        protected = guarded_ass(job.ass_path, folder, spec)
        if protected:
            job = replace(job, ass_path=protected)
            spec.update(shader_gpu=False, caption_guard=spec['mask'],mask=None,
                        caption_hwdecode=spec.get('sample_floor') or job.duration_seconds*spec['fps']>=1200)
    if spec.get('shader_gpu'):
        from .gpu_effect_shader import clean_runs
        fps = Fraction(str(spec['fps'])).limit_denominator(100100)
        start = Fraction(str(job.export_context.get('_native_start',job.start_seconds or 0)))
        count = job.export_context.get('_native_count') or frame_count(job.duration_seconds, fps)
        spec['masks'] = [m for m in spec['masks'] if m['use'] != 'foreground' or job.ass_path]
        captions=None
        if job.ass_path:
            from .gpu_caption_tiles import samples
            captions=samples(job.ass_path,start,fps,count)
        spec['runs'] = clean_runs(spec, start+spec['offset'], fps, count, cancelled, captions)
        from .export_run_log import note_export
        note_export('gpu_effect_plan', dict(frames=count, runs=spec['runs'], masks=len(spec['masks']),
                    source_format=Path(spec['path']).suffix, indexed=spec['path']!=spec['decode_path'],
                    surface='Vulkan Video -> sampled shader -> device-to-device CUDA NV12 -> NVENC'))
        spec['origin'] = start
        for track in graph['video_tracks']:
            for clip in track['clips']:
                clip['effects'], clip['transform'] = {}, {}
        return replace(job,video_graph=graph,settings=replace(job.settings,fps=spec['fps']),
                       export_context=dict(job.export_context,effects_prepared=True,native_windows=spec))
    if spec['mask'] and spec['mask']['use']=='foreground' and not job.ass_path:
        spec['mask'] = None
    if spec['mask'] and job.ass_path:
        from .foreground_ass import guarded_ass
        protected = guarded_ass(job.ass_path, folder, spec)
        if protected:
            job = replace(job, ass_path=protected)
            spec.update(caption_guard=spec['mask'],mask=None,caption_hwdecode=spec.get('sample_floor') or job.duration_seconds*spec['fps']>=1200)
    if spec.get('sample_floor') and job.ass_path and not spec['mask'] and not spec['geometry']:
        spec['caption_hwdecode'] = True
    if (job.ass_path and spec['regular'] and not spec['mask'] and not spec['geometry']
            and not spec.get('caption_guard') and not spec.get('caption_hwdecode')):
        # Plain captions: each distinct caption picture is drawn once and laid on the picture on the card.
        from .gpu_caption_layers import planned as layer_plan
        from .studio_render import native_ass_filter
        layers = layer_plan(job, spec, native_ass_filter(job), folder, cancelled)
        if layers:
            spec['caption_layers'] = dict(layers, start=str(Fraction(str(job.start_seconds or 0))))
        else:
            from .gpu_caption_strip import planned
            strip = planned(job, spec, native_ass_filter(job))
            if strip:
                spec['caption_strip'] = strip
    if job.ass_path and not spec.get('caption_layers'):
        # The export page says why the captions were not laid on the card.
        from .gpu_caption_layers import note_cpu_route
        note_cpu_route(job, 'mask' if spec['mask'] or spec.get('caption_guard') else 'geometry' if spec['geometry']
                       else 'cut' if spec.get('sample_floor') else 'source' if not spec['regular'] else 'other')
    if spec['mask']:
        from ..timeline.object_masks import ObjectMask
        mask = ObjectMask.from_dict(spec['mask'])
        spec['mask'] = dict(spec['mask'], **mask.to_dict())
        if all(key.shape == mask.keys[0].shape for key in mask.keys):
            plane = mask.alpha(mask.start_ms,(spec['width'],spec['height']))
            matte = Path(folder)/'alpha.pgm'
            with matte.open('wb') as stream:
                stream.write(f"P5\n{spec['width']} {spec['height']}\n255\n".encode('ascii'))
                stream.write(plane.tobytes())
            spec['matte'] = str(matte)
        else:
            spec['animated_mask'] = mask
    # graph came from export_range_graph and belongs exclusively to this job.
    for track in graph['video_tracks']:
        for clip in track['clips']:
            clip['effects'] = {}
            clip['transform'] = {}
    return replace(job,video_graph=graph,settings=replace(job.settings,fps=spec['fps']),export_context=dict(job.export_context,
                   effects_prepared=True,native_windows=spec))


def _frame_clock(project, fps, finer=1, ahead=0):
    """Frame numbers on an exact project clock, ``ahead`` ticks of a ``finer`` time base later."""
    ticks = math.lcm(project.denominator,fps.numerator)
    if ticks<=2**31-1:
        finer = max(1, min(finer, (2**31-1)//ticks))
        return (f'settb=1/{ticks*finer},setpts=N*{int(ticks/fps)*finer}'
                f'+{int(project*ticks)*finer + (ahead if finer > 1 else 0)}')
    return f'settb=AVTB,setpts=round((N/({fps})+{float(project):.12f})*1000000)+{ahead}'


def _caption_clock(project, fps):
    """The clock in front of libass: a frame that lies on a caption edge is never seen a millisecond early.

    The ``ass`` filter multiplies pts by the time base in floating point and cuts the product to whole
    milliseconds: at 60 fps frame 24 (exactly 0.4 s) became 399 ms, one frame late for one edge in thirteen.
    One tick of about a microsecond keeps the product above the edge and is far below the distance to the next.
    """
    ticks = math.lcm(project.denominator,fps.numerator)
    return _frame_clock(project, fps, 1_000_000//ticks+1, 1)


def painter_yuv(job):
    color = job.export_context.get('_roughcut_color')
    if color and color[1] in (1,5,6):
        matrix = 'bt709' if color[1] == 1 else 'bt601'
        # FFmpeg tags the encode from the frames, so the painted frames carry the source's
        # primaries and transfer too (the -color_primaries / -color_trc options alone are dropped).
        tags = ':'.join(f'{name}={int(value)}' for name, value in zip(('color_primaries','color_trc'), color[2:4])
                        if value not in (0, 2))
        return f'scale=out_color_matrix={matrix}:out_range=tv,' + (f'setparams={tags},' if tags else '')
    return ''


def encoder_colour(job):
    """What the encoder options say about the matrix, as a filter for the frames that go into it.

    ffmpeg puts a scaler between frames and an encoder that disagree. For a source without colour tags that failed
    while the frames stayed on the card, and turned BT.601 into BT.709 when captions had brought them down.
    """
    color = job.export_context.get('_roughcut_color')
    return f'setparams=colorspace={int(color[1])}' if color and color[1] != 2 else ''


def compile_windows(ffmpeg, job, graph, ass_filter):
    from .audio_export import compile_audio_mix
    spec = job.export_context['native_windows']
    if 'batch' in spec:
        from .roughcut_windows import compile_batch
        return compile_batch(job,spec['batch'],ass_filter)
    if spec.get('raster_pipe'):
        info = job.export_context['effect_stream']
        fps = Fraction(str(job.settings.fps)).limit_denominator(100100)
        start = Fraction(job.export_context['_native_start'])
        chain = f'{painter_yuv(job)}format=yuv444p,{_caption_clock(start,fps)},{ass_filter},setpts=PTS-STARTPTS,format=yuv420p'
        return ['-filter_threads','2','-f','rawvideo','-pix_fmt','bgra','-s',
                f"{info['width']}x{info['height']}",'-framerate',str(fps),'-i','pipe:0',
                '-an','-vf',chain,'-frames:v',str(job.export_context['_native_count'])]
    width,height = spec['width'],spec['height']
    video_path = next(a['canonical_source'] for a in graph['media_pool']
                      if a['asset_id']==graph['video_tracks'][0]['clips'][0]['asset_id'])
    if Path(video_path).resolve() != Path(spec['path']).resolve():
        raise NativeRouteUnavailable('prepared media identity changed')
    fps = Fraction(str(job.settings.fps)).limit_denominator(100100)
    # Parallel parts carry their exact lattice coordinates; never ceil a float approximation.
    start = Fraction(str(job.export_context.get('_native_start',job.start_seconds or 0)))
    count = job.export_context.get('_native_count') or frame_count(job.duration_seconds, fps)
    source = start + spec['offset']
    video_path = spec.get('decode_path',video_path)
    if spec.get('shader_gpu'):
        from .gpu_window_command import compile_effect_window
        return compile_effect_window(ffmpeg, job, graph, spec, ass_filter, start, fps, count)
    mask = spec['mask']
    a = b = 0
    if mask:
        def edge(ms):
            return min(count,max(0,math.ceil((Fraction(ms,1000)-HALF-source)*fps)))
        a,b = edge(mask['start_ms']),edge(mask['end_ms'])
    bounds = sorted({0,a,b,count}) if a<b else [0,count]
    cuda = not spec['geometry'] and ass_filter == 'null' and a==b and not (mask and mask['use']=='cutout')
    strip = spec.get('caption_strip') if ass_filter != 'null' and not mask and not spec['geometry'] else None
    layers = spec.get('caption_layers') if ass_filter != 'null' and not mask and not spec['geometry'] else None
    if layers:
        strip = None
    colour = encoder_colour(job)
    inputs = []
    filters = []
    pieces = []
    if spec['geometry']:
        inputs += ['-init_hw_device',OPENCL_DEVICE,'-filter_hw_device','geom']
    for first,last in zip(bounds,bounds[1:]):
        clock = source + first/fps
        project = start + first/fps
        frames = last-first
        active = a <= first < b
        index = inputs.count('-i')
        if cuda:
            inputs.extend(['-init_hw_device','cuda=sourcegpu:0,primary_ctx=1','-hwaccel_device','sourcegpu',
                           '-threads','1','-hwaccel','cuda','-hwaccel_output_format','cuda'])
            if spec['regular']:
                inputs.extend(['-analyzeduration','1','-probesize','32768','-fpsprobesize','0'])
        elif layers:
            from .gpu_caption_layers import INPUT
            inputs.extend(INPUT)
        elif strip:
            from .gpu_caption_strip import INPUT
            inputs.extend(INPUT)
        elif (spec['geometry'] or spec.get('caption_hwdecode')) and not spec.get('software_input'):
            inputs.extend(['-hwaccel','cuda','-threads','1'])
        # Accurate input seeking and fps round-up retain the original range clock.
        seek = math.floor((clock+spec.get('ahead', GUARD))*fps)/fps if spec.get("sample_floor") else clock
        if seek:
            aligned = (seek*fps).denominator == 1 if spec['regular'] else has_sample(video_path,spec['identity'],clock)
            if not aligned:
                raise NativeRouteUnavailable('source sample is outside the exact cut grid')
            inputs.extend(['-ss',f'{float(seek):.9f}'])
        inputs.extend(['-t',f'{float((frames+2)/fps):.9f}','-i',video_path])
        if layers:
            from .gpu_caption_layers import segment_stream
            first_frame = (project - Fraction(layers['start'])) * fps
            if first_frame.denominator != 1:
                raise NativeRouteUnavailable('caption layer window is off the frame grid')
            inputs.extend(['-i', segment_stream(layers, int(first_frame), frames, spec['folder'])])
        if cuda and spec['regular'] and not job.preview_url and job.settings.audio_codec=='none':
            # Input seek was proved to be a real presentation sample. No
            # software filter, time-base conversion or FPS resampler is needed.
            return ['-filter_threads','1',*inputs,'-map','0:v:0','-an',*(['-vf',colour] if colour else []),'-frames:v',str(frames)]
        if (spec.get('caption_guard') or spec.get('caption_hwdecode')) and spec['regular'] and not job.preview_url and job.settings.audio_codec=='none':
            pixel_format = 'nv12' if spec.get('caption_hwdecode') else 'yuv420p'
            burn = f'{_caption_clock(project,fps)},{ass_filter},setpts=PTS-STARTPTS,format={pixel_format}' + (','+colour if colour else '')
            return ['-filter_threads','2' if spec.get('sample_floor') else str(min(6,max(1,(os.cpu_count() or 2)//(2*int(job.export_context.get('_workers',1)))))),*inputs,
                    '-map','0:v:0','-an','-vf',burn,'-frames:v',str(frames)]
        normalize = '' if spec['regular'] else f'fps={fps}:round=up:start_time=0,setsar=1,'
        chain = f'[{index}:v:0]{normalize}trim=end_frame={frames}'
        if spec['geometry']:
            from .gpu_geometry import kernel_source
            kernel = kernel_source(spec['transform'],spec['curves'],clock*1000,1000/fps,width,height,spec['left_chroma'])
            with tempfile.NamedTemporaryFile(dir=spec['folder'],suffix='.cl',delete=False) as file:
                file.write(kernel.encode('ascii'))
            direct = spec['regular'] and ass_filter=='null' and not job.preview_url and job.settings.audio_codec=='none'
            # libass and other downstream software filters may require a writable
            # frame. A read-only OpenCL mapping is safe for the straight NVENC sink.
            transfer = 'hwmap=mode=read' if direct and not spec.get('download') else 'hwdownload'
            effect = (f'format=nv12,hwupload,program_opencl=source={filter_path(file.name)}:kernel=transform_frame,'
                      f'{transfer},format=nv12')
            if direct:
                return inputs+['-map','0:v:0','-an','-vf',effect,'-frames:v',str(frames)]
            chain += ','+effect
        fg = active and mask['use']=='foreground'
        shield = ass_filter != 'null' and (fg or (active and mask['use']=='cutout' and mask.get('above_text')))
        if active:
            use = mask['use']
            mid = inputs.count('-i')
            if 'matte' in spec:
                inputs += ['-framerate',str(fps),'-i',spec['matte']]
            else:
                inputs += ['-f','rawvideo','-pixel_format','gray','-video_size',f'{width}x{height}',
                           '-framerate',str(fps),'-i','pipe:0']
                def feed(stdin, start_clock=clock, length=frames):
                    for i in range(length):
                        if spec['cancel_check'] and spec['cancel_check']():
                            raise InterruptedError('已取消动态蒙版')
                        alpha = spec['animated_mask'].alpha((start_clock+i/fps)*1000,(width,height))
                        stdin.write(memoryview(alpha))
                job.export_context['_matte_feeder'] = feed
            tag = f'm{index}'
            # Preserve source YUV exactly away from the painted silhouette.
            # Chroma covers a 2x2 luma area; use its downsampled coverage.
            coverage = f'[{mid}:v:0]'
            if not fg and use!='cutout':
                filters.append(coverage+f'split[{tag}paint][{tag}support]')
                coverage=f'[{tag}support]'
                filters.append(f'[{tag}paint]scale=in_range=full:out_range=full,format=gbrp[{tag}alpha]')
                filters.append(chain+f',format=yuv420p,split[{tag}untouched][{tag}paintbase]')
                chain=f'[{tag}paintbase]null'
            filters.append(coverage+f'split[{tag}y][{tag}sub]')
            choose = '' if fg or use=='cutout' else ",lut=y='if(gt(val,0),255,0)'"
            filters.append(f'[{tag}y]null{choose}[{tag}ya]')
            filters.append(f'[{tag}sub]scale={width//2}:{height//2}:flags=area:in_range=full:out_range=full{choose}[{tag}uv]')
            filters.append(f'[{tag}ya][{tag}uv]mergeplanes=0x001010:yuv420p,setparams=range=tv[{tag}support420]')
            if use=='cutout':
                alpha=f'[{tag}support420]'
                if shield:
                    filters.append(alpha+f'split[{tag}cutalpha][{tag}guard]')
                    alpha=f'[{tag}cutalpha]'
                filters.append(chain+f',format=yuv420p,split[{tag}original][{tag}blackinput]')
                filters.append(f'[{tag}blackinput]drawbox=c=black:t=fill[{tag}black]')
                chain=f'[{tag}black][{tag}original]{alpha}maskedmerge'
            elif not fg:
                filters.append(chain+f',format=gbrp,split[{tag}original][{tag}effect]')
                if use in ('blur', 'mosaic'):
                    from .native_video_effects import spatial_filter
                    effect = spatial_filter(use, width, height, mask.get('strength', 32))
                elif use == 'adjust':
                    from .adjustment_masks import grade_filter
                    effect = grade_filter(mask['_grade_table'])
                elif use=='grade':
                    effect = 'format=gray,format=gbrp'
                else:
                    color = mask['replacement_color'] if use=='replace' else 'black'
                    effect = f'drawbox=c={color}:t=fill'
                filters.append(f'[{tag}effect]{effect},format=gbrp[{tag}patch]')
                filters.append(f'[{tag}original][{tag}patch][{tag}alpha]maskedmerge,'
                               f'{painter_yuv(job) or "scale=out_range=tv,"}format=yuv420p[{tag}composite]')
                chain=f'[{tag}untouched][{tag}composite][{tag}support420]maskedmerge'
        elif mask and mask['use']=='cutout':
            chain += ',drawbox=c=black:t=fill'
        if shield:
            filters.append(chain+f',format=yuv420p,split[{tag}clean][{tag}letters]')
            chain = f'[{tag}letters]null'
        if layers:
            from .gpu_caption_layers import chain as layer_chain
            extra, chain = layer_chain(index, layers, frames, spec['color_signature'], _frame_clock(Fraction(0), fps))
            filters.extend(extra)
        elif strip:
            from .gpu_caption_strip import chain as strip_chain
            extra, chain = strip_chain(index, strip, width, height, frames, fps, _caption_clock(project,fps), ass_filter)
            filters.extend(extra)
        elif ass_filter != 'null':
            # Use the same inferred matrix as the CUDA layer and its libass references.
            tags = spec.get('native_caption_colour', '')
            chain += f',{_caption_clock(project,fps)},{tags}{ass_filter},setpts=PTS-STARTPTS'
        if shield:
            filters.append(chain+f',format=yuv420p[{tag}lettered]')
            guard = f'[{tag}support420]' if fg else f'[{tag}guard]'
            chain = f'[{tag}lettered][{tag}clean]{guard}maskedmerge'
        label = f'win{index}'
        if spec['geometry'] and ass_filter=='null':
            chain += ',format=nv12'
        elif not cuda and not strip and not layers:
            chain += ',format=yuv420p'
        if not cuda and not strip and not layers:
            chain += f",setparams=range={spec['source_range']}"
        filters.append(chain+(','+colour if colour else '')+f',setpts=PTS-STARTPTS[{label}]')
        pieces.append(f'[{label}]')
    video = pieces[0]
    if len(pieces)>1:
        filters.append(''.join(pieces)+f'concat=n={len(pieces)}:v=1:a=0,settb=1/({fps}),setpts=N[windows]')
        video = '[windows]'
    if job.preview_url:
        filters.append(video+'split[encoded][previewin]')
        download = ',hwdownload,format=nv12' if cuda or strip else ''
        if layers:      # the card's frames carry the padded size; the preview shows the real picture
            download = f',hwdownload,format=yuv420p,crop={width}:{height}:0:0'
        filters.append(f'[previewin]fps=2:round=up:start_time=0:eof_action=pass{download},'+PREVIEW_SCALE+'[exportpreview]')
        video = '[encoded]'
    audio = None
    if job.settings.audio_codec != 'none':
        args,af,audio = compile_audio_mix(ffmpeg,job,graph['audio_mix'],input_offset=inputs.count('-i'))
        inputs += args
        filters += af
    threads = max(1,min(8,(os.cpu_count() or 2)//int(job.export_context.get('_workers',1))))
    from .caption_composite_region import exact_graph
    return (inputs+['-filter_complex_threads',str(threads),'-filter_complex',exact_graph(';'.join(filters)),'-map',video]
            + (['-map',audio] if audio else ['-an']) + ['-t',f'{float(count/fps):.9f}'])


class NativeRouteUnavailable(RuntimeError):
    pass
