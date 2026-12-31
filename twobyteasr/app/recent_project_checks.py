"""Probe recent project paths off the GUI thread, including disconnected shares."""
from collections import deque
from pathlib import Path
import json
import os
import threading
import time

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtGui import QImage, QImageReader


def inspect_entry(path, cover):
    project = Path(path)
    if not project.is_file():
        return False, '', QImage()
    return True, *read_project_cover(project, cover)


def read_project_cover(project, cover=''):
    canonical = Path(project).parent / 'preview' / 'project-cover.jpg'
    candidate = canonical if canonical.is_file() else Path(project).parent / cover if cover else None
    if candidate is None or not candidate.is_file():
        return '', QImage()
    reader = QImageReader(str(candidate))
    reader.setAutoTransform(True)
    size = reader.size()
    if size.width() > 960 or size.height() > 540:      # the home page shows it large
        reader.setScaledSize(size.scaled(960, 540, Qt.AspectRatioMode.KeepAspectRatio))
    return str(candidate), reader.read()


def library_recents(limit=12):
    """Read summaries for the newest files only. Never open an editor or save a project."""
    from ..projects.project_paths import _INTERNAL_PROJECT_DIRS, _internal_project_snapshot
    from ..projects.project_summary import read_project_summary
    from ..projects.studio_project import load_library_index, project_library_root

    root = project_library_root()
    resolved_root = root.resolve()          # index paths are resolved, the setting may not be
    candidates = {Path(key) for key in load_library_index() if Path(key).is_absolute()}
    for folder, dirs, names in os.walk(root):
        dirs[:] = [d for d in dirs if d.casefold() not in _INTERNAL_PROJECT_DIRS]
        candidates.update(Path(folder) / name for name in names if name.lower().endswith(".2byteproj"))
    stamps = []
    for path in candidates:
        if path.suffix.lower() != ".2byteproj" or _internal_project_snapshot(
                path, root if path.is_relative_to(root) else resolved_root):
            continue
        try:
            if path.is_file():
                stamps.append((path.stat().st_mtime_ns, path))
        except (OSError, ValueError):
            continue
    records = []
    for _, path in sorted(stamps, reverse=True):
        try:
            records.append(dict(read_project_summary(path), path=str(path)))
        except (OSError, ValueError, TypeError, AttributeError, IndexError, RecursionError, OverflowError):
            continue
        if len(records) >= limit:
            break
    return records


class RecentChecks(QObject):
    recovered = Signal(object, object)
    done = Signal(object)

    def __init__(self, owner):
        super().__init__(owner)
        self.cache = {}
        self.busy = False
        self.pending = set()
        self._queue = deque()
        self._lock = threading.Lock()
        self._workers = 0
        self._refresh_scheduled = False
        self.done.connect(self._received)
        self.owner = owner
        self.recovered.connect(self._recovered)
        self._library_key = None
        self._library_rows = []
        self._retry_at = 0.

    def fallback(self):
        from ..projects.studio_project import studio_settings_path
        path = studio_settings_path()
        try:
            stamp = path.stat().st_mtime_ns
        except FileNotFoundError:
            stamp = None
        except OSError:
            return []
        key = (path, stamp)
        if key != self._library_key or time.monotonic() >= self._retry_at:
            if key != self._library_key:
                self._library_rows = []
            self._library_key = key
            self._retry_at = float("inf")
            threading.Thread(target=self._scan, args=(key,), daemon=True,
                             name="home-library-recovery").start()
        return self._library_rows

    def _scan(self, key):
        path, stamp = key
        rows = []
        try:
            payload = json.loads(path.read_text("utf-8-sig")) if stamp is not None else {}
            if isinstance(payload, dict) and not payload.get("recent_projects_cleared"):
                rows = library_recents()
        except (OSError, ValueError, TypeError):
            pass
        try:
            self.recovered.emit(key, rows)
        except RuntimeError:
            pass  # owner closed

    def _recovered(self, key, rows):
        if key == self._library_key:
            self._library_rows = rows
            self._retry_at = time.monotonic() + 60
            self._refresh()

    def apply(self, entries):
        now = time.monotonic()
        missing, visible = [], []
        for entry in entries:
            key = entry['path'], entry['cover']
            checked = self.cache.get(key)
            if key not in self.pending and (checked is None or now >= checked[0]):
                missing.append(key)
            if checked and not checked[1]:
                continue
            entry['cover_checked'] = checked is not None
            entry['cover_image'] = checked[3] if checked else None
            if checked:
                entry['cover'] = checked[2]
            visible.append(entry)
        if missing:
            missing = list(dict.fromkeys(missing))
            self.pending.update(missing)
            self.busy = True
            with self._lock:
                self._queue.extend(missing)
                starts = min(3 - self._workers, len(self._queue))
                self._workers += starts
            for _ in range(starts):
                threading.Thread(target=self._work, daemon=True, name='recent-project-files').start()
        return visible

    def _work(self):
        while True:
            with self._lock:
                if not self._queue:
                    self._workers -= 1
                    return
                key = self._queue.popleft()
            try:
                exists, path, image = inspect_entry(*key)
            except (ValueError, OSError):
                exists, path, image = False, '', QImage()
            try:
                self.done.emit((key, (time.monotonic() + (60 if exists else 120), exists, path, image)))
            except RuntimeError:
                return  # the window was destroyed

    def _received(self, result):
        key, value = result
        self.pending.discard(key)
        self.busy = bool(self.pending)
        self.cache[key] = value
        while len(self.cache) > 100:
            self.cache.pop(next(iter(self.cache)))
        if not self._refresh_scheduled:
            self._refresh_scheduled = True
            QTimer.singleShot(0, self, self._refresh)

    def _refresh(self):
        self._refresh_scheduled = False
        self.owner._refresh_studio_entry_card()
        session = self.owner.__dict__.get('_studio_loading_session')
        if session and session.active:
            entries = self.owner._loading_recent_entries(session.path)
            if session.view.library_mode:
                session.view.refresh_fan(entries)
            else:
                session.view._fill_poster(session.path, entries)


def _checks(owner):
    if '_recent_file_checks' not in vars(owner):
        owner._recent_file_checks = RecentChecks(owner)
    return owner._recent_file_checks


def loading_order(records):
    """Sort only the loading fan. Keep legacy order for ties and undated rows."""
    from datetime import datetime, timezone

    def opened(row):
        stamp = row.get("last_opened") if isinstance(row, dict) else None
        try:
            value = datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
            return value.astimezone(timezone.utc) if value.tzinfo else value.replace(tzinfo=timezone.utc)
        except (ValueError, OverflowError):
            return datetime.min.replace(tzinfo=timezone.utc)

    return sorted(records, key=opened, reverse=True)


def home_records(owner, studio):
    if studio is not None:
        records = studio._recent_records_unchecked()
    else:
        from ..projects.studio_project import studio_settings_path
        try:
            payload = json.loads(studio_settings_path().read_text("utf-8-sig"))
        except FileNotFoundError:
            payload = {}
        records = payload.get("recent_projects", []) if isinstance(payload, dict) else []
    return records or _checks(owner).fallback()


def checked_entries(owner, records):
    from .home_studio_entry import recent_studio_entries
    return _checks(owner).apply(recent_studio_entries(records, limit=50))
