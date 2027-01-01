"""Evidence from a live Studio page, the selected journal window and W2 publication receipts.

The GUI copies counts and observed player state only. Hardware probes and file
hashes belong on the support worker. Never open a project or a media file here.
"""
from __future__ import annotations

from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass
import hashlib
import math
import os
import platform
from pathlib import Path
import re
import sys

from .event_log import now

_EFFECTS = frozenset("""
    blendMode chromaKey redactions layer3d camera3d looksV1 playbackPitchV1
    contentLayer object_masks puppet crop shutter adjustmentTransform nestedSequence
    blur mask mosaic opacity colorGrading audio_keyframes transition keyframes
    video_keyframes video_keyframe_modifiers parentRef code_clip web_caption
""".split())
_ENGINES = frozenset("""
    rust audio delta_export smart_gop static_cuda transition_cuda static_ffmpeg_cuda cuda_effects
    raster_ffmpeg native_windows advanced_ffmpeg static_ffmpeg native_gpu ffmpeg
    SMART_RENDER VIDEO_COPY_AUDIO_ENCODE CONCAT_STREAM_COPY KEYFRAME_STREAM_COPY
""".split())


def _number(x):
    return type(x) in (int, float) and 0 <= x < 2**63


def _choice(value, allowed):
    return value if isinstance(value, str) and value in allowed else None


def _mapping(value):
    return value if isinstance(value, Mapping) else {}


def _effect_key(name):
    if _choice(name, _EFFECTS) or name in ('other', 'caption'):
        return name
    if isinstance(name, str) and name.startswith('fx:'):
        from ..playback.video_effects_catalog import CATALOG
        if name[3:] in CATALOG:
            return name
    return None


def _project(project):
    from ..projects.document_read import read_records_only
    from .studio_events import project_fields
    counts = project_fields(project)
    summary = {k: counts[k] for k in ('cue_count', 'speaker_count', 'video_track_count', 'audio_track_count')}
    summary['caption_track_count'] = counts['speaker_count']
    effects = Counter()
    from ..timeline.studio_transitions import KEY as TRANSITIONS
    state = _mapping(getattr(project, 'studio_state', None))
    drawings = _mapping(state.get('codeClips'))
    recipes = _mapping(getattr(project, 'style_recipes', None))
    transitions = state.get(TRANSITIONS)
    if isinstance(transitions, (list, tuple)) and transitions:
        effects['transition'] = len(transitions)
    for kind in ('video', 'audio'):
        count = 0
        for track in getattr(project, kind + '_tracks', ()):
            for clip in track.clips:
                count += 1
                if kind == 'video' and getattr(clip, 'asset_id', None) in drawings:
                    effects['code_clip'] += 1
                for key, value in _mapping(getattr(clip, 'effects', None)).items():
                    if key == 'fxStack' and isinstance(value, (list, tuple)):
                        for entry in value:
                            if isinstance(entry, dict) and entry.get('enabled') is not False:
                                ident = entry.get('id')
                                label = _effect_key('fx:' + ident) if isinstance(ident, str) else None
                                effects[label or 'other'] += 1
                        continue
                    if (not value or _mapping(value).get('enabled') is False
                            or (key == 'blendMode' and value == 'normal')):
                        continue
                    effects[_choice(key, _EFFECTS) or 'other'] += 1
        summary[kind + '_clip_count'] = count
    # Never inspect a cue's text or export the names of custom effects.
    for cue in read_records_only(project):
        if recipes and _mapping(recipes.get(getattr(cue, 'style_id', None))).get('webTheme'):
            effects['web_caption'] += 1
        elif getattr(cue, 'effect_id', 'none') not in ('none', None, ''):
            effects['caption'] += 1
    return dict(summary, effect_types=dict(effects), source='open_project')


