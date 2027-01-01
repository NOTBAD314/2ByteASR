"""Durable, job-owned evidence captured at actual child-process boundaries."""
from __future__ import annotations

from contextvars import ContextVar
from dataclasses import asdict
from datetime import datetime, timezone
from functools import lru_cache
import json
import hashlib
import os
import subprocess
from pathlib import Path
import threading
import uuid
import time
import traceback
import queue
import re

from ..storage.half_characters import AS_JSON

STREAM_BYTES = 4 * 1024 * 1024
EVENT_BYTES = 16 * 1024 * 1024
_LOG_FILE = re.compile(
    r'manifest\.json|(?:processes|renderer-children)\.jsonl|'
    r'\d+\.(?:(?:stdout|stderr)\.log|encoding\.jsonl)|'
    r'(?:process-)?\d+(?:\.\d+)*\.filter_complex\.txt'
)


_CURRENT = ContextVar('studio_export_log', default=None)


def current_export_log():
    return _CURRENT.get()


@lru_cache(maxsize=16)
def _version(binary, size, mtime_ns):
    from ..system.processes import run_hidden_subprocess
    try:
        result = run_hidden_subprocess([binary, '-version'], purpose='export FFmpeg version',
            capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=5)
        return str(result.stdout or '').splitlines()[0] if result.returncode == 0 else 'unavailable'
    except (OSError, RuntimeError, IndexError, TimeoutError):
        return 'unavailable'
    except subprocess.TimeoutExpired:
        return 'unavailable'


