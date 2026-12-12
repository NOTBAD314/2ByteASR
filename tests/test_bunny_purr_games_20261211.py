"""兔白 purrs when petted, and plays more games with the pointer (2026-12-11).

User (2026-12-10): petting her after she lies down gave a grating three-note 「嘻嘻嘻」; it should be
cuter, like a kitten's purr. More sounds, sound styles to choose, more detail in how she plays with the
pointer. These tests drive her real errands, puck and mascot with an injected pointer and a stand-in
voice that records what she would play (no audio device)."""
from __future__ import annotations

import math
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


class _Voice:
    """Records her effects (MascotVoice.play_effect) and channel fades."""

    enabled = True

    def __init__(self):
        self.effects, self.fades = [], []

    def play_effect(self, name, variant, pitch, volume, style='bunny', channel=''):
        self.effects.append((name, channel))
        return True

    def fade_channel(self, channel, seconds):
        self.fades.append((channel, seconds))
        return True

    def names(self):
        return [name for name, _channel in self.effects]


@pytest.fixture
def page(app, monkeypatch):
    from PySide6.QtWidgets import QWidget
    from twobyteasr.app import bunny_chat, bunny_errands, bunny_permissions, bunny_puck
    monkeypatch.setattr(bunny_chat.BunnyChat, 'FLOATING', False)
    monkeypatch.setattr(bunny_chat, 'ai_readiness', lambda settings: (True, 'DeepSeek · deepseek-chat'))
    monkeypatch.setattr(bunny_puck, 'REST_BEFORE_HOME_MS', 50)
    monkeypatch.setattr(bunny_puck, 'SETTLE_MS', 60)
    monkeypatch.setattr(bunny_errands, 'PACE', 0.05)
    monkeypatch.setattr(bunny_permissions, '_sound_style', 'bunny')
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


def _folded(page, monkeypatch):
    from twobyteasr.app import bunny_chat
    from twobyteasr.app.bunny_sfx import BunnySfx
    from PySide6.QtWidgets import QApplication
    chat = bunny_chat.show_bunny(page)
    if chat is None:
        pytest.skip('no mascot pictures in this build')
    app = QApplication.instance()
    # her entrance waves hello a moment after she appears: let it finish before a test drives her
    _until(app, lambda: not chat.mascot.entering() and chat.puck is not None and chat.puck.mode == 'rest', seconds=5)
    settle = time.monotonic() + .5
    _until(app, lambda: time.monotonic() > settle and chat.mascot.current_move != 'wave', seconds=4)
    errands = chat.errands
    errands._watcher.stop()
    errands._check.stop()
    errands.input_at = time.monotonic() - 60
    chat.mascot.reduced_motion = False
    chat.mascot.stop_move()
    voice = _Voice()
    chat.sfx = chat.mascot.sfx = BunnySfx(voice, warm=False)
    return chat, voice


class _Pointer:
    def __init__(self, errands, monkeypatch, at):
        from PySide6.QtCore import QPointF
        self.at = QPointF(at)
        monkeypatch.setattr(errands, '_cursor_point', lambda: QPointF(self.at))


def _belly(chat):
    from twobyteasr.app.bunny_errands import BELLY_CENTRE
    return chat.puck.window_point(BELLY_CENTRE)


def _on_her_back(app, chat, monkeypatch, at):
    from twobyteasr.app import bunny_errands
    errands = chat.errands
    pointer = _Pointer(errands, monkeypatch, at)
    lines = []
    monkeypatch.setattr(errands, '_line', lambda text: lines.append(text))
    assert errands.start('belly_up', False)
    assert _until(app, lambda: isinstance(errands._step, bunny_errands.BellyUp), seconds=4)
    return pointer, lines


# ---------------------------------------------------------------- the moves
def test_the_new_moves_are_valid_and_her_moves_on_her_back_meet_the_lying_pose():
    from twobyteasr.app.bunny_sfx import MOVE_SOUNDS, NAMES
    from twobyteasr.design import bunny_moves as m
    for name in ('belly_purr', 'belly_peek', 'belly_kick', 'belly_reach', 'hug', 'sniff', 'twirl'):
        move = m.MOVES[name]
        for index in range(41):
            assert move.pose(index / 40, index / 40 * move.seconds).valid(), (name, index)
    lying = m._belly_pose(m.BELLY_ANGLE, 1.0)
    for name in ('belly_purr', 'belly_peek', 'belly_kick', 'belly_reach'):
        for k in (0.0, 0.999):
            pose = m.MOVES[name].pose(k, 0.0)
            assert abs(pose.turn - lying.turn) < 1 and abs(pose.dx - lying.dx) < 2 and abs(pose.dy - lying.dy) < 2, name
    assert m.MOVES['belly_purr'].pose(.3, .5).eyes_closed and not m.MOVES['belly_peek'].pose(.5, .8).eyes_closed
    assert {MOVE_SOUNDS[name] for name in ('belly_kick', 'belly_peek', 'sniff', 'hug', 'twirl')} <= set(NAMES)


