"""Workbench layouts: where the side panels are, the built-in ones, and the file the user's are kept in.

2026-12-16 (user): panels at the left, the right or beside the tracks, closed for good, and workspaces to save and
come back to, as in Premiere. No Qt here.

The file (``panel-workspaces.json`` beside the Studio settings) is its own, so a damaged one can cost only the
layout: the workbench then opens as it always did, and the unreadable file is kept beside the new one. ``current``
stays empty until the user moves a panel or picks a workspace. Until then nothing here has a say and each project
brings its own panel widths, as before 2026-12-16.

Widths are shares of the workbench's width and ``timeline`` is a share of its height: the same layout fits another
window and another scaling.
"""
from __future__ import annotations

import json
import os
import threading
from dataclasses import dataclass, field, replace
from pathlib import Path

FILE = 'panel-workspaces.json'
VERSION = 1
PANELS = ('list', 'tools')
PLACES = ('left', 'right', 'bottom_left', 'bottom_right')
MAX_NAME = 40


@dataclass(frozen=True)
class Layout:
    places: dict = field(default_factory=lambda: {'list': 'left', 'tools': 'right'})
    closed: frozenset = frozenset()
    front: str = 'tools'                       # which of the two is seen when both are in one place
    widths: dict = field(default_factory=lambda: {'left': .22, 'right': .24, 'bottom_left': .22, 'bottom_right': .24})
    timeline: float = .42

    def moved(self, **changes) -> 'Layout':
        return replace(self, **changes)

    def as_dict(self) -> dict:
        return dict(places=dict(self.places), closed=sorted(self.closed), front=self.front,
                    widths={place: round(float(share), 4) for place, share in self.widths.items()},
                    timeline=round(float(self.timeline), 4))


DEFAULT = Layout()
# The names are shown through ``tr``.
BUILT_IN = (
    ('default', '默认', DEFAULT),
    ('edit', '剪视频', DEFAULT.moved(closed=frozenset({'list'}), timeline=.5,
                                widths={**DEFAULT.widths, 'right': .26})),
    ('captions', '校对字幕', DEFAULT.moved(closed=frozenset({'tools'}), timeline=.34, widths={**DEFAULT.widths, 'left': .38})),
    ('picture', '大画面', DEFAULT.moved(places={'list': 'bottom_left', 'tools': 'bottom_right'}, timeline=.44)),
)


def _share(value, low, high):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value != value:
        return None
    return max(low, min(high, float(value)))


def read_layout(raw) -> Layout | None:
    """A layout from its stored form. None when a panel's place is missing or unknown; a bad number only
    falls back to the default one."""
    if not isinstance(raw, dict) or not isinstance(raw.get('places'), dict):
        return None
    places = {panel: raw['places'].get(panel) for panel in PANELS}
    if any(place not in PLACES for place in places.values()):
        return None
    closed = raw.get('closed')
    closed = frozenset(panel for panel in closed if panel in PANELS) if isinstance(closed, (list, tuple)) else frozenset()
    widths = dict(DEFAULT.widths)
    if isinstance(raw.get('widths'), dict):
        for place in PLACES:
            share = _share(raw['widths'].get(place), .08, .7)
            if share is not None:
                widths[place] = share
    timeline = _share(raw.get('timeline'), .15, .8)
    return Layout(places=places, closed=closed, front=raw.get('front') if raw.get('front') in PANELS else 'tools',
                  widths=widths, timeline=DEFAULT.timeline if timeline is None else timeline)


def clean_name(text) -> str:
    return ' '.join(str(text or '').split())[:MAX_NAME]


class WorkspaceStore:
    """``current`` (None: never customised), ``active`` (``built-in id`` or ``user:<name>``) and ``saved`` (name → layout)."""

    def __init__(self, path=None):
        if path is None:
            from ..projects.studio_project import studio_data_root
            path = studio_data_root() / FILE
        self.path = Path(path)
        self.current: Layout | None = None
        self.active = 'default'
        self.saved: dict[str, Layout] = {}
        self.problem = ''                       # why the file was not used
        self._lock, self._latest, self._writer = threading.Lock(), None, None
        self._load()

    def _load(self) -> None:
        try:
            raw = json.loads(self.path.read_text('utf-8'))
        except FileNotFoundError:
            return
        except (OSError, ValueError, RecursionError) as error:
            self.problem = f'unreadable: {type(error).__name__}'
            return
        if not isinstance(raw, dict) or raw.get('version') != VERSION:
            self.problem = f"version {raw.get('version') if isinstance(raw, dict) else None}"
            return
        for row in raw.get('saved') if isinstance(raw.get('saved'), list) else ():
            name = clean_name(row.get('name')) if isinstance(row, dict) else ''
            layout = read_layout(row.get('layout')) if name else None
            if layout is not None:
                self.saved[name] = layout
        self.current = read_layout(raw.get('current'))
        active = str(raw.get('active') or 'default')
        self.active = active if self.named(active) is not None else 'default'

    def named(self, key: str) -> Layout | None:
        if key.startswith('user:'):
            return self.saved.get(key[5:])
        return next((layout for identifier, _name, layout in BUILT_IN if identifier == key), None)

    def same_name(self, name: str) -> str | None:
        """The saved name that only differs in letter case, if any."""
        return next((known for known in self.saved if known.casefold() == name.casefold()), None)

    def as_dict(self) -> dict:
        return dict(version=VERSION, active=self.active, current=self.current.as_dict() if self.current else None,
                    saved=[dict(name=name, layout=layout.as_dict()) for name, layout in self.saved.items()])

    # ---- writing: one worker, newest state last (the flush to disk took up to half a second on a busy disk)

    def save(self, *, wait: bool = False) -> None:
        with self._lock:
            self._latest = self.as_dict()
            if self._writer is None:
                self._writer = threading.Thread(target=self._write, name='panel-workspaces', daemon=True)
                self._writer.start()
            writer = self._writer
        if wait:
            writer.join(5)

    def _write(self) -> None:
        from ..projects.studio_project import _atomic_json_write
        while True:
            with self._lock:
                latest, self._latest = self._latest, None
                if latest is None:
                    self._writer = None
                    return
            try:
                if self.problem:
                    self._keep_unreadable()
                _atomic_json_write(self.path, latest)
            except OSError:
                from ..diagnostics.editor_diagnostics import record
                record('studio.workspaces.not_saved', path=self.path.name)

    def _keep_unreadable(self) -> None:
        """A newer version's file, or a damaged one, is not lost under this version's."""
        kept = self.path.with_suffix('.unread.json')
        if self.path.is_file() and not kept.exists():
            os.replace(self.path, kept)
        self.problem = ''

    def flush(self) -> None:
        writer = self._writer
        if writer is not None:
            writer.join(5)
