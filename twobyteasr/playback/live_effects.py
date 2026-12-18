"""Effects and transitions as the app shows them: the GPU when it answers, a smaller CPU picture when it does not.

``LiveEffects`` is handed to ``video_effects_engine.paint_source`` inside the stage (key ``live``) by the
playback compositor and by the paused canvas. Export never sets it: a finished film is always drawn at
full size by the CPU engine, the reference the GPU programs are tested against (tests/test_effect_gpu.py).

While a film plays, a picture that would take too long is drawn at 1/2 or 1/4 and enlarged by the canvas,
like the playback resolution of other editors. A paused picture is always drawn at full size.

2026-12-18 (user: transitions flickered): the first GPU picture of new effects includes setting the programs up and
is not a measurement (it made the next pictures half size, then full size again a moment later). A transition keeps
one size until it ends, so it never sharpens or blurs half way: the size already measured for these effects, or else
the first size, until a few pictures have been measured (the middle one decides, once).
"""
from __future__ import annotations

from time import perf_counter

import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage

from . import effect_gpu
from .effect_shaders import Plan, stack_plan, transition_plan
from .video_effects_catalog import CATALOG

BUDGET_MS = 14.         # of the 16.7 ms between two pictures of a 60 fps film, a little is for the canvas itself
SCALES = (1., .5, .25)
SETTLE = 3              # pictures measured before a transition seen for the first time settles on its size
HOLD_GAP_S = .5         # a transition not drawn for this long has ended: the next one settles afresh
_HISTORY = 'before'


def _packed(image):
    return image if image.format() in (QImage.Format.Format_ARGB32, QImage.Format.Format_RGB32) \
        else image.convertToFormat(QImage.Format.Format_ARGB32)


def _view(image):
    return np.frombuffer(image.constBits(), np.uint8, count=image.sizeInBytes()).reshape(image.height(), image.width(), 4)


def _owned(pixels, size, opaque):
    """A QImage over ``pixels`` that keeps them alive (Qt only borrows the memory)."""
    image = QImage(pixels, *size, size[0]*4, QImage.Format.Format_RGB32 if opaque else QImage.Format.Format_ARGB32)
    image._pixels = pixels
    return image


def _reduced(image, scale):
    return image if scale == 1 else _packed(image.scaled(
        max(2, round(image.width()*scale)), max(2, round(image.height()*scale)),
        Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation))


def staged(layer, change):
    """``layer`` with its effect stage changed; a graded layer keeps the stage one level down (``prior``)."""
    fx = layer.get('transition_fx') or {}
    if fx.get('catalog'):
        return dict(layer, transition_fx=dict(fx, catalog=change(fx['catalog'])))
    prior = fx.get('prior') or {}
    if prior.get('catalog'):
        return dict(layer, transition_fx=dict(fx, prior=dict(prior, catalog=change(prior['catalog']))))
    return layer


