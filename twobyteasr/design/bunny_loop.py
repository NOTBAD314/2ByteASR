"""兔白's resting loop as ready pictures, for a drawer that does not need the GUI thread (2026-12-04).

User (2026-12-04): while a project opens 兔白 stands frozen (2026-12-03: she stuttered because the
loading holds the GUI thread she is drawn on); asked for a way, then: 「做兔白獨立繪製吧」.

While she rests and nothing else is going on, ``LoopRender`` draws one cycle of her resting
motion — both ears and the head ornament (and the bob when she sits on a card), all on the same
``LOOP_S`` period — into
``FRAMES`` pictures a few at a time (``SLICE_S`` per turn), plus ``BLINK_FRAMES`` pictures of
the same moments with her eyes shut. ``app/bunny_loop_player`` hands them to a small process of
the app that plays them in a window of its own while a project loads, so she keeps breathing
however busy this process is. Frame ``k`` is her picture at ``t = k / FPS`` of her own clock
(``BunnyMascot.clock() - _started``), so the player can start and stop on the very frame the
widget would draw: the hand-over is not seen.

Out on the page (the big 兔白) her body is the puck's (``life.carried``): the loop holds her plush
physics at rest (``_StillLife``: her body at its resting angle, springs and squash at rest, eyes
ahead) and ``settle`` brings her gaze ahead at the hand-over, so afterwards it turns back to the
pointer smoothly. Only her plain resting pose loops (``loopable``): a prop, a held sticker
(dozing, thinking), a mood, or swinging from the ring with no body of the puck's keep the
2026-12-03 behaviour (she stands still).
What ends by itself anyway — a fidget move, a reaction sticker, a hop, ears turned toward
something — is ended at the hand-over (``settle``); the loop is drawn with her ears and lean at
rest, and the pictures are drawn as if no fidget were under way (she fidgets every few seconds on
Home, and just after the start she is busy greeting).
"""
from __future__ import annotations

import math
import time

LOOP_S = 2.4                 # = the bob's period (bunny_mascot); the ears and ornament use it too
FPS = 60
FRAMES = round(LOOP_S * FPS)
BLINK_AT = round(1.2 * FPS)  # the first frame of a blink (1.2 s into the cycle)
BLINK_FRAMES = round(.133 * FPS)  # 0.13 s, as her own blink (0.14 s)
SLICE_S = .004               # drawing per turn while she rests
SLICE_GAP_MS = 24            # between turns: the window stays responsive


def _carried(mascot) -> bool:
    life = mascot.life
    return life is not None and life.carried is not None


def _settleable(mascot) -> bool:
    """Nothing that lasts keeps her from her resting pose (what passes is ``settle``'s)."""
    held = getattr(mascot, 'HELD_STICKERS', frozenset())
    return (mascot.available and mascot.isVisible() and not mascot.reduced_motion
            and (mascot.motion == 'bob' or _carried(mascot)) and mascot.mood == 'idle' and mascot.prop is None
            and mascot._prop_leaving is None and mascot._entrance is None
            and not any(name in held for name, _ in mascot._stickers)
            and abs(mascot.stretch) < 1e-3 and abs(mascot.zoom - 1.0) < 1e-3
            and mascot.impact_offset.isNull() and mascot._layers() is not None)


def loopable(mascot) -> bool:
    """She is in her plain resting pose now: what the loop draws is what she looks like."""
    try:
        return (_settleable(mascot) and mascot._move is None and not mascot._stickers
                and mascot._hop_lift(mascot.clock()) == 0 and abs(mascot._sway) < .05)
    except (AttributeError, RuntimeError):
        return False


