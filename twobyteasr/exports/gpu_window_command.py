"""Compile a single frame-aligned window with GPU-resident video surfaces."""
from tempfile import NamedTemporaryFile
import math

from .cut_frames import GUARD
from .export_preview import PREVIEW_SCALE
from .ffmpeg_paths import filter_path
from .native_frame_windows import NativeRouteUnavailable


def compile_effect_window(ffmpeg, job, graph, spec, ass_filter, start, rate, count):
    source = start + spec['offset']
    first = (start-spec['origin'])*rate
    if first.denominator != 1 or count < 1:
        raise NativeRouteUnavailable('effect segment is off the project frame grid')
    active = any(effect and a < first+count and b > first for a,b,effect in spec['runs'])
    ahead = spec.get('ahead', GUARD)
    if not spec.get('sample_floor') and (source*rate).denominator != 1:
        raise NativeRouteUnavailable('effect source is off its presentation grid')
    # The picture on screen when the window starts, counted from the first picture of the file.
    indexed_frame = math.floor((source+ahead-spec.get('video_delay',0))*rate)
    pad = min(count,max(0,-indexed_frame))
    seek = max(0,indexed_frame)/rate
    captions = None
    if job.ass_path and ass_filter != 'null':
        from .gpu_caption_tiles import tiles
        captions = tiles(ffmpeg, job.ass_path, ass_filter, start, rate, count,
                         spec['width'],spec['height'],spec['cancel_check'])
        active |= any(item is not None for item in captions)

    if active:
        # Keep the existing per-plane Vulkan layout for the shader.
        # The NVIDIA card is not always Vulkan device 0 (see gpu_vulkan_device).
        args = ['-init_hw_device',f"vulkan=fx:{int(spec.get('vulkan_index') or 0)},disable_multiplane=1",'-filter_hw_device','fx',
                '-hwaccel','vulkan','-hwaccel_device','fx','-hwaccel_output_format','vulkan']
    else:
        args = ['-init_hw_device','cuda=fx:0,primary_ctx=1','-hwaccel_device','fx',
                '-hwaccel','cuda','-hwaccel_output_format','cuda']
    args += ['-threads','1','-analyzeduration','1','-probesize','32768','-fpsprobesize','0']
    if seek:
        args += ['-ss',f'{float(seek):.9f}']
    args += ['-t',f'{float((count+2)/rate):.9f}','-i',spec['decode_path']]
    matrix = 'bt709' if spec['color_signature'][1] == 1 else 'bt470bg'
    chain='[0:v:0]'
    clock_pad=f'tpad=start_mode=clone:start={pad},' if pad else ''
    filters=[]
    if active:
        from .gpu_effect_shader import shader
        with NamedTemporaryFile(dir=spec['folder'],suffix='.hook',delete=False,mode='w',encoding='ascii',newline='\n') as out:
            shader(spec,source,rate,count,captions=captions,cancelled=spec['cancel_check'],output=out)
        # The source matrix in the window spec is resolved before either conversion.
        options = ('libplacebo=format=nv12:upscaler=nearest:downscaler=bilinear:dithering=none:'
                   f'colorspace={matrix}:chroma_location={spec["chroma_location"]}:custom_shader_path={filter_path(out.name)}')
        if spec.get('static_grade'):
            from ..playback.color_grading_engine import write_ffmpeg_cube
            with NamedTemporaryFile(dir=spec['folder'], suffix='.cube', delete=False) as lut:
                path = lut.name
            write_ffmpeg_cube(path, spec['static_grade'], size=33)
            options += ':lut=' + filter_path(path) + ':lut_type=normalized'
        from .gpu_shader_cache import private_prefix
        cache = private_prefix(ffmpeg,out.name)
        if cache:
            options += ':shader_cache='+filter_path(cache)
        # CUDA may reject Vulkan's Win32 external allocation even with
        # separate image planes. Bridge the final NV12 frame without
        # rescaling or changing the shader, clock or encoder.
        import os
        transfer = ('hwdownload,format=nv12,hwupload_cuda' if os.name == 'nt'
                    else 'hwupload=derive_device=cuda')
        chain += clock_pad+f'setparams=colorspace={matrix}:chroma_location=center,{options},{transfer}[fxvideo]'
        filters.append(chain)
        chain = '[fxvideo]'
    else:
        filters.append(chain+clock_pad+f'setparams=range=tv:colorspace={matrix}[fxvideo]')
        chain='[fxvideo]'
    if job.preview_url:
        filters.append(chain+'split[fxout][fxpreview]')
        filters.append('[fxpreview]fps=2:round=up:start_time=0:eof_action=pass,hwdownload,format=nv12,'+PREVIEW_SCALE+'[exportpreview]')
        chain='[fxout]'
    audio=None
    if job.settings.audio_codec!='none':
        from .audio_export import compile_audio_mix
        more, af, audio=compile_audio_mix(ffmpeg,job,graph['audio_mix'],input_offset=1)
        args += more
        filters += af
    args += ['-filter_complex_threads','1','-filter_complex',';'.join(filters)]
    limit = ['-t',f'{float(count/rate):.9f}'] if audio else ['-frames:v',str(count)]
    return args + ['-map',chain] + (
        ['-map',audio] if audio else ['-an']) + limit

def check_shader_result(logs):
    # A libplacebo hook can be rejected while the surrounding codec succeeds.
    # A finished MP4 with an omitted mask must not be published.
    for line in getattr(logs,'errors',()):
        error=line.lower()
        if 'libplacebo' in error or ('shader' in error and any(s in error for s in ('fail','invalid','error'))):
            raise NativeRouteUnavailable(line)
