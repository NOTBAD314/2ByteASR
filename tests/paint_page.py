"""A Studio page with a paint layer on it, for the tests of the 「画笔」 card and of drawing on the picture."""
from __future__ import annotations

import copy
import os
from contextlib import contextmanager
from pathlib import Path

import pytest
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QInputDevice, QPointingDevice, QTabletEvent
from PySide6.QtWidgets import QApplication

from tests.layer_parity import SIZE
from tests.text_page import click, drag, key, mouse, settle     # noqa: F401  (the same hands)
from twobyteasr.playback import content_layer
from twobyteasr.playback import paint_store as ps
from twobyteasr.studio.paint_brushes import DEFAULTS
from twobyteasr.timeline import content_paint as cp

NONE = Qt.KeyboardModifier.NoModifier
PRESS, MOVE, LIFT = QEvent.Type.TabletPress, QEvent.Type.TabletMove, QEvent.Type.TabletRelease
_PENS = {}


def kernel_or_skip():
    if not ps.available():
        pytest.skip('this checkout has no paint kernel')


@contextmanager
def paint_page(tmp_path, monkeypatch, *, size=SIZE, start='brush', change=None):
    """A page with a 480 × 270 paint layer above the film, selected, the brush in the hand; (page, card)."""
    from tests.studio_layers import clip_with, select, studio, write
    from twobyteasr.timeline.media_generators import CreateGeneratorCommand, GeneratorSpec
    with studio(tmp_path, monkeypatch) as page:
        before = {clip.id for track in page.project.video_tracks for clip in track.clips}
        page.undo_stack.push(CreateGeneratorCommand(page.project, GeneratorSpec('paint', width=size[0], height=size[1], duration_ms=4000), 0, ''))
        track, clip = next((track, clip) for track in page.project.video_tracks for clip in track.clips if clip.id not in before)
        if change is not None:
            clip_id = clip.id
            write(page, lambda project: change(clip_with(project, clip_id)))
            track, clip = next((track, clip) for track in page.project.video_tracks for clip in track.clips if clip.id == clip_id)
        card = page.paint_card
        card.pen.change(**copy.deepcopy(DEFAULTS))      # the pen is kept between windows, so between tests too
        card._lay_brushes()
        select(page, track, clip)
        card.refresh()
        page._sync_video_compositor(0)
        page.undo_stack.clear()
        settle()
        if start:
            assert card.editor.start(start)
        yield page, card


def device(eraser=False):
    """A made-up tablet pen (or its other end)."""
    if eraser not in _PENS:
        kind = QPointingDevice.PointerType.Eraser if eraser else QPointingDevice.PointerType.Pen
        _PENS[eraser] = QPointingDevice('test pen', 7 + eraser, QInputDevice.DeviceType.Stylus, kind,
                                        QInputDevice.Capability.All, 1, 3)
    return _PENS[eraser]


def pen(page, kind, point, *, pressure=.5, tilt=(0., 0.), rotation=0., time=0, eraser=False, modifiers=NONE,
        button=Qt.MouseButton.LeftButton):
    """One tablet event sent to the picture; returns whether it was taken."""
    scene = page.video_compositor
    point = QPointF(point)
    held = Qt.MouseButton.NoButton if kind == LIFT else button
    pressed = Qt.MouseButton.NoButton if kind == MOVE else button
    event = QTabletEvent(kind, device(eraser), point, QPointF(scene.mapToGlobal(point)), pressure, tilt[0], tilt[1], 0., rotation, 0.,
                         modifiers, pressed, held)
    if time:
        event.setTimestamp(int(time))
    QApplication.sendEvent(scene, event)
    return event.isAccepted()


def at(card, x, y):
    """Layer pixels → the picture's widget pixels."""
    return card.editor._space().point(x, y)


def wave(left=60., right=420., middle=135., high=50., count=40):
    import math
    return [(left + (right - left) * step / (count - 1), middle - high * math.sin(2 * math.pi * step / (count - 1))) for step in range(count)]


def draw(page, card, points=None, *, step=8, start=1000, lift=True, pressure=None, **options):
    """A pen stroke through layer points, ``step`` ms apart."""
    points = list(points or wave())
    press = pressure or (lambda number: .6)
    for number, (x, y) in enumerate(points):
        pen(page, PRESS if not number else MOVE, at(card, x, y), pressure=press(number), time=start + number * step, **options)
    if lift:
        pen(page, LIFT, at(card, *points[-1]), pressure=0., time=start + len(points) * step, **options)


def strokes(card, drawing=0):
    layer = card.stored_layer()
    return ps.get_strokes(layer['doc']['drawings'][drawing]['strokes']) if layer['doc']['drawings'] else ()


def pixels(card, ms=None, size=SIZE):
    """The stored layer drawn through ``content_layer``: (height, width, BGRA)."""
    import numpy as np
    from PySide6.QtGui import QImage
    blank = QImage(*size, QImage.Format.Format_ARGB32)
    blank.fill(Qt.GlobalColor.transparent)
    image = content_layer.layer_picture(blank, {cp.KEY: card.stored_layer()}, card.source_ms() if ms is None else ms)
    return np.frombuffer(image.constBits(), np.uint8).reshape(size[1], size[0], 4).copy()


def shot(widget, name):
    """``widget`` as a PNG in TWOBYTEASR_PAINT_SHOTS, for a person to look at."""
    folder = os.environ.get('TWOBYTEASR_PAINT_SHOTS')
    if folder:
        settle(60)
        Path(folder).mkdir(parents=True, exist_ok=True)
        widget.grab().save(str(Path(folder) / f'{name}.png'))
