"""兔白 drawn by a player of her own while a project loads (2026-12-04, user: 「做兔白獨立繪製吧」)."""
from __future__ import annotations

import os
import time

import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')


@pytest.fixture
def app():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def _until(app, condition, seconds=8.0):
    deadline = time.monotonic() + seconds
    while not condition() and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.01)
    return condition()


def _resting(app, height=120):
    from twobyteasr.design.bunny_mascot import BunnyMascot
    mascot = BunnyMascot(None, height=height)
    mascot.reduced_motion = False          # (this machine may have Windows animations off)
    mascot.show()
    assert _until(app, lambda: mascot._layers() is not None), 'her layers were not prepared'
    return mascot


def test_her_resting_loop_is_her_own_picture_at_each_moment_and_loops(app):
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtGui import QImage, QRegion
    from twobyteasr.design import bunny_loop
    mascot = _resting(app)
    try:
        assert bunny_loop.loopable(mascot)
        render = bunny_loop.LoopRender(mascot)
        loop = None
        for _ in range(400):
            loop = render.step()
            if loop is not None:
                break
        assert loop is not None and len(loop.frames) == bunny_loop.FRAMES == 72
        assert sorted(loop.blinks) == list(range(bunny_loop.BLINK_AT, bunny_loop.BLINK_AT + bunny_loop.BLINK_FRAMES))
        one = loop.size[0] * loop.size[1] * 4
        assert all(len(picture) == one for picture in loop.frames)
        assert len(set(loop.frames)) > 30, 'she moves through the loop'
        assert loop.blinks[bunny_loop.BLINK_AT] != loop.frames[bunny_loop.BLINK_AT], 'eyes shut in the blink'
        # Frame k is exactly what the widget draws at t = k / FPS of her clock (springs at rest,
        # no glare sweep): the player can take over and hand back on the same frame.
        k = 17
        at = mascot._started + k / bunny_loop.FPS
        mascot.clock, mascot.life, mascot._next_blink, mascot._loop_drawing = (lambda: at), None, float('inf'), True
        mascot._blink_until = float('-inf')
        image = QImage(loop.size[0], loop.size[1], QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(Qt.GlobalColor.transparent)
        image.setDevicePixelRatio(loop.ratio)
        mascot.render(image, QPoint(0, 0), QRegion(loop.crop), mascot.RenderFlag(0))
        assert bytes(image.constBits())[:one] == loop.frames[k]
        # The loop closes: the ears, the ornament and the bob all share its period.
        angles = mascot._layer_angles
        assert angles(0.4) == pytest.approx(angles(0.4 + bunny_loop.LOOP_S))
    finally:
        mascot.close()
        mascot.deleteLater()


def test_a_move_or_a_mood_keeps_the_old_still_picture(app):
    from twobyteasr.design import bunny_loop
    mascot = _resting(app)
    try:
        mascot.set_mood('happy')
        assert not bunny_loop.loopable(mascot)
        mascot.set_mood('idle')
        assert bunny_loop.loopable(mascot)
        key = bunny_loop.loop_key(mascot)
        mascot.mirrored = True
        assert bunny_loop.loop_key(mascot) != key, 'turned the other way: that loop is not shown'
    finally:
        mascot.close()
        mascot.deleteLater()


def test_out_on_the_page_her_body_is_the_pucks_and_her_loop_holds_it_at_rest(app):
    """The big 兔白 hangs from the puck's body (``life.carried``, motion 'swing'): that loops too."""
    from twobyteasr.design import bunny_loop
    from twobyteasr.design.bunny_physics import Pose
    mascot = _resting(app)
    try:
        mascot.motion = 'swing'
        assert 'motion' in bunny_loop.why_not(mascot), 'swinging from the ring with no body: not a loop'
        mascot.enable_physics()
        mascot.life.carried = Pose(300.0, 300.0, 0.0, mascot.scale)
        assert bunny_loop.loopable(mascot), bunny_loop.why_not(mascot)
        key = bunny_loop.loop_key(mascot)
        render = bunny_loop.LoopRender(mascot)
        loop = None
        for _ in range(400):
            loop = render.step()
            if loop is not None:
                break
        assert loop is not None and len(set(loop.frames)) > 30, 'her ears and ornament move through it'
        assert mascot.life.carried is not None and mascot.life.__class__.__name__ == 'BunnyLife', 'her own physics back'
        mascot.life.carried = Pose(300.0, 300.0, .3, mascot.scale)
        assert bunny_loop.loop_key(mascot) != key, 'resting at another angle: drawn again'
        # At the hand-over a fidget and her gaze settle: she looks ahead, as in the loop.
        mascot.life.gaze[:] = [.8, .2, 0.0, 0.0]
        mascot.play('nod')
        assert not bunny_loop.loopable(mascot) and bunny_loop.settle(mascot)
        assert mascot.life.gaze[:2] == [0.0, 0.0] and mascot.current_move == ''
    finally:
        mascot.close()
        mascot.deleteLater()


class _Away:
    def __init__(self, ok=True):
        self.ok, self.calls = ok, []

    def begin(self, mascot):
        self.calls.append('begin')
        return self.ok

    def end(self):
        self.calls.append('end')


def test_handed_over_she_is_not_drawn_here_and_her_clock_runs_on(app):
    from twobyteasr.design.bunny_mascot import BunnyMascot
    now = [100.0]
    mascot = BunnyMascot(None, height=120)
    mascot.reduced_motion = False
    mascot.show()
    app.processEvents()
    mascot.clock = lambda: now[0]
    mascot.away = away = _Away()
    mascot.hold_still(True, 'loading')
    assert away.calls == ['begin'] and mascot.held_still and mascot.drawn_away
    assert not mascot._timer.isActive(), 'nothing is drawn here meanwhile'
    now[0] = 103.0
    assert mascot.clock() == 103.0, 'her clock keeps running: the player shows the same moment'
    mascot.hold_still(False, 'loading')
    assert away.calls == ['begin', 'end'] and not mascot.held_still and not mascot.drawn_away
    assert mascot.clock() == 103.0, 'back on the frame the player was showing, no jump'
    # Any other reason, or a player that could not show her: she stands still as before.
    mascot.away = refused = _Away(ok=False)
    mascot.hold_still(True, 'loading')
    assert mascot.held_still and not mascot.drawn_away
    now[0] = 105.0
    assert mascot.clock() == 103.0
    mascot.hold_still(False, 'loading')
    mascot.hold_still(True, 'host')
    assert refused.calls == ['begin'], 'only a loading project hands her over'
    mascot.hold_still(False, 'host')
    # Hidden while handed over: the player stops and she stands still where she was.
    mascot.away = away = _Away()
    mascot.hold_still(True, 'loading')
    mascot.hide()
    assert away.calls == ['begin', 'end'] and mascot.held_still and not mascot.drawn_away
    mascot.deleteLater()


def test_the_helper_is_started_by_the_frozen_app_and_from_source(monkeypatch, tmp_path):
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    text = (root / 'quick_start.py').read_text(encoding='utf-8')
    assert "'--bunny-loop'" in text and 'bunny_loop_player import child_main' in text
    from twobyteasr.app import bunny_loop_player
    monkeypatch.setenv(bunny_loop_player.ENV, '0')
    assert not bunny_loop_player.enabled()