def test_a_blended_move_starts_from_the_pose_she_was_in():
    from twobyteasr.design import bunny_moves as m
    rolling = m.MOVES['belly_up'].pose(.25, .4)
    up = m.MOVES['roll_up'].pose(0.0, 0.0)
    start = m.blend_poses(rolling, up, 0.0)
    assert start.turn == pytest.approx(rolling.turn) and start.paws['left'][:3] == pytest.approx(rolling.paws['left'][:3])
    assert m.blend_poses(rolling, up, 1.0).turn == pytest.approx(up.turn)
    middle = m.blend_poses(rolling, up, .5)
    assert min(rolling.turn, up.turn) <= middle.turn <= max(rolling.turn, up.turn) and middle.valid()


def test_the_mascot_eases_into_a_blended_move(app, page, monkeypatch):
    from twobyteasr.design import bunny_moves as m
    chat, _voice = _folded(page, monkeypatch)
    mascot = chat.mascot
    clock = {'now': 500.0}
    monkeypatch.setattr(mascot, 'clock', lambda: clock['now'])
    assert mascot.play('belly_up')
    clock['now'] += m.BELLY_S * .25
    before = mascot._pose(clock['now'])
    assert mascot.play('roll_up', blend=.25)
    assert mascot._pose(clock['now']).turn == pytest.approx(before.turn, abs=.01)        # no jump
    clock['now'] += .3
    assert mascot._pose(clock['now']).turn == pytest.approx(m.MOVES['roll_up'].pose(.3 / m.ROLL_UP_S, .3).turn)


# ---------------------------------------------------------------- on her back
def test_stroking_her_belly_purrs_instead_of_giggling_then_she_asks_for_more(app, page, monkeypatch):
    from twobyteasr.app import bunny_errands
    chat, voice = _folded(page, monkeypatch)
    errands, mascot = chat.errands, chat.mascot
    monkeypatch.setattr(bunny_errands, 'BELLY_LOOPS', (2, 2))
    monkeypatch.setattr(bunny_errands, 'BELLY_MAX_S', 400.0)     # (PACE 0.05: 24 s would be over in 1.2 s)
    centre = _belly(chat)
    pointer, lines = _on_her_back(app, chat, monkeypatch, centre)
    seen, flip = set(), [0]

    def stroke():
        flip[0] += 1
        pointer.at.setX(centre.x() + (8 if flip[0] % 2 else -8))
        seen.add(mascot.current_move)
    deadline = time.monotonic() + 1.2
    _until(app, lambda: time.monotonic() > deadline, seconds=2, each=stroke)
    assert errands.name == 'belly_up', 'petted, she stays on her back'
    assert 'belly_purr' in seen and mascot.current_move == 'belly_purr'
    purrs = [effect for effect in voice.effects if effect[0].startswith('purr')]
    assert purrs and all(channel == 'purr' for _name, channel in purrs)
    assert 'giggle' not in voice.names(), 'no more 「嘻嘻嘻」 for a belly rub'
    assert any(line in {text for style in bunny_errands.ERRAND_POOLS['belly_purr'] for text in style} for line in lines)
    # the hand stops: the purr fades, she opens her eyes and beckons — more?
    assert _until(app, lambda: mascot.current_move == 'belly_peek', seconds=3)
    assert ('purr', 0.5) in voice.fades
    assert 'more' in voice.names()
    more = {text for style in bunny_errands.ERRAND_POOLS['belly_more'] for text in style}
    assert lines[-1] in more
    assert _until(app, lambda: not errands.busy(), seconds=8)
    assert mascot.current_move not in ('belly_up', 'belly_purr', 'belly_peek', 'roll_up') and chat.puck.mode == 'rest'


