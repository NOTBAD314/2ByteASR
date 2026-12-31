"""Crash records for the existing closed-GOP exporter.

Work files are private to a request. A receipt is written *after* its media
has been closed, checked and flushed. Neither a queue percentage nor a file
left by FFmpeg can authorize reuse. Rebuild the dependencies on every run.
"""
from __future__ import annotations

from dataclasses import asdict
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shutil
import threading
import uuid

from ..storage.atomic_files import replace_atomic, write_bytes_atomic
from ..system.cache_identity import checksum, file_revision
from .export_validation import _check_cancelled, verify_source_versions

RESERVE = 512 * 1024**2
_DIGEST = re.compile('[a-f0-9]{64}')
_TOKEN = re.compile('[a-f0-9]{32}')
_OWNED = re.compile(r'(?:plan\.(?:json|backup)|captions\.ass|(?:[0-9]{1,5}|audio)\.(?:json|bin)|[a-f0-9]{32}\.tmp)')


def unavailable_reason(job, *, resolved=False):
    """Describe the actual protection boundary before inviting a restart."""
    settings = job.settings
    context = job.export_context
    if settings.output_kind == 'audio':
        return '整条音轨连续编码，不能分段拼接'
    if context.get('delivery_mode') in ('auto', 'smart', 'rust', 'lossless'):
        return '智能、高速或直拷路线没有独立断点，续算请选完整进阶渲染'
    if not settings.incremental:
        return '未开启断点续算，连续编码需从头开始'
    if settings.container not in ('mp4', 'mov') or settings.codec != 'h264':
        return '断点续算只支持 H.264 的 MP4 或 MOV'
    if settings.encoder not in ('libx264', 'h264_nvenc', 'auto'):
        return '断点续算仅支持 x264 或 NVIDIA H.264 编码器'
    if context.get('damage_recovery'):
        return '损坏素材需要连续解码，不能独立拼接'
    versions = context.get('source_versions') or {}
    if any(str(v).startswith('bytes:') for v in versions.get('files', {}).values()):
        return '素材卷没有稳定的文件版本，不能在编码期间安全确认换档'
    if resolved:
        if job.composition_resolved or context.get('advanced_display') or context.get('effects_prepared'):
            return '该合成或动画需要跨段状态，不能独立编码'
        if context.get('native_windows') or context.get('static_cuda') or context.get('transition_cuda'):
            return '本次显卡合成复用前后帧，没有可独立校验的断点'
        if not job.duration_seconds or settings.fps <= 0:
            return '无法确定输出帧时钟'
        return '当前时间映射或编码路线没有独立分段保证'
    return ''


def has_output(job):
    """Planning may precede a destination. Only a named output owns a journal."""
    path = getattr(job, "output_path", None)
    if not isinstance(path, (str, os.PathLike)):
        return False
    name = Path(path).name.strip()
    return name not in ("", ".", "..")


def segment_root(job):
    from ..projects.studio_project import studio_data_root
    ctx = job.export_context
    scope = [ctx.get('project_path') or getattr(job, 'media_path', None), ctx.get('output_collection_id')]
    if not has_output(job):
        if not scope[0]:
            raise ValueError('规划缓存需要工程或素材路径')
        # Do not steal a rendering job's publication ticket, index or pending data.
        scope.append('planning-only-v1')
    return studio_data_root() / 'cache' / 'export-segments-v1' / checksum(scope)


def _token(job):
    if not has_output(job):
        raise ValueError('尚未选择输出文件，不能使用续算断点')
    ctx = job.export_context
    return checksum([ctx.get('job_id') or ctx.get('queue_job_id'), job.output_path])[:32]


def preserve_ass(job, data):
    """Own the exact compiled program. An export preview cache can be evicted."""
    if data and job.settings.incremental and has_output(job) and job.export_context.get('ass_sha256'):
        path = segment_root(job) / 'pending' / _token(job) / 'captions.ass'
        if Path(job.ass_path) != path:
            write_bytes_atomic(path, data)


def recovery_ass(job):
    """Never replace a modified or external file. Only bind our own identical copy."""
    source = job.ass_path
    if not source or not has_output(job) or Path(source).is_file() or not job.settings.incremental:
        return source
    path = segment_root(job) / 'pending' / _token(job) / 'captions.ass'
    if path.is_file() and sha256(path.read_bytes()).hexdigest() == job.export_context.get('ass_sha256'):
        return str(path)
    return source


def _write(path, body):
    content = json.dumps([body, checksum(body)], separators=(',', ':'), allow_nan=False)
    write_bytes_atomic(path, content.encode('ascii'))


def _read(path, limit=4096):
    try:
        with path.open('rb') as stream:
            data = stream.read(limit + 1)
        if len(data) <= limit:
            body, digest = json.loads(data)
            if isinstance(body, dict) and checksum(body) == digest:
                return body
    except (OSError, TypeError, ValueError, OverflowError, RecursionError):
        pass
    return {}


