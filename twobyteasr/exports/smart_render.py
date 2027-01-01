"""Studio route selection. A single detached job feeds both renderers."""
from __future__ import annotations

import importlib.util
import hashlib
from contextlib import contextmanager
import json
import os
from pathlib import Path
import queue
import subprocess
import sys
import tempfile
import threading
import time

from ..system.processes import popen_hidden_subprocess, stop_process_tree
from .export_failure import ExportFailure
from .export_scratch import scratch_folder
from .export_validation import record_completion
from .studio_render import _run_probe, export_progress, validate_export_config

ROOT = Path(__file__).resolve().parents[2]
BRIDGE = ROOT / 'rust-render'


def worker_path():
    custom = os.getenv('TWOBYTE_RENDER_WORKER')
    if custom:
        return Path(custom).resolve()
    exe = 'twobyte-render-worker.exe' if os.name == 'nt' else 'twobyte-render-worker'
    compiled = BRIDGE / 'target/release' / exe
    if compiled.is_file() or ROOT.parent.name != 'sources':
        return compiled
    return ROOT.parents[1] / 'artifacts/rust-core-next-1224' / exe


def open_rescue():
    script = BRIDGE / 'rescue_window.py'
    worker = worker_path()
    if not script.is_file() or not worker.is_file() or getattr(sys, 'frozen', False):
        raise RuntimeError('未找到独立救援窗口或快速引擎。')
    from PySide6.QtCore import QProcess
    ok, _ = QProcess.startDetached(sys.executable, ['-X', 'utf8', str(script), str(worker)])
    if not ok:
        raise RuntimeError('未能打开独立救援窗口。')


class Incompatible(ValueError):
    def __init__(self, reason, status='unsupported'):
        super().__init__(reason)
        self.status = status