class LiveEffects:
    """One per drawing thread. ``playing`` pictures may be reduced, paused ones never."""

    def __init__(self, *, playing, session=None):
        self.playing = bool(playing)
        self.session = session
        self.costs = {}             # (route, effects) -> milliseconds a full-size picture would take
        self.scale = 1.
        self.route = ''
        self.drawn = {'gpu': 0, 'cpu': 0}
        self.quality_losses = 0
        self.held = {}              # (route, effects) of a transition -> [pictures, kept scale, last drawn, costs]

    def _choose(self, route, signature):
        if not self.playing:
            return 1.
        held = self.held.get((route, signature))
        if held is not None and held[1] is not None and perf_counter() - held[2] < HOLD_GAP_S:
            return held[1]
        cost = self.costs.get((route, signature))
        if cost is None:            # the first picture decides: a GPU is fast enough until measured otherwise
            return 1. if route == 'gpu' else .5
        return self._fitting(cost)

    @staticmethod
    def _fitting(cost):
        return next((scale for scale in SCALES if cost*scale*scale <= BUDGET_MS), SCALES[-1])

    def _measured(self, route, signature, scale, milliseconds, transition=False):
        key, cost = (route, signature), milliseconds/(scale*scale)
        if transition and self.playing:
            now, held = perf_counter(), self.held.get(key)
            if held is None or now - held[2] >= HOLD_GAP_S:
                known = self.costs.get(key)
                held = self.held[key] = [0, None if known is None else self._fitting(known), now, []]
                if len(self.held) > 64:
                    self.held = {key: held}
            held[0], held[2] = held[0] + 1, now
            if held[1] is None:     # seen for the first time: it stays at the first size while measured
                if held[0] > 1 or route != 'gpu':       # the first GPU picture also set the programs up
                    held[3].append(cost)
                if len(held[3]) >= SETTLE:
                    settled = sorted(held[3])[len(held[3]) // 2]
                    held[1], self.costs[key] = self._fitting(settled), settled
                return
        old = self.costs.get(key)
        if old is None and len(self.costs) > 64:
            self.costs.clear()
        self.costs[key] = cost if old is None else old*.8 + cost*.2

    def draw(self, image, stage, canvas, before=None):
        """``image`` with the stage's effects and its side of a transition (a QImage of any size).

        ``before``: the picture the clip showed before this one, for effects that look back.
        """
        look = stage.get('look')
        signature = tuple(entry.get('id') for entry in stage['stack']) + ((look['id'],) if look else ())
        if not signature:
            return image
        image = _packed(image)
        session = self.session or effect_gpu.shared()
        route = 'gpu' if session.ready() else 'cpu'
        scale = self._choose(route, signature)
        if any(CATALOG[key].family == 'canvas' for key in signature if key in CATALOG):
            scale = 1.              # the portrait canvas takes its size from the preview, not from the picture
        started = perf_counter()
        small = _reduced(image, scale)
        result = self._gpu(session, small, stage, canvas, before) if route == 'gpu' else None
        if scale<1. or route=='gpu' and result is None:
            self.quality_losses += 1
        if result is None:
            route, result = 'cpu', self._cpu(small, stage, canvas, before)
        self._measured(route, signature, scale, (perf_counter()-started)*1000, transition=bool(look))
        self.scale, self.route = scale, route
        self.drawn[route] += 1
        return result

    @staticmethod
    def _gpu(session, image, stage, canvas, before):
        from .video_effects_engine import from_qimage, render_stack, to_qimage
        entries, look = list(stage['stack']), stage.get('look')
        known_opaque = stage.get('opaque', False)       # the film has no transparency and nothing cut it
        if before is not None:
            before = {_HISTORY: _view(_packed(before))}
        while True:
            size = image.width(), image.height()
            opaque = (known_opaque or image.format() == QImage.Format.Format_RGB32
                      or bool(_view(image)[..., 3].min() == 255))
            plan = Plan(size, opaque=opaque)
            taken = stack_plan(plan, entries, stage['phase'], seconds=stage.get('seconds', 0.),
                               history=_HISTORY if before else None, canvas=canvas)
            whole = taken == len(entries)
            if whole and look and not transition_plan(plan, look['id'], stage['incoming'], stage['progress'],
                                                      look.get('params'), look.get('keyframes')):
                return None
            if plan.passes:
                used = before if before and any(_HISTORY in step[2:6] for step in plan.passes) else None
                answer = session.render(image.constBits(), size, plan, used)
                if answer is None:
                    return None
                image = _owned(*answer, plan.opaque)
            if whole:
                return image
            # One effect the GPU has no program for, then back to the GPU with the rest.
            image = to_qimage(render_stack(from_qimage(image), entries[taken:taken+1], stage['phase'], size=canvas))
            image, entries, known_opaque = _packed(image), entries[taken+1:], False

    @staticmethod
    def _cpu(image, stage, canvas, before):
        from .video_effects_engine import from_qimage, render_stack, to_qimage, transition_layer
        look = stage.get('look')
        result = render_stack(from_qimage(image), stage['stack'], stage['phase'], size=canvas,
                              previous=from_qimage(before) if before is not None else None)
        if look:
            result = transition_layer(look['id'], result, stage['incoming'], stage['progress'],
                                      look.get('params'), look.get('keyframes'))
        return to_qimage(result)

    def snapshot(self):
        return dict(scale=self.scale, route=self.route, drawn=dict(self.drawn),
                    gpu=(self.session or effect_gpu.shared()).snapshot())