def _receipt(folder, name):
    entry = _read(folder / (name + '.json'))
    if (entry.get('part') != name or type(entry.get('size')) is not int or entry['size'] <= 0
            or not all(isinstance(entry.get(k), str) and _DIGEST.fullmatch(entry[k])
                       for k in ('key', 'sha256'))):
        return {}
    return entry


def _file(root, folder, entry):
    return (root / (entry['key'] + '.bin') if entry.get('shared') is True
            else folder / (entry['part'] + '.bin'))


def _remove(folder):
    # Never take a filesystem target from a receipt. Leave unknown files and
    # reparse points alone. An interrupted cleanup is harmless.
    try:
        if folder.resolve() != folder.absolute():
            return
        for child in folder.iterdir():
            if _OWNED.fullmatch(child.name) and not child.is_symlink():
                child.unlink(missing_ok=True)
        folder.rmdir()
    except OSError:
        pass


def discard_pending(job):
    if job.settings.incremental and has_output(job):
        try:
            folder = segment_root(job) / 'pending' / _token(job)
        except OSError:
            return  # Cleanup never invalidates a successful publication.
        _remove(folder)


def pending_summary(job):
    """Read small receipts only. A fresh render still hashes every byte it copies."""
    if not job.settings.incremental or not has_output(job):
        return {}
    root = segment_root(job)
    folder = root / 'pending' / _token(job)
    plan = _read(folder / 'plan.json', 4 * 1024**2) or _read(folder / 'plan.backup', 4 * 1024**2)
    spans = plan.get('parts')
    if (plan.get('version') != 1 or plan.get('id') != _token(job)
            or plan.get('revision') != job.export_context.get('project_revision')
            or not isinstance(spans, list) or not 0 < len(spans) <= 20000):
        return {}
    frames = done = 0
    try:
        available = {e.name[:-5] for e in folder.iterdir() if e.name.endswith('.json')}
    except OSError:
        return {}
    total = 0
    for i, span in enumerate(spans):
        if (not isinstance(span, list) or len(span) != 2 or not all(type(n) is int for n in span)
                or span[0] != total or not total < span[1] <= 100_000_000):
            return {}
        total = span[1]
        if str(i) in available and _present(folder, root, str(i), span, plan):
            done += 1
            frames += span[1] - span[0]
    audio = _present(folder, root, 'audio', None, plan)
    return dict(completed_segments=done, total_segments=len(spans), checkpoint_frames=frames,
                total_frames=total, audio_ready=int(audio), encoder=plan.get('encoder', ''),
                checkpoint_percent=round(frames * 100 / total, 1))


def _present(folder, root, name, span, plan):
    entry = _receipt(folder, name)
    if not entry or entry.get('span') != span or entry.get('plan') != plan.get('signature'):
        return False
    try:
        path = _file(root, folder, entry)
        if path.stat().st_size != entry['size']:
            return False
        if file_revision(path) == entry['file_version']:
            return True
        # Publishing the complete index can change a hard link's change
        # time just before a crash. Only count it after verifying its bytes.
        shared = root / (entry['key'] + '.bin')
        if not entry.get('shared') and path.samefile(shared):
            from ..system.cache_identity import digest_file
            return digest_file(path) == entry['sha256']
        return False
    except (OSError, KeyError):
        return False


def check_video(path, metadata, count, rate):
    """A standalone AVC run must actually begin on a random access sample."""
    from .mp4_frame_clock import regular_video_samples
    from .parallel_video_export import NativeSegmentMismatch
    import av
    valid = metadata.get('codec_name') == 'h264' and regular_video_samples(path, path.stat().st_size, rate, count)
    if valid:
        with av.open(str(path), timeout=10) as mux:
            stream, = mux.streams.video
            first = next((p for p in mux.demux(stream) if p.size), None)
            # FFprobe's fallback may lack the parameter-set hash. Always
            # compare the exact decoder configuration before packet copy.
            if stream.codec_context.extradata:
                metadata['parameters'] = sha256(stream.codec_context.extradata).hexdigest()
            valid = (len(mux.streams) == 1 and stream.start_time == 0 and stream.codec_context.extradata
                     and first is not None and first.is_keyframe and first.pts == 0 and first.dts is not None)
    if not valid:
        raise NativeSegmentMismatch('分段缺少独立首帧或时间戳不完整，不能安全拼接')


def check_audio(path, duration):
    """Audio is one finished track. Never splice separately primed AAC chunks."""
    import av
    with av.open(str(path), timeout=10) as mux:
        if (not mux.streams.audio or len(mux.streams.audio) != len(mux.streams)
                or not mux.duration or abs(mux.duration / av.time_base - duration) > .15
                or not any(p.size for p in mux.demux(audio=0))):
            raise RuntimeError('连续音轨不完整，不能用于续算')