class ExportRunLog:
    def __init__(self, ffmpeg, job):
        from ..projects.studio_project import studio_data_root
        context = job.export_context
        context.pop('failure', None)
        context.pop('last_progress', None)
        context.pop('media_progress', None)
        context['active_stage'] = 'prepare_project'
        context.setdefault('job_id', uuid.uuid4().hex)
        context.setdefault('requested_encoder', job.settings.encoder)
        context.setdefault('requested_settings', asdict(job.settings))
        if 'project_revision' not in context:
            import hashlib
            context['project_revision'] = ('sha256:' + hashlib.sha256(json.dumps(job.export_project_data,
                ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode('utf-8', AS_JSON)).hexdigest()
                if job.export_project_data else 'unavailable')
        # A log name is an internal identifier, never an arbitrary user path.
        identity = ''.join(c for c in str(context['job_id']) if c.isalnum() or c in '-_')[:100]
        root = Path(os.environ.get('TWOBYTEASR_EXPORT_LOG_ROOT') or studio_data_root() / 'logs' / 'exports')
        self._managed = not os.environ.get('TWOBYTEASR_EXPORT_LOG_ROOT')
        self._event_bytes = 0
        self._dropped_events = 0
        self.path = root / (identity or uuid.uuid4().hex) / uuid.uuid4().hex
        self.path.mkdir(parents=True, exist_ok=True)
        context['diagnostics_path'] = str(self.path)
        from .export_probes import ExportProbes
        self.probes = ExportProbes()
        self._lock = threading.RLock()
        self._serial = 0
        self._started = time.monotonic()
        self._process_logs = []
        self.job = job
        from .render_coverage import CoverageLog
        self.coverage = CoverageLog()
        binary = Path(ffmpeg).resolve()
        try:
            stat = binary.stat()
            version = _version(str(binary), stat.st_size, stat.st_mtime_ns)
        except OSError:
            version = 'unavailable'
        # The seam painter later attaches live Cut objects and PTS tables.
        # A shallow copy of the outer context would retain that mutable dict
        # and break the next process receipt, including a fallback attempt.
        public = {k: v for k, v in context.items() if k != '_sample_clocks'}
        if isinstance(public.get('effect_stream'), dict):
            public['effect_stream'] = {k: v for k, v in public['effect_stream'].items() if k != '_sample_clocks'}
        self.manifest = dict(public, ffmpeg_path=str(binary), ffmpeg_version=version,
            input_path=str(job.media_path), output_path=str(Path(job.output_path).resolve()),
            settings=asdict(job.settings), target_video_bitrate_bps=(int(job.settings.bitrate_kbps) * 1000
                if job.settings.quality_mode in {'target', 'limited', 'vbr', 'cbr'} else None),
            max_video_bitrate_bps=(int(job.settings.max_bitrate_kbps) * 1000
                if job.settings.quality_mode in {'limited', 'vbr'} else None))
        import sys
        runtime = dict(executable_path=sys.executable, argv0=sys.argv[0],
            packaged=bool(getattr(sys, 'frozen', False)), module_path=__file__)
        if runtime['packaged']:
            try:
                runtime.update(json.loads((Path(sys.executable).parent/'2byteasr_build.json').read_text(encoding='utf-8')))
            except (OSError, ValueError): runtime['build_metadata'] = 'unavailable'
        self.manifest.update(runtime=runtime, worker_pid=os.getpid(), worker_thread=threading.current_thread().name,
            burn_in=dict(enabled=bool(job.ass_path), cue_count=len((job.export_project_data or {}).get('cues', [])),
                visibility=(job.export_project_data or {}).get('studio_state', {}).get('subtitle_track_visibility', {})))
        self.note('job_started', self.manifest)
        self._save_manifest()

    def _save_manifest(self):
        with self._lock:
            from ..providers.provider_diagnostics import redact_diagnostics
            (self.path / 'manifest.json').write_text(json.dumps(redact_diagnostics(self.manifest),
                ensure_ascii=False, indent=2), encoding='utf-8', errors=AS_JSON)

    def note(self, event, payload):
        from ..providers.provider_diagnostics import redact_diagnostics
        record = dict(timestamp=datetime.now(timezone.utc).isoformat(timespec='milliseconds'),
            job_id=self.job.export_context['job_id'], monotonic_seconds=time.monotonic()-self._started, event=event, payload=payload)
        data = (json.dumps(redact_diagnostics(record), ensure_ascii=False) + '\n').encode('utf8', AS_JSON)
        with self._lock:
            if isinstance(payload, dict):
                self.coverage.observe(event, payload)
                if event in ('static_cuda_failure','static_ffmpeg_cuda_failure','parallel_retry',
                             'transition_cuda_fallback','native_effects_fallback','packet_fallback',
                             'export_route_fallback','packet_table_distrusted','smart_gop_fallback'):
                    self.job.completion_metadata.pop('first_frame_seconds', None)
                    self.job.completion_metadata.pop('first_progress_seconds', None)
                    self.job.completion_metadata.pop('first_frame_basis', None)
            if self._event_bytes + len(data) > EVENT_BYTES:
                self._dropped_events += 1
                return
            with (self.path / 'processes.jsonl').open('ab') as stream:
                stream.write(data)
            self._event_bytes += len(data)

    def process_started(self, command, purpose, process, cwd=None, redirected=None,
                        capture_stdout=True, stderr_merged=False):
        from ..diagnostics.process_diagnostics import _safe_command
        with self._lock:
            self._serial += 1
            identity = f'{self._serial:03d}'
        argv = [str(x) for x in command]
        filter_scripts = self._capture_filter_scripts(argv, identity, getattr(process, 'pid', None), cwd)
        # This receives the exact list passed to Popen, after preview/script rewrites.
        encoder = argv[argv.index('-c:v') + 1] if '-c:v' in argv else None
        encoding = dict(actual_encoder=encoder,
            rate_control=('crf' if '-crf' in argv else 'cq' if any(x in argv for x in ('-cq', '-qp_i', '-global_quality'))
                          else self.job.settings.quality_mode if '-b:v' in argv else None),
            bitrate_argument=(argv[argv.index('-b:v') + 1] if '-b:v' in argv else None),
            maxrate_argument=(argv[argv.index('-maxrate') + 1] if '-maxrate' in argv else None),
            bufsize_argument=(argv[argv.index('-bufsize') + 1] if '-bufsize' in argv else None),
            encoder_rate_control=(argv[argv.index('-rc') + 1] if '-rc' in argv else None))
        self.note('process_started', dict(process_id=identity, phase='start', pid=getattr(process, 'pid', None),
            purpose=purpose, argv=_safe_command(argv), command=_safe_command(argv), cwd=str(cwd or Path.cwd()),
            stdout_payload_logged=capture_stdout, stderr_merged_with_stdout=stderr_merged,
            stdout_log=f'{identity}.stdout.log' if capture_stdout else None,
            stderr_log=f'{identity}.stdout.log' if stderr_merged else f'{identity}.stderr.log',
            filter_scripts=filter_scripts, **encoding))
        final_encoders = {'libx264', 'libx265', 'libaom-av1', 'libsvtav1', 'h264_nvenc', 'hevc_nvenc',
            'av1_nvenc', 'h264_qsv', 'hevc_qsv', 'av1_qsv', 'h264_amf', 'hevc_amf', 'av1_amf',
            'h264_mf', 'hevc_mf', 'av1_mf'}
        if encoder in final_encoders and purpose in {'ffmpeg studio render', 'advanced preview/render child'}:
            self.manifest['last_encoding'] = dict(purpose=purpose, **encoding)
            self.job.completion_metadata.update(actual_encoder=encoder, actual_rate_control=encoding['rate_control'])
            self._save_manifest()
        log=ProcessLog(self, identity, redirected or {}, capture_stdout)
        if encoder in final_encoders and '-progress' in argv:
            from .encoding_observer import EncodingObserver
            from fractions import Fraction
            fps = float(Fraction(argv[argv.index('-r')+1])) if '-r' in argv else self.job.settings.fps
            log.observer = EncodingObserver(self.path/f'{identity}.encoding.jsonl', process.pid,
                fps=fps, duration=self.job.duration_seconds, encoder=encoder,
                context=dict(project=self.job.export_project_data, start_seconds=self.job.start_seconds))
        self._process_logs.append(log)
        if encoder in final_encoders and purpose in {'ffmpeg studio render', 'advanced preview/render child'}:
            from .export_steps import encoder_started
            encoder_started()
        return log

    def _capture_filter_scripts(self, argv, identity, pid, cwd):
        """Retain only files referenced by the actual FFmpeg launch arguments."""
        from ..providers.provider_diagnostics import redact_diagnostics
        evidence = []
        for index, option in enumerate(argv):
            if option not in {'-/filter_complex', '-filter_complex_script'}:
                continue
            argument = argv[index + 1] if index + 1 < len(argv) else None
            record = dict(option=option, argument=argument)
            evidence.append(record)
            if argument is None:
                record['read_error'] = 'Missing filter script argument'
                continue
            try:
                source = Path(argument)
                if not source.is_absolute():
                    source = Path(cwd or Path.cwd()) / source
                source = source.resolve()
                record['resolved_path'] = str(source)
                raw = source.read_bytes()
                record.update(source_sha256=hashlib.sha256(raw).hexdigest(), source_bytes=len(raw))
                saved = redact_diagnostics(raw.decode('utf-8', errors='replace')).encode('utf-8')
                # All writes stay in the job-owned diagnostics directory, regardless of argv paths.
                stem = str(pid) if isinstance(pid, int) and pid >= 0 else f'process-{identity}'
                suffix = '' if len(evidence) == 1 else f'.{len(evidence)}'
                destination = self.path / f'{stem}{suffix}.filter_complex.txt'
                if destination.exists():
                    destination = self.path / f'{stem}.{identity}{suffix}.filter_complex.txt'
                destination.write_bytes(saved)
                record.update(saved_path=str(destination), saved_sha256=hashlib.sha256(saved).hexdigest(),
                    saved_bytes=len(saved), text_encoding='utf-8', redacted=True)
            except (OSError, ValueError) as error:
                record['read_error'] = f'{type(error).__name__}: {error}'
        return evidence

    def finish(self, error=None):
        for log in self._process_logs:
            log.finish()
        from .export_steps import current_steps
        steps = current_steps()
        if steps is not None:
            state = steps.state()
            self.manifest['steps'] = [dict(step=step, seconds=seconds) for step, seconds in state['finished']]
            self.manifest['last_step'] = dict(step=state['step'], seconds=state['step_seconds'])
        failure = None
        if error is not None:
            source = error
            seen = set()
            while id(source) not in seen and not getattr(source, 'evidence', None):
                seen.add(id(source))
                previous = source.__cause__ or source.__context__
                if previous is None:
                    break
                source = previous
            failure = dict(getattr(source, 'evidence', {}))
            if source is not error:
                failure['secondary_error'] = f'{type(error).__name__}: {error}'
            failure.setdefault('stage', self.job.export_context.get('active_stage', 'prepare_project'))
            failure.setdefault('progress', self.job.export_context.get('media_progress') or self.job.export_context.get('last_progress', {}))
            failure.setdefault('encoder', (self.manifest.get('last_encoding') or {}).get('actual_encoder'))
            failure.update(error_type=type(error).__name__, message=str(error),
                traceback=''.join(traceback.format_exception(type(error), error, error.__traceback__)))
            self.job.export_context['failure'] = failure
        self.manifest.update(failure=failure, published=bool(self.job.completion_metadata.get('output_path')))
        coverage = self.coverage.finish(self.job.completion_metadata, failure)
        self.manifest['render_coverage'] = coverage
        self.note('render_coverage', coverage)
        if self.job.export_context.get('preview_warning'):
            self.manifest['preview_warning'] = self.job.export_context['preview_warning']
        self.note('job_finished', dict(error_type=type(error).__name__ if error else None,
            failure=failure, published=self.manifest['published']))
        self.manifest.update(dropped_log_chunks=sum(log.dropped_chunks for log in self._process_logs),
                             dropped_log_events=self._dropped_events,
                             log_write_errors=sum(bool(log.write_error) for log in self._process_logs))
        self._save_manifest()
        # Register only closed diagnostics created by this job. Custom roots belong to the caller.
        if self._managed and all(not log._active for log in self._process_logs):
            from ..storage.storage_service import register_cache
            try:
                for path in self.path.iterdir():
                    if _LOG_FILE.fullmatch(path.name) and not path.is_symlink() and path.is_file():
                        register_cache(path, 'log', producer='studio_export_log')
            except OSError:
                pass  # Accounting cannot turn an already published export into a failure.


class ProcessLog:
    def __init__(self, owner, identity, redirected, capture_stdout=True):
        self.owner, self.identity, self.redirected = owner, identity, redirected
        self.capture_stdout = capture_stdout
        self._streams = {}
        self._queue = queue.Queue(maxsize=1024)
        self._writer = None
        self._guard = threading.Lock()
        self._bytes = {}
        self._active = False
        self._written = {}
        self._finished = False
        self.observer = None
        self._exited = False
        self.dropped_chunks = 0
        self.write_error = None
        self._started = time.monotonic()

    def output(self, channel, value):
        if not value:
            return
        if channel == 'stdout' and not self.capture_stdout:
            return  # Raw video/PCM/image pixels are media payload, never diagnostics.
        text = value.decode('utf-8', errors='replace') if isinstance(value, bytes) else str(value)
        if channel == 'stdout' and self.observer:
            self.observer.feed(text)
        # Pipe readers must keep draining when the disk is slow. Drop whole chunks,
        # never split a secret before redaction. Bound queued bytes as well as count.
        size = len(text.encode('utf8'))
        with self._guard:
            used = self._bytes.get(channel, 0)
            if self._finished or used + size > STREAM_BYTES or self._queue.full():
                self.dropped_chunks += 1
                return
            self._bytes[channel] = used + size
            self._queue.put_nowait((channel, text))
            if not self._active:
                self._active = True
                self._writer = threading.Thread(target=self._write_buffers, name='export-log', daemon=True)
                self._writer.start()

    def _write_buffers(self):
        from ..providers.provider_diagnostics import redact_diagnostics
        while True:
            try:
                item = self._queue.get(timeout=.2)
            except queue.Empty:
                item = None
            if item is None:
                # Release handles and threads between bursts. A late reader may
                # enqueue more output while the process is already exiting.
                for stream in self._streams.values():
                    try:
                        stream.close()
                    except OSError as exc:
                        self.write_error = type(exc).__name__
                self._streams.clear()
                with self._guard:
                    if self._queue.empty():
                        self._active = False
                        return
                continue
            if isinstance(item, threading.Event):
                item.set()
                continue
            channel, text = item
            try:
                data = redact_diagnostics(text).encode('utf8')
                total = self._written.get(channel, 0) + len(data)
                if total > STREAM_BYTES:
                    self.dropped_chunks += 1
                    continue
                stream = self._streams.get(channel)
                if stream is None:
                    stream = (self.owner.path / f'{self.identity}.{channel}.log').open('ab')
                    self._streams[channel] = stream
                stream.write(data)
                stream.flush()
                self._written[channel] = total
            except (OSError, ValueError, RecursionError) as exc:
                self.write_error = type(exc).__name__
                self.dropped_chunks += 1

    def flush(self):
        with self._guard:
            if not self._active or self._queue.full():
                return
            mark = threading.Event()
            self._queue.put_nowait(mark)
        if not mark.wait(timeout=1):
            self.write_error = 'flush_timeout'

    def finish(self):
        if self.observer:
            self.observer.close()
        with self._guard:
            if self._finished:
                return
            self._finished = True
            if self._active and not self._queue.full():
                self._queue.put_nowait(None)
        if self._writer is not None:
            self._writer.join(timeout=3)
            if self._writer.is_alive():
                self.write_error = 'writer_timeout'

    def exited(self, code):
        self._exited=True
        if self.observer:self.observer.close()
        # File redirects (FFV1/decode) are copied before their temp directories disappear.
        for channel, filename in self.redirected.items():
            try:
                if channel == 'stdout' and not self.capture_stdout:
                    continue
                with Path(filename).open('rb') as stream:
                    data = stream.read(STREAM_BYTES + 1)
                    if len(data) > STREAM_BYTES:
                        self.dropped_chunks += 1
                        data = data[:STREAM_BYTES].rpartition(b'\n')[0]
                    self.output(channel, data)
            except (OSError, TypeError):
                pass
        self.flush()
        self.owner.note('process_exited', dict(process_id=self.identity, phase='exit', returncode=code, elapsed_seconds=time.monotonic()-self._started))


class LoggedPipe:
    """Transparent pipe reader; its logger is captured before drain threads start."""
    def __init__(self, stream, log, channel):
        self.stream, self.log, self.channel = stream, log, channel

    def __iter__(self):
        return self

    def __next__(self):
        value = next(self.stream)
        self.log.output(self.channel, value)
        return value

    def readline(self, *args, **kwargs):
        value = self.stream.readline(*args, **kwargs)
        self.log.output(self.channel, value)
        return value

    def read(self, *args, **kwargs):
        value = self.stream.read(*args, **kwargs)
        self.log.output(self.channel, value)
        return value

    def __getattr__(self, name):
        return getattr(self.stream, name)

    def __enter__(self):
        self.stream.__enter__()
        return self

    def __exit__(self, *args):
        return self.stream.__exit__(*args)


def begin_export_log(ffmpeg, job):
    logger = ExportRunLog(ffmpeg, job)
    from .export_steps import current_steps
    steps = current_steps()
    if steps is not None:
        steps.run_log = logger
    return logger, _CURRENT.set(logger)


def end_export_log(logger, token, error=None):
    try:
        logger.finish(error)
    finally:
        _CURRENT.reset(token)


def note_export(event, payload):
    logger = current_export_log()
    if logger is not None:
        logger.note(event, payload)
        if event in {'validation_started','publication_started'}:
            logger.job.export_context['active_stage'] = payload['stage']
        if event == 'render_backend':
            logger.manifest['render_backend'] = payload
            logger._save_manifest()
