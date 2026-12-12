"""What the pen draws with (2026-12-11, motion workbench M3): the brush, its colour and size, how steady and
how pressure-sensitive it is, and how a new stroke appears.

``PenSettings`` belongs to the 「画笔」 card; the picture side reads it when a stroke starts. Every brush keeps
its own size (a spray is not as wide as a pencil), and the eraser its own. The settings are the person's, not
the project's: they are kept with the app's other view settings (QSettings ``studio/paint_pen``) and a project
only ever holds finished strokes.
"""
from __future__ import annotations

import json
import math

from ..i18n import tr
from ..playback import paint_store as ps
from ..timeline import content_paint as cp

ERASER = 'eraser'                   # the bundled brush that is a tool of its own and not among the tiles
KEY = 'studio/paint_pen'
IMPORTED = 24                       # brushes of the person's own that are kept in the row
# 平滑 -> the 1 € filter's cutoff (lower: steadier, and further behind the pen); None: the raw points
SMOOTHING = {'none': None, 'little': 4., 'normal': 1.5, 'much': .5}
SECONDS = (.1, 600.)                # 一段时间: how long a stroke may stay
DEFAULTS = dict(brush='pen', colour='#ffd25a', opacity=1., sizes={}, smoothing='normal', pressure=1., taper_in=None, taper_out=None,
                blend='normal', buildup=False, duration='constant', seconds=2., speed=1., imported=[],
                onion=dict(on=True, before=1, after=1, opacity=.45), clone=dict(hardness=.6, aligned=True, locked=False, shift=0.))
# 仿制图章 as an entry of its own: a round tip, not among the brushes' tiles
STAMP = dict(id='clone', name='仿制图章', tool='clone', preset=None, size=60., blend='normal', ink=None, smudge=False)


def _in_hand(tool):
    """The entry's name for ``'clone'`` or the eraser (True); None: the chosen brush."""
    return tool if isinstance(tool, str) else ERASER if tool else None


def _store():
    from PySide6 import QtCore      # looked up at call time: the tests' isolated QSettings
    return QtCore.QSettings('2ByteASR', '2ByteASR')