def _player(props):
    info = {}
    for field, options in (
        ('hwdec-current', ('no', 'd3d11va', 'dxva2', 'cuda', 'nvdec', 'vaapi', 'vdpau',
                           'videotoolbox', 'vulkan', 'drm', 'mediacodec', 'qsv')),
        ('current-vo', ('gpu', 'gpu-next', 'libmpv', 'd3d11', 'direct3d', 'vulkan', 'sdl', 'xv', 'x11')),
        ('video-codec', ('av1', 'h264', 'hevc', 'vp8', 'vp9', 'mpeg4', 'prores', 'mpeg2video', 'mjpeg')),
    ):
        value = props.get(field)
        if field == 'video-codec' and isinstance(value, str):
            value = value.partition(' ')[0].lower()
        if isinstance(value, str) and value.removesuffix('-copy') in options:
            info[field] = value
    for field in ('decoder-frame-drop-count', 'frame-drop-count', 'vo-delayed-frame-count'):
        if _number(props.get(field)):
            info[field] = props[field]
    return dict(engine='mpv', **info) if info else None


def _playback(controller):
    # A software decoder on its own is not evidence of a failure. The mpv
    # controller retains the crash that changed modes and DecodeGuard counts
    # only accepted software retries, never a speculative request.
    player = _player(controller.observed_properties())
    failure = getattr(controller, 'graphics_failure', None)
    retries = getattr(getattr(controller, '_decode_guard', None), 'count', None)
    reasons = []
    if isinstance(failure, tuple) and len(failure) == 3 and type(failure[1]) is int:
        reasons.append(dict(reason='mpv_access_violation', previous_graphics_level=failure[1],
                            repeated=failure[2] is True))
    if _number(retries) and retries:
        reasons.append(dict(reason='d3d11_decode_failure', accepted_software_retries=retries))
    if not player and not reasons:
        return None
    result = dict(player or {'engine': None}, fallback=True if reasons else None, fallback_reasons=reasons)
    level = getattr(controller, 'graphics_level', None)
    if type(level) is int and 0 <= level <= 3:
        result['graphics_level'] = level
    return result


@dataclass(frozen=True)
class _StudioObservation:
    """Only capture_studio constructs these; arbitrary mappings are not page evidence."""
    project: dict | None = None
    core: dict | None = None
    player: dict | None = None


def capture_studio(page):
    """Run on the page owner thread. No QObject or mutable project escapes to the worker."""
    from .native_ownership import page_usage
    result = {}
    if page is None:
        return _StudioObservation()
    try:
        if page.project is not None:
            result['project'] = _project(page.project)
    except Exception:
        result['project'] = None
    try:
        result['core'] = page_usage(page)
    except Exception:
        result['core'] = None
    try:
        result['player'] = _playback(page.video.controller)
    except Exception:
        result['player'] = None
    return _StudioObservation(**result)


def _checked_project(value):
    data = _mapping(value)
    counts = {k: data[k] for k in ('cue_count', 'speaker_count', 'video_track_count', 'audio_track_count',
                                    'caption_track_count', 'video_clip_count', 'audio_clip_count')
              if type(data.get(k)) is int and _number(data[k])}
    if not counts:
        return None
    effects = {k: n for k, n in _mapping(data.get('effect_types')).items()
               if _effect_key(k) and type(n) is int and _number(n)}
    return dict(counts, effect_types=effects, source='open_project')


def _checked_player(value):
    data = _mapping(value)
    player = _player(data)
    reasons = []
    entries = data.get('fallback_reasons')
    for entry in entries[:2] if isinstance(entries, list) else []:
        row = _mapping(entry)
        level, retries = row.get('previous_graphics_level'), row.get('accepted_software_retries')
        if row.get('reason') == 'mpv_access_violation' and type(level) is int and 0 <= level <= 3:
            reasons.append(dict(reason='mpv_access_violation', previous_graphics_level=level,
                                repeated=row.get('repeated') is True))
        if row.get('reason') == 'd3d11_decode_failure' and type(retries) is int and _number(retries) and retries:
            reasons.append(dict(reason='d3d11_decode_failure', accepted_software_retries=retries))
    if not player and not reasons:
        return None
    result = dict(player or {'engine': None}, fallback=True if reasons else None, fallback_reasons=reasons)
    level = data.get('graphics_level')
    if type(level) is int and 0 <= level <= 3:
        result['graphics_level'] = level
    return result


