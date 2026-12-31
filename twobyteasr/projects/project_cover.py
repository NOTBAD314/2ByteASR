"""Project covers: which picture to take a frame from, and a queue that fills in missing ones.

The frame itself is written by ``StudioProjectController._ensure_project_cover``
(``preview/project-cover.jpg`` next to the project). This module has no Qt
dependency: the recognition worker, the project library and Home all use it.

2026-12-08 (user: projects often show only the grey CC placeholder):
- the library started at most two cover jobs and dropped every further project;
- a project whose first source is missing or has no picture never tried the
  other clips in its media pool;
- Home's recent cards never asked for a missing cover.
"""
from __future__ import annotations

import json
import os
import subprocess
import threading
from collections import deque
from pathlib import Path
from types import SimpleNamespace

AUDIO_ONLY_SUFFIXES = frozenset({'.mp3', '.m4a', '.aac', '.wav', '.flac', '.ogg', '.opus', '.wma'})


def canonical_cover(project_path) -> Path:
    from ..system.studio_mode import daily
    if daily() or os.environ.get("TWOBYTEASR_PORTABLE_RC1") == "1":
        import hashlib
        from ..runtime_paths import user_data_root
        key = hashlib.sha256(str(Path(project_path).resolve()).casefold().encode()).hexdigest()
        return user_data_root() / "covers" / key / "project-cover.jpg"
    return Path(project_path).resolve().parent / 'preview' / 'project-cover.jpg'


def ffmpeg_path() -> Path:
    """The same ffmpeg the workbench plays and exports with (bundled, or on PATH from source)."""
    from ..playback.audio_engine import studio_ffmpeg_path
    return Path(studio_ffmpeg_path())


def seek_candidates(duration_ms) -> list[float]:
    """Where to take the frame: about 1% in (1–90 s), then the very first frame.

    A clip shorter than the first position, or one whose seek fails, still has
    a first frame.
    """
    duration = max(0.0, float(duration_ms or 0) / 1000.0)
    first = min(90.0, max(1.0, duration / 100.0))
    if duration and first >= duration:
        first = 0.0
    return [first, 0.0] if first > 0 else [0.0]


def cover_sources(project) -> list[tuple[Path, int]]:
    """Existing sources that may have a picture, the project's main source first.

    ``project`` is a project or a summary stand-in with ``media.path`` /
    ``media.duration_ms`` and optionally ``media_pool`` (assets, or mappings
    read from the project file).
    """
    rows: list[tuple[Path, int]] = []
    seen: set[str] = set()

    def add(source, duration, has_video=None, offline=False):
        text = str(source or '').strip()
        if not text or offline or has_video is False:
            return
        path = Path(text)
        key = os.path.normcase(text)
        if key in seen or path.suffix.lower() in AUDIO_ONLY_SUFFIXES:
            return
        seen.add(key)
        try:
            if not path.is_file():
                return
        except OSError:
            return
        rows.append((path, int(duration or 0)))

    media = getattr(project, 'media', None)
    pool = list(getattr(project, 'media_pool', None) or [])

    def field(asset, name, default=None):
        return asset.get(name, default) if isinstance(asset, dict) else getattr(asset, name, default)

    main = str(getattr(media, 'path', '') or '')
    main_asset = next((asset for asset in pool
                       if os.path.normcase(str(field(asset, 'canonical_source', '') or '')) == os.path.normcase(main)), None)
    add(main, getattr(media, 'duration_ms', 0),
        (field(main_asset, 'video_metadata') or {}).get('has_video') if main_asset is not None else None)
    for asset in pool:
        add(field(asset, 'canonical_source', ''), field(asset, 'duration_ms', 0),
            (field(asset, 'video_metadata') or {}).get('has_video'), bool(field(asset, 'offline', False)))
    return rows


NO_PICTURE_SOURCES: set[tuple] = set()


def picture_key(media: Path) -> tuple:
    try:
        stat = media.stat()
        return str(media), stat.st_size, stat.st_mtime_ns
    except OSError:
        return str(media), None, None


def media_has_no_picture(project, media: Path) -> bool:
    """Audio recordings, and sources ffmpeg already found no picture in, are not tried (again)."""
    if media.suffix.lower() in AUDIO_ONLY_SUFFIXES:
        return True
    assets = list(getattr(project, 'media_pool', None) or [])

    def metadata(asset):  # assets, or mappings read straight from the project file
        return (asset.get('video_metadata') if isinstance(asset, dict) else asset.video_metadata) or {}
    if assets and all(metadata(asset).get('has_video') is False for asset in assets):
        return True
    return picture_key(media) in NO_PICTURE_SOURCES