def why_not(mascot) -> list:
    """What keeps her from ``loopable`` now (diagnostics and checks)."""
    held = getattr(mascot, 'HELD_STICKERS', frozenset())
    reasons = {
        'unavailable': not mascot.available, 'hidden': not mascot.isVisible(), 'reduced': mascot.reduced_motion,
        'motion': mascot.motion != 'bob' and not _carried(mascot), 'mood': mascot.mood != 'idle',
        'prop': mascot.prop is not None,
        'prop_leaving': mascot._prop_leaving is not None, 'entrance': mascot._entrance is not None,
        'held_sticker': any(name in held for name, _ in mascot._stickers), 'stretch': abs(mascot.stretch) >= 1e-3,
        'zoom': abs(mascot.zoom - 1.0) >= 1e-3,
        'impact': not mascot.impact_offset.isNull(), 'layers': mascot._layers() is None,
        'move': mascot._move is not None,
        'sticker': bool(mascot._stickers), 'hop': mascot._hop_lift(mascot.clock()) != 0, 'sway': abs(mascot._sway) >= .05}
    return [name for name, on in reasons.items() if on]


def drawable(mascot) -> bool:
    """Her loop can be drawn now (a passing fidget is left out of the pictures)."""
    try:
        return _settleable(mascot)
    except (AttributeError, RuntimeError):
        return False


def settle(mascot) -> bool:
    """Just before a hand-over: a fidget move, a reaction sticker, a hop, a swing or ears turned
    toward something end now (they end by themselves anyway); True if she is then ``loopable``."""
    try:
        if not _settleable(mascot):
            return False
        if mascot._move is not None:
            mascot.stop_move()
        mascot._stickers = []
        mascot._hop_from = -1e9
        mascot._sway = mascot._sway_v = 0.0
        mascot.ear_bias = 0.0
        mascot.lean = mascot.lean_target = 0.0
        life = mascot.life
        if life is not None:                   # eyes ahead, as the loop has them; then back to the pointer
            life.gaze[:] = [0.0, 0.0, 0.0, 0.0]
            life._last_valid_gaze = (0.0, 0.0, 0.0, 0.0)
            life.lean = life.lean_target = 0.0
        return loopable(mascot)
    except (AttributeError, RuntimeError):
        return False


def crop_rect(mascot):
    """The part of her widget the loop covers: her drawn body with room for the bob and the ears."""
    rect = mascot.drawn_rect().adjusted(-10, -12, 10, 6)
    return rect.intersected(mascot.rect())


class _StillLife:
    """Her plush physics held at rest for the loop's pictures: her body at the puck's resting
    angle, springs and squash at rest, eyes ahead, no touch faces."""

    def __init__(self, life):
        from collections import defaultdict
        from types import SimpleNamespace
        carried = life.carried
        self.carried = None if carried is None else SimpleNamespace(angle=float(carried.angle), valid=lambda: True)
        self.lean = 0.0
        self.squash = SimpleNamespace(e=0.0, pivot=(0.0, 0.0), axis=0.0)
        self.gaze = [0.0, 0.0, 0.0, 0.0]
        rest = SimpleNamespace(lift=0.0, angle=0.0, stretch=0.0)
        self.rig = SimpleNamespace(parts=defaultdict(lambda: rest), settled=lambda: True)

    def advance(self, *_args, **_kwargs):
        return '', 0.0, 0.0, 0

    def eyes_closed(self, _now):
        return False

    mouth_open = eyes_closed

    def blush_now(self, _now):
        return 0.0

    flash = blush_now

    def glare(self, _now):
        return None

    def rebase(self):
        pass


def _resting_angle(mascot) -> float:
    return round(float(mascot.life.carried.angle), 2) if _carried(mascot) else 0.0


def loop_key(mascot) -> tuple:
    """Everything that changes her pictures; a loop drawn for another key is not shown."""
    raster = mascot._scaled
    crop = crop_rect(mascot)
    return (mascot.width(), mascot.height(), round(mascot.devicePixelRatioF(), 3), mascot.mascot_height,
            bool(mascot.mirrored), tuple(sorted(mascot.expression.items())),
            round(mascot.room.x(), 1), round(mascot.room.y(), 1), _carried(mascot), _resting_angle(mascot),
            (crop.x(), crop.y(), crop.width(), crop.height()), getattr(raster, 'key', None))


