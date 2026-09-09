"""Background, lossless seek indexes for recordings without random access.

Only completed and validated files become playable. GUI requests do no disk
work; originals and project paths are preserved, and failure uses the source.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import queue
import subprocess
import threading

from .processes import run_hidden_subprocess


class IndexedMediaCache:
    def __init__(self, root=None):
        configured = root or os.environ.get('TWOBYTEASR_SEEK_CACHE_ROOT')
        self.root = Path(configured) if configured else Path(os.environ.get("LOCALAPPDATA", Path.home())) / "2ByteASR/cache/media/seek"
        self._ready = {}
        self._requested = set()
        self._queue = queue.Queue()
        self._lock = threading.Lock()
        self._thread = None
        self.errors = {}

    def resolve(self, source: str) -> str:
        source = str(source)
        if not source.lower().endswith(".flv"):
            return source
        with self._lock:
            if source not in self._requested:
                self._requested.add(source)
                self._queue.put(source)
                if self._thread is None:
                    self._thread = threading.Thread(target=self._run, name="studio-seek-index", daemon=True)
                    self._thread.start()
            return self._ready.get(source, source)

    def _run(self):
        while True:
            source = self._queue.get()
            try:
                target = self._prepare(Path(source))
                with self._lock:
                    self._ready[source] = str(target)
            except Exception as exc:
                self.errors[source] = str(exc)
            finally:
                self._queue.task_done()

    def _prepare(self, source: Path) -> Path:
        from .audio_engine import studio_ffmpeg_path
        ffmpeg = studio_ffmpeg_path()
        ffprobe = ffmpeg.with_name("ffprobe.exe" if os.name == "nt" else "ffprobe")
        stat = source.stat()
        key = hashlib.sha256(f"seek-v1|{source}|{stat.st_size}|{stat.st_mtime_ns}".encode()).hexdigest()[:32]
        folder = self.root / key
        target, manifest = folder / "indexed.mkv", folder / "ready.json"
        if target.is_file() and manifest.is_file():
            return target
        folder.mkdir(parents=True, exist_ok=True)
        partial = folder / f"index-{os.getpid()}.partial.mkv"

        def probe(path):
            result = run_hidden_subprocess(
                [str(ffprobe), "-v", "error", "-show_entries", "format=start_time,duration:stream=codec_type,start_time",
                 "-of", "json", str(path)], capture_output=True, timeout=90, purpose="validate seek index")
            if result.returncode:
                raise RuntimeError("Cannot validate seek index")
            return json.loads(result.stdout)

        try:
            original = probe(source)
            result = run_hidden_subprocess(
                [str(ffmpeg), "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
                 "-copyts", "-start_at_zero", "-i", str(source), "-map", "0:v:0?", "-map", "0:a:0?",
                 "-c", "copy", "-avoid_negative_ts", "disabled", str(partial)],
                stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=1800, purpose="prepare FLV seek index")
            if result.returncode:
                raise RuntimeError("FLV index preparation failed")
            indexed = probe(partial)
            old_format, new_format = original['format'], indexed['format']
            old_start, new_start = float(old_format.get('start_time', 0)), float(new_format.get('start_time', 0))
            if abs(float(old_format['duration']) - old_start - (float(new_format['duration']) - new_start)) > .2:
                raise RuntimeError("Seek index duration mismatch")
            old_streams = {s['codec_type']: float(s.get('start_time', old_start))-old_start for s in original['streams']}
            new_streams = {s['codec_type']: float(s.get('start_time', new_start))-new_start for s in indexed['streams']}
            if old_streams.keys() != new_streams.keys() or any(abs(t-new_streams[k]) > .05 for k,t in old_streams.items()):
                raise RuntimeError("Seek index stream timing mismatch")
            os.replace(partial, target)
            manifest.write_text(json.dumps({'source':str(source),'size':stat.st_size,'mtime_ns':stat.st_mtime_ns}), encoding="utf-8")
            return target
        finally:
            partial.unlink(missing_ok=True)


GLOBAL_INDEXED_MEDIA = IndexedMediaCache()
