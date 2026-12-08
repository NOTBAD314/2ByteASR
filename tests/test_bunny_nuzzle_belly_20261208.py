"""兔白 nuzzles the pointer, lies belly up, and edge hits cost her flight nothing (2026-12-08).

User (2026-12-08): thrown, she visibly stutters when she hits a screen edge. When she sneaks up on the
pointer she should not always grab it, but lean her head in and rub it to be petted, like a kitten;
and now and then she should just flop down on her back.
"""
from __future__ import annotations

import time

import pytest


@pytest.fixture
def app():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def _until(app, condition, seconds=6.0, each=None):
    deadline = time.monotonic() + seconds
    while not condition() and time.monotonic() < deadline:
        if each is not None:
            each()
        app.processEvents()
        time.sleep(0.01)
    return condition()


@pytest.fixture
def page(app, monkeypatch):
    from PySide6.QtWidgets import QWidget
    from twobyteasr.app import bunny_chat, bunny_errands, bunny_puck
    monkeypatch.setattr(bunny_chat.BunnyChat, 'FLOATING', False)
    monkeypatch.setattr(bunny_chat, 'ai_readiness', lambda settings: (True, 'DeepSeek · deepseek-chat'))
    monkeypatch.setattr(bunny_puck, 'REST_BEFORE_HOME_MS', 50)
    monkeypatch.setattr(bunny_puck, 'SETTLE_MS', 60)
    monkeypatch.setattr(bunny_errands, 'PACE', 0.05)
    window = QWidget()
    window.resize(1200, 800)
    window.show()
    app.processEvents()
    yield window
    chat = getattr(window, '_bunny_chat', None)
    if chat is not None:
        chat.close_chat()
    window.close()
    window.deleteLater()
    app.processEvents()


def _folded(page):
    from twobyteasr.app import bunny_chat
    chat = bunny_chat.show_bunny(page)
    if chat is None:
        pytest.skip('no mascot pictures in this build')
    return chat


class _Pointer:
    """An injected pointer (window coordinates) for her errands: no real mouse, no focus needed."""

    def __init__(self, errands, monkeypatch, at):
        from PySide6.QtCore import QPointF
        self.at = QPointF(at)
        monkeypatch.setattr(errands, '_cursor_point', lambda: QPointF(self.at))


def _beside_head(chat, dx=40.0, dy=0.0):
    from PySide6.QtCore import QPointF
    from twobyteasr.app.bunny_errands import HEAD_RUB
    head = chat.puck.window_point(HEAD_RUB)
    return QPointF(head.x() + dx, head.y() + dy)


def _quiet(chat, monkeypatch):
    errands = chat.errands
    errands._watcher.stop()
    errands._check.stop()
    errands.input_at = time.monotonic() - 60
    chat.mascot.reduced_motion = False     # a test machine may have Windows animations off
    chat.mascot.stop_move()


# ---------------------------------------------------------------- the moves themselves
def test_the_new_moves_are_valid_and_join_up():
    from twobyteasr.design import bunny_moves as m
    for name in ('creep', 'nuzzle', 'roll_over', 'belly_up', 'roll_up'):
        move = m.MOVES[name]
        for i in range(41):
            pose = move.pose(i / 40, i / 40 * move.seconds)
            assert pose.valid(), (name, i)
    assert m.MOVES['creep'].loop and m.MOVES['nuzzle'].loop and m.MOVES['belly_up'].loop
    assert not m.MOVES['roll_over'].loop and not m.MOVES['roll_up'].loop, 'these end by themselves'
    end = m.MOVES['roll_over'].pose(1.0, m.ROLL_OVER_S)
    lying = m.MOVES['belly_up'].pose(0.0, 0.0)
    up = m.MOVES['roll_up'].pose(0.0, 0.0)
    assert abs(end.turn - lying.turn) < 1.5 and abs(lying.turn - up.turn) < 1.5, 'no jump between them'
    assert abs(m.MOVES['roll_up'].pose(1.0, m.ROLL_UP_S).turn) < .5, 'upright again at the end'
    assert lying.gravity and not m.MOVES['nuzzle'].pose(.3, .3).gravity