class PenSettings:
    """The values above as attributes; ``change`` sets and keeps them."""

    def __init__(self):
        self.__dict__.update(json.loads(json.dumps(DEFAULTS)))
        self._load()

    def _load(self):
        try:
            kept = json.loads(str(_store().value(KEY, '') or '{}'))
        except (TypeError, ValueError):
            kept = {}
        if not isinstance(kept, dict):
            return
        for name, start in DEFAULTS.items():
            value = kept.get(name, start)
            if isinstance(value, type(start)) or start is None and isinstance(value, (int, float)) or \
                    isinstance(start, float) and isinstance(value, (int, float)):
                setattr(self, name, value)
        self.imported = [row for row in self.imported if isinstance(row, dict) and cp.is_sha(row.get('preset'))
                         and isinstance(row.get('name'), str)][:IMPORTED]
        self.sizes = {str(key): float(value) for key, value in self.sizes.items() if isinstance(value, (int, float))}
        self.onion = {name: self.onion[name] if type(self.onion.get(name)) is type(start) else start
                      for name, start in DEFAULTS['onion'].items()}
        self.clone = {name: self.clone[name] if type(self.clone.get(name)) is type(start) else start
                      for name, start in DEFAULTS['clone'].items()}
        self.clone['hardness'] = min(1., max(0., self.clone['hardness']))
        try:                        # one broken value: start afresh rather than refuse every stroke
            self.style(0.)
            self.record(False)
        except (ValueError, KeyError, TypeError):
            self.__dict__.update(json.loads(json.dumps(dict(DEFAULTS, imported=self.imported))))

    def change(self, **values):
        for name, value in values.items():
            if name not in DEFAULTS:
                raise KeyError(name)
            setattr(self, name, value)
        try:
            _store().setValue(KEY, json.dumps({name: getattr(self, name) for name in DEFAULTS}))
        except Exception:           # the pen works without its settings being kept
            pass

    # ---- brushes
    def brushes(self):
        """The bundled brushes without the eraser, then the imported ones, as ``paint_store.bundled_brushes`` gives them."""
        own = [dict(id=row['preset'], name=row['name'], tool='brush', preset=row['preset'], size=float(row.get('size') or 20.),
                    blend='normal', ink=None) for row in self.imported]
        return [brush for brush in ps.bundled_brushes() if brush['id'] != ERASER] + own

    def entry(self, name=None):
        """The chosen brush (or the one called ``name``); the first one when it is gone."""
        name = name or self.brush
        if name == STAMP['id']:
            return STAMP
        every = [*ps.bundled_brushes(), *self.brushes()]
        return next((brush for brush in every if brush['id'] == name), every[0])

    def choose(self, name):
        entry = self.entry(name)
        self.change(brush=entry['id'], taper_in=None, taper_out=None)

    def add_imported(self, preset, name, size=20.):
        rows = [row for row in self.imported if row['preset'] != preset]
        self.change(imported=[*rows, dict(preset=preset, name=name[:24], size=size)][-IMPORTED:], brush=preset)

    def size(self, eraser=False):
        entry = self.entry(_in_hand(eraser))
        return float(self.sizes.get(entry['id'], entry['size']))

    def set_size(self, size, eraser=False):
        low, high = cp.SIZE_RANGE
        entry = self.entry(_in_hand(eraser))
        self.change(sizes=dict(self.sizes, **{entry['id']: round(min(high, max(low, float(size))), 1)}))

    def stepped(self, direction, eraser=False):
        """The next size up or down on a fixed ladder, coarser the thicker the brush: up and then down again is
        the size it was."""
        now = self.size(eraser)
        inside = now - 1e-6 if direction < 0 else now       # the step below 50 belongs to the sizes below 50
        step = next((step for below, step in ((4, .5), (20, 1.), (50, 2.), (100, 5.), (200, 10.)) if inside < below), 20.)
        steps = now / step
        return (math.floor(steps + 1e-6) + 1 if direction > 0 else math.ceil(steps - 1e-6) - 1) * step

    def taper(self):
        """(in, out) in px: the person's, else the brush's own."""
        ink = self.entry()['ink'] or {}
        return (float(ink.get('taper_in', 0.) if self.taper_in is None else self.taper_in),
                float(ink.get('taper_out', 0.) if self.taper_out is None else self.taper_out))

    # ---- a new stroke
    def style(self, source_ms, *, eraser=False, constant=False):
        """A stroke without samples, as ``paint_store.begin_stroke`` wants it. ``constant``: no time of its own
        (the eraser, and every stroke of a layer that is drawn frame by frame: its cells say when it shows)."""
        entry = self.entry(ERASER if eraser else None)
        stroke = dict(id=cp.new_stroke_id(), seed=cp.new_seed(), tool=entry['tool'], color=self.colour,
                      size=self.size(eraser), opacity=1. if eraser else self.opacity,
                      blend='erase' if eraser else self.blend, buildup=False if eraser else self.buildup)
        if entry['tool'] == 'brush':
            stroke['preset'] = entry['preset']
        else:
            taper_in, taper_out = self.taper()
            stroke['ink'] = dict(cp.DEFAULT_INK, **(entry['ink'] or {}))
            stroke['ink'].update(thinning=stroke['ink']['thinning'] * self.pressure, taper_in=taper_in, taper_out=taper_out)
        return dict(stroke, **({} if eraser or constant else self.timing(source_ms)))

    def stamp(self, source_ms, copies, *, constant=False):
        """The same for a clone stamp; ``copies``: its source, offset and hardness (``paint_clone``)."""
        stroke = dict(id=cp.new_stroke_id(), seed=cp.new_seed(), tool='clone', size=self.size('clone'), opacity=self.opacity, **copies)
        return dict(stroke, **({} if constant else self.timing(source_ms)))

    def timing(self, source_ms):
        """When a new stroke shows: from the moment it is drawn at, or always."""
        if self.duration == 'constant':
            return dict(duration='constant', t0=0., t1=None, speed=1.)
        start = max(0., float(source_ms))
        return dict(duration=self.duration, t0=start, t1=start + self.seconds * 1000. if self.duration == 'custom' else None,
                    speed=self.speed)

    def record(self, mouse):
        """The smoothing of a stroke; a mouse has no pressure, so the kernel makes one from the speed."""
        cutoff = SMOOTHING[self.smoothing]
        pressure = 'simulate' if mouse and self.pressure > 0 else 'device'
        if cutoff is None:
            return dict(filter='none', pressure=pressure)
        return dict(filter='one_euro', min_cutoff=cutoff, beta=.02, catch_up=True, pressure=pressure)

    def felt(self, pressure, eraser=False):
        """A device's pressure as the brush gets it: 压感 at 0 is a steady half for a painting brush. A pen's
        line has its own setting (``thinning``), which ``style`` already scales."""
        if eraser or self.entry()['tool'] == 'ink':
            return pressure
        return .5 + (pressure - .5) * self.pressure


def import_brush(settings, path):
    """Takes a ``.myb`` file into the row and chooses it; returns its name. ``ValueError`` in plain words."""
    from pathlib import Path
    path = Path(path)
    try:
        text = path.read_text(encoding='utf-8-sig')
        data = json.loads(text)
    except (OSError, ValueError) as error:
        raise ValueError('这个文件读不出来，它不像 MyPaint 的 .myb 笔刷') from error
    found = data.get('settings') if isinstance(data, dict) else None
    if not isinstance(found, dict):
        raise ValueError('这个文件不是 MyPaint 的 .myb 笔刷')
    try:
        preset = ps.import_brush(text)
    except ValueError as error:
        if 'smudge' in str(error).lower() or '涂抹' in str(error) or _smudges(found):
            raise ValueError('这支笔是「涂抹」笔：它要沾起画面上已有的颜色再抹开，'
                             '这一版的动效内核还画不了。换一支不带涂抹的笔就行') from error
        raise ValueError(tr('这支笔用不了：{reason}', reason=tr(str(error)))) from error
    radius = found.get('radius_logarithmic')
    size = 20.
    if isinstance(radius, dict) and isinstance(radius.get('base_value'), (int, float)):
        import math
        size = round(min(400., max(1., 2. * math.exp(min(6., radius['base_value'])))), 1)
    name = path.stem.replace('_', ' ').strip() or '导入的笔刷'
    settings.add_imported(preset, name, size)
    return name


def _smudges(found):
    smudge = found.get('smudge')
    return isinstance(smudge, dict) and bool(smudge.get('base_value') or smudge.get('inputs'))
