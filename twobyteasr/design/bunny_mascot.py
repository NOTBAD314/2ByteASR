"""The 2ByteASR bunny keychain, rebuilt from the user's PNGTuber Remix model.

2026-11-02 (user, loading pages): the loading surfaces use the bunny from
``兔子.pngRemix``. ``assets/mascot/bunny/rig.json`` lists its 26 layers in paint
order with the model's pivots and clip masks (glare clipped to the glasses
and the key ring). The widget blinks (open/closed eye layers), talks
(mouth layers), wiggles both ears around their roots, sweeps the glare and
bobs or swings around the key ring. Sad closes the eyes and drops the ears;
happy hops. Missing assets leave an empty widget, never an error.

2026-11-14 (「问问兔白」): ``play`` acts out a move, ``stick`` floats a sticker by her head and
``act`` does both (``bunny_moves``); ``ear_bias`` / ``lean`` / ``nudge`` let the chat turn her ears
toward something, lean her toward the input and sway her when the window is dragged.
``expression`` picks a layer whose role is ``"<role>:<name>"`` (new eyes or mouths the user draws,
added to rig.json) instead of the plain one, when the rig has it. ``clock`` can be replaced to
render frames at chosen times (the review page).

2026-11-26 (user, later): with her dialog box folded away she gets up to things with the software
(``app/bunny_errands.py``): ``hold`` puts a prop from ``bunny_props`` in her paws (a wrench, the term
library's book), ``mirrored`` turns her to face the other way, and a move's ``hang`` swings her about
the key ring while she dangles from a button.

2026-11-26 (「问问兔白」, feel B 真实布偶): ``enable_physics`` gives her a ``bunny_life.BunnyLife``:
every loose part swings on its own spring pendulum, she squashes and stretches, her eyes and the
layers' depth follow the pointer, and touch reactions can shut her eyes, blush or flash the
glasses. While the puck carries her (``life.carried``) she turns about her centre of mass and the
widget is a roomy square around it (``set_roomy``) so no turn or squash cuts her off; ``room`` is
the extra margin left of and above her card-sized box.
"""
from __future__ import annotations

import json
import math
import random
import time
from functools import lru_cache
from pathlib import Path

from PySide6.QtCore import QEvent, QPoint, QPointF, QRect, QRectF, QSize, QSizeF, Qt, QTimer, Slot
from PySide6.QtGui import QPainter, QPainterPath, QPixmap
from PySide6.QtWidgets import QWidget

from ..diagnostics import bunny_performance

FRAME_MS = 16


def mascot_root() -> Path:
    from ..runtime_paths import detect_install_root
    return detect_install_root() / 'assets' / 'mascot' / 'bunny'


@lru_cache(maxsize=1)
def load_rig():
    """(rig dict, {file: QPixmap}) or None when the assets are not installed."""
    root = mascot_root()
    try:
        rig = json.loads((root / 'rig.json').read_text('utf-8'))
    except (OSError, ValueError):
        return None
    images = {}
    for layer in rig.get('layers', ()):
        for name in (layer.get('img'), layer.get('mask')):
            if name and name not in images:
                pixmap = QPixmap(str(root / name))
                if pixmap.isNull():
                    return None
                images[name] = pixmap
    # Preserve PNGs and authored pivots. Crop only fully transparent margins
    # AFTER scaling, so pixel phase and the original animation are unchanged.
    try:
        import hashlib
        manifest=json.loads((root/'alpha-bounds.json').read_text('utf-8'))
        rig['_alpha_bounds']={name:entry['box'] for name,entry in manifest.get('images',{}).items()
            if name in images and hashlib.sha256((root/name).read_bytes()).hexdigest()==entry['sha256']}
    except (OSError,ValueError,KeyError):rig['_alpha_bounds']={}
    return rig, images


@lru_cache(maxsize=8)
def bunny_face_pixmap(size: int, ratio: float = 1.0) -> QPixmap:
    """A round crop of the bunny's face (progress knobs, small badges)."""
    side = max(1, round(size * ratio))
    out = QPixmap(side, side)
    out.fill(Qt.GlobalColor.transparent)
    source = _still_source()
    if source.isNull():
        return out
    # Face centre and span in the trimmed composite (561 x 664).
    crop = QRectF(283 - 200, 470 - 200, 400, 400)
    painter = QPainter(out)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    clip = QPainterPath()
    clip.addEllipse(QRectF(0, 0, side, side))
    painter.setClipPath(clip)
    painter.drawPixmap(QRectF(0, 0, side, side), source, crop)
    painter.end()
    out.setDevicePixelRatio(ratio)
    return out


@lru_cache(maxsize=8)
def bunny_head_pixmap(height: int, ratio: float = 1.0) -> QPixmap:
    """Her whole head with ears and key ring, ``height`` logical pixels tall (small markers). Null without the art."""
    source = _still_source()
    if source.isNull():
        return QPixmap()
    out = source.scaledToHeight(max(1, round(height * ratio)), Qt.TransformationMode.SmoothTransformation)
    out.setDevicePixelRatio(ratio)
    return out


@lru_cache(maxsize=1)
def _still_source() -> QPixmap:
    return QPixmap(str(mascot_root() / 'bunny_face.png'))


RESIDENT_HEIGHT, RESIDENT_MARGIN = 150, 16       # the big one in Home's corner (= BunnyChat.MASCOT_HEIGHT, MARGIN)


class ResidentStill(QWidget):
    """The authored first image while the optional chat card is assembled."""

    standing = False                   # the launch screen brought her here: no entrance of her own

    def __init__(self, window, page, height: int, margin: int, requested_at: float):
        super().__init__(page)
        self.setObjectName('bunnyResidentStill')
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.art = _still_source()
        width = round(height * self.art.width() / max(1, self.art.height()))
        self.pad_x, self.pad_top = round(width * .12), round(height * .14)
        self.destination = QRectF(self.pad_x, self.pad_top, width, height)
        self.resize(width + 2 * self.pad_x, height + self.pad_top + round(height * .06))
        self.owner = window
        self.margin = margin
        self._placement_pending = False
        self.requested_at = requested_at
        self.fade_start = None
        self.fade = None
        window.installEventFilter(self)
        self._place()

    def start_entrance(self, rise):
        from PySide6.QtCore import QVariantAnimation
        from .motion_tokens import BUNNY_ENTER, easing_curve
        self.fade_start = time.perf_counter()
        self.rise = rise
        self.fade = QVariantAnimation(self)
        self.fade.setDuration(BUNNY_ENTER.ms)
        self.fade.setEasingCurve(easing_curve(BUNNY_ENTER))
        self.fade.setStartValue(0.)
        self.fade.setEndValue(1.)
        self.fade.valueChanged.connect(lambda _value: self.update())
        self.fade.start()

    def _place(self):
        self._placement_pending = False
        window, margin, page = self.owner, self.margin, self.parentWidget()
        bottom = window.height() - margin
        start = getattr(window, 'start_button', None)
        if start is not None and start.isVisible() and start.window() is window:
            edge = start.mapTo(window, QPoint()).y()
            if self.height() + 2 * margin <= edge < window.height():
                bottom = edge - margin
        at = QPoint(max(0, window.width() - margin - self.width()), max(0, bottom - self.height()))
        self.move(page.mapFromGlobal(window.mapToGlobal(at)))

    def eventFilter(self, watched, event):
        if watched is self.owner and event.type() == QEvent.Type.Resize and not self._placement_pending:
            self._placement_pending = True
            QTimer.singleShot(0, self, self._place)
        return False

    def paintEvent(self, _event):
        if self.art.isNull():
            return
        with QPainter(self) as painter:
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            if self.fade is not None:
                opacity = self.fade.currentValue()
                painter.setOpacity(opacity)
                painter.translate(0, self.rise * (1 - opacity))
            painter.drawPixmap(self.destination, self.art, QRectF(self.art.rect()))
        if self.requested_at is not None:
            from ..diagnostics.editor_diagnostics import record
            record('bunny.resident.first_static',
                   duration_ms=round((time.perf_counter() - self.requested_at) * 1000, 3))
            self.requested_at = None