class Loop:
    """The finished pictures: premultiplied BGRA rows, ``size`` device pixels each."""

    def __init__(self, key, crop, ratio, size, frames, blinks):
        self.key, self.crop, self.ratio, self.size = key, crop, ratio, size
        self.frames, self.blinks = frames, blinks          # [bytes], {frame index: bytes}


class LoopRender:
    """Draws one ``Loop`` for ``mascot`` in slices; ``step()`` returns the Loop once it is done."""

    def __init__(self, mascot):
        self.mascot = mascot
        self.key = loop_key(mascot)
        self.crop = crop_rect(mascot)
        self.ratio = mascot.devicePixelRatioF()
        self.size = (max(1, round(self.crop.width() * self.ratio)), max(1, round(self.crop.height() * self.ratio)))
        self.frames: list = []
        self.blinks: dict = {}
        self._todo = [(k, False) for k in range(FRAMES)] + [(BLINK_AT + i, True) for i in range(BLINK_FRAMES)]

    def stale(self) -> bool:
        """Drawn for another size, screen, side or face: start again."""
        return loop_key(self.mascot) != self.key

    def step(self, budget_s: float = SLICE_S):
        """Draw for up to ``budget_s`` (nothing while something lasting is on: a prop, a mood...)."""
        if not drawable(self.mascot):
            return None
        began = time.perf_counter()
        while self._todo:
            k, shut = self._todo.pop(0)
            picture = self._draw(k, shut)
            if shut:
                self.blinks[k] = picture
            else:
                self.frames.append(picture)
            if time.perf_counter() - began > budget_s:
                break
        if self._todo:
            return None
        return Loop(self.key, self.crop, self.ratio, self.size, self.frames, self.blinks)

    def _draw(self, k: int, shut: bool) -> bytes:
        """Her picture at ``t = k / FPS``, everything that does not loop held at rest."""
        from PySide6.QtCore import QPoint, Qt
        from PySide6.QtGui import QImage, QRegion
        mascot = self.mascot
        saved = {name: getattr(mascot, name) for name in (
            'clock', 'life', '_next_blink', '_blink_until', '_talk_until', '_open_until', '_hop_from',
            '_resident_requested_at', '_sway_at', '_loop_drawing', 'ear_bias', 'lean', '_move', '_stickers',
            '_sway', '_sway_v')}
        interval = mascot._timer.interval()
        image = QImage(self.size[0], self.size[1], QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(Qt.GlobalColor.transparent)
        image.setDevicePixelRatio(self.ratio)
        at = mascot._started + k / FPS
        try:
            mascot.clock = lambda: at
            # Springs at rest, eyes ahead; out on the page, her body at the puck's resting angle.
            mascot.life = _StillLife(saved['life']) if saved['life'] is not None and saved['life'].carried is not None else None
            mascot._next_blink = math.inf
            mascot._blink_until = math.inf if shut else -math.inf
            mascot._talk_until = mascot._open_until = 0.0
            mascot._hop_from = -1e9
            mascot._resident_requested_at = None
            mascot._sway_at = 0.0
            mascot._loop_drawing = True            # no glare sweep (its own 3.6 s period)
            mascot.ear_bias = mascot.lean = 0.0    # at rest (``settle`` puts them there at the hand-over)
            mascot._move, mascot._stickers = None, []          # a passing fidget is not in the loop
            mascot._sway = mascot._sway_v = 0.0
            mascot.render(image, QPoint(0, 0), QRegion(self.crop), mascot.RenderFlag(0))
        finally:
            for name, value in saved.items():
                setattr(mascot, name, value)
            if mascot._timer.interval() != interval:
                mascot._timer.setInterval(interval)
        return bytes(image.constBits())[:self.size[0] * 4 * self.size[1]]


__all__ = ['BLINK_AT', 'BLINK_FRAMES', 'FPS', 'FRAMES', 'LOOP_S', 'Loop', 'LoopRender', 'crop_rect', 'loop_key',
           'drawable', 'loopable', 'settle', 'why_not']