def _adapter():
    # Use the exact phase-one schema without adding a generic "snapshot" to sys.path.
    spec = importlib.util.spec_from_file_location('_studio_worker_v1', BRIDGE / 'snapshot.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _dry_audio(effects, rate):
    """Only versioned, validated unity pitch is transparent to the v1 worker."""
    from ..playback.clip_pitch import KEY, pitch_key
    if not isinstance(effects, dict) or effects.keys() - {KEY}:
        raise Incompatible('音频片段包含未知效果', 'unknown')
    if KEY not in effects:
        return
    pitch = effects[KEY]
    if not isinstance(pitch, dict) or pitch.keys() - {'mode', 'cents', 'formant'}:
        raise Incompatible('音高设置包含未知字段', 'unknown')
    try:
        value = pitch_key(effects)
    except ValueError as exc:
        raise Incompatible('无法确认音高设置', 'unknown') from exc
    if rate != 1 or (value and (value[1] or value[2])):
        raise Incompatible('变速、变调或共振峰处理需要完整渲染')


def _guard_inputs(doc):
    # capture_video_graph moves the audible owner's pitch off the picture
    # track. Check the detached original too, before the v1 picture guard.
    from ..playback.clip_pitch import KEY

    def picture(clip):
        fx = clip.get('effects', {})
        if not isinstance(fx, dict):
            raise Incompatible('无法确认画面设置', 'unknown')
        if KEY not in fx:
            return clip
        _dry_audio({KEY: fx[KEY]}, clip.get('playback_rate', 1))
        return dict(clip, effects={k: v for k, v in fx.items() if k != KEY})

    for lane in doc.get('audio_tracks', ()):
        for clip in lane.get('clips', ()):
            _dry_audio(clip.get('effects', {}), clip.get('playback_rate', 1))
    return dict(doc, video_tracks=[dict(lane, clips=[picture(c) for c in lane.get('clips', ())])
                                  for lane in doc.get('video_tracks', ())])


def _check_schema(graph):
    common = {'id', 'asset_id', 'source_in_ms', 'source_out_ms', 'timeline_in_ms',
              'timeline_out_ms', 'playback_rate', 'enabled'}
    video = common | {'audio_enabled', 'transform', 'effects'}
    audio = common | {'stream_index', 'linked_video_clip_id', 'link_group_id', 'gain_db', 'effects'}
    transform = {'position_x', 'position_y', 'scale_x', 'scale_y', 'rotation',
                 'opacity', 'anchor_x', 'anchor_y', 'fit_mode'}
    known = {'media_pool', 'audio_mix', 'clip_transitions', 'canvas_background', 'chapter_bar',
             'video_tracks', 'audio_tracks', 'width', 'height', 'fps', 'duration_ms'}
    if graph.keys() - known:
        raise Incompatible('工程包含未知画面或音频设置', 'unknown')
    lane = {'id', 'name', 'clips', 'enabled', 'muted', 'soloed', 'locked', 'z_index', 'kind'}
    mix = {'track_id', 'audio_track_id', 'track_name', 'clip_id', 'asset_id', 'source_path',
           'audio_unprobed', 'audio_clip_id', 'stream_index', 'stream_start_ms', 'timeline_in_ms',
           'timeline_out_ms', 'source_in_ms', 'source_out_ms', 'audio_envelopes', 'playback_rate',
           'gain_db', 'project_gain_db', 'audio_enabled', 'track_muted', 'audio_only',
           'audio_only_source', 'primary_media'}
    for row in graph.get('audio_mix', ()):
        _dry_audio(row.get('effects', {}), row.get('playback_rate', 1))
        if row.keys() - mix - {'effects'}:
            raise Incompatible('混音包含未知字段', 'unknown')
    for key, allowed in (('video_tracks', video), ('audio_tracks', audio)):
        for track in graph.get(key, ()):
            extra = {'linked_video_track_id', 'stream_ordinal'} if key == 'audio_tracks' else set()
            if track.keys() - lane - extra:
                raise Incompatible('轨道包含未知字段', 'unknown')
            if track.get('soloed'):
                raise Incompatible('独奏轨道由完整引擎处理')
            for clip in track['clips']:
                if clip.keys() - allowed or clip.get('transform', {}).keys() - transform:
                    raise Incompatible('片段包含未知字段', 'unknown')
                effects = clip.get('effects', {})
                if key == 'audio_tracks':
                    _dry_audio(effects, clip.get('playback_rate', 1))
                elif not isinstance(effects, dict) or effects.keys() - {'blendMode', 'chromaKey'}:
                    raise Incompatible('蒙版、关键帧或其他画面效果需要完整渲染', 'unknown')
                elif (effects.get('blendMode', 'normal') != 'normal'
                      or not isinstance(effects.get('chromaKey', {}), dict)
                      or effects.get('chromaKey', {}).get('enabled')):
                    raise Incompatible('混合或抠像需要完整渲染')


def display_requires_advanced(project):
    """Check effective language-layer recipes, including per-cue sparse patches."""
    from ..caption_style.bilingual_layout import project_display_cues
    from ..caption_style.style_recipe import route_recipe
    from ..caption_style.style_resolution import recipe_for_cue
    for cue in project_display_cues(project, project.cues):
        recipe = recipe_for_cue(project.style_recipes, cue)
        if recipe and route_recipe(recipe).engine != 'native':
            return True
    return False


def _accepted_shadow(job):
    context = job.export_context
    return (context.get('delivery_mode') == 'auto' and context.get('advanced_display')
            and context.get('accept_soft_shadow_ass') is True and bool(job.ass_path))


def _verify_soft_shadow(data):
    """Authorize only the one visual difference documented for the v1 rescue renderer."""
    from ..projects.studio_project import SubtitleProject
    from ..caption_style.bilingual_layout import project_display_cues
    from ..caption_style.style_recipe import route_recipe
    from ..caption_style.style_resolution import recipe_for_cue
    known_shadow = {'blur', 'blur_radius', 'color', 'enabled', 'offset_x', 'offset_y',
                    'opacity', 'spread', 'strength'}
    def check_shadow(recipe):
        for section in ('effects', 'outline'):
            shadow = (recipe.get(section) or {}).get('shadow')
            if shadow and (not isinstance(shadow, dict) or shadow.keys() - known_shadow):
                raise Incompatible('无法确认字影的附加效果', 'unknown')

    # Validation canonicalizes the shadow dictionary and drops unknown attributes.
    # Inspect these before loading, including private per-language style patches.
    for recipe in data.get('style_recipes', {}).values():
        check_shadow(recipe)
    for cue in data.get('cues', ()):
        appearance = cue.get('appearance_override') or {}
        for override in (appearance, *(appearance.get('language_layers') or {}).values()):
            for key in ('_recipe_base', '_recipe_patch'):
                if override.get(key):
                    check_shadow(override[key])
    project = SubtitleProject.from_dict(data)
    seen = False
    for cues in (project.cues, project_display_cues(project, project.cues)):
        for cue in cues:
            recipe = recipe_for_cue(project.style_recipes, cue)
            if not recipe:
                continue
            check_shadow(recipe)
            route = route_recipe(recipe)
            motion = recipe.get('motion', {})
            if (motion.get('mode', 'none') != 'none' or motion.get('preset', 'none') != 'none'
                    or any((motion.get(k) or {}).get('type', 'none') != 'none' for k in ('entry', 'exit'))
                    or recipe.get('wordHighlight', {}).get('mode', 'none') != 'none'):
                raise Incompatible('字幕动画需要完整渲染')
            if route.engine != 'native':
                if route.reasons != ('capability shadow requires full: soft glyph shadow',):
                    raise Incompatible('除柔化字影外还有其他高级效果，需要完整渲染', 'visible_difference')
                seen = True
    if not seen:
        raise Incompatible('无法确认柔化字影设置', 'unknown')


def _verified_ass(job):
    raw = Path(job.ass_path).read_bytes() if job.ass_path else b''
    expected = job.export_context.get('ass_sha256')
    if expected and hashlib.sha256(raw).hexdigest() != expected:
        raise ExportFailure('导出字幕文件已改变，请重新创建任务', stage='prepare_project', category='input_media')
    return raw


def _bundled_faces():
    # Application fonts registered in Qt do not follow us into FFmpeg.
    # Only accept aliases read from the bytes we actually ship to libass.
    from ..caption_style.font_metadata import read_faces
    names = set()
    for font in (ROOT / 'assets/fonts').glob('*'):
        if font.suffix.lower() in ('.ttf', '.ttc', '.otf'):
            try:
                names.update(name.casefold() for face in read_faces(str(font)) for name in face.aliases)
            except (ValueError, OSError):
                continue
    return names


def plan(job):
    """Pure selection over a detached, already projected document and frozen ASS."""
    s, graph = job.settings, job.video_graph
    if not graph or not job.export_project_data:
        raise Incompatible('缺少导出快照', 'unknown')
    if job.export_context.get('advanced_display') and not _accepted_shadow(job):
        raise Incompatible('字幕有柔化字影或其他高级效果', 'visible_difference')
    if job.start_seconds or round((job.duration_seconds or 0) * 1000) != graph['duration_ms']:
        raise Incompatible('指定范围由完整引擎处理')
    if (s.container != 'mp4' or s.codec != 'h264' or s.quality_mode not in {'vbr', 'limited'}
            or (s.encoder, s.preset) not in {('libx264', 'medium'), ('h264_nvenc', 'p4')}
            or s.profile or s.level or s.gop or s.b_frames != -1 or s.pixel_format != 'yuv420p'
            or s.font_directory or job.export_context.get('preserve_audio_streams')):
        raise Incompatible('快速引擎需要 MP4、H.264 均衡、VBR、默认配置和像素格式')
    if (s.width and (s.width, s.height) != (graph['width'], graph['height'])) or (
            s.fps and s.fps != graph['fps']):
        raise Incompatible('调整分辨率或帧率需要完整渲染')
    if s.audio_codec != 'none' and (s.audio_codec != 'aac' or s.audio_bitrate_kbps != 192
            or s.audio_sample_rate not in (0, 48000) or s.audio_channels not in (0, 2)):
        raise Incompatible('快速引擎支持 AAC 192 kbps 双声道或无音频')
    _check_schema(graph)
    bridge = _adapter()
    try:
        doc = bridge._inputs(job.export_project_data)
        bridge._guard(doc)
        if _accepted_shadow(job):
            _verify_soft_shadow(job.export_project_data)
        payload = bridge._plan(dict(graph, audio_mix=[]) if s.audio_codec == 'none' else graph)
    except bridge.Unsupported as exc:
        if '素材离线' in str(exc):
            raise ExportFailure(str(exc), stage='prepare_project', category='input_media') from exc
        raise Incompatible(str(exc)) from exc
    raw = _verified_ass(job)
    ass = raw.decode('utf-8-sig').replace('\r\n', '\n')
    if doc.get('cues') and not any(row.startswith('Dialogue:') for row in ass.splitlines()):
        raise ExportFailure('导出字幕缺少正文，请重新创建任务', stage='prepare_project', category='input_media')
    for cue in doc.get('cues', ()):
        style = cue.get('appearance_override') or {}
        if any(row.get('font_file') for row in (style, *(style.get('language_layers') or {}).values())):
            raise Incompatible('外置字体需要完整渲染')
    if ass:
        from PySide6.QtGui import QFontDatabase
        families = {name.casefold(): name for name in QFontDatabase.families()}
        bundled = None
        for row in ass.splitlines():
            if row.startswith('Style:'):
                family = row.split(',')[1].strip()
                # ASS stores full face names too. Qt lists family and style separately.
                if family.casefold() not in families and not any(
                    base in families and face in {s.casefold() for s in QFontDatabase.styles(families[base])}
                    for i, char in enumerate(family) if char == ' '
                    for base, face in [(family[:i].casefold(), family[i+1:].casefold())]
                ):
                    if bundled is None:
                        bundled = _bundled_faces()
                    if family.casefold() not in bundled:
                        raise Incompatible('无法确认字幕字体 ' + family, 'unknown')
        if any(x.get('font_file') for x in doc.get('styles', ())) or r'\fn' in ass:
            raise Incompatible('外置或逐字切换字体需要完整渲染')
    payload.update(ass=ass, encoder=s.encoder, bitrate_k=s.bitrate_kbps, maxrate_k=s.max_bitrate_kbps)
    if (len(payload['audio']) > 64 or not 1 <= payload['duration_ms'] <= 86400000
            or not 1 <= payload['bitrate_k'] <= payload['maxrate_k'] <= 500000
            or any(size % 2 or not 16 <= size <= 8192 for size in (payload['width'], payload['height']))
            or any(not -120 <= c['gain_db'] <= 60 for lane in payload['audio'] for c in lane)):
        raise Incompatible('轨道数、尺寸、响度、时长或码率超出快速引擎限制')
    return payload


def _probe_origins(ffmpeg, payload, cancelled):
    if payload['ass']:
        result = _run_probe([str(worker_path()), '--studio-build-info'], timeout=5,
                            cancelled=cancelled, purpose='studio font support')
        try:
            info = json.loads(result.stdout)
        except ValueError:
            info = None
        if (result.returncode or not isinstance(info, dict) or info.get('role') != 'render'
                or info.get('studio_fonts') is not True):
            raise Incompatible('当前快速引擎不能确认随附字幕字体', 'unknown')
    probe = Path(ffmpeg).with_name('ffprobe.exe' if os.name == 'nt' else 'ffprobe')
    for index, asset in enumerate(payload['assets']):
        result = _run_probe([str(probe), '-v', 'error', '-protocol_whitelist', 'file',
            '-show_entries', 'format=format_name,start_time:stream=codec_type,start_time',
            '-of', 'json', asset['path']], timeout=12, cancelled=cancelled)
        if result.returncode:
            cuts = payload['video'] + [c for lane in payload['audio'] for c in lane]
            start = min(c['start'] for c in cuts if c['asset'] == index)
            raise ExportFailure(f"不能读取素材 {asset['path']}（时间轴 {start} ms）{result.stderr[-500:]}",
                                stage='prepare_project', category='input_media')
        info = json.loads(result.stdout)
        if info['format']['format_name'] == 'wav':
            continue
        for item in [info['format'], *info['streams']]:
            if item.get('codec_type', 'video') not in ('video', 'audio'):
                continue
            # Worker v1 can trim a non-zero video origin exactly when it falls on
            # its frame grid and every source cut starts at or after that frame.
            if item.get('codec_type') == 'video' and 'start_time' in item:
                offset = float(item['start_time']) * payload['fps']
                if (offset >= 0 and abs(offset - round(offset)) < .001
                        and all(c['source'] * payload['fps'] >= 1000 * offset - .01
                                for c in payload['video'] if c['asset'] == index)):
                    continue
            if 'start_time' not in item or float(item['start_time']) != 0:
                raise Incompatible('源文件时间戳有偏移或未知', 'unknown')


def failure_kind(error):
    if isinstance(error, InterruptedError):
        return 'cancelled'
    if isinstance(error, ExportFailure):
        return error.evidence['category']
    text = str(error).lower()
    for kind, tokens in (
        ('disk_full', ('no space left', 'disk full', 'os error 112', '磁盘空间不足', 'disk quota')),
        ('input_media', ('invalid data', 'outside stream', 'asset changed', 'corrupt', 'error while decoding')),
        ('encoder', ('nvenc', 'no capable devices', 'cannot load nvcuda')),
        ('capability', ('use advanced renderer', 'unsupported rotation', 'ambiguous audio',
                        'ambiguous video', 'unknown timestamp', 'missing audio', 'missing video')),
        ('command_length', ('winerror 206', 'os error 206')),
    ):
        if any(token in text for token in tokens):
            return kind
    return 'worker_exit'


def _execute(ffmpeg, payload, folder, progress, cancelled):
    snapshot = folder / 'plan.json'
    snapshot.write_text(json.dumps(payload, ensure_ascii=False, allow_nan=False), encoding='utf-8')
    movie = folder / 'movie.mp4'
    env = dict(os.environ, TWOBYTE_RENDER_PIPE='1', TWOBYTE_RENDER_FONTS=str(ROOT / 'assets/fonts'),
               PATH=str(Path(ffmpeg).resolve().parent) + os.pathsep + os.environ.get('PATH', ''))
    if cancelled and cancelled():
        raise InterruptedError('已取消导出')
    # The engine starts FFmpeg itself. One job object ends both, also when this program is killed.
    proc = popen_hidden_subprocess([str(worker_path()), str(snapshot), str(movie)], purpose='studio fast engine', own_process_tree=True,
                                   cwd=folder, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    events = queue.SimpleQueue()

    def drain():
        try:
            for row in proc.stdout:
                events.put(row)
        finally:
            events.put(None)

    reader = threading.Thread(target=drain, daemon=True)
    reader.start()
    done, error, last = False, '', time.monotonic()
    try:
        while True:
            if cancelled and cancelled():
                raise InterruptedError('已取消导出')
            try:
                row = events.get(timeout=.1)
            except queue.Empty:
                if time.monotonic() - last > 200:
                    raise RuntimeError('快速引擎未响应，可重试')
                continue
            if row is None:
                break
            last = time.monotonic()
            try:
                item = json.loads(row)
            except ValueError:
                error = row.decode('utf-8', 'replace')[-1000:]
                continue
            if item['event'] == 'error':
                error = item['message']
            elif item['event'] == 'done':
                done = True
            elif progress and item['event'] == 'progress' and item['stage'] == 'encode':
                progress(export_progress('encode', message='快速编码中…',
                    frame=str(item['frames']),
                    out_time_us=int(item['frames'] * 1_000_000 / payload['fps']),
                    duration_seconds=payload['duration_ms'] / 1000))
        if proc.wait(timeout=5) or not done or not movie.is_file():
            reason = error or f'快速引擎退出（{proc.returncode}），可重新开始导出'
            kind = failure_kind(reason)
            if kind == 'capability':
                raise Incompatible(reason)
            if kind == 'input_media':
                cuts = payload['video'] + [c for lane in payload['audio'] for c in lane]
                reason += '\n' + '\n'.join(
                    f"{a['path']}，首次使用 {min(c['start'] for c in cuts if c['asset'] == i)} ms"
                    for i, a in enumerate(payload['assets']))
            raise ExportFailure(reason, stage='encode', category=kind,
                                encoder=payload['encoder'], retry_cpu=kind == 'encoder')
        return movie
    finally:
        try:
            proc.stdin.close()  # managed pipe EOF cancels the whole worker group
        except OSError:
            pass
        try:
            proc.wait(timeout=4)
        except subprocess.TimeoutExpired:
            stop_process_tree(proc)
        reader.join(timeout=2)
        if not reader.is_alive():       # closing a pipe under a read waits for that read
            proc.stdout.close()


def _render_worker(ffmpeg, job, payload, progress, cancelled):
    from .export_validation import validate_output, output_validation_options, publish_output
    output = Path(job.output_path).resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    with scratch_folder('.studio-fast-', output.parent) as work:
        from .export_performance import export_phase
        with export_phase('rust_encode_and_mux'):
            staged = _execute(ffmpeg, payload, Path(work), progress, cancelled)
        if progress:
            progress(export_progress('validate', message='检查成片…'))
        metadata = validate_output(ffmpeg, staged, duration=job.duration_seconds, fps=payload['fps'],
            cancelled=cancelled, preview_path=job.completion_preview_path, **output_validation_options(job))
        metadata['audio_plan'] = 'mix' if payload['audio'] else 'AUDIO_NONE'
        metadata['actual_encoder'] = payload['encoder']
        publish_output(staged, output, job, metadata, cancelled=cancelled)
    return output


@record_completion
def render_studio_job(ffmpeg, job, runner, *, advanced=False, progress=None, cancelled=None, trace=None):
    from .export_run_log import note_export
    mode = job.export_context.get('delivery_mode')
    route = 'advanced' if advanced else 'native'
    from .export_delivery_status import observe_space
    progress = observe_space(job, progress)
    if job.settings.incremental:
        from .delta_export import fallback
        from dataclasses import replace
        reason = '高级合成需要完整渲染' if advanced else '当前画面效果无法独立分段'
        fallback(job, reason if mode == 'full' else '仅适用于完整进阶渲染')
        if mode != 'full':
            job = replace(job, settings=replace(job.settings, incremental=False))
    from .export_validation import verify_source_versions
    verify_source_versions(job)
    if job.export_context.get('ass_sha256'):
        raw = _verified_ass(job)
        if job.settings.incremental:
            from .export_checkpoints import preserve_ass
            preserve_ass(job, raw)
        del raw
    output = Path(job.output_path).resolve()
    graph = job.video_graph or {}
    sources = [job.media_path, job.ass_path, job.export_context.get('project_path')]
    sources.extend(a.get('canonical_source') for a in graph.get('media_pool', ()))
    sources.extend(a.get('source_path') for a in graph.get('audio_mix') or ())
    for source in filter(None, sources):
        if output == Path(source).resolve() or (output.exists() and Path(source).exists()
                                                and output.samefile(source)):
            raise ValueError('不能覆盖输入素材或工程')

    def record(engine, status, reason):
        decision = dict(mode=mode, engine=engine, status=status, reason=reason,
                        fallback=mode == 'auto' and engine in ('native', 'advanced'))
        job.completion_metadata['studio_route'] = decision
        job.export_context['studio_route'] = decision
        note_export('studio_route', decision)
        if trace:
            trace('studio_route', decision)

    if mode in ('auto', 'rust'):
        validate_export_config(job)
        if Path(job.output_path).exists() and not job.overwrite_existing:
            raise FileExistsError(job.output_path)
        if cancelled and cancelled():
            raise InterruptedError('已取消导出')
        try:
            if advanced and not _accepted_shadow(job):
                raise Incompatible('柔化字影、动画或高级字幕需完整渲染', 'visible_difference')
            if os.environ.get('TWOBYTE_DISABLE_RUST_RENDER') == '1' or not worker_path().is_file():
                raise Incompatible('快速引擎未启用或未安装')
            try:
                payload = plan(job)
                _probe_origins(ffmpeg, payload, cancelled)
            except (KeyError, TypeError, IndexError, ImportError, FileNotFoundError, subprocess.TimeoutExpired) as exc:
                raise Incompatible('无法确认快速引擎兼容性 ' + str(exc), 'unknown') from exc
            if _accepted_shadow(job):
                record('rust', 'accepted_soft_shadow_ass', '已同意本次使用救援 ASS 字影，边缘不保留原有柔化')
            else:
                record('rust', 'native', '快速引擎支持当前设置和效果，素材由引擎复核')
            if progress:
                progress(export_progress('prepare_project', stage_label='快速引擎', encoder=payload['encoder']))
            from ..playback.unified_render import enabled as unified_enabled
            if unified_enabled():
                from .unified_export import record as record_wgpu
                record_wgpu(job, trace, 'rust-render', 'direct worker accepts the original graph')
            return _render_worker(ffmpeg, job, payload, progress, cancelled)
        except Incompatible as exc:
            if mode == 'rust':
                record('stopped', exc.status, str(exc))
                raise ValueError(f'快速导出不可用。{exc}。请选择智能导出。') from exc
            record(route, exc.status, str(exc))
        except Exception as exc:
            record('stopped', failure_kind(exc), str(exc)[:500])
            raise
    else:
        record(route, 'native', '按指定的导出方式处理')
    if cancelled and cancelled():
        raise InterruptedError('已取消导出')
    if mode == 'auto':
        check_native_fallback(ffmpeg, job)
    # No call back into this router from either renderer, including internal retries.
    kwargs = dict(progress=progress, cancelled=cancelled)
    if trace is not None:
        kwargs['trace'] = trace
    result = runner(ffmpeg, job, **kwargs)
    if (job.settings.incremental and job.completion_metadata.get('published_monotonic')
            and 'encoded' not in job.completion_metadata.get('delta', {})):
        # Unsupported routes may only have a frozen ASS, never a SegmentIndex.
        from .export_checkpoints import discard_pending
        discard_pending(job)
    return result


def check_native_fallback(ffmpeg, job):
    """Input grouping belongs to the native command builder, after stream resolution."""
    if not Path(ffmpeg).is_file():
        raise FileNotFoundError(f'未找到完整引擎 {ffmpeg}')


@contextmanager
def bounded_command(command):
    """Keep large filter graphs out of CreateProcess, including raster audio."""
    if os.name != 'nt' or len(subprocess.list2cmdline(command).encode('utf-16-le')) < 60000:
        yield command
        return
    with tempfile.TemporaryDirectory(prefix='studio-filters-') as work:
        compact = list(command)
        for index, arg in enumerate(command[:-1]):
            if arg in ('-filter_complex', '-vf', '-af') and len(command[index+1]) > 256:
                path = Path(work) / f'{index}.txt'
                path.write_text(command[index+1], encoding='utf-8')
                compact[index:index+2] = ['-/' + arg[1:], str(path)]
        check_command_length(compact)
        yield compact


def check_command_length(command):
    units = len(subprocess.list2cmdline(command).encode('utf-16-le')) // 2 + 1
    if units > 32767:
        raise ExportFailure(f'导出命令超出 Windows 限制（{units} / 32767）。请缩短素材路径或分段导出。',
                            stage='prepare_project', category='command_length')