# ---------------------------------------------------------------- the chooser
def test_a_resting_pointer_near_her_makes_her_creep_up_and_nuzzle(app, page, monkeypatch):
    from twobyteasr.app import bunny_errands
    chat = _folded(page)
    errands = chat.errands
    _quiet(chat, monkeypatch)
    monkeypatch.setattr(errands, '_watchable', lambda: True)
    monkeypatch.setattr(bunny_errands, 'NUZZLE_CHANCE', 1.0)
    monkeypatch.setattr(bunny_errands, 'NUZZLE_HOVER_S', 0.05)
    _Pointer(errands, monkeypatch, _beside_head(chat, -170, -10))
    errands._watch()
    time.sleep(.08)
    errands._watch()
    assert errands.name == 'nuzzle'
    errands.interrupt()


@pytest.mark.parametrize('blocked', ['typing', 'button_held', 'gap', 'far'])
def test_no_nuzzle_while_the_user_works_or_holds_a_button(app, page, monkeypatch, blocked):
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication
    from twobyteasr.app import bunny_errands
    chat = _folded(page)
    errands = chat.errands
    _quiet(chat, monkeypatch)
    monkeypatch.setattr(errands, '_watchable', lambda: True)
    monkeypatch.setattr(bunny_errands, 'NUZZLE_CHANCE', 1.0)
    monkeypatch.setattr(bunny_errands, 'NUZZLE_HOVER_S', 0.05)
    at = _beside_head(chat, -170, -10)
    if blocked == 'typing':
        errands.input_at = time.monotonic()
    elif blocked == 'button_held':
        monkeypatch.setattr(QApplication, 'mouseButtons', staticmethod(lambda: Qt.MouseButton.LeftButton))
    elif blocked == 'gap':
        errands.nuzzle_at = time.monotonic()
    else:
        at = _beside_head(chat, -bunny_errands.NUZZLE_REACH - 80, 0)
    _Pointer(errands, monkeypatch, at)
    errands._watch()
    time.sleep(.08)
    errands._watch()
    assert errands.name == ''


def test_she_is_not_watching_the_pointer_when_she_may_not(app, page, monkeypatch):
    """Reduced motion, the card open, busy or the studio's editor: no nuzzle and no belly."""
    chat = _folded(page)
    errands, mascot = chat.errands, chat.mascot
    _quiet(chat, monkeypatch)
    monkeypatch.setattr(errands, '_free', lambda allow_fidget=False: True)
    assert errands._watchable() and errands._belly_allowed()
    mascot.reduced_motion = True
    assert not errands._belly_allowed() and not errands._belly_allowed(after_pet=True)
    mascot.reduced_motion = False
    monkeypatch.setattr(errands, 'context', lambda: 'editor')
    assert not errands._watchable() and not errands._belly_allowed()
    monkeypatch.undo()


def test_the_rare_belly_flop_comes_from_her_fidgets_and_from_a_long_pat(app, page, monkeypatch):
    from twobyteasr.app import bunny_errands
    chat = _folded(page)
    errands = chat.errands
    _quiet(chat, monkeypatch)
    _Pointer(errands, monkeypatch, _beside_head(chat, -700, -300))
    assert 0 < bunny_errands.BELLY_IDLE_CHANCE <= .1 and bunny_errands.BELLY_GAP_S >= 60, 'rare'
    monkeypatch.setattr(bunny_errands, 'BELLY_IDLE_CHANCE', 1.0)
    errands._fidget(may_step=False)
    assert errands.name == '', 'not in her small editor fidgets'
    errands._fidget(may_step=True)
    assert errands.name == 'belly_up'
    errands.interrupt()
    errands._fidget(may_step=True)
    assert errands.name != 'belly_up', 'at most every BELLY_GAP_S'
    errands.interrupt()
    chat.mascot.stop_move()
    # A long pat: with the pat gap passed and her free, she may roll over.
    errands.belly_at = time.monotonic() - bunny_errands.BELLY_PET_GAP_S - 1
    monkeypatch.setattr(bunny_errands, 'PET_BELLY_CHANCE', 1.0)
    monkeypatch.setattr(errands, '_free', lambda allow_fidget=False: False)
    assert not errands.petted_long() and errands.name == ''
    monkeypatch.setattr(errands, '_free', lambda allow_fidget=False: True)
    assert errands.petted_long() and errands.name == 'belly_up'
    errands.interrupt()


