"""Join PTS-trimmed CUDA surfaces on one output grid before overlay."""
from dataclasses import replace
from fractions import Fraction
from pathlib import Path
import math
import shutil


def attempt(job, binary, sparse, progress, cancelled, trace):
    from .gpu_caption_layers import _tools_present, padded
    from .static_caption_clock import windows
    from .cuda_effect_route import Unsupported
    from .parallel_video_export import render_parallel_native, SourceChanged
    from .parallel_export_policy import temporary_space_estimate
    from .export_run_log import note_export
    s = job.settings
    w, h = s.width, s.height
    if w % 2 or h % 2 or max(w, h) > 4096 or not sparse.get('path'):
        return None
    try:
        rate = Fraction(str(s.fps)).limit_denominator(100100)
        cuts = windows(job, binary, rate, resample=True)
        # Each simultaneous input reserves an NVDEC pool. Larger EDLs keep
        # the sequential native decoder or use the bounded CPU path.
        if len(cuts) > 16:
            raise Unsupported('decoder_pool')
        if not _tools_present(str(binary), Path(binary).stat().st_mtime_ns):
            raise Unsupported('ffmpeg')
        if shutil.disk_usage(Path(job.output_path).parent).free < temporary_space_estimate(job)['required_bytes']:
            raise Unsupported('disk')
        shape = cuts[0].shape
        plan = dict(cuts=cuts, sparse=sparse, width=padded(w), height=padded(h), signature=shape[6])
        decision = dict(segments=1, reason='FFmpeg CUDA scale and static Qt overlay')
        context = dict(job.export_context, static_ffmpeg=plan, parallel_decision=decision,
                       _roughcut_color=shape[6])
        ready = replace(job, ass_path='', export_context=context)
        note_export('static_ffmpeg_cuda', dict(clips=len(cuts), source_rate=str(shape[4]), output_rate=s.fps))
        job.completion_metadata.update(caption_route=dict(route='card', static=True, segments=1,
                                                         backend='overlay_cuda'), parallel_selection=decision)
        job.completion_metadata['parallel_segments'] = 1
        return render_parallel_native(binary, ready, progress=progress, cancelled=cancelled, trace=trace)
    except (InterruptedError, SourceChanged):
        raise
    except Exception as error:
        if job.completion_metadata.get('published_monotonic'):
            raise
        if cancelled and cancelled():
            raise InterruptedError('render cancelled') from error
        condition = (str(error).removeprefix('clock: ') if isinstance(error, Unsupported) else 'static_failed')
        detail = dict(error=str(error)[:700], condition=condition)
        job.completion_metadata['static_ffmpeg_failure'] = detail
        note_export('static_ffmpeg_cuda_failure', detail)
        if trace:
            trace('static_ffmpeg_cuda_failure', detail)
        return None


def arguments(job):
    from .gpu_caption_layers import INPUT
    from .static_caption_timeline import caption_input
    from .export_preview import STATIC_PREVIEW_SCALE
    plan = job.export_context['static_ffmpeg']
    s = job.settings
    w, h = s.width, s.height
    pw, ph = plan['width'], plan['height']
    rate = Fraction(str(s.fps)).limit_denominator(100100)
    count = job.export_context['_native_count']
    sparse = plan['sparse']
    args = [*INPUT[:4], '-copyts']
    filters = []
    labels = []
    for i, cut in enumerate(plan['cuts']):
        grid = cut.grid
        stamp = cut.stamp(cut.first)
        # Keep the input PTS through seeking. Decode from the preceding keyframe
        # and trim in the stream time base, even with a non-zero MP4 edit list.
        seek = max(0, stamp - 1/cut.shape[4])
        args += [*INPUT[4:], '-extra_hw_frames','12','-noaccurate_seek',
                 '-ss', f'{float(seek):.9f}', '-i', cut.path]
        pts = (stamp + grid.mux)*grid.scale
        frames = cut.last-cut.first
        # Every output frame shows the picture on screen when it starts. The first picture also covers
        # the frames before a video track that begins after the sound.
        ticks = math.lcm(rate.numerator, 1_000_000)
        if ticks > 2**31 - 1:
            ticks = 1_000_000_000
        opens = (cut.origin + cut.ahead + grid.mux)*ticks
        filters.append(
            f'[{i}:v]settb=1/{grid.scale},trim=start_pts={round(pts)},settb=1/{ticks},setpts=ceil(PTS-({opens})),'
            f'fps={rate}:round=up:start_time=0:eof_action=pass,'
            f'tpad=stop_mode=clone:stop=2,'
            f'trim=end_frame={frames},settb=1/({rate}),setpts=N,'
            f'scale_cuda=w={w}:h={h}:format=yuv420p:interp_algo=bicubic,setsar=1[c{i}]')
        labels.append(f'[c{i}]')
    joined = ''.join(labels)
    if len(labels)>1:
        joined += f'concat=n={len(labels)}:v=1:a=0,'
    graph = ';'.join(filters) + ';' + tiled_caption_chain(
        joined+f'settb=1/({rate}),setpts=N', len(labels), sparse, plan['signature'], rate, (pw,ph))
    if job.preview_url:
        graph += (f',split[out][sample];[sample]fps=2:round=up:start_time=0:eof_action=pass,'
                  f'hwdownload,format=yuv420p,crop={w}:{h}:0:0,{STATIC_PREVIEW_SCALE}[exportpreview]')
    else:
        graph += '[out]'
    return [*args, *caption_input(sparse),
            '-filter_complex_threads', '1', '-filter_complex', graph, '-map', '[out]', '-an',
            '-frames:v', str(count)]



def tiled_caption_chain(base, input_index, sparse, signature, rate, padded_size):
    """Give each PNG pixel its own chroma block then average after blending."""
    x, y = sparse['bounds'][:2]
    pw,ph = padded_size
    matrix = 'bt709' if signature[1] == 1 else 'bt601'
    return (base +
            f',pad_cuda=w={pw}:h={ph}:x=0:y=0,'
            f'scale_cuda=w={2*pw}:h={2*ph}:interp_algo=nearest:use_filters=0[base];'
            f'[{input_index}:v]settb=1/({rate}),format=rgba,scale=iw*2:ih*2:flags=neighbor:out_color_matrix={matrix},'
            f"format=yuva420p,setparams=colorspace={signature[1]}:range={signature[0]}:alpha_mode=unspecified,hwupload[layer];"
            f'[base][layer]overlay_cuda=x={2*x}:y={2*y}:eval=init,'
            f'scale_cuda=w={pw}:h={ph}:interp_algo=bilinear:use_filters=0,setparams=range=tv:alpha_mode=unspecified,setsar=1')
