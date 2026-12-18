"""Transactional stem jobs and non-destructive timeline binding."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from types import SimpleNamespace
from uuid import uuid4

from . import vocal_studio_bridge as bridge
from ..runtime_paths import get_runtime_paths

POOL = ThreadPoolExecutor(max_workers=1, thread_name_prefix='studio-local-audio')
LABELS = {'vocal': ('🟢', '人声', '#30ae83'), 'other': ('🟣', '背景声', '#a37dd6'),
          'music': ('🔵', '音乐', '#518cec'), 'sfx': ('🟠', '音效', '#e49a42'), 'audio': ('🔷', '提取音轨', '#50a9bf')}


def submit(operation, *, progress=None, timeout=3600):
    stop = Event()
    control = bridge.JobControl(stop.is_set, progress, timeout)
    return POOL.submit(operation, control), stop.set


@dataclass(frozen=True)
class Stems:
    key: str
    mode: str
    engine: str
    frames: int
    files: dict
    cached: bool = False

    @property
    def duration_ms(self):
        return round(self.frames / 48)


def _manifest(result):
    return {'key': result.key, 'mode': result.mode, 'engine': result.engine, 'rate': bridge.RATE,
            'frames': result.frames, 'roles': list(bridge.ROLES[result.mode])}


def _read(folder, key, mode, engine):
    data = json.loads((folder / 'stems.json').read_text(encoding='utf8'))
    frames = int(data['frames'])
    result = Stems(key, mode, engine, frames, {role: folder / (role + '.wav') for role in bridge.ROLES[mode]}, True)
    if data != _manifest(result) or not all(bridge.pcm_geometry(path) == (48000, 2, 24, frames) for path in result.files.values()):
        raise ValueError('分轨清单或 PCM 已损坏')
    return result


def _cache_hit(folder, key, mode, engine):
    try:
        generation = (folder / (key + '.ref')).read_text(encoding='ascii')
        if len(generation) == 64 and all(char in '0123456789abcdef' for char in generation):
            key = generation
            generation = (folder / (key + '.ref')).read_text(encoding='ascii')
        if len(generation) == 32 and all(char in '0123456789abcdef' for char in generation):
            return _read(folder / (key + '.' + generation), key, mode, engine)
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return None


def _publish_ref(root, key, value, work):
    marker = work / (key + '.ref')
    marker.write_text(value, encoding='ascii')
    os.replace(marker, root / marker.name)


def lane_source_identity(layers):
    files = sorted({str(layer['source_path']) for layer in layers})
    return bridge.digest([layers, [bridge.file_identity(path) for path in files]])


def render_lane(layers, start_ms, end_ms, work, control, *, dialogue=False):
    from ..exports.audio_export import compile_audio_mix
    if end_ms <= start_ms or start_ms < 0:
        raise ValueError('无效的工程区间')
    ffmpeg = bridge.media_tool('ffmpeg')
    job = SimpleNamespace(start_seconds=start_ms / 1000, duration_seconds=(end_ms - start_ms) / 1000)
    clean = [{**layer, 'project_gain_db': 0.} for layer in layers]
    rate, channels = (16000 if dialogue else 48000), 2
    inputs, filters, label = compile_audio_mix(ffmpeg, job, clean, input_offset=0, sample_rate=rate,
                                                channels=channels, audio_only=True, audio_verified=True)
    if not label:
        raise ValueError('所选音轨在此区间没有声音片段')
    graph_file = work / 'lane.graph'
    graph_file.write_text(';'.join(filters), encoding='utf8')
    target = work / ('analysis.f32' if dialogue else 'input.wav')
    fmt = ['-f', 'f32le'] if dialogue else ['-c:a', 'pcm_s24le', '-rf64', 'auto']
    control.run([ffmpeg, '-nostdin', '-v', 'error', '-xerror', *inputs, '-filter_complex_threads', '1', '-/filter_complex',
                 str(graph_file), '-map', label, '-ar', str(rate), '-ac', str(channels), *fmt, str(target)], work)
    expected = (end_ms - start_ms) * (rate // 1000)
    aligned = (target.stat().st_size == expected * channels * 4 if dialogue
               else bridge.pcm_geometry(target) == (rate, channels, 24, expected))
    if not aligned:
        raise ValueError('轨道渲染与工程时钟不一致')
    return target, expected


def stem_loudness(path, columns, control):
    """The loudest sample in each of ``columns`` equal parts of a stem, 0 to 1 (from the top byte of its PCM)."""
    import numpy as np
    (_rate, _channels, _bits, frames), start, _length = bridge._pcm_layout(path)
    data = np.memmap(path, np.int8, 'r', start, (frames, 6))
    edges = np.linspace(0, frames, columns + 1).astype(np.int64)
    loud = np.zeros(columns, np.float32)
    for index in range(columns):
        if not index % 64:
            control.check()
        part = data[edges[index]:max(edges[index] + 1, edges[index + 1]), 2::3]
        if part.size:
            loud[index] = max(int(part.max()), -int(part.min())) / 128
    return loud


class SeparationService:
    def __init__(self, *, runtime=None, cache_root=None):
        self.runtime = runtime or bridge.discover()
        self.cache_root = Path(cache_root or (get_runtime_paths().cache_root / 'vocal-studio')).resolve()

    def submit(self, source, *, progress=None, timeout=3600, **options):
        return submit(lambda control: self.separate(source, control=control, **options), progress=progress, timeout=timeout)

    def separate(self, source=None, *, mode='fast', start_ms=0, end_ms=None, stream_index=0, layers=None, control=None):
        control = control or bridge.JobControl()
        control.check()
        engine = self.runtime.engine(mode)
        if layers is not None and end_ms is None:
            raise ValueError('工程音轨需要明确结束时间')
        def identity():
            return lane_source_identity(layers) if layers is not None else bridge.file_identity(source)
        before = identity()
        signature = self.runtime.identities[mode]
        request_key = bridge.digest(['stems-v1', before, mode, engine, signature, start_ms, end_ms, stream_index])
        root = self.cache_root
        hit = _cache_hit(root, request_key, mode, engine)
        if hit:
            control.progress(100, '复用已校验的分轨')
            return hit
        root.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=root, prefix='job-') as temporary:
            work = Path(temporary)
            control.progress(3, '正在解码指定音轨')
            if layers is not None:
                original, frames = render_lane(layers, start_ms, end_ms, work, control)
            else:
                original, frames = bridge.prepare_pcm(Path(source).resolve(), work, control, stream_index=stream_index,
                                                      start_ms=start_ms, end_ms=end_ms)
            key = bridge.digest(['pcm-stems-v1', mode, engine, signature, bridge.pcm_fingerprint(original, control)])
            hit = _cache_hit(root, key, mode, engine)
            if hit:
                if identity() != before:
                    raise ValueError('源素材在解码期间发生变化')
                control.check()
                _publish_ref(root, request_key, key, work)
                control.progress(100, '复用相同 PCM 的已校验分轨')
                return hit
            output = work / 'external'
            output.mkdir()
            control.progress(12, '正在本地处理：' + engine)
            bridge.separate_pcm(self.runtime, original, frames, mode, output, work, control)
            if identity() != before:
                raise ValueError('源素材在分离期间发生变化')
            staged = work / 'verified'
            staged.mkdir()
            for role in bridge.ROLES[mode]:
                (output / f'input_{role}.wav').rename(staged / (role + '.wav'))
            result = Stems(key, mode, engine, frames, {})
            (staged / 'stems.json').write_text(json.dumps(_manifest(result)), encoding='utf8')
            report = output / 'input_separation.json'
            if report.is_file():
                report.rename(staged / 'diagnostics.json')
            generation = uuid4().hex
            folder = root / (key + '.' + generation)
            control.check()
            staged.rename(folder)
            _publish_ref(root, key, generation, work)
            _publish_ref(root, request_key, key, work)
            control.progress(100, '已校验所有分轨')
            return replace(_read(folder, key, mode, engine), cached=False)


def persist_stems(result, project_path, control=None):
    if not project_path:
        raise ValueError('请先保存工程，再落轨')
    control = control or bridge.JobControl()
    path = Path(project_path).resolve()
    preferred = path.parent / (path.stem + '.stems') / result.key
    if preferred.exists():
        return _read(preferred, result.key, result.mode, result.engine)
    preferred.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=preferred.parent) as temporary:
        staged = Path(temporary) / 'stems'
        staged.mkdir()
        for role, source in result.files.items():
            control.check()
            with source.open('rb') as reader, (staged / (role + '.wav')).open('xb') as writer:
                while block := reader.read(2**20):
                    control.check()
                    writer.write(block)
        (staged / 'stems.json').write_text(json.dumps(_manifest(result)), encoding='utf8')
        _read(staged, result.key, result.mode, result.engine)
        control.check()
        try:
            staged.rename(preferred)
        except OSError:
            if not preferred.is_dir():
                raise
    return _read(preferred, result.key, result.mode, result.engine)


def bind_stems_command(project, result, *, start_ms=0, source_lane=None):
    from ..projects.studio_project import AudioClip, AudioTrack, MediaAsset
    from ..timeline.studio_media_commands import media_graph_command
    if start_ms < 0 or not result.duration_ms:
        raise ValueError('无效分轨区间')
    result = _read(next(iter(result.files.values())).parent, result.key, result.mode, result.engine)
    end_ms = start_ms + result.duration_ms

    def mutate(working):
        if source_lane is not None:
            owner = next((track for track in working.audio_tracks if track.id == source_lane), None)
            from ..timeline.studio_track_gain import audio_track_locked
            if owner is None or audio_track_locked(working, source_lane):
                raise ValueError('原音轨已锁定或不存在')
            if any(row['source'] == source_lane and row['end'] > start_ms and row['start'] < end_ms
                   and any(lane.id in row['lanes'] for lane in working.audio_tracks)
                   for row in working.studio_state.get('audio_stem_replacements', ())):
                raise ValueError('此音轨区间已有分轨，请先撤销旧的落轨')
        added = []
        for role, path in result.files.items():
            symbol, label, color = LABELS[role]
            if role == 'vocal' and result.mode == 'three':
                label = '对白'
            asset_id, lane_id, clip_id = (uuid4().hex for _ in range(3))
            working.media_pool.append(MediaAsset(asset_id, str(path), label + '.wav', duration_ms=result.duration_ms,
                video_metadata={'has_video': False}, audio_metadata={'has_audio': True, 'sample_rate': 48000,
                    'channels': 2, 'stem_role': role, 'color': color, 'pcm_frames': result.frames, 'stem_key': result.key}))
            clip = AudioClip(clip_id, asset_id, 0, result.duration_ms, start_ms, end_ms)
            working.audio_tracks.append(AudioTrack(lane_id, symbol + ' ' + label, [clip], z_index=len(working.audio_tracks)))
            added.append(lane_id)
        state = working.studio_state
        if source_lane is not None:
            state.setdefault('audio_stem_replacements', []).append({'source': source_lane, 'lanes': added, 'start': start_ms, 'end': end_ms})
        else:
            state['audio_master_mode'] = 'mix_all'
    return media_graph_command(project, '落入独立音轨 · ' + bridge.MODES[result.mode], mutate)