def test_a_sneak_up_is_mostly_a_nuzzle_and_sometimes_still_a_pounce(app, page, monkeypatch):
    from twobyteasr.app import bunny_errands
    chat = _folded(page)
    errands = chat.errands
    _quiet(chat, monkeypatch)
    assert .5 < bunny_errands.NUZZLE_SHARE < 1.0
    point = _beside_head(chat, -170, -10)
    picks = [errands._sneak_choice(point)[0] for _ in range(300)]
    nuzzles = picks.count('nuzzle')
    assert picks.count('pounce') > 30 and nuzzles > 150, (nuzzles, len(picks))


# ---------------------------------------------------------------- the nuzzle
def test_nuzzle_never_grabs_the_pointer_and_ends_back_at_rest(app, page, monkeypatch):
    from twobyteasr.app import bunny_errands
    chat = _folded(page)
    errands, mascot, puck = chat.errands, chat.mascot, chat.puck
    _quiet(chat, monkeypatch)
    monkeypatch.setattr(bunny_errands, 'PET_BELLY_CHANCE', 0.0)
    pointer = _Pointer(errands, monkeypatch, _beside_head(chat, -180, -20))
    seen = {'modes': set(), 'moves': set(), 'steps': set()}
    flip = [0]

    def watch():
        seen['modes'].add(puck.mode)
        seen['moves'].add(mascot.current_move)
        seen['steps'].add(type(errands._step).__name__)
        if isinstance(errands._step, bunny_errands.Nuzzle):     # a gentle stroke over her head
            flip[0] += 1
            head = puck.window_point(bunny_errands.HEAD_RUB)
            pointer.at.setX(head.x() + (6 if flip[0] % 2 else -6))
            pointer.at.setY(head.y() - 4)
    assert errands.start('nuzzle', pointer.at)
    assert _until(app, lambda: not errands.busy(), seconds=8, each=watch)
    assert 'nuzzle' in seen['moves'] and 'Nuzzle' in seen['steps']
    assert 'held' not in seen['modes'] and 'Dangle' not in seen['steps'] and 'Chase' not in seen['steps']
    assert not {'catch', 'cling'} & seen['moves']
    assert puck.mode == 'rest' and mascot.current_move not in ('creep', 'nuzzle') and not mascot.mirrored
    assert mascot.life is None or (mascot.life.focus is None and mascot.life.lean_until == 0.0)


def test_the_pointer_going_away_she_looks_after_it_and_gives_up(app, page, monkeypatch):
    from twobyteasr.app import bunny_errands
    chat = _folded(page)
    errands, mascot = chat.errands, chat.mascot
    _quiet(chat, monkeypatch)
    monkeypatch.setattr(bunny_errands, 'NUZZLE_S', (40.0, 40.0))
    pointer = _Pointer(errands, monkeypatch, _beside_head(chat, -160, -10))
    lines = []
    monkeypatch.setattr(errands, '_line', lambda text: lines.append(text))
    assert errands.start('nuzzle', pointer.at)
    assert _until(app, lambda: isinstance(errands._step, bunny_errands.Nuzzle), seconds=4)
    rub = errands._step
    pointer.at.setX(pointer.at.x() - 500)
    assert _until(app, lambda: not errands.busy(), seconds=4)
    assert rub.outcome == 'left'
    pool = set(bunny_errands.ERRAND_POOLS['nuzzle_left'][0] + bunny_errands.ERRAND_POOLS['nuzzle_left'][1])
    assert lines and lines[-1] in pool
    assert mascot.current_move != 'nuzzle' and not mascot.mirrored