def test_a_click_on_her_tummy_makes_her_kick(app, page, monkeypatch):
    from twobyteasr.app import bunny_errands
    chat, voice = _folded(page, monkeypatch)
    errands, mascot = chat.errands, chat.mascot
    monkeypatch.setattr(bunny_errands, 'BELLY_LOOPS', (2, 2))
    _on_her_back(app, chat, monkeypatch, _belly(chat).__class__(5, 5))
    assert errands.touched('body')
    assert mascot.current_move == 'belly_kick' and 'kick' in voice.names() and 'notes' in mascot.stickers
    assert errands._step.loops == 3
    assert _until(app, lambda: mascot.current_move == 'belly_up', seconds=3), 'back to rolling after the kick'
    assert _until(app, lambda: not errands.busy(), seconds=8)


def test_the_pointer_hovering_above_her_gets_a_swat(app, page, monkeypatch):
    from PySide6.QtCore import QPointF
    from twobyteasr.app import bunny_errands
    chat, voice = _folded(page, monkeypatch)
    monkeypatch.setattr(bunny_errands, 'BELLY_LOOPS', (6, 6))
    centre = _belly(chat)
    h = chat.mascot.mascot_height
    _on_her_back(app, chat, monkeypatch, QPointF(centre.x(), centre.y() - .6 * h))
    assert _until(app, lambda: chat.mascot.current_move == 'belly_reach', seconds=3)
    assert 'swat' in voice.names()
    assert _until(app, lambda: not chat.errands.busy(), seconds=8)


def test_petted_while_she_nuzzles_she_purrs(app, page, monkeypatch):
    from twobyteasr.app import bunny_errands
    from twobyteasr.app.bunny_errands import HEAD_RUB
    chat, voice = _folded(page, monkeypatch)
    errands, puck = chat.errands, chat.puck
    monkeypatch.setattr(bunny_errands, 'NUZZLE_S', (40.0, 40.0))
    monkeypatch.setattr(bunny_errands, 'PET_BELLY_CHANCE', 0.0)
    head = puck.window_point(HEAD_RUB)
    pointer = _Pointer(errands, monkeypatch, head.__class__(head.x() - 160, head.y() - 10))
    flip = [0]

    def stroke():
        if isinstance(errands._step, bunny_errands.Nuzzle):
            flip[0] += 1
            now = puck.window_point(HEAD_RUB)
            pointer.at.setX(now.x() + (6 if flip[0] % 2 else -6))
            pointer.at.setY(now.y() - 4)
    assert errands.start('nuzzle', pointer.at)
    assert _until(app, lambda: any(name.startswith('purr') for name in voice.names()), seconds=6, each=stroke)
    assert not any(name == 'purr_sleepy' for name in voice.names()), 'standing, she never gets sleepy'
    errands.interrupt()
    assert ('purr', 0.5) in voice.fades


# ---------------------------------------------------------------- the pointer games
def _games(chat, monkeypatch):
    errands = chat.errands
    errands.input_at = errands.game_at = errands.pounce_at = -1e9
    errands._trail.clear()
    monkeypatch.setattr(errands, '_over_video', lambda point: False)
    return errands


def _feed(errands, points, t0):
    for index, (x, y, t) in enumerate(points):
        errands._trail.add(x, y, t0 + t)


def test_the_pointer_going_round_and_round_her_makes_her_dizzy(app, page, monkeypatch):
    from PySide6.QtCore import QPointF
    chat, voice = _folded(page, monkeypatch)
    errands = _games(chat, monkeypatch)
    middle = QPointF(errands._drawn(chat.puck.pos).center())
    r = chat.mascot.mascot_height
    now = time.monotonic()
    points = [(middle.x() + r * math.cos(i / 100 * 4.4 * math.pi), middle.y() + r * math.sin(i / 100 * 4.4 * math.pi), i * .035)
              for i in range(101)]
    _feed(errands, points[:30], now - 3.5)
    assert not errands._pointer_games(QPointF(*points[29][:2]), 300.0, now - 3.5 + points[29][2])
    assert errands._following and chat.mascot.life.focus is not None, 'half way round, her eyes follow it'
    _feed(errands, points[30:], now - 3.5)
    assert errands._pointer_games(QPointF(*points[-1][:2]), 300.0, now)
    assert errands.name == 'dizzy_circle' and chat.mascot.current_move == 'dizzy' and 'stars' in chat.mascot.stickers
    assert 'dizzy' in voice.names()


