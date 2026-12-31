"""Local-only Vocal Studio discovery, cancellable execution and PCM contracts."""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import shutil
import struct
import subprocess
import time
from contextlib import contextmanager
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path

from ..runtime_paths import get_runtime_paths
from ..system.gpu_room import wanted
from ..system.platform_media import ffmpeg_tool
from ..system.processes import external_python_environment, popen_hidden_subprocess, stop_process_tree

MODES = {'fast': '极速直播', 'quality': '高质量直播', 'general': '通用人声', 'three': '对白 · 音乐 · 音效',
         'experiment': '实验融合', 'extract': '提取独立音轨'}
ROLES = {mode: ('vocal', 'other') for mode in MODES}
ROLES.update(three=('vocal', 'music', 'sfx'), extract=('audio',))
RATE = 48000


def media_tool(name):
    bundled = ffmpeg_tool(name)
    if bundled.is_file():
        return str(bundled)
    installed = shutil.which(name)
    if not installed:
        raise FileNotFoundError(name)
    return installed


def file_identity(path):
    path = Path(path).resolve()
    stat = path.stat()
    return str(path), stat.st_size, stat.st_mtime_ns


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, default=str).encode()).hexdigest()


@dataclass(frozen=True)
class Runtime:
    script: Path
    python: Path
    models: Path
    engines: dict
    reasons: dict
    identities: dict
    device: str = 'auto'
    segment: int | None = None
    site: Path | None = None       # packages installed for the app's own runtime, when that runs it


    def engine(self, mode):
        if mode not in self.engines:
            raise ValueError(self.reasons.get(mode, '未知分离模式：' + str(mode)))
        return self.engines[mode]


def mode_tags(settings):
    """The models each way runs, by Vocal Studio's settings.json."""
    return {'fast': settings.get('fast_models'), 'quality': settings.get('quality_models'), 'three': [settings.get('three_track_model')],
            'general': ['resurrection', 'beta6x'], 'experiment': settings.get('experiment_models'), 'extract': []}


def job_environment(runtime):
    return {'PYTHONPATH': str(runtime.site)} if runtime.site else {}