def _hardware(events):
    cpu = dict(logical=os.cpu_count(), physical=None, model=None)
    ram = dict(total_bytes=None, available_bytes=None)
    gpu = dict(driver=None, total_vram_bytes=None, free_vram_bytes=None, gpu_percent=None)
    adapters = []
    try:
        import psutil
        mem = psutil.virtual_memory()
        ram.update(total_bytes=mem.total, available_bytes=mem.available)
        cpu['physical'] = psutil.cpu_count(logical=False)
        if sys.platform == 'win32':
            name = platform.processor()
            if re.fullmatch(r'[a-zA-Z0-9 .(),+-]{1,100}', name):
                cpu['model'] = name
    except Exception:
        pass
    try:
        # Same bounded observation as the export scheduler, without the GPU UUID.
        from ..exports.export_acceleration import device_observation
        device = device_observation()
        for key in gpu:
            if key == 'driver':
                if re.fullmatch(r'[0-9.]{2,24}', str(device.get(key))):
                    gpu[key] = device[key]
            elif _number(device.get(key)):
                gpu[key] = device[key]
    except Exception:
        pass
    try:
        from ..system.hardware import windows_display_adapters
        names = windows_display_adapters()
    except Exception:
        names = ()
    inventory = next((r.get('adapters') for r in reversed(events) if r.get('event_name') == 'graphics'), None)
    for row in inventory[:16] if isinstance(inventory, list) else [inventory]:
        row = _mapping(row)
        name, driver = row.get('Name'), row.get('DriverVersion')
        if name in names and isinstance(driver, str) and re.fullmatch(r'[0-9.]{2,24}', driver):
            adapters.append(dict(name=name, driver=driver))
    for name in names:
        if not any(a['name'] == name for a in adapters):
            driver = None
            try:
                from ..playback.mpv_graphics import _driver
                version = _driver(name)
                if re.fullmatch(r'[0-9.,]{2,64}', version):
                    driver = version
            except (ImportError, OSError, ValueError, TypeError, AttributeError):
                pass
            adapters.append(dict(name=name, driver=driver))
    return dict(captured_at=now(), cpu=cpu, memory=ram, display_adapters=adapters,
                nvidia_device_0=gpu)


def _binary_hash(path):
    if not path:
        return None
    path = Path(path)
    if (not path.is_absolute() or str(path).startswith(('\\\\', '//')) or path.is_symlink()
            or path.suffix.lower() not in ('', '.exe', '.dll', '.so', '.dylib')
            or not path.is_file() or not 0 < path.stat().st_size <= 128 * 1024**2):
        return None
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        initial = os.fstat(stream.fileno())
        remaining = initial.st_size
        while remaining > 0:
            block = stream.read(min(1024**2, remaining))
            if not block:
                return None
            digest.update(block)
            remaining -= len(block)
        final = os.fstat(stream.fileno())
        if (initial.st_mtime_ns, initial.st_size) != (final.st_mtime_ns, final.st_size):
            return None
    return digest.hexdigest()


def _build(build):
    # These are hashes of files at collection time, never proof a DLL ran.
    sources = {'python_host': lambda: sys.executable,
               'rust_timeline': lambda: os.environ.get('TWOBYTE_TIMELINE_DLL')}
    try:
        from ..studio.document_client import executable
        from ..exports.smart_render import worker_path
        sources.update(rust_document=executable, rust_render=worker_path)
    except ImportError:
        pass
    hashes = dict.fromkeys(('python_host', 'rust_document', 'rust_render', 'rust_timeline'))
    for name, locate in sources.items():
        try:
            hashes[name] = _binary_hash(locate())
        except (OSError, ValueError, ImportError):
            pass
    source = build.get('source_sha256')
    return dict(source_sha256=source if isinstance(source, str) and re.fullmatch('[0-9a-fA-F]{64}', source) else None,
                files_sha256_at_collection=hashes)