def test_a_cat_toy_wiggle_near_her_makes_her_pounce(app, page, monkeypatch):
    from PySide6.QtCore import QPointF
    chat, _voice = _folded(page, monkeypatch)
    errands = _games(chat, monkeypatch)
    middle = QPointF(errands._drawn(chat.puck.pos).center())
    started = []
    monkeypatch.setattr(errands, 'start', lambda name, target: started.append(name) or True)
    now = time.monotonic()
    _feed(errands, [(middle.x() + 150 + 50 * math.sin(2 * math.pi * 3 * i / 30), middle.y() - 40, i / 30 - 1.5)
                    for i in range(46)], now)
    assert errands._pointer_games(QPointF(middle.x() + 150, middle.y() - 40), 600.0, now)
    assert started == ['pounce']


def test_a_slow_slow_approach_to_her_face_makes_her_shy_and_a_resting_pointer_at_her_nose_a_sniff(app, page, monkeypatch):
    from PySide6.QtCore import QPointF
    from twobyteasr.app import bunny_errands
    chat, voice = _folded(page, monkeypatch)
    errands = _games(chat, monkeypatch)
    monkeypatch.setattr(bunny_errands, 'SHY_CHANCE', 1.0)
    nose = chat.puck.window_point(bunny_errands.NOSE)
    h = chat.mascot.mascot_height
    now = time.monotonic()
    _feed(errands, [(nose.x() + h * (1.0 - .8 * i / 39), nose.y(), i * 1.3 / 39 - 1.3) for i in range(40)], now)
    assert errands._pointer_games(QPointF(nose.x() + .2 * h, nose.y()), 60.0, now)
    assert errands.name == 'shy' and chat.mascot.current_move == 'shy' and 'shy' in voice.names()
    errands.interrupt()
    errands.game_at = -1e9
    errands._trail.clear()
    at = QPointF(nose.x() + 4, nose.y() + 2)
    assert not errands._pointer_games(at, 0.0, now + 1)
    assert errands._pointer_games(at, 0.0, now + 1 + bunny_errands.SNIFF_HOVER_S + .05)
    assert errands.name == 'sniff' and chat.mascot.current_move == 'sniff' and 'sniff' in voice.names()


def test_no_games_right_after_a_click_or_a_key(app, page, monkeypatch):
    from PySide6.QtCore import QPointF
    chat, _voice = _folded(page, monkeypatch)
    errands = _games(chat, monkeypatch)
    middle = QPointF(errands._drawn(chat.puck.pos).center())
    r = chat.mascot.mascot_height
    now = time.monotonic()
    _feed(errands, [(middle.x() + r * math.cos(i / 60 * 4.4 * math.pi), middle.y() + r * math.sin(i / 60 * 4.4 * math.pi),
                     i * .05 - 3) for i in range(61)], now)
    errands.input_at = now - .5
    assert not errands._pointer_games(middle, 300.0, now) and not errands.busy()


def test_back_after_a_long_while_she_welcomes_the_pointer(app, page, monkeypatch):
    from PySide6.QtCore import QPointF
    from twobyteasr.app import bunny_errands
    chat, voice = _folded(page, monkeypatch)
    errands = chat.errands
    lines = []
    monkeypatch.setattr(errands, '_line', lambda text: lines.append(text))
    now = time.monotonic()
    inside, outside = QPointF(600, 400), QPointF(-50, 400)
    errands._present_at, errands.welcome_at = now - 5, -1e9
    assert not errands._returned(inside, now), 'away only a moment: nothing'
    assert not errands._returned(outside, now + 10)
    assert errands._returned(inside, now + 10 + bunny_errands.WELCOME_AWAY_S)
    assert errands.start('welcome', inside)
    assert chat.mascot.current_move == 'wave' and 'welcome' in voice.names() and 'pat' not in voice.names()
    assert lines and lines[0] in {text for style in bunny_errands.ERRAND_POOLS['welcome'] for text in style}
    assert not errands._returned(inside, now + 100 + bunny_errands.WELCOME_AWAY_S * 2), 'once in a while only'


# ---------------------------------------------------------------- hug and double click
def _mouse(mascot, kind, local):
    from PySide6.QtCore import QEvent, QPointF, Qt
    from PySide6.QtGui import QMouseEvent
    held = kind not in (QEvent.Type.MouseButtonRelease,)
    button = Qt.MouseButton.LeftButton if kind != QEvent.Type.MouseMove else Qt.MouseButton.NoButton
    return QMouseEvent(kind, QPointF(local), QPointF(mascot.mapToGlobal(local.toPoint())), button,
                       Qt.MouseButton.LeftButton if held else Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier)