def write_project_cover(project_path, project, *, run=None, timeout: float = 20) -> Path | None:
    """Write ``preview/project-cover.jpg`` from the project's picture; None when there is none.

    Safe on any thread and in the recognition worker. ``run`` is the hidden
    subprocess runner (tests replace it).
    """
    project_path = Path(project_path)
    if run is None:
        from ..system.processes import run_hidden_subprocess as run
    cover = canonical_cover(project_path)
    preview_dir = cover.parent
    if cover.is_file() and cover.stat().st_size > 1024:
        # This helper runs on the existing cover worker. QImage decoding
        # is thread-safe; a large corrupt JPEG must not count as cached.
        try:
            from PySide6.QtGui import QImage
            valid = not QImage(str(cover)).isNull()
        except ImportError:
            valid = True
        if valid:
            return cover
    # 2026-12-08: the path used to be built from this file's location, which
    # does not exist in a packaged install; use the workbench's own ffmpeg.
    try:
        ffmpeg = ffmpeg_path()
    except Exception:  # noqa: BLE001 - e.g. runtime paths not initialised in a tool script
        ffmpeg = Path(__file__).resolve().parents[2] / "tools" / "ffmpeg" / "bin" / "ffmpeg.exe"
    if not ffmpeg.is_file():
        return None
    # The main source first; when it is missing or has no picture, the
    # first usable clip of the media pool.
    sources = [(media, duration) for media, duration in cover_sources(project)
               if not media_has_no_picture(project, media)]
    if not sources:
        return None
    preview_dir.mkdir(parents=True, exist_ok=True)
    import tempfile
    def version(path):
        try:
            stat=path.stat();return stat.st_ino,stat.st_size,stat.st_mtime_ns
        except OSError:return None
    project_version,cover_version=version(project_path),version(cover)
    descriptor,name=tempfile.mkstemp(prefix='.project-cover-',suffix='.jpg',dir=preview_dir)
    os.close(descriptor);temporary=Path(name)
    try:
        written = False
        for media, duration_ms in sources[:3]:
            for seek_seconds in seek_candidates(duration_ms):
                # mkstemp left an empty file: a seek past the end "succeeds"
                # and writes nothing, which must not become the cover.
                temporary.unlink(missing_ok=True)
                result = run(
                    [str(ffmpeg), '-hide_banner', '-loglevel', 'error', '-y',
                     '-ss', f'{seek_seconds:.3f}', '-i', str(media), '-frames:v', '1',
                     '-vf', 'scale=640:360:force_original_aspect_ratio=decrease,pad=640:360:(ow-iw)/2:(oh-ih)/2',
                     '-q:v', '3', str(temporary)],
                    purpose='ffmpeg project cover',capture_output=True,timeout=timeout)
                if result.returncode != 0 and 'does not contain any stream' in str(getattr(result, 'stderr', '') or ''):
                    NO_PICTURE_SOURCES.add(picture_key(media))
                    break  # no picture in this source at any position
                try:
                    written = result.returncode == 0 and temporary.stat().st_size > 0
                except OSError:
                    written = False
                if written:
                    break
            if written:
                break
        if not written:return None
        if version(project_path)!=project_version or version(cover)!=cover_version:return None
        if cover_version is None:
            try:os.link(temporary,cover)  # atomic no-replace if a user supplied a cover meanwhile
            except FileExistsError:return None
            except OSError:
                if os.name!='nt':raise
                try:os.rename(temporary,cover)  # Windows rename never overwrites an existing file
                except FileExistsError:return None
        else:
            os.replace(temporary,cover)
        return cover
    finally:
        temporary.unlink(missing_ok=True)