ENTRANCE_WAIT_S = 4.0              # enter(): this long at most for her layers before showing anyway
ZOOM_FEET = (455.0, 668.0)         # rig canvas, under her shoes (= BunnyPuck.FEET): ``zoom`` scales about it


class BunnyMascot(QWidget):
    """``motion``: ``bob`` (sitting, gentle bounce) or ``swing`` (hanging from the ring)."""

    def __init__(self, parent=None, *, height: int = 150, motion: str = 'bob'):
        super().__init__(parent)
        bunny_performance.raster_lifetime(created=1)
        self.destroyed.connect(lambda: bunny_performance.raster_lifetime(destroyed=1))
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground)
        self.motion = motion
        self.mood = 'idle'
        self._talk_until = 0.0
        self._open_until = 0.0
        self._hop_from = -1.0
        self._entrance = None              # fading in at her first real frame (enter())
        self._entrance_generation = 0
        self._entrance_canvas = None
        self._resident_requested_at = None
        self._on_resident_frame = None
        self.clock = time.perf_counter     # replaceable: rendering a move frame by frame
        self._move = None                  # (name, started)
        self._blend = None                 # 2026-12-11: (the pose blended from, when, seconds)
        self.sfx = None                    # 2026-11-27: her chat's bunny_sfx.BunnySfx (the resident only)
        self._stickers = []                # [(name, started)]
        self.ear_bias = 0.0                # degrees: both ears lean toward something (positive: right)
        self.lean = 0.0                    # degrees: the whole bunny leans (toward the input box)
        self.lean_target = 0.0             # where ``lean`` is easing to (the chat eases it)
        self._sway = 0.0                   # a spring: the window was dragged, she swings after it
        self._sway_v = 0.0
        self._sway_at = 0.0
        self.expression = {}               # role -> expression name (D: the user's own new layers)
        self.stretch = 0.0               # >0 taller and thinner, <0 squashed (the tutorial's puck)
        self.zoom = 1.0                  # <1 drawn smaller about her feet while her size changes (2026-12-08)
        self.impact_offset = QPointF()  # paint-only; never changes physics or window geometry
        self.life = None                 # 2026-11-26: plush physics (enable_physics)
        self.room = QPointF()            # extra margin while she is out on her own (set_roomy)
        self._roomy = False
        self.prop = None                 # (name, started): what she holds (bunny_props.PROPS)
        self._prop_leaving = None        # (name, started): shrinking away after put_away
        self.mirrored = False            # facing the other way (toward something on her left)
        # 2026-11-27 (user: every motion must be smooth): idle breathing may run at a calmer rate
        # (``idle_frame_ms``, the chat's 33 ms), but anything lively — a move, a sticker, a prop,
        # a hop, being carried, loose parts still swinging, an errand (``keep_lively``) — is drawn
        # on every beat.
        self.idle_frame_ms = FRAME_MS
        self.host_busy = None
        self._lively_until = 0.0
        self._still_reasons = set()      # hold_still: who asked her to stand still
        self._frozen = None              # (live clock, the moment she stopped, away) while held still
        # 2026-12-04 (user: 「做兔白獨立繪製吧」): while a project loads, ``away`` (app/bunny_loop_player)
        # may play her resting loop in a window of its own; she is then not drawn here at all.
        self.away = None
        self._loop_drawing = False       # design/bunny_loop is drawing her loop's pictures
        # 2026-11-27 (user: while she acts, her left and right are sometimes cut off): a move, a
        # sticker or a prop draws outside her standing body; whoever clips to that body (the puck's
        # resting mask) hears about it through ``on_animating(bool)``.
        self.on_animating = None
        self._animating = False
        self._base_size = QSize()
        self._started = self.clock()
        self._next_blink = self._started + 1.2
        self._blink_until = 0.0
        self._scaled = None
        self._scale_key = None
        self._glare_canvases = {}
        from .mascot_assets import provider
        self._assets = provider()
        self._assets.ready.connect(self._assets_ready)
        self.rig = (self._assets.rig, {}) if self._assets.rig else None
        self.trim = (self.rig[0]['trim'] if self.rig else [0, 0, 1, 1])
        self.set_mascot_height(height)
        from .frame_clock import FrameTimer
        self._timer = FrameTimer(self, FRAME_MS)       # on the shared beat (frame_clock, 2026-11-27)
        self.idle_suppressed = None
        self._timer.timeout.connect(self._animate_frame)
        from .ui_motion import reduced_motion, watch_motion
        self.reduced_motion = reduced_motion()
        watch_motion(self._motion_changed)

    @Slot(bool)
    def _motion_changed(self, reduced):
        self.reduced_motion = reduced
        if self.life is not None:
            self.life.rebase()
        if reduced:
            self.cancel_entrance()
            self._timer.stop()
        elif self.isVisible() and self.available and self._frozen is None and self._layers() is not None:
            self._timer.start()
        self.update()

    @property
    def available(self) -> bool:
        return self.rig is not None

    # Her drawn body on the rig canvas, ears to feet, without the keyring above her head
    # (alpha bounds of the layers in rig.json): what "centred" means when she sits on something.
    BODY_BOX = (178, 80, 739, 667)

    def body_center(self) -> QPointF:
        """The middle of her body (ears to feet, keyring left out) in this widget's coordinates."""
        left, top, right, bottom = self.BODY_BOX
        s = self.scale
        return QPointF(self.room.x() + self.pad_x + ((left + right) / 2 - self.trim[0]) * s,
                       self.room.y() + self.pad_top + ((top + bottom) / 2 - self.trim[1]) * s)

    def set_mascot_height(self, height: int) -> None:
        self.mascot_height = int(height)
        self.scale = self.mascot_height / float(self.trim[3])
        # Room for the hop above and the swing on both sides.
        self.pad_x = round(self.trim[2] * self.scale * 0.12)
        self.pad_top = round(self.mascot_height * 0.14)
        self._base_size = QSize(round(self.trim[2] * self.scale) + 2 * self.pad_x,
                                self.mascot_height + self.pad_top + round(self.mascot_height * 0.06))
        self._apply_room()

    # ------------------------------------------------------- plush physics (2026-11-26)
    def enable_physics(self) -> None:
        from .bunny_life import BunnyLife
        if self.life is None:
            self.life = BunnyLife()

    def docked_size(self) -> QSize:
        """Her size on the card (without the room she gets while out on her own)."""
        return QSize(self._base_size)

    def drawn_rect(self) -> QRect:
        """Her drawn body (ring to feet) as she stands upright, with what she holds, in this widget's coordinates."""
        s = self.scale
        rect = QRectF(self.room.x() + self.pad_x, self.room.y() + self.pad_top, self.trim[2] * s, self.mascot_height)
        if self.prop is not None:
            reach = 40 * s
            rect.adjust(-reach, -reach, reach, reach * 2)
        return rect.adjusted(-6, -14, 6, 8).toAlignedRect()

    def docked_com(self) -> QPointF:
        """Her centre of mass in her card-sized box."""
        from .bunny_physics import COM
        s = self.scale
        return QPointF(self.pad_x + (COM[0] - self.trim[0]) * s, self.pad_top + (COM[1] - self.trim[1]) * s)

    def com_point(self) -> QPointF:
        return self.docked_com() + self.room

    def set_roomy(self, roomy: bool) -> None:
        if bool(roomy) != self._roomy:
            self._roomy = bool(roomy)
            self._apply_room()

    def _apply_room(self) -> None:
        base = self._base_size
        if not self._roomy:
            self.room = QPointF()
            self.setFixedSize(base)
            return
        from .bunny_physics import ROOM_R
        c = self.docked_com()
        r = max(ROOM_R * self.scale, c.x(), c.y(), base.width() - c.x(), base.height() - c.y())
        self.room = QPointF(r - c.x(), r - c.y())
        side = math.ceil(2 * r)
        self.setFixedSize(QSize(side, side))

    def _body_angle(self) -> float:
        life = self.life
        return life.carried.angle + life.lean if life is not None and life.carried is not None else 0.0

    def rig_point(self, point: QPointF) -> tuple[float, float]:
        """The rig canvas point under ``point`` (this widget's coordinates)."""
        from .bunny_physics import COM, rot
        s = self.scale
        p = QPointF(point) - self.room - self.impact_offset
        x, y = (p.x() - self.pad_x) / s + self.trim[0], (p.y() - self.pad_top) / s + self.trim[1]
        angle = self._body_angle()
        if angle:
            dx, dy = rot(x - COM[0], y - COM[1], -angle)
            x, y = COM[0] + dx, COM[1] + dy
        if self.mirrored:
            x = 2 * self.MIRROR_X - x
        return x, y

    MIRROR_X = 458.0                     # the canvas column she turns about

    def rig_to_widget(self, x: float, y: float) -> QPointF:
        from .bunny_physics import COM, rot
        if self.mirrored:
            x = 2 * self.MIRROR_X - x
        angle = self._body_angle()
        if angle:
            dx, dy = rot(x - COM[0], y - COM[1], angle)
            x, y = COM[0] + dx, COM[1] + dy
        s = self.scale
        return QPointF(self.pad_x + (x - self.trim[0]) * s, self.pad_top + (y - self.trim[1]) * s) + self.room

    # -------------------------------------------------------------- control
    def talk(self, seconds: float = 0.7) -> None:
        self._talk_until = self.clock() + seconds
        self.update()

    def open_mouth(self, seconds: float = 0.08) -> None:
        """One syllable (2026-11-11, the tutorial's babble): the mouth opens now, not on the next flap."""
        self._open_until = self.clock() + seconds
        self.update()

    def animating(self) -> bool:
        """Drawn beyond her standing body now: a move, a sticker, a prop, a hop."""
        return (self._move is not None or bool(self._stickers) or self.prop is not None
                or self._prop_leaving is not None or self._hop_lift(self.clock()) > 0
                or self._entrance is not None)

    def _shape_check(self) -> None:
        now = self.animating()
        if now != self._animating:
            self._animating = now
            callback = self.on_animating
            if callback is not None:
                try:
                    callback(now)
                except RuntimeError:
                    self.on_animating = None

    def hold_still(self, still: bool, reason: str = 'host') -> None:
        """Stand still as one picture while ``reason`` asks for it (2026-12-03).

        User (2026-12-03): entering the project library and opening a project were choppy — she
        moved while the project loaded on the same thread, and every busy moment of the loading
        tore her motion. While the window does that heavy work she keeps her current pose, no
        frame timer runs, and nothing of her is redrawn unless something else asks. When the last
        reason goes, her clock goes on from the moment she stopped, so a move, a blink or a
        swinging ear carries on where it was instead of jumping."""
        if still:
            self._still_reasons.add(reason)
        else:
            self._still_reasons.discard(reason)
        frozen = bool(self._still_reasons)
        if frozen == (self._frozen is not None):
            return
        if frozen:
            live = self.clock
            at = live()
            # 2026-12-04: for a loading project, her resting loop may go on in its own window
            # (``away.begin`` returns once its first picture is up). Her clock then keeps running,
            # so whichever draws her shows the same moment, and here she draws nothing.
            away = False
            if reason == 'loading' and self.away is not None and self.isVisible():
                try:
                    away = bool(self.away.begin(self))
                except Exception:  # noqa: BLE001 - she stands still, as before
                    away = False
            self._frozen = (live, at, away)
            self._timer.stop()
            if away:
                self.repaint()
            else:
                self.clock = lambda: at
            return
        live, at, away = self._frozen
        self._frozen = None
        if away:
            # Herself again on the frame the player shows now, then the player's window goes.
            if self.isVisible() and self.available and not self.reduced_motion and self._layers() is not None:
                self._timer.start()
            self.repaint()
            self._end_away()
            return
        pause = max(0.0, live() - at)
        self.clock = (lambda: live() - pause) if pause else live
        if self.isVisible() and self.available and not self.reduced_motion and self._layers() is not None:
            self._timer.start()
        self.update()

    @property
    def held_still(self) -> bool:
        return self._frozen is not None

    @property
    def drawn_away(self) -> bool:
        """Her resting loop is being played in its own window (``away``) and not drawn here."""
        return self._frozen is not None and self._frozen[2]

    def _end_away(self) -> None:
        try:
            if self.away is not None:
                self.away.end()
        except Exception:  # noqa: BLE001 - the player's window goes by itself with its owner
            pass

    def keep_lively(self, seconds: float = 0.5) -> None:
        """Draw her on every beat for at least ``seconds`` (an errand, a pounce, a reaction)."""
        self._lively_until = max(self._lively_until, self.clock() + seconds)
        if self._timer.isActive() and self._timer.interval() != FRAME_MS:
            self._timer.setInterval(FRAME_MS)

    def _animate_frame(self):
        if self.idle_suppressed is not None and self._timer.interval() >= self.idle_frame_ms and self.idle_suppressed():
            return
        self.update()

    def _frame_rate_for(self, now: float, pose, lift, carried) -> int:
        life = self.life
        lively = (now < self._lively_until or pose is not None or bool(self._stickers) or lift
                  or self.prop is not None or self._prop_leaving is not None or carried
                  or self.mood == 'happy' or abs(self._sway) > .05 or abs(self._sway_v) > .05
                  or (life is not None and (abs(life.squash.e) > 1e-3 or not life.rig.settled())))
        if self.host_busy is not None and self.host_busy():
            return 33 if lively else 66
        return FRAME_MS if lively else self.idle_frame_ms

    def enter(self, tween, rise: float, *, cue_ms: int = 0, cue=None, still_visible: bool = False) -> None:
        """Fade in while rising ``rise`` px into place over ``tween`` (motion_tokens), no bounce;
        ``cue`` (e.g. her wave) runs ``cue_ms`` into it.

        2026-11-27 (user: at start she popped in two or three seconds late): the clock starts at
        her first frame drawn with her real layers, so the still placeholder never flashes first.
        """
        from .motion_tokens import easing_curve
        self._entrance_generation += 1
        self._entrance = {'tween': tween, 'rise': float(rise), 'started': None, 'asked': self.clock(),
                          'curve': easing_curve(tween), 'cue_ms': int(cue_ms), 'cue': cue,
                          'still_visible': still_visible}
        QTimer.singleShot(round(ENTRANCE_WAIT_S * 1000), self, self.update)
        self.update()

    def cancel_entrance(self):
        self._entrance_generation += 1
        if self._entrance is not None:
            self._entrance = self._entrance_canvas = None
            self.update()

    def continue_entrance(self, started):
        # Transfer the placeholder's clock to the layered drawing at handoff.
        if started is not None and self._entrance is not None:
            self._entrance.update(started=started, still_visible=False)
            self.keep_lively(self._entrance['tween'].ms / 1000.)

    def entering(self) -> bool:
        return self._entrance is not None

    def _entrance_step(self, now: float):
        """(opacity, px still below her place) for this frame, or None once she stands there."""
        entrance = self._entrance
        if entrance is None:
            return None
        if entrance['started'] is None:
            entrance['started'] = now
            self.keep_lively(entrance['tween'].ms / 1000.0 + 0.1)
        elapsed_ms = (now - entrance['started']) * 1000.0
        k = elapsed_ms / max(1, entrance['tween'].ms)
        done = k >= 1.0 or self.reduced_motion
        cue = entrance['cue']
        if cue is not None and (done or elapsed_ms >= entrance['cue_ms']):
            entrance['cue'] = None
            generation = self._entrance_generation

            def deliver():
                if generation == self._entrance_generation and self.isVisible():
                    cue()

            QTimer.singleShot(0, self, deliver)
        if done:
            self._entrance = None
            self._entrance_canvas = None
            return None
        value = entrance['curve'].valueForProgress(max(0.0, k))
        if entrance['still_visible']:
            return None  # The static image is already at the final position and opacity.
        return value, entrance['rise'] * (1.0 - value)

    def hop(self) -> None:
        """One small jump (a click on the tutorial bunny)."""
        self._hop_from = self.clock()
        self._sound('hop')
        self.update()

    def _sound(self, name: str, move: bool = False) -> None:
        sfx = self.sfx
        if sfx is not None:
            try:
                sfx.move(name) if move else sfx.play(name)
            except Exception:  # noqa: BLE001 - a sound never stops a move
                pass

    def set_mood(self, mood: str) -> None:
        if mood != self.mood:
            self.mood = mood
            self.update()

    # ------------------------------------------------------- moves and stickers (2026-11-14)
    def play(self, name: str, blend: float = 0.0, sound: bool = True) -> bool:
        """Act out ``bunny_moves.MOVES[name]`` (a looping one runs until ``stop_move``). ``blend`` > 0
        (2026-12-11): ease over that many seconds from the pose she is in, for a move that does not
        start where the current one is; ``sound`` False: without the sound it starts with."""
        from .bunny_moves import MOVES
        if name not in MOVES or self.reduced_motion:
            return False
        if sound and (self._move is None or self._move[0] != name):
            self._sound(name, move=True)       # a looping move sounds once, as it starts
        now = self.clock()
        origin = self._pose(now) if blend > 0 and self._move is not None else None
        self._move = (name, now)
        self._blend = (origin, now, float(blend)) if origin is not None else None
        self._shape_check()
        self.update()
        return True

    def stop_move(self, name: str = '') -> None:
        if self._move is not None and (not name or self._move[0] == name):
            self._move = None
            self._shape_check()
            self.update()

    @property
    def current_move(self) -> str:         # (not "move": that is QWidget.move)
        return self._move[0] if self._move is not None else ''

    def stick(self, name: str) -> bool:
        """Float ``bunny_moves.STICKERS[name]`` by her head (a looping one stays until ``unstick``)."""
        from .bunny_moves import STICKERS
        if name not in STICKERS or self.reduced_motion:
            return False
        self._stickers = [item for item in self._stickers if item[0] != name] + [(name, self.clock())]
        self._shape_check()
        self.update()
        return True

    def hold(self, name: str) -> bool:
        """Put ``bunny_props.PROPS[name]`` in her paws until ``drop_prop``."""
        from .bunny_props import PROPS
        if name not in PROPS:
            return False
        if self.prop is None or self.prop[0] != name:
            self._sound('pop')                 # out it comes
        self.prop = (name, self.clock())
        self._shape_check()
        self.update()
        return True

    def drop_prop(self, name: str = '') -> None:
        if self.prop is not None and (not name or self.prop[0] == name):
            self.prop = None
            self._shape_check()
            self.update()

    PROP_IN_S, PROP_OUT_S = 0.24, 0.2

    def put_away(self, name: str = '') -> None:
        """She puts it back: it shrinks away into her paw instead of vanishing."""
        if self.prop is not None and (not name or self.prop[0] == name):
            self._prop_leaving = (self.prop[0], self.clock())
            self.prop = None
            self.update()

    @property
    def held(self) -> str:
        return self.prop[0] if self.prop is not None else ''

    def _prop_frame(self, painter, prop, pose, s) -> None:
        """Move the painter onto the paw that holds ``prop`` (its shift, turn and growth), like _draw_paws."""
        from .bunny_props import PAW_PIVOT
        paw = pose.paws.get(prop.paw) if (pose is not None and prop.paw) else None
        if not paw:
            return
        dx, dy, turn, *rest = paw
        grow = rest[0] if rest else 1.0
        painter.translate(dx * s, dy * s)
        if turn or grow != 1.0:
            pivot = QPointF(PAW_PIVOT[prop.paw][0] * s, PAW_PIVOT[prop.paw][1] * s)
            painter.translate(pivot)
            painter.rotate(turn)
            painter.scale(grow, grow)
            painter.translate(-pivot)

    def _draw_prop(self, painter, pose, s, now, front: bool) -> None:
        from .bunny_props import PROPS
        entries = []
        if self.prop is not None:
            name, started = self.prop
            entries.append((name, now - started, min(1.0, (now - started) / self.PROP_IN_S)))
        if self._prop_leaving is not None:
            name, started = self._prop_leaving
            k = (now - started) / self.PROP_OUT_S
            if k >= 1:
                self._prop_leaving = None
            else:
                entries.append((name, now - started, 1 - k))
        for name, t, grow in entries:
            prop = PROPS[name]
            grow = grow * grow * (3 - 2 * grow)
            painter.save()
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)    # drawn shapes keep smooth edges
            pivot = QPointF(prop.grow_about[0] * s, prop.grow_about[1] * s)
            if prop.still is not None and not front:       # 2026-12-08: a part that stays in her body's frame
                painter.save()
                if grow < .999:
                    painter.translate(pivot)
                    painter.scale(max(.01, grow), max(.01, grow))
                    painter.translate(-pivot)
                prop.still(painter, t, s)
                painter.restore()
            self._prop_frame(painter, prop, pose, s)
            if grow < .999:
                painter.translate(pivot)
                painter.scale(max(.01, grow), max(.01, grow))
                painter.translate(-pivot)
            if front:
                if prop.front is not None:
                    prop.front(painter, t, s)
            else:
                prop.back(painter, t, s)
            painter.restore()

    def unstick(self, name: str = '') -> None:
        self._stickers = [item for item in self._stickers if name and item[0] != name]
        self.update()

    @property
    def stickers(self) -> list:
        return [name for name, _started in self._stickers]

    def act(self, name: str) -> bool:
        """A named reaction (``bunny_moves.ACTS``): its move and its sticker together."""
        from .bunny_moves import ACTS
        act = ACTS.get(name)
        if act is None:
            return False
        played = self.play(act.move) if act.move else False
        stuck = self.stick(act.sticker) if act.sticker else False
        return played or stuck

    def nudge(self, push: float) -> None:
        """The window moved by ``push`` px: she swings after it a little (C7)."""
        if self.reduced_motion:
            return
        self._sway_v += max(-70.0, min(70.0, -push * 1.6))
        self.update()

    def _sway_step(self, now: float) -> float:
        dt = min(0.05, max(0.0, now - self._sway_at)) if self._sway_at else 0.0
        self._sway_at = now
        if dt and (self._sway or self._sway_v):
            self._sway_v += (-60.0 * self._sway - 7.0 * self._sway_v) * dt
            self._sway += self._sway_v * dt
            if abs(self._sway) < 0.05 and abs(self._sway_v) < 0.05:
                self._sway = self._sway_v = 0.0
        return max(-25.0, min(25.0, self._sway))

    def _pose(self, now: float):
        from .bunny_moves import MOVES
        if self._move is None:
            return None
        name, started = self._move
        move = MOVES.get(name)
        elapsed = now - started
        if move is None or not math.isfinite(elapsed) or elapsed < 0 or (not move.loop and elapsed >= move.seconds):
            self._move = None
            return None
        k = (elapsed % move.seconds) / move.seconds if move.loop else elapsed / move.seconds
        pose = move.pose(k, elapsed)
        blend = self._blend
        if blend is not None:
            origin, at, seconds = blend
            if at != started or elapsed >= seconds:
                self._blend = None
            else:
                from .bunny_moves import blend_poses
                pose = blend_poses(origin, pose, elapsed / seconds)
        if not pose.valid():
            self._move = None
            bunny_performance.recovery('invalid_action_transform')
            return None
        return pose

    # Looping stickers that stay until the chat takes them off (she is waiting / dozing). Any other
    # looping sticker is a reaction: it goes by itself. 2026-11-15 (user: "右边一直是晕着的") — the
    # dizzy stars looped forever because nothing ever took them off.
    HELD_STICKERS = frozenset({'dots', 'magnifier', 'zzz'})
    REACTION_STICKER_S = 3.6

    def _live_stickers(self, now: float):
        from .bunny_moves import STICKERS
        live = []
        for name, started in self._stickers:
            sticker = STICKERS[name]
            elapsed = now - started
            if not sticker.loop and elapsed >= sticker.seconds:
                continue
            if sticker.loop and name not in self.HELD_STICKERS and elapsed >= self.REACTION_STICKER_S:
                continue
            live.append((name, started))
        self._stickers = live
        return [(STICKERS[name], ((now - started) % STICKERS[name].seconds) / STICKERS[name].seconds
                 if STICKERS[name].loop else (now - started) / STICKERS[name].seconds) for name, started in live]

    STICKER_SCALE = 1.3

    @staticmethod
    def _draw_paws(painter, pixmap, at, paws, s):
        """The paws layer as two paws (left of x 458, right of it), each with its own shift and turn."""
        ratio = pixmap.devicePixelRatio() or 1.0
        width, height = pixmap.width() / ratio, pixmap.height() / ratio
        split = 458 * s - at.x()
        for side, pivot_x in (('left', 425), ('right', 492)):
            dx, dy, turn, *rest = paws.get(side, (0.0, 0.0, 0.0))
            grow = rest[0] if rest else 1.0          # a paw held out is drawn bigger, so a wave reads
            painter.save()
            painter.translate(dx * s, dy * s)
            pivot = QPointF(pivot_x * s, 612 * s)
            if turn or grow != 1.0:
                painter.translate(pivot)
                painter.rotate(turn)
                painter.scale(grow, grow)
                painter.translate(-pivot)
            clip = QRectF(at.x(), at.y(), split, height) if side == 'left' else QRectF(at.x() + split, at.y(), width - split, height)
            painter.setClipRect(clip)
            painter.drawPixmap(at, pixmap)
            painter.restore()

    @staticmethod
    def _draw_flash(painter, centre, radius, strength):
        """A four-pointed white star with a soft glow: the glasses catching the light."""
        from PySide6.QtGui import QColor, QPainterPath, QRadialGradient
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)    # inside the layer's save()
        glow = QRadialGradient(centre, radius * 1.4)
        light = QColor(255, 255, 255)
        light.setAlphaF(0.75 * strength)
        glow.setColorAt(0.0, light)
        light.setAlphaF(0.0)
        glow.setColorAt(1.0, light)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(glow)
        painter.drawEllipse(centre, radius * 1.4, radius * 1.4)
        path = QPainterPath()
        for i in range(8):
            r = radius if i % 2 == 0 else radius * .18
            a = math.radians(-90 + i * 45)
            point = QPointF(centre.x() + math.cos(a) * r, centre.y() + math.sin(a) * r)
            path.moveTo(point) if i == 0 else path.lineTo(point)
        path.closeSubpath()
        star = QColor(255, 255, 255)
        star.setAlphaF(min(1.0, 1.2 * strength))
        painter.setBrush(star)
        painter.drawPath(path)

    def _variant(self, role: str) -> str:
        """The role to draw for ``role``: an expression layer when one is chosen and present."""
        name = self.expression.get(role)
        if name and self.rig is not None and any(layer.get('role') == f'{role}:{name}' for layer in self.rig[0]['layers']):
            return f'{role}:{name}'
        return role

    def showEvent(self, event):
        if self.available and not self.reduced_motion and self._frozen is None and self._layers() is not None:
            self._timer.start()
        super().showEvent(event)

    def hideEvent(self, event):
        if self.drawn_away:
            # Hidden while the player draws her: it stops too, and she is still here when she shows.
            live = self._frozen[0]
            at = live()
            self._frozen = (live, at, False)
            self.clock = lambda: at
            self._end_away()
        self._timer.stop()
        self._entrance_canvas = None
        self._sway_at = 0.0
        self._sway_v = 0.0
        if self.life is not None:
            self.life.rebase()
        super().hideEvent(event)

    # ------------------------------------------------------------- painting
    def _layers(self):
        """Demand shared, background-prepared layers for this size and DPI.

        Until a new size or screen is ready, keep the previous complete set.
        Its raster size, DPR and offsets travel with the pixmaps."""
        ratio = self.devicePixelRatioF()
        key = self._assets.request(self.mascot_height, ratio)
        cached = self._assets.cache.get(key)
        if cached is not None and cached is not self._scaled:
            self._scaled = cached
            self._scale_key = key
            self._glare_canvases.clear()
        return self._scaled

    @Slot(object)
    def _assets_ready(self, _key):
        if self.isVisible():
            if (self._layers() is not None and not self.reduced_motion and self._frozen is None
                    and not self._timer.isActive()):
                self._timer.start()
            self.update()

    def _eyes_closed(self, now):
        if self.mood == 'sad':
            return True
        if now >= self._next_blink and now >= self._blink_until:
            self._blink_until = now + 0.14
            self._next_blink = now + 2.2 + random.random() * 2.6
        return now < self._blink_until and not self.reduced_motion

    def _mouth_open(self, now):
        return now < self._open_until or (now < self._talk_until and int(now / 0.11) % 2 == 0)

    HOP_S = 0.42

    def _hop_lift(self, now):
        k = (now - self._hop_from) / self.HOP_S
        return math.sin(math.pi * k) if 0.0 <= k < 1.0 and not self.reduced_motion else 0.0

    def _advance_life(self, life, now: float, docked_angle: float):
        from PySide6.QtGui import QCursor
        from .bunny_physics import COLL_R, FACE
        # Hit testing uses the body angle too. Validate it before even
        # constructing the screen-space inputs to the simulation.
        if life.carried is not None and not life.carried.valid():
            return life.advance(now, self.scale, docked_angle)
        face = self.mapToGlobal(self.rig_to_widget(*FACE).toPoint())
        body = self.mapToGlobal(self.com_point().toPoint())
        cursor = QCursor.pos()
        return life.advance(now, self.scale, docked_angle, face_global=(face.x(), face.y()),
                            cursor=(cursor.x(), cursor.y()), body_global=(body.x(), body.y()),
                            reach=COLL_R * self.scale, docked=life.carried is None)

    def paintEvent(self, _event):
        paint_started = time.perf_counter()
        if not self.available or self.drawn_away:
            return
        rig, _images = self.rig
        raster = self._layers()
        if raster is None:
            if self._entrance is not None:
                if self.clock() - self._entrance['asked'] < ENTRANCE_WAIT_S:
                    return                   # entering: she fades in with her real layers, not this
                self._entrance = None        # her layers never came: the still picture, as before
            # Her layers are still being prepared: the whole still picture at her real size.
            # 2026-11-15 (user): this used to be a round crop of her face blown up to her full
            # height, so on opening (the chat and the tutorial) she looked huge for a moment.
            still = _still_source()
            if not still.isNull():
                painter = QPainter(self)
                painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
                painter.drawPixmap(QRectF(self.pad_x, self.pad_top, self.trim[2] * self.scale, self.mascot_height),
                                   still, QRectF(still.rect()))
                painter.end()
            return
        now = self.clock()
        if not math.isfinite(now):
            now = time.perf_counter()
            if self.life is not None:
                self.life.rebase()
        if not abs(self.lean) <= 360 or not abs(self.ear_bias) <= 360 or not -.45 <= self.stretch <= .6:
            self.lean = self.ear_bias = self.stretch = 0.0
            bunny_performance.recovery('invalid_widget_transform')
        if not (abs(self.impact_offset.x()) <= self.width() and abs(self.impact_offset.y()) <= self.height()):
            self.impact_offset = QPointF()
            bunny_performance.recovery('invalid_widget_offset')
        t = 0.0 if self.reduced_motion else now - self._started
        s = self.scale
        pose = self._pose(now)
        sway = self._sway_step(now)
        life = self.life if not self.reduced_motion else None
        carried = life is not None and life.carried is not None
        idle_swing = (6 * math.sin(t * 2 * math.pi / 3.2) if self.motion == 'swing' and self.mood not in ('sad', 'happy')
                      and (pose is None or pose.base) else 0.0)
        result, simulation_ms = ('', 0.0, 0.0, 0), 0.0
        if life is not None:
            before_simulation = time.perf_counter()
            # 2026-12-08: a move that lays her down (belly up) tips her loose parts too, so her ears
            # and hair hang toward the floor instead of standing out sideways.
            tipped = pose.turn if pose is not None and pose.gravity else 0.0
            result = self._advance_life(life, now, math.radians(sway + self.lean + idle_swing + tipped))
            simulation_ms = (time.perf_counter() - before_simulation) * 1000
            carried = life.carried is not None
            if result[0] in ('invalid_input', 'invalid_pose'):
                self._move = None
                pose = None
        entrance = self._entrance_step(now)
        faded = None                         # her whole picture while she fades in
        if entrance is not None:
            # Fading in, she is drawn whole and then laid down at the opacity: layer by layer the
            # face would show through her hair.
            ratio = self.devicePixelRatioF()
            size = self.size() * ratio
            faded = self._entrance_canvas
            if faded is None or faded.size() != size or faded.devicePixelRatio() != ratio:
                faded = self._entrance_canvas = QPixmap(size)
                faded.setDevicePixelRatio(ratio)
            faded.fill(Qt.GlobalColor.transparent)
        painter = QPainter(self) if faded is None else QPainter(faded)
        # 2026-11-27 (profiling her frames, 3.5 ms each at 150 px, most of it in drawPixmap): her
        # ~25 layers are drawn turned and smoothly scaled, but without Antialiasing. Every layer
        # keeps a transparent margin, so it only changed the raster path: 2-3x faster, two to
        # four pixels a frame differ by at most 15/255. The drawn shapes (flash, fog, props,
        # stickers) still turn it on for themselves.
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.translate(self.impact_offset)
        painter.translate(self.room)
        if entrance is not None:
            painter.translate(0, entrance[1])
        if life is not None and abs(life.squash.e) > 1e-3:
            # Volume-keeping squash along its axis, about the hand that holds her or where she hit.
            q = self.docked_com() + QPointF(*life.squash.pivot)
            e = life.squash.e
            painter.translate(q)
            painter.rotate(math.degrees(life.squash.axis))
            painter.scale(1 + e, 1 / (1 + e))
            painter.rotate(-math.degrees(life.squash.axis))
            painter.translate(-q)
        # Canvas origin so the trimmed bunny sits at (pad_x, pad_top).
        painter.translate(self.pad_x - self.trim[0] * s, self.pad_top - self.trim[1] * s)
        if not .2 <= self.zoom <= 1.0:
            self.zoom = 1.0
        if raster.key[0] != self.mascot_height:
            # 2026-11-27 (user: switching scenes tore her apart, head, hair, ears and body each
            # somewhere else): resized (Studio makes her smaller) before her layers for the new
            # height were ready, the old height's layers were placed with the new scale. Until
            # the new set arrives everything below is laid out at the old set's scale, and the
            # whole picture is scaled to her new height.
            s = raster.key[0] / float(self.trim[3])
            painter.scale(self.scale / s, self.scale / s)
        if self.zoom != 1.0:
            # 2026-12-08 (user: changing pages she jerked off her place and back): her size used to
            # change in one frame in the middle of a spin. It eases now: the pictures of the bigger
            # size drawn smaller about the point under her shoes (``BunnyPuck.FEET``), which stays
            # where it is when the pictures of the other size take over.
            under = QPointF(ZOOM_FEET[0] * s, ZOOM_FEET[1] * s)
            painter.translate(under)
            painter.scale(self.zoom, self.zoom)
            painter.translate(-under)
        painter.save()                       # the stickers are drawn from here, not turned with her
        lift = self._hop_lift(now)
        if lift:
            painter.translate(0, -lift * 70 * s)
        feet = QPointF(455 * s, 650 * s)
        if self.stretch:   # 2026-11-11: picked up it stretches, landing it squashes (about its feet)
            painter.translate(feet)
            painter.scale(1 - 0.5 * self.stretch, 1 + self.stretch)
            painter.translate(-feet)
        ring = QPointF(rig['ring'][0] * s, rig['ring'][1] * s)
        if carried:
            from .bunny_physics import COM
            self._rotate(painter, QPointF(COM[0] * s, COM[1] * s), math.degrees(self._body_angle()))
        elif sway or self.lean:
            self._rotate(painter, ring if self.motion == 'swing' else feet, sway + self.lean)
        if life is not None and not carried and life.lean:
            self._rotate(painter, feet, math.degrees(life.lean))
        if carried or (pose is not None and not pose.base):
            pass
        elif self.mood == 'sad':
            self._rotate(painter, feet, -9)
            painter.translate(0, 10 * s)
        elif self.mood == 'happy':
            painter.translate(0, -abs(math.sin(t * math.pi / 0.5)) * 40 * s)
            self._rotate(painter, feet, 3 * math.sin(t * math.pi / 0.5))
        elif self.motion == 'swing':
            self._rotate(painter, ring, idle_swing)
        else:
            painter.translate(0, -(0.5 - 0.5 * math.cos(t * 2 * math.pi / 2.4)) * 16 * s)
            self._rotate(painter, feet, 1.5 * math.sin(t * 2 * math.pi / 2.4))
        if pose is not None:
            if pose.dx or pose.dy:
                painter.translate(pose.dx * s, pose.dy * s)
            if pose.turn:
                self._rotate(painter, feet, pose.turn)
            if pose.sx != 1.0 or pose.sy != 1.0:
                painter.translate(feet)
                painter.scale(pose.sx, pose.sy)
                painter.translate(-feet)
            if pose.spin:
                self._rotate(painter, QPointF(458 * s, 400 * s), pose.spin)   # about her middle
            if pose.hang:
                self._rotate(painter, ring, pose.hang)
            if pose.mirror:
                axis = QPointF(458 * s, 0)
                painter.translate(axis)
                painter.scale(-1, 1)
                painter.translate(-axis)
        if self.mirrored:
            axis = QPointF(self.MIRROR_X * s, 0)
            painter.translate(axis)
            painter.scale(-1, 1)
            painter.translate(-axis)
        closed, talking = self._eyes_closed(now), self._mouth_open(now)
        if pose is not None and pose.eyes_closed is not None:
            closed = pose.eyes_closed
        if pose is not None and pose.mouth_open is not None:
            talking = pose.mouth_open
        if life is not None:
            closed = closed or life.eyes_closed(now)
            talking = talking or life.mouth_open(now)
            from .bunny_physics import GAZE_SHIFT
            gaze_x, gaze_y = life.gaze[0] * GAZE_SHIFT[0] * s, life.gaze[1] * GAZE_SHIFT[1] * s
            extra_blush = life.blush_now(now)
            flash = life.flash(now)
            forced_glare = life.glare(now)
        else:
            extra_blush = flash = 0.0
            forced_glare = None
        shown = {'blink': self._variant('blink'), 'eyes': self._variant('eyes'),
                 'mouthOpen': self._variant('mouthOpen'), 'mouthClosed': self._variant('mouthClosed')}
        angles = self._layer_angles(t)
        for layer, name, role, base_role, pixmap, at, pivot, part, joint, depth in raster.layers:
            if base_role in shown and role != shown[base_role]:
                continue                      # another expression of this part is showing
            if (base_role == 'blink' and not closed) or (base_role == 'eyes' and closed) \
                    or (base_role == 'mouthOpen' and not talking) or (base_role == 'mouthClosed' and talking):
                continue
            painter.save()
            if life is not None:
                if depth:
                    painter.translate(depth * gaze_x, depth * gaze_y)
                if part is not None:
                    state = life.rig.parts[part.id]
                    if state.lift:
                        painter.translate(0, state.lift * s)
                    if state.angle:
                        self._rotate(painter, joint, math.degrees(state.angle))
                    if abs(state.stretch) > .002:     # an ear pulled long, thinner as it stretches
                        painter.translate(joint)
                        painter.rotate(math.degrees(part.angle))
                        painter.scale(1 + state.stretch, 1 / math.sqrt(1 + state.stretch))
                        painter.rotate(-math.degrees(part.angle))
                        painter.translate(-joint)
            angle = angles.get(name, 0)
            if name in ('左耳', '右耳'):
                angle += self.ear_bias
            if pose is not None:
                angle += pose.layer_turn.get(name, 0.0)
                shift = pose.layer_shift.get(name)
                if shift:
                    at = at + QPointF(shift[0] * s, shift[1] * s)
            if angle:
                self._rotate(painter, pivot, angle)
            if name == '双手' and (self.prop is not None or self._prop_leaving is not None):
                self._draw_prop(painter, pose, s, now, front=False)      # behind her paws: they hold it
            if layer.get('mask'):
                self._draw_glare(painter, layer, pixmap, raster.images[layer['mask']], at, t,
                                 forced_glare if forced_glare is not None else pose.glare if pose is not None else None,
                                 s, raster.offsets[layer['mask']])
            elif name == '双手' and pose is not None and pose.paws:
                self._draw_paws(painter, pixmap, at, pose.paws, s)
            elif name == '腮红' and pose is not None and pose.blush_scale != 1.0:
                centre = QPointF(458 * s, 568 * s)
                painter.translate(centre)
                painter.scale(pose.blush_scale, pose.blush_scale)
                painter.translate(-centre)
                painter.drawPixmap(at, pixmap)
                painter.setOpacity(min(1.0, max(0.0, pose.blush - 1)))
                painter.drawPixmap(at, pixmap)
                if pose.blush > 2:
                    painter.setOpacity(min(1.0, pose.blush - 2))
                    painter.drawPixmap(at, pixmap)
                painter.setOpacity(1.0)
            else:
                painter.drawPixmap(at, pixmap)
                blush = (pose.blush if pose is not None else 1.0) + (extra_blush if name == '腮红' else 0.0)
                if name == '腮红' and blush > 1:
                    painter.setOpacity(min(1.0, blush - 1))
                    painter.drawPixmap(at, pixmap)
                    if blush > 2:
                        painter.setOpacity(min(1.0, blush - 2))
                        painter.drawPixmap(at, pixmap)
                    painter.setOpacity(1.0)
                if name == '眼镜' and flash > 0:
                    self._draw_flash(painter, QPointF(548 * s, 532 * s), 64 * s * flash + 8 * s, flash)
                if name == '眼镜' and pose is not None and pose.fog > 0:
                    # Two soft ovals of mist over the lenses (canvas: lenses about x 400 and 518, y 548).
                    from PySide6.QtGui import QColor, QRadialGradient
                    painter.setRenderHint(QPainter.RenderHint.Antialiasing)    # inside the layer's save()
                    for lens_x in (400, 518):
                        centre = QPointF(lens_x * s, 548 * s)
                        gradient = QRadialGradient(centre, 70 * s)
                        mist = QColor(255, 255, 255)
                        mist.setAlphaF(0.85 * pose.fog)
                        gradient.setColorAt(0.0, mist)
                        mist.setAlphaF(0.55 * pose.fog)
                        gradient.setColorAt(0.6, mist)
                        mist.setAlphaF(0.0)
                        gradient.setColorAt(1.0, mist)
                        painter.setPen(Qt.PenStyle.NoPen)
                        painter.setBrush(gradient)
                        painter.drawEllipse(centre, 66 * s, 30 * s)
                if name == '眼镜' and pose is not None and pose.lens_flash > 0:
                    self._draw_flash(painter, QPointF(548 * s, 532 * s), 64 * s * pose.lens_flash, pose.lens_flash)
            painter.restore()
        if self.prop is not None or self._prop_leaving is not None:
            self._draw_prop(painter, pose, s, now, front=True)
        painter.restore()
        for sticker, k in self._live_stickers(now):
            painter.save()
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            head = QPointF(458 * s, 330 * s)               # stickers a third larger, about her head
            painter.translate(head)
            painter.scale(self.STICKER_SCALE, self.STICKER_SCALE)
            painter.translate(-head)
            sticker.draw(painter, k, s)
            painter.restore()
        painter.end()
        if faded is not None:
            painter = QPainter(self)
            painter.setOpacity(entrance[0])
            painter.drawPixmap(0, 0, faded)
            painter.end()
        if self._loop_drawing:
            return                           # a picture for design/bunny_loop: nothing else changes
        self._shape_check()
        want = self._frame_rate_for(now, pose, lift, carried)
        if self._timer.interval() != want:
            self._timer.setInterval(want)
        if self.life is not None and not self._loop_drawing:
            bunny_performance.frame(elapsed_ms=(time.perf_counter() - paint_started) * 1000,
                                    simulation_ms=simulation_ms, simulation=result, layers=len(raster.images),
                                    width=self.width(), height=self.height(), pending=len(self._assets.pending),
                                    cache_bytes=self._assets.bytes, interval_ms=want)
        if self._resident_requested_at is not None and (entrance is None or entrance[0] > 0):
            from ..diagnostics.editor_diagnostics import record
            record('bunny.resident.first_frame',
                   duration_ms=round((time.perf_counter() - self._resident_requested_at) * 1000, 3))
            self._resident_requested_at = None
            if self._on_resident_frame is not None:
                callback, self._on_resident_frame = self._on_resident_frame, None
                QTimer.singleShot(0, self, callback)

    @staticmethod
    def _rotate(painter, pivot, degrees):
        if degrees:
            painter.translate(pivot)
            painter.rotate(degrees)
            painter.translate(-pivot)

    def _layer_angles(self, t):
        if self.mood == 'sad':
            return {'左耳': -24, '右耳': 22}
        if self.reduced_motion:
            return {}
        wave = lambda period, delay=0.0: math.sin((t - delay) * 2 * math.pi / period)  # noqa: E731
        # 2026-12-04: the ears (2.6 s) and the ornament (3.4 s) now share the bob's 2.4 s period
        # (the ornament a little behind), so her resting motion is one loop (design/bunny_loop).
        return {'左耳': -4.5 + 4.5 * wave(2.4), '右耳': 5 - 5 * wave(2.4, .3),
                '头饰': -4 + 4 * wave(2.4, .7)}

    def _draw_glare(self, painter, layer, pixmap, mask, at, t, forced, s, mask_offset):
        """Glare sweeping across its parent, clipped to the parent's pixels (``forced``: a move's sweep).

        ``s``: the scale her layer set is laid out at (paintEvent's, which may be an older set's)."""
        if forced is None and self._loop_drawing:
            return                           # not in her resting loop (its own 3.6 s period)
        period, delay = 3.6, (1.4 if layer['name'] == '反光2' else 0.0)
        phase = ((t - delay) % period) / period
        k = 0.0 if phase < .55 else 1.0 if phase > .85 else (phase - .55) / .30
        if forced is not None and layer['name'] == '反光':
            k = max(0.0, min(1.0, forced))
        offset = QPointF((-260 + 520 * k) * s, (120 - 240 * k) * s)
        mask_at = QPointF(layer['maskShift'][0] * s, layer['maskShift'][1] * s) + mask_offset
        # 2026-11-27 (performance): most of the time the sweep is off its parent (before and after
        # it passes); nothing to draw then. And one canvas per glare, reused, not one per frame.
        glare_ratio = max(1e-6, pixmap.devicePixelRatio())
        mask_ratio = max(1e-6, mask.devicePixelRatio())
        glare_box = QRectF(at + offset, QSizeF(pixmap.width() / glare_ratio, pixmap.height() / glare_ratio))
        mask_box = QRectF(mask_at, QSizeF(mask.width() / mask_ratio, mask.height() / mask_ratio))
        if not glare_box.intersects(mask_box):
            return
        canvases = self._glare_canvases
        # The canvas has its mask's pixel ratio (not the widget's): a set prepared for another
        # screen keeps lining up until the set for this one arrives.
        key = (layer['name'], mask.width(), mask.height(), mask_ratio)
        canvas = canvases.get(key)
        if canvas is None:
            canvas = canvases[key] = QPixmap(mask.size())
            canvas.setDevicePixelRatio(mask_ratio)
        canvas.fill(Qt.GlobalColor.transparent)
        inner = QPainter(canvas)
        inner.drawPixmap(at + offset - mask_at, pixmap)
        inner.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)
        inner.drawPixmap(QPointF(0, 0), mask)
        inner.end()
        painter.drawPixmap(mask_at, canvas)


__all__ = ['BunnyMascot', 'bunny_face_pixmap', 'load_rig', 'mascot_root']