def test_pressed_and_held_she_hugs_the_pointer_and_letting_go_is_no_click(app, page, monkeypatch):
    from PySide6.QtCore import QEvent
    from twobyteasr.app import bunny_puck
    chat, voice = _folded(page, monkeypatch)
    mascot = chat.mascot
    monkeypatch.setattr(bunny_puck, 'HUG_AFTER_MS', 40)
    assert _until(app, lambda: chat.puck.mode == 'rest', seconds=4)
    body = mascot.rig_to_widget(458, 470)
    chat.eventFilter(mascot, _mouse(mascot, QEvent.Type.MouseButtonPress, body))
    assert _until(app, lambda: mascot.current_move == 'hug', seconds=2)
    assert _until(app, lambda: any(name.startswith('purr') for name in voice.names()), seconds=2)
    assert 'hug' in voice.names()
    chat.eventFilter(mascot, _mouse(mascot, QEvent.Type.MouseButtonRelease, body))
    assert mascot.current_move != 'hug' and chat.collapsed, 'letting go of a hug does not open her card'
    assert ('purr', 0.5) in voice.fades and 'heart' in mascot.stickers


def test_a_hug_that_moves_becomes_a_pick_up(app, page, monkeypatch):
    from PySide6.QtCore import QEvent, QPointF
    from twobyteasr.app import bunny_puck
    chat, _voice = _folded(page, monkeypatch)
    mascot = chat.mascot
    monkeypatch.setattr(bunny_puck, 'HUG_AFTER_MS', 40)
    assert _until(app, lambda: chat.puck.mode == 'rest', seconds=4)
    body = mascot.rig_to_widget(458, 470)
    chat.eventFilter(mascot, _mouse(mascot, QEvent.Type.MouseButtonPress, body))
    assert _until(app, lambda: mascot.current_move == 'hug', seconds=2)
    far = QPointF(body.x() + 70, body.y() + 50)
    chat.eventFilter(mascot, _mouse(mascot, QEvent.Type.MouseMove, far))
    assert chat.puck.mode == 'held' and mascot.current_move != 'hug'
    chat.eventFilter(mascot, _mouse(mascot, QEvent.Type.MouseButtonRelease, far))
    assert _until(app, lambda: chat.puck.mode == 'rest', seconds=8)


def test_a_double_click_makes_her_twirl_with_a_jingle(app, page, monkeypatch):
    from PySide6.QtCore import QEvent
    chat, voice = _folded(page, monkeypatch)
    mascot = chat.mascot
    assert _until(app, lambda: chat.puck.mode == 'rest', seconds=4)
    face = mascot.rig_to_widget(458, 470)
    chat.eventFilter(mascot, _mouse(mascot, QEvent.Type.MouseButtonPress, face))
    chat.eventFilter(mascot, _mouse(mascot, QEvent.Type.MouseButtonRelease, face))
    chat.eventFilter(mascot, _mouse(mascot, QEvent.Type.MouseButtonDblClick, face))
    chat.eventFilter(mascot, _mouse(mascot, QEvent.Type.MouseButtonRelease, face))
    assert mascot.current_move == 'twirl' and 'spin' in voice.names()


# ---------------------------------------------------------------- the setting
def test_the_sound_style_is_chosen_in_her_settings(tmp_path, monkeypatch, app):
    from twobyteasr.app import application_settings_ui, bunny_permissions, onboarding
    monkeypatch.setenv('LOCALAPPDATA', str(tmp_path / 'local'))
    onboarding.save_state({bunny_permissions.KEY: dict(bunny_permissions.DEFAULTS)})
    monkeypatch.setattr(bunny_permissions, '_sound_style', None)
    dialog = application_settings_ui.ApplicationSettingsDialog(
        None, {}, tmp_path / 'projects', browse=lambda *a: None, clear_recent=lambda: None, reset_layout=lambda: None)
    try:
        labels = [dialog.navigation.item(i).text() for i in range(dialog.navigation.count())]
        dialog.navigation.setCurrentRow(labels.index('兔白权限'))
        app.processEvents()
        combo = dialog.bunny_sound_style
        assert combo.objectName() == 'bunnySoundStyleSetting'
        assert [combo.itemData(i) for i in range(combo.count())] == ['bunny', 'cat', 'quiet']
        assert combo.currentData() == 'bunny'
        combo.setCurrentIndex(combo.findData('cat'))
        dialog._save_bunny_permissions()
        assert bunny_permissions.load()['sound_style'] == 'cat'
        assert bunny_permissions.current_sound_style() == 'cat'
    finally:
        dialog._input_baseline = dict(dialog._input_values())
        dialog.reject()
        dialog.deleteLater()