def test_petted_while_nuzzling_she_may_roll_over_and_get_back_up(app, page, monkeypatch):
    from twobyteasr.app import bunny_errands
    chat = _folded(page)
    errands, mascot, puck = chat.errands, chat.mascot, chat.puck
    _quiet(chat, monkeypatch)
    monkeypatch.setattr(bunny_errands, 'PET_BELLY_CHANCE', 1.0)
    monkeypatch.setattr(bunny_errands, 'NUZZLE_S', (40.0, 40.0))
    errands.belly_at = -1e9
    pointer = _Pointer(errands, monkeypatch, _beside_head(chat, -160, -10))
    seen = set()
    flip = [0]

    def stroke():
        seen.add(mascot.current_move)
        if isinstance(errands._step, bunny_errands.Nuzzle):
            flip[0] += 1
            head = puck.window_point(bunny_errands.HEAD_RUB)
            pointer.at.setX(head.x() + (6 if flip[0] % 2 else -6))
            pointer.at.setY(head.y() - 4)
    assert errands.start('nuzzle', pointer.at)
    assert _until(app, lambda: not errands.busy(), seconds=10, each=stroke)
    assert {'nuzzle', 'belly_up', 'roll_up'} <= seen, seen
    assert mascot.current_move not in ('roll_over', 'belly_up', 'roll_up', 'nuzzle') and puck.mode == 'rest'
    assert not mascot.mirrored


def test_a_click_while_she_nuzzles_is_a_pat_not_the_end_and_a_drag_still_picks_her_up(app, page, monkeypatch):
    from PySide6.QtCore import QEvent, QPointF, Qt
    from PySide6.QtGui import QMouseEvent
    from twobyteasr.app import bunny_errands
    chat = _folded(page)
    errands, mascot, puck = chat.errands, chat.mascot, chat.puck
    _quiet(chat, monkeypatch)
    monkeypatch.setattr(bunny_errands, 'NUZZLE_S', (40.0, 40.0))
    pointer = _Pointer(errands, monkeypatch, _beside_head(chat, -160, -10))
    assert errands.start('nuzzle', pointer.at)
    assert _until(app, lambda: isinstance(errands._step, bunny_errands.Nuzzle), seconds=4)
    assert errands.touchable()

    def mouse(kind, local):
        held = kind != QEvent.Type.MouseButtonRelease
        button = Qt.MouseButton.LeftButton if kind != QEvent.Type.MouseMove else Qt.MouseButton.NoButton
        return QMouseEvent(kind, QPointF(local), QPointF(mascot.mapToGlobal(local.toPoint())), button,
                           Qt.MouseButton.LeftButton if held else Qt.MouseButton.NoButton,
                           Qt.KeyboardModifier.NoModifier)
    face = mascot.rig_to_widget(458, 470)
    chat.eventFilter(mascot, mouse(QEvent.Type.MouseButtonPress, face))
    chat.eventFilter(mascot, mouse(QEvent.Type.MouseButtonRelease, face))
    assert errands.name == 'nuzzle' and chat.collapsed, 'still nuzzling; the card did not open'
    assert 'heart' in mascot.stickers
    chat.eventFilter(mascot, mouse(QEvent.Type.MouseButtonPress, face))
    chat.eventFilter(mascot, mouse(QEvent.Type.MouseMove, QPointF(face.x() + 60, face.y() + 40)))
    assert not errands.busy() and puck.mode == 'held', 'a drag picks her up and ends the nuzzle'
    chat.eventFilter(mascot, mouse(QEvent.Type.MouseButtonRelease, QPointF(face.x() + 60, face.y() + 40)))
    assert _until(app, lambda: puck.mode == 'rest', seconds=8)