class CheckpointJournal:
    def __init__(self, index, job):
        self.root = index.root
        self.job = job
        self.token = _token(job)
        self.folder = self.root / 'pending' / self.token
        self.folder.mkdir(parents=True, exist_ok=True)
        ctx = job.export_context
        self.parts = index.parts
        self.lock = threading.Lock()
        self.start_attempt()
        self.encoder = job.settings.encoder
        self.cancelled = index.cancelled
        header = dict(version=1, id=self.token, revision=ctx.get('project_revision'),
                      sources=ctx.get('source_versions'), subtitle=index.ass,
                      settings=asdict(job.settings), encoder=self.encoder, parts=index.parts,
                      dependencies=index.base, audio_key=index.keys['audio'],
                      mapping=checksum([job.start_seconds, job.duration_seconds, job.edit_segments]),
                      effects=checksum(ctx.get('_delta_transition')))
        self.signature = checksum(header)
        for filename in ('plan.json', 'plan.backup'):
            _write(self.folder / filename, dict(header, signature=self.signature))
        # A newly submitted edit can still borrow matching windows of the
        # interrupted request. Only a recomputed, exact window key may match.
        last = self.folder.parent / 'last.json'
        previous = _read(last).get('token')
        self.previous = None
        if previous != self.token and isinstance(previous, str) and _TOKEN.fullmatch(previous):
            self.previous = self.folder.parent / previous
        _write(last, {'token': self.token})

    def start_attempt(self):
        # Resource backoff may start another pool for the very same plan.
        # Receipts on disk remain usable, live counters and file handles do not.
        self.ready = {}
        self.working = {}
        self.frames = self.copied = 0

    def verify_working(self):
        from .parallel_video_export import SourceChanged
        for name, (path, revision) in self.working.items():
            _check_cancelled(self.cancelled)
            if file_revision(path) != revision:
                raise SourceChanged(f'临时编码段 {name} 已改变，停止发布。请从已验证的断点重试。')

    def find(self, name, key):
        for folder in (self.folder, self.previous):
            if folder is None:
                continue
            entry = _receipt(folder, name)
            span = list(self.parts[int(name)]) if name != 'audio' else None
            if entry and entry['key'] == key and entry.get('span') == span:
                yield entry, _file(self.root, folder, entry)

    def commit(self, name, key, path, *, restored=None):
        """Publish this one result independently of other workers and final mux."""
        from .delta_export import transfer
        _check_cancelled(self.cancelled)
        verify_source_versions(self.job)
        revision = file_revision(path)
        size = path.stat().st_size
        target = self.folder / (name + '.bin')
        shared = False
        digest = None
        if restored:
            entry, cached = restored
            shared = cached == self.root / (key + '.bin')
            if shared or cached == target:
                target = cached
                digest = entry['sha256']
        if not digest:
            if shutil.disk_usage(self.folder).free < size + RESERVE:
                raise OSError('断点缓存所在磁盘空间不足，已保留完成段。请释放空间后继续。')
            tmp = self.folder / (uuid.uuid4().hex + '.tmp')
            try:
                with tmp.open('xb') as out:
                    digest = transfer(path, self.cancelled, out)
                    out.flush()
                    os.fsync(out.fileno())
                if tmp.stat().st_size != size:
                    raise OSError('断点缓存写入不完整')
                replace_atomic(tmp, target)
            finally:
                tmp.unlink(missing_ok=True)
        span = self.parts[int(name)] if name != 'audio' else None
        if file_revision(path) != revision:
            raise OSError('临时编码段在保存期间发生变化，已停止发布。')
        entry = dict(part=name, span=span, key=key, size=size, sha256=digest, file_version=file_revision(target),
                     shared=shared, plan=self.signature)
        _write(self.folder / (name + '.json'), entry)
        with self.lock:
            self.working[name] = path, revision
            duplicate = name in self.ready
            self.ready[name] = entry
            if duplicate:
                return
            if span:
                self.frames += span[1] - span[0]
                self.copied += int(bool(restored))

    def stage(self, name, temp):
        """Promote already flushed bytes to the complete P9 index without copying twice."""
        entry = self.ready.get(name)
        if not entry:
            return None
        path = _file(self.root, self.folder, entry)
        try:
            if file_revision(path) != entry['file_version']:
                return None
            if not entry['shared']:
                os.link(path, temp)
            return dict(key=entry['key'], sha256=entry['sha256'])
        except OSError:
            return None

    def progress(self):
        with self.lock:
            audio = int('audio' in self.ready)
            done = len(self.ready) - audio
            total = self.parts[-1][1]
            return dict(completed_segments=done, total_segments=len(self.parts), reused_segments=self.copied,
                        encoded_segments=done-self.copied, checkpoint_frames=self.frames, total_frames=total,
                        checkpoint_percent=round(100*self.frames/total, 1), audio_ready=audio,
                        encoder=self.encoder, recovery_mode='segments')

    def published(self):
        _remove(self.folder)
