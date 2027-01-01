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
import math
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
    # Stable tab ids. Empty means keep the page already open (including version 1 files).
    tool: str = ''
    clip_tool: str = ''
    source: str = ''
    preview: str = 'docked'
    display: str = ''
    bounds: tuple = ()                         # floating client's last normal rectangle in Qt logical pixels
    floating: dict = field(default_factory=dict)  # panel -> (screen, normal bounds). places holds its dock.

    def moved(self, **changes) -> 'Layout':
        return replace(self, **changes)

    def as_dict(self) -> dict:
        return dict(places=dict(self.places), closed=sorted(self.closed), front=self.front,
                    widths={place: round(float(share), 4) for place, share in self.widths.items()},
                    timeline=round(float(self.timeline), 4), tool=self.tool, clip_tool=self.clip_tool, source=self.source,
                    preview=self.preview, display=self.display, bounds=list(self.bounds),
                    floating={name: dict(display=screen, bounds=list(rect))
                              for name, (screen, rect) in self.floating.items()})


DEFAULT = Layout()
# The names are shown through ``tr``.
BUILT_IN = (
    ('default', '默认', DEFAULT),
    ('edit', '视频剪辑', DEFAULT.moved(closed=frozenset({'list'}), timeline=.5, tool='media',
                                widths={**DEFAULT.widths, 'right': .26})),
    ('captions', '字幕精校', DEFAULT.moved(closed=frozenset({'tools'}), source='captions',
                                       timeline=.34, widths={**DEFAULT.widths, 'left': .38})),
    ('picture', '大画面', DEFAULT.moved(places={'list': 'bottom_left', 'tools': 'bottom_right'}, timeline=.44)),
)
# A mode is an ordinary remembered layout. Empty and older stores retain their
# previous selection and per-project widths. Only a deliberate pick changes it.
SUBTITLE_MODE = 'subtitles'
PROFESSIONAL_MODE = 'professional'
MODES = (
    (SUBTITLE_MODE, '极简字幕模式', DEFAULT.moved(
        source='captions', tool='style', timeline=.30,
        widths={**DEFAULT.widths, 'left': .26, 'right': .25})),
    (PROFESSIONAL_MODE, '专业剪辑模式', DEFAULT.moved(source='captions', tool='style')),
)
# The four original presets and their ids also serve older menus and stored layouts.
WORKSPACES = BUILT_IN + MODES + (
    ('highlights', '精华挑选', DEFAULT.moved(tool='highlight', clip_tool='clips', source='captions', timeline=.32,
                                         widths={**DEFAULT.widths, 'left': .19, 'right': .32})),
    ('style', '字幕样式与动画', DEFAULT.moved(tool='style', timeline=.30, closed=frozenset({'list'}),
                                        widths={**DEFAULT.widths, 'right': .34})),
    ('audio', '音频处理', DEFAULT.moved(timeline=.65, closed=frozenset(PANELS))),
    ('dual', '双屏工作', DEFAULT.moved(preview='second', source='captions', timeline=.53)),
)
SOURCE_PAGES = ('captions', 'ai', 'media', 'terms')
PREVIEW_MODES = ('docked', 'window', 'second')


def _share(value, low, high):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        if not math.isfinite(value):
            return None
    except OverflowError:
        return None
    return max(low, min(high, float(value)))


def _window(raw):
    display, bounds = raw.get('display'), raw.get('bounds')
    if not (isinstance(bounds, (tuple, list)) and len(bounds) == 4
            and all(type(n) is int and abs(n) <= 1_000_000 for n in bounds) and min(bounds[2:]) > 0):
        bounds = ()
    return display[:256] if isinstance(display, str) else '', tuple(bounds)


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
    from .studio_context_tabs import CONTEXT_TAB_IDS
    tool = raw.get('tool')
    source = raw.get('source')
    mode = raw.get('preview')
    display, bounds = _window(raw)
    floating = raw.get('floating')
    floating = ({name: _window(floating[name]) for name in PANELS if isinstance(floating.get(name), dict)}
                if isinstance(floating, dict) else {})
    return Layout(places=places, closed=closed, front=raw.get('front') if raw.get('front') in PANELS else 'tools',
                  widths=widths, timeline=DEFAULT.timeline if timeline is None else timeline,
                  tool=tool if tool in CONTEXT_TAB_IDS and tool not in ('mask', 'keyframes') else '',
                  clip_tool=raw.get('clip_tool') if raw.get('clip_tool') in ('clips', 'rough') else '',
                  source=source if source in SOURCE_PAGES else '',
                  preview=mode if mode in PREVIEW_MODES else 'docked',
                  display=display, bounds=bounds, floating=floating)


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
        self.previous: tuple[str, Layout] | None = None
        self.sizes = {}
        self.write_error = ''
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
            name = clean_name(row['name']) if isinstance(row, dict) and isinstance(row.get('name'), str) else ''
            layout = read_layout(row.get('layout')) if name else None
            if layout is not None:
                self.saved[name] = layout
        self.current = read_layout(raw.get('current'))
        active = raw.get('active') if isinstance(raw.get('active'), str) else 'default'
        self.active = active if self.named(active) is not None else 'default'
        sizes = raw.get('sizes')
        if isinstance(sizes, dict):
            for key, _, base in WORKSPACES:
                item = sizes.get(key)
                if isinstance(item, dict) and key != 'default':
                    adjusted = read_layout(dict(item, places=base.places))
                    self.sizes[key] = adjusted.widths, adjusted.timeline
        previous = raw.get('previous')
        if isinstance(previous, dict) and isinstance(previous.get('key'), str):
            layout = read_layout(previous.get('layout'))
            key = previous['key']
            if layout is not None and self.named(key) is not None:
                self.previous = key, layout

    def named(self, key: str) -> Layout | None:
        if key.startswith('user:'):
            return self.saved.get(key[5:])
        return next((layout for identifier, _name, layout in WORKSPACES if identifier == key), None)

    def same_name(self, name: str) -> str | None:
        """The saved name that only differs in letter case, if any."""
        return next((known for known in self.saved if known.casefold() == name.casefold()), None)

    def as_dict(self) -> dict:
        previous = self.previous
        return dict(version=VERSION, active=self.active, current=self.current.as_dict() if self.current else None,
                    sizes={key: dict(widths=dict(widths), timeline=height)
                           for key, (widths, height) in self.sizes.items()},
                    previous=dict(key=previous[0], layout=previous[1].as_dict()) if previous else None,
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
                self.write_error = ''
            except (OSError, ValueError) as error:
                self.write_error = type(error).__name__
                from ..diagnostics.editor_diagnostics import record
                record('studio.workspaces.not_saved', path=self.path.name)

    def _keep_unreadable(self) -> None:
        """A newer version's file, or a damaged one, is not lost under this version's."""
        kept = self.path.with_suffix('.unread.json')
        if self.path.is_file():
            number = 1
            while kept.exists():
                number += 1
                kept = self.path.with_suffix(f'.unread-{number}.json')
            os.replace(self.path, kept)
        self.problem = ''

    def flush(self) -> None:
        writer = self._writer
        if writer is not None:
            writer.join(5)