# ---------------------------------------------------------------- belly up
def test_on_her_back_a_rub_or_click_makes_her_giggle_and_she_gets_up(app, page, monkeypatch):
    from twobyteasr.app import bunny_errands
    chat = _folded(page)
    errands, mascot, puck = chat.errands, chat.mascot, chat.puck
    _quiet(chat, monkeypatch)
    _Pointer(errands, monkeypatch, _beside_head(chat, -700, -300))
    monkeypatch.setattr(bunny_errands, 'BELLY_LOOPS', (2, 2))
    lines = []
    monkeypatch.setattr(errands, '_line', lambda text: lines.append(text))
    assert errands.start('belly_up', False)
    assert _until(app, lambda: isinstance(errands._step, bunny_errands.BellyUp), seconds=4)
    assert mascot.current_move == 'belly_up' and errands.touchable()
    belly = errands._step
    assert errands.touched('body')
    assert belly.loops == 3 and 'notes' in mascot.stickers
    assert _until(app, lambda: not errands.busy(), seconds=6)
    assert mascot.current_move not in ('roll_over', 'belly_up', 'roll_up') and puck.mode == 'rest'
    belly_pool = {line for pair in (bunny_errands.ERRAND_POOLS[key] for key in ('belly', 'belly_rub', 'belly_done'))
                  for style in pair for line in style}
    assert lines and all(line in belly_pool for line in lines)


# ---------------------------------------------------------------- edge hits (the stutter)
def test_an_edge_hit_loads_nothing_and_says_nothing_in_the_hit_frame(app, page, monkeypatch):
    """Measured 2026-12-08: a hit used to say a line (6-19 ms of card layout), show and raise a
    full-window glow layer (0.5-3 ms) and could start the audio process (12-30 ms) right then."""
    from PySide6.QtCore import QPointF
    from twobyteasr.app import bunny_touch
    chat = _folded(page)
    puck = chat.puck
    _quiet(chat, monkeypatch)
    said, shown, raised = [], [], []
    monkeypatch.setattr(chat, 'say', lambda *a, **k: said.append(a))
    puck.velocity = QPointF(-2400.0, 0.0)            # thrown: the glow layer goes up now, before any hit
    assert not puck.glow.isHidden()
    monkeypatch.setattr(puck.glow, 'show', lambda: shown.append(1))
    monkeypatch.setattr(puck.carrier, 'raise_', lambda: raised.append(1))
    for side in ('left', 'top', 'right', 'bottom'):
        puck._edge_hit(side, 1.0)
        chat.touch.bumped(1.0)
    assert not said and not shown and not raised, (said, shown, raised)
    assert puck.glow.flash is not None and puck.glow._flash_rect.width() < 300, 'only the small box repaints'
    # Her words about it come once she rests (and only with her card open).
    calls = []
    monkeypatch.setattr(bunny_touch.QTimer, 'singleShot', staticmethod(lambda ms, fn: calls.append(ms)))
    chat.touch.settled(folded=True)
    assert not calls
    chat.touch.bumped(1.0)
    chat.touch.settled(folded=False)
    assert calls == [bunny_touch.BUMP_LINE_DELAY_MS]
    puck.timer.stop()
    puck.glow.disarm()


def test_her_sound_output_is_warmed_ahead_not_at_the_first_bump(app, monkeypatch):
    from PySide6 import QtCore
    from twobyteasr.app import bunny_sfx
    from twobyteasr.design import frame_clock

    class Voice:
        enabled = True
        warmed = 0

        def play_effect(self, *_args, **_kwargs):
            return True

        def warm_up(self):
            Voice.warmed += 1
    shots = []
    monkeypatch.setattr(QtCore.QTimer, 'singleShot', staticmethod(lambda ms, fn: shots.append((ms, fn))))
    bunny_sfx.BunnySfx(Voice(), warm=True)
    assert shots and shots[0][0] == round(bunny_sfx.WARM_OUTPUT_AFTER_S * 1000)
    assert Voice.warmed == 0, 'not started on the spot'
    monkeypatch.setattr(frame_clock, 'motion_active', lambda: True)
    shots[0][1]()
    assert Voice.warmed == 0 and len(shots) == 2, 'mid-motion: tried again later'
    monkeypatch.setattr(frame_clock, 'motion_active', lambda: False)
    shots[1][1]()
    assert Voice.warmed == 1
