"""Probe recent project paths off the GUI thread, including disconnected shares."""
from collections import deque
from pathlib import Path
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
    if size.isValid():
        reader.setScaledSize(size.scaled(640, 360, Qt.AspectRatioMode.KeepAspectRatio))
    return str(candidate), reader.read()


class RecentChecks(QObject):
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
                fan = session.view.fan
                selected = (fan.selected_entry() or {}).get('path')
                armed = fan.armed
                fan.set_entries(entries)
                for index, entry in enumerate(fan.entries):
                    if entry.get('path') == selected:
                        fan.set_armed(armed, index)
                        break
            else:
                session.view._fill_poster(session.path, entries)


def checked_entries(owner, records):
    from .home_studio_entry import recent_studio_entries
    if '_recent_file_checks' not in vars(owner):
        owner._recent_file_checks = RecentChecks(owner)
    return owner._recent_file_checks.apply(recent_studio_entries(records, limit=50))