def discover(*, paths=None, config=None, legacy_root=None, fallback=None, main_python=None):
    from . import vocal_enhancement
    config = config or {}
    standard = (paths or get_runtime_paths()).model_root / 'vocal-studio'
    legacy = Path(legacy_root or Path.home() / 'Documents/Codex/2026-11-27/files-mentioned-by-the-user-vocal')

    def choose(key, candidates, test):
        override = config.get(key) or os.environ.get('TWOBYTEASR_VOCAL_' + key.upper())
        if override:
            return Path(override).expanduser().resolve()
        return next((path for path in candidates if test(path)), candidates[0]).resolve()

    from . import vocal_studio_install
    vocal_studio_install.refresh(standard)      # an update of the app updates the copy it installed
    script = choose('script', [standard / 'vocal_avg_fft.py', standard / 'outputs/vocal-studio/vocal_avg_fft.py',
                               legacy / 'outputs/vocal-studio/vocal_avg_fft.py'], Path.is_file)
    home = script.parent
    python = choose('python', [home / 'runtime/Scripts/python.exe', standard / 'runtime/Scripts/python.exe',
                               standard / 'work/runtime/Scripts/python.exe', home.parent.parent / 'work/runtime/Scripts/python.exe'], Path.is_file)
    site = None
    if not python.is_file():        # installed from inside the app: its own runtime runs it, with a few packages next to it
        if main_python is None:
            from ..system.runtime_registry import resolve_runtime_python
            main_python = lambda: resolve_runtime_python('main')
        main = main_python()
        if main and Path(main).is_file():
            python, site = Path(main), home / 'site'
    try:
        settings, catalog = [json.loads((home / name).read_text(encoding='utf-8-sig')) for name in ('settings.json', 'models.json')]
        if not isinstance(settings, dict) or not isinstance(catalog, dict):
            raise ValueError('配置不是对象')
    except (OSError, ValueError):
        settings, catalog = {}, {}
    candidates = [standard / 'roformer', standard / 'audio-separator-models', standard]
    if settings.get('roformer_dir'):
        candidates.append(home / settings['roformer_dir'])
    candidates.append(Path('C:/tmp/audio-separator-models'))
    models = choose('models', candidates, lambda path: any((path / spec['weights']).is_file() for spec in catalog.values()
                                                           if isinstance(spec, dict) and spec.get('family') == 'roformer' and spec.get('weights')))
    tags = mode_tags(settings)
    tags.pop('extract')
    engines, reasons, identities = {}, {}, {}
    for mode, chosen in tags.items():
        try:
            deps = [python, script, *(home / name for name in ('settings.json', 'models.json', 'models.py', 'timeline.py', 'alignment.py'))]
            if not chosen:
                raise ValueError('未配置此模式模型')
            for tag in chosen:
                spec = catalog[tag]
                model_dir = models if spec['family'] == 'roformer' else home / 'checkpoints' / tag
                deps.append(model_dir / spec['weights'])
                if spec.get('config_sha256'):
                    deps.append(model_dir / spec.get('config', 'config.json'))
                if spec.get('vendor') and not (home / 'vendor' / spec['vendor']).is_dir():
                    raise ValueError('缺少模型代码：' + str(spec['vendor']))
            identities[mode] = digest([file_identity(path) for path in deps])
            engines[mode] = 'vocal-studio'
        except (OSError, KeyError, TypeError, ValueError) as error:
            reasons[mode] = f'{MODES[mode]}不可用：{error}'
    if 'fast' not in engines and (fallback if fallback is not None else vocal_enhancement.assets_present()):
        engines['fast'] = 'htdemucs'
        identities['fast'] = 'htdemucs-44k-stereo-residual-v2'
        reasons.pop('fast', None)
    engines['extract'], identities['extract'] = 'copy', 'extract-48k-s24-copy-v1'      # the track as it is: no model
    device = config.get('device') or os.environ.get('TWOBYTEASR_VOCAL_DEVICE', 'auto')
    segment = config.get('segment') or os.environ.get('TWOBYTEASR_VOCAL_SEGMENT')
    segment = int(segment) if segment else None
    if device not in ('auto', 'cpu', 'cuda') or segment is not None and not 8 <= segment <= 6001:
        raise ValueError('无效的 Vocal Studio 设备或分段长度')
    if device != 'auto' or segment is not None:
        identities = {mode: digest([signature, device, segment]) for mode, signature in identities.items()}
    return Runtime(script, python, models, engines, reasons, identities, device, segment, site)


def build_command(runtime, source, mode, output, work, stream_index=0):
    if runtime.engine(mode) != 'vocal-studio' or stream_index < 0:
        raise ValueError('无效的外部运行时或音流序号')
    return [str(runtime.python), '-B', '-X', 'utf8', '-u', str(runtime.script), str(source), '--mode', mode,
            '--audio-track', str(stream_index), '--out-dir', str(output), '--work-dir', str(work),
            '--roformer-dir', str(runtime.models), '--no-reference',
            *(['--device', runtime.device] if runtime.device != 'auto' else []),
            *(['--segment', str(runtime.segment)] if runtime.segment is not None else [])]