# The W2 coverage log accepts exception bodies as reasons. Only expose stable
# diagnostics here, never an exception or a custom font name supplied by a user.
_REASONS = frozenset("""
音频片段包含未知效果
音高设置包含未知字段
无法确认音高设置
变速、变调或共振峰处理需要完整渲染
无法确认画面设置
工程包含未知画面或音频设置
混音包含未知字段
轨道包含未知字段
独奏轨道由完整引擎处理
片段包含未知字段
蒙版、关键帧或其他画面效果需要完整渲染
混合或抠像需要完整渲染
无法确认字影的附加效果
字幕动画需要完整渲染
除柔化字影外还有其他高级效果，需要完整渲染
无法确认柔化字影设置
缺少导出快照
字幕有柔化字影或其他高级效果
指定范围由完整引擎处理
快速引擎需要 MP4、H.264 均衡、VBR、默认配置和像素格式
调整分辨率或帧率需要完整渲染
快速引擎支持 AAC 192 kbps 双声道或无音频
外置字体需要完整渲染
外置或逐字切换字体需要完整渲染
轨道数、尺寸、响度、时长或码率超出快速引擎限制
当前快速引擎不能确认随附字幕字体
源文件时间戳有偏移或未知
柔化字影、动画或高级字幕需完整渲染
快速引擎未启用或未安装
分段编码规格不一致
剪切要求无章节的单视频 MP4
视频需为零起点、无旋转的恒帧率 SDR AVC 8 位
启用了字幕烧录
指定了视频编码或画质转换
有转场、画面合成或特效
剪辑含空隙、变速或画面处理
片段超出源范围
视频未覆盖整个输出范围
视频编码参数、色彩或帧率不一致
视频解码参数集不一致
工程或输出需要缩放、转换帧率
片段超出实际视频范围
所有画面均需变速处理
ordinary CUDA plus bounded opaque transition is not applicable
source is incomplete
cannot join inputs with unknown or different colour contracts
ambiguous clip identifier
no device-resident intervals
no device-resident frames outside the seam
CUDA graph not available in installed FFmpeg
unsupported sparse captions
insufficient hardware or workspace headroom
insufficient headroom for larger device surfaces
device memory or session pressure
card failure
reserved moov space insufficient
NVENC concurrent session budget exhausted
""".strip().splitlines()) | frozenset("""
    input_media split_mismatch unsupported unknown visible_difference device_lost
    out_of_memory encoder_unavailable encoder_busy session_exhausted unsupported_effect
    unsupported_codec unsupported_effects gpu_unavailable cuda_unavailable timeout
""".split())


def safe_reason(value):
    if _choice(value, _REASONS):
        return value
    if isinstance(value, str):
        for prefix in ('无法确认字幕字体', '无法确认快速引擎兼容性'):
            if value.startswith(prefix):
                return prefix
        if 'CUDA_ERROR_OUT_OF_MEMORY' in value:
            return 'CUDA_ERROR_OUT_OF_MEMORY'
        if 'DXGI_ERROR_DEVICE_REMOVED' in value:
            return 'DXGI_ERROR_DEVICE_REMOVED'
    return 'detail_withheld'


_STAGES = frozenset('''
    studio_route packet_table_distrusted caption_layers_skipped parallel_retry cuda_effects_fallback
    gpu_index_fallback parallel_audio_source_fallback native_packet_mux_fallback mux_retry packet_fallback
    smart_gop_fallback static_cuda_failure mixed_caption_fallback static_cpu_retry static_ffmpeg_cuda_failure
    gpu_effect_transfer_retry caption_layers_fallback caption_strip_fallback native_effects_retry
    native_effects_fallback export_route_fallback transition_cuda_fallback
'''.split())
_PHASES = frozenset('''
    probe_json ffprobe_process metadata_lookup whole_route packet_plan final_pipeline validation_finished
    publication raster_pcm timestamp_index prepare_project prepare_subtitles render_video encode_audio
'''.split()) | {'ffmpeg studio render', 'advanced preview/render child', 'parallel export final mux'}


def coverage(value):
    """Read W2 CoverageLog.finish, preserving rejected/retried paths separately."""
    data = _mapping(value)
    reasons = data.get('fallback_reasons')
    published = data.get('published') if type(data.get('published')) is bool else None
    result = dict(published=published, engine=_choice(data.get('engine'), _ENGINES) if published else None,
                  fallback_reasons=[], fallback=None)
    if isinstance(reasons, list):
        for raw in reasons[:24]:
            row = _mapping(raw)
            stage = _choice(row.get('stage'), _STAGES) or 'unknown_stage'
            result['fallback_reasons'].append(dict(stage=stage, reason=safe_reason(row.get('reason'))))
        # A failure, retry or cancelled task alone does not establish a fallback.
        if not reasons:
            result['fallback'] = False
        elif any(r['stage'].endswith('_fallback')
                 or (published and r['stage'] in ('studio_route', 'static_cuda_failure', 'static_ffmpeg_cuda_failure'))
                 for r in result['fallback_reasons']):
            result['fallback'] = True
    for key in ('gpu_encode', 'gpu_composition', 'stages_may_overlap'):
        if type(data.get(key)) is bool:
            result[key] = data[key]
    for key in ('output_frames', 'fast_ratio', 'advanced_ratio', 'copied_frames',
                'elapsed_seconds', 'first_progress_seconds', 'first_frame_seconds'):
        if _number(data.get(key)):
            result[key] = data[key]
    result['stage_seconds'] = {key: duration for key, duration in _mapping(data.get('stage_seconds')).items()
                               if key in _PHASES and _number(duration)}
    encoder = data.get('encoder')
    if isinstance(encoder, str) and re.fullmatch(
            r'(?:libx26[45]|copy|(?:h264|hevc|av1)_(?:nvenc|amf|qsv|videotoolbox)|libsvtav1|libaom-av1)', encoder):
        result['encoder'] = encoder
    return result