def summary_project(project_path, summary=None):
    """A light stand-in of the project for a cover job: main source and media pool only."""
    from .project_summary import JsonProjection, read_project_summary
    import mmap
    summary = dict(summary or {})
    project_path = Path(project_path)
    stamp = project_path.stat()
    if not summary.get('source_media') or summary.get('_file_version') != (stamp.st_size, stamp.st_mtime_ns):
        summary.update(read_project_summary(project_path))
    source = str(summary.get('source_media') or '')
    pool = []
    try:
        available = bool(source) and Path(source).is_file()
    except OSError:
        available = False
    if not available:
        # Only now is the pool worth reading (a few short records of the file).
        try:
            with project_path.open('rb') as stream:
                with mmap.mmap(stream.fileno(), 0, access=mmap.ACCESS_READ) as data:
                    payload, _ = JsonProjection(data).project(3 if data[:3] == b'\xef\xbb\xbf' else 0,
                                                              {'media_pool': True})
            pool = [row for row in payload.get('media_pool') or [] if isinstance(row, dict)]
        except (OSError, ValueError):
            pool = []
    return SimpleNamespace(media=SimpleNamespace(path=source, duration_ms=int(summary.get('duration_ms') or 0)),
                           media_pool=pool)


def record_project_cover(project_path, cover, *, settings_path=None) -> bool:
    """Store ``cover_path`` on the project's library record. GUI thread (it owns that file)."""
    from .studio_project import studio_settings_path
    settings = Path(settings_path) if settings_path else studio_settings_path()
    from ..storage.studio_settings import update_settings

    def mutate(payload):
        records = payload.get('recent_projects', []) if isinstance(payload, dict) else []
        wanted = os.path.normcase(os.path.abspath(str(project_path)))
        changed = False
        for record in records:
            if (isinstance(record, dict) and os.path.normcase(os.path.abspath(str(record.get('path', '')))) == wanted
                    and record.get('cover_path') != str(cover)):
                record['cover_path'] = str(cover)
                changed = True
        return changed

    return update_settings(settings, mutate, required=False)


class CoverQueue:
    """At most ``limit`` cover jobs at a time; every other request waits its turn.

    ``submit(key, work, done)``: ``work()`` runs on a worker thread and returns
    the cover path or ''. ``done(key, cover)`` is then called on that worker
    thread (callers hand over to their own thread, e.g. by a Qt signal). A key
    that is running or waiting is not queued twice; every asker is still told.
    """

    def __init__(self, limit: int = 2):
        self.limit = max(1, int(limit))
        self._lock = threading.Lock()
        self._pending: deque = deque()
        self._listeners: dict[str, list] = {}
        self._running = 0
        self._held = False

    def hold(self) -> None:
        """Start nothing new until ``release``: the program is starting and needs the disk itself."""
        with self._lock:
            self._held = True

    def release(self) -> None:
        with self._lock:
            self._held = False
        for _slot in range(self.limit):
            self._pump()

    def keys(self) -> set[str]:
        with self._lock:
            return set(self._listeners)

    def submit(self, key, work, done) -> bool:
        """Queue ``work`` for ``key``; False when it is already queued (``done`` is still called)."""
        key = str(key)
        with self._lock:
            if key in self._listeners:
                self._listeners[key].append(done)
                return False
            self._listeners[key] = [done]
            self._pending.append((key, work))
        self._pump()
        return True

    def _pump(self) -> None:
        while True:
            with self._lock:
                if self._held or self._running >= self.limit or not self._pending:
                    return
                key, work = self._pending.popleft()
                self._running += 1
            threading.Thread(target=self._run, args=(key, work), daemon=True,
                             name='project-cover-backfill').start()

    def _run(self, key, work) -> None:
        cover = ''
        try:
            cover = str(work() or '')
        except Exception:  # noqa: BLE001 - a cover is optional; the placeholder stays
            cover = ''
        with self._lock:
            self._running -= 1
            listeners = self._listeners.pop(key, [])
        for done in listeners:
            try:
                done(key, cover)
            except Exception:  # noqa: BLE001 - the receiver may be gone (window closed)
                pass
        self._pump()


# One queue for the whole application: the library and Home never run more than
# two ffmpeg cover jobs between them.
COVER_QUEUE = CoverQueue(2)


def make_cover(project_path, summary=None) -> str:
    """Worker-thread body of a backfill job: summary stand-in → frame. Returns the cover path or ''."""
    try:
        return str(write_project_cover(project_path, summary_project(project_path, summary)) or '')
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
        return ''


__all__ = ['AUDIO_ONLY_SUFFIXES', 'COVER_QUEUE', 'CoverQueue', 'NO_PICTURE_SOURCES', 'canonical_cover', 'cover_sources',
           'ffmpeg_path', 'make_cover', 'media_has_no_picture', 'picture_key', 'record_project_cover',
           'seek_candidates', 'summary_project', 'write_project_cover']