class JobControl:
    def __init__(self, cancel=None, progress=None, timeout=3600):
        self.cancel = cancel
        self.progress = progress or (lambda percent, message: None)
        self.deadline = time.monotonic() + timeout

    def check(self):
        if self.cancel and self.cancel():
            from ..recognition.service import CancelledError
            raise CancelledError('已取消人声处理')
        if time.monotonic() >= self.deadline:
            raise TimeoutError('本地音频任务已超时')
        return False

    @contextmanager
    def without_limit(self):
        """For work that watches its own progress: how long it takes says nothing about whether it hangs."""
        deadline, began = self.deadline, time.monotonic()
        self.deadline = math.inf
        try:
            yield
        finally:
            self.deadline = deadline + time.monotonic() - began

    def run(self, command, work, *, stages=False, extra=None):
        self.check()
        env = external_python_environment()
        env.update(PYTHONDONTWRITEBYTECODE='1', HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1',
                   TEMP=str(work), TMP=str(work), TMPDIR=str(work), **(extra or {}))
        env['PATH'] = str(Path(media_tool('ffmpeg')).parent) + os.pathsep + env.get('PATH', '')
        log = Path(work) / 'process.log'
        with log.open('wb') as output, log.open('rb') as reader:
            process = popen_hidden_subprocess(command, purpose='Vocal Studio local audio', cwd=str(work),
                stdin=subprocess.DEVNULL, stdout=output, stderr=subprocess.STDOUT, env=env, own_process_tree=True)
            pending = b''
            try:
                while process.poll() is None:
                    self.check()
                    if stages:
                        pending += reader.read(65536)
                        *lines, pending = pending.split(b'\n')
                        for line in lines:
                            match = re.search(rb'\[([1-4])/4\]', line)
                            if match:
                                self.progress(12 + 18 * int(match[1]), line.decode('utf-8', 'replace').strip())
                        pending = pending[-4096:]
                    time.sleep(.06)
                self.check()
                if process.returncode:
                    reader.seek(max(0, log.stat().st_size - 1800))
                    details = reader.read().decode('utf-8', 'replace').strip()
                    raise RuntimeError(f'音频子进程退出 {process.returncode}：{details}')
            finally:
                if process.poll() is None:
                    stop_process_tree(process)
        return log