def _distribution(rows):
    values = sorted(row['duration_ms'] for row in rows if _number(row.get('duration_ms')))
    def quantile(fraction):
        return values[math.ceil(fraction * len(values)) - 1] if values else None
    return dict(count=len(values), p50_ms=quantile(.5), p95_ms=quantile(.95), max_ms=quantile(1))


def _operations(rows):
    important = {'operation.start', 'operation.end', 'data.commit', 'data.rollback', 'project.loaded',
                 'project.saved', 'problem.marked', 'player.intent', 'background.result', 'gc.pause',
                 'gui.stall', 'gui.stall.ongoing', 'gui.hang.dump', 'system.pause'}
    recent, faults = [], []
    for row in reversed(rows):
        name = row.get('event_name', '')
        fault = name in ('thread.exception', 'python.exception', 'unraisable.exception', 'gui.hang.dump',
                         'worker.fault', 'native.fault')
        slow = row.get('slow') is True or (_number(row.get('duration_ms')) and row['duration_ms'] > 250)
        if not (name in important or fault or slow or row.get('level') in ('ERROR', 'WARN', 'CRITICAL')
                or name.startswith(('video.export.', 'subtitle.export.', 'ai.'))):
            continue
        item = {k: row[k] for k in ('sequence', 'event_name', 'time', 'action', 'result', 'level', 'thread_id',
                                   'operation_id', 'duration_ms', 'generation', 'samples') if k in row}
        if len(recent) < 50:
            recent.append(dict(item, slow=slow))
        if fault and len(faults) < 8:
            faults.append(dict(item, exception=row.get('exception')))
        if len(recent) == 50 and len(faults) == 8:
            break
    recent.reverse()
    samples = dict(all=_distribution(recent), slow=_distribution(r for r in recent if r['slow']),
                   gc=_distribution(r for r in recent if r['event_name'] == 'gc.pause'),
                   stall=_distribution(r for r in recent if r['event_name'].startswith('gui.stall')))
    return recent, samples, faults


def snapshot(events, build, studio, exports, crashes, inventory):
    """Use only selected events. Don't mistake previous-session context for this run."""
    from .native_ownership import capabilities
    recent, durations, faults = _operations(events)
    if not isinstance(studio, _StudioObservation):
        studio = _StudioObservation()
    try:
        core = capabilities(usage=studio.core)
    except Exception:
        core = {}
    player = _checked_player(studio.player)
    project = _checked_project(studio.project)
    for row in reversed(events):
        if not player and row.get('event_name') == 'studio.state':
            player = _player(_mapping(row.get('player')))
        if not project and row.get('event_name') == 'project.scale':
            project = dict(source='journal', cue_count=row.get('cues'), speaker_count=row.get('speakers'),
                           caption_track_count=row.get('speakers'),
                           video_track_count=row.get('video_tracks'), audio_track_count=row.get('audio_tracks'),
                           effect_types=None)
        if player and project:
            break
    accepted = core.get('accepted', {})
    engines = dict(core=core, observed_write_routes=[k for k, v in accepted.items() if v],
                   playback=player, exports=exports,
                   published_engines=sorted({r['engine'] for r in exports if r['engine']}))
    return dict(schema=1, hardware=_hardware(inventory), build=_build(build), engines=engines, project=project,
                recent_operations=recent, duration_distribution=durations, thread_faults=faults,
                crash_records=crashes[:8])