def _pcm_layout(path):
    size = Path(path).stat().st_size
    with Path(path).open('rb') as stream:
        header = stream.read(12)
        if header[:4] not in (b'RIFF', b'RF64') or header[8:] != b'WAVE':
            raise ValueError('不是 PCM WAV/RF64')
        geometry = large_data = None
        while stream.tell() + 8 <= size:
            name, length = struct.unpack('<4sI', stream.read(8))
            start = stream.tell()
            if name == b'ds64' and length >= 28:
                large_data = struct.unpack('<QQ', stream.read(16))[1]
            elif name == b'fmt ' and length >= 16:
                raw = stream.read(min(40, length))
                codec, channels, rate, _, width, bits = struct.unpack_from('<HHIIHH', raw)
                if codec == 65534 and len(raw) >= 40:
                    codec = struct.unpack_from('<I', raw, 24)[0]
                if codec != 1 or not channels or not rate or bits not in (16, 24, 32) or width != channels * (bits // 8):
                    raise ValueError('无效的整数 PCM 格式')
                geometry = rate, channels, bits, width
            elif name == b'data' and geometry:
                if length == 0xffffffff and large_data is not None:
                    length = large_data
                if length <= 0 or start + length > size or length % geometry[3]:
                    raise ValueError('PCM 数据不完整')
                return geometry[:3] + (length // geometry[3],), start, length
            stream.seek(start + length + length % 2)
    raise ValueError('缺少 PCM 数据块')


def pcm_geometry(path):
    return _pcm_layout(path)[0]


def pcm_fingerprint(path, control):
    geometry, offset, remaining = _pcm_layout(path)
    checksum = hashlib.sha256()
    with Path(path).open('rb') as stream:
        stream.seek(offset)
        while remaining:
            control.check()
            block = stream.read(min(remaining, 2**20))
            if not block:
                raise ValueError('PCM 数据不完整')
            checksum.update(block)
            remaining -= len(block)
    return geometry, checksum.hexdigest()


def _time(stream):
    if stream.get('start_pts') not in (None, 'N/A') and stream.get('time_base'):
        return int(stream['start_pts']) * Fraction(stream['time_base'])
    return Fraction(stream.get('start_time') or '0') if stream.get('start_time') != 'N/A' else Fraction(0)


def prepare_pcm(source, work, control, *, stream_index=0, start_ms=0, end_ms=None):
    if stream_index < 0 or start_ms < 0 or (end_ms is not None and end_ms <= start_ms):
        raise ValueError('音流序号或时间区间无效')
    probe = control.run([media_tool('ffprobe'), '-v', 'error', '-show_streams', '-of', 'json', str(source)], work)
    streams = json.loads(probe.read_text(encoding='utf-8'))['streams']
    audio = [row for row in streams if row['codec_type'] == 'audio']
    if stream_index >= len(audio):
        raise ValueError('所选音流不存在')
    video = next((row for row in streams if row['codec_type'] == 'video' and not row.get('disposition', {}).get('attached_pic')), None)
    offset = round((_time(audio[stream_index]) - _time(video)) * RATE) if video else 0
    filters = ['asetpts=PTS-STARTPTS', 'aresample=48000' + (':async=1:min_hard_comp=0.001:first_pts=0' if video else '')]
    if offset > 0:
        filters.append(f'adelay={offset}S:all=1')
    first = start_ms * 48 + max(0, -offset)
    last = None if end_ms is None else first + (end_ms - start_ms) * 48
    filters.append(f'atrim=start_sample={first}' + (f':end_sample={last}' if last is not None else ''))
    target = Path(work) / 'input.wav'
    control.run([media_tool('ffmpeg'), '-v', 'error', '-nostdin', '-xerror', '-i', str(source), '-map', f'0:a:{stream_index}',
                 '-af', ','.join(filters), '-ar', str(RATE), '-ac', '2', '-c:a', 'pcm_s24le', '-rf64', 'auto', str(target)], work)
    frames = pcm_geometry(target)[3]
    if end_ms is not None and frames != (end_ms - start_ms) * 48:
        raise ValueError('选区超出可解码 PCM 范围')
    return target, frames


def separate_pcm(runtime, source, frames, mode, output, work, control):
    from . import htdemucs_recording
    roles = ROLES[mode]
    if runtime.engine(mode) == 'copy':
        shutil.copyfile(source, output / 'input_audio.wav')
    elif runtime.engine(mode) == 'htdemucs':
        ffmpeg, layout = media_tool('ffmpeg'), ['-f', 's16le', '-ar', '44100', '-ac', '2']
        original, isolated = work / 'original.pcm', work / 'voice.pcm'
        control.run([ffmpeg, '-v', 'error', '-i', str(source), *layout, str(original)], work)
        with control.without_limit():
            htdemucs_recording.separate_recording(original, isolated, work, control, cpu_only=runtime.device == 'cpu')
        target, wav = output / 'input_vocal.wav', ['-c:a', 'pcm_s24le', '-rf64', 'auto']
        control.run([ffmpeg, '-v', 'error', *layout, '-i', str(isolated),
                     '-af', f'aresample=48000,apad,atrim=end_sample={frames}', *wav, str(target)], work)
        control.run([ffmpeg, '-v', 'error', '-i', str(source), '-i', str(target), '-filter_complex',
                     '[1:a]volume=-1[inverse];[0:a][inverse]amix=inputs=2:normalize=0', *wav, str(output / 'input_other.wav')], work)
    else:
        with wanted('vocals'):
            control.run(build_command(runtime, source, mode, output, work / 'model-work'), work, stages=True, extra=job_environment(runtime))
        report = json.loads((output / 'input_separation.json').read_text(encoding='utf-8'))
        decoded = report['timeline']['decoded']
        if (decoded['rate'], decoded['frames']) != (RATE, frames) or report['placement']['wav_start_relative_to_video_samples'] != 0:
            raise ValueError('分离报告与输入 PCM 时钟不符')
        if (report.get('alignment_exported_vocal') or {}).get('status') == 'possible_fixed_lag':
            raise ValueError('检测到固定的分离延迟，拒绝落轨')
    for role in roles:
        if pcm_geometry(output / f'input_{role}.wav') != (RATE, 2, 24, frames):
            raise ValueError('分轨 PCM 不对齐：' + role)
    control.check()
