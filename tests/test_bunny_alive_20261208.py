"""兔白 keeps moving in Subtitle Studio, changes size without a jerk, and stretches without a pointed head
(2026-12-08).

User (2026-12-08): entering the project library and a project she simply pauses, sometimes a leftover
figure of her stays over the project and she flickers away; in the editor she is gone or half an ear is
left — 「我還是希望她能正常運動的」. Switching to the model workshop, the history or the term library she
jerks off her place and back. Stretching, her whole head goes pointed.

Measured in the real window the same day: her two timers (``_check``, ``_watcher``) were stopped whenever
the window was activated while a project was open (2026-12-05, to save work in the background), and
only a page change started them again — one dialog or Alt+Tab in the editor and she never moved again;
when that happened while a project loaded, the stillness of the loading was never taken back either.
"""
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
    chat.mascot.reduced_motion = False     # a test machine may have Windows animations off
    return chat


def _in(errands, monkeypatch, context, *, front=True):
    """The page she is on and whether the window is the one in front, without a real desktop."""
    monkeypatch.setattr(errands, 'context', lambda: context)
    errands.window.isActiveWindow = lambda: front
    errands._sync_activity()


# ---------------------------------------------------------------- her timers
def test_her_timers_run_in_the_editor(app, page, monkeypatch):
    errands = _folded(page).errands
    _in(errands, monkeypatch, 'editor')
    assert errands._check.isActive() and errands._watcher.isActive(), 'a project is open: she still lives'


def test_her_timers_come_back_after_another_window_had_the_focus(app, page, monkeypatch):
    errands = _folded(page).errands
    _in(errands, monkeypatch, 'editor', front=False)
    assert not errands._watcher.isActive(), 'no pointer watching 30 times a second behind another window'
    _in(errands, monkeypatch, 'editor')
    assert errands._check.isActive() and errands._watcher.isActive()


def test_behind_another_window_she_starts_nothing_but_a_loading_stillness_still_ends(app, page, monkeypatch):
    from twobyteasr.app import bunny_errands
    chat = _folded(page)
    errands, mascot = chat.errands, chat.mascot
    started = []
    monkeypatch.setattr(errands, 'start', lambda *a, **k: started.append(a) or True)
    errands.input_at = time.monotonic() - 60
    errands.next_at = 0.0
    mascot.hold_still(True, 'loading')
    errands._still_until = math.inf                    # as ``_still_for_loading`` leaves it
    _in(errands, monkeypatch, 'editor', front=False)   # the project opened while a dialog had the focus
    assert errands._check.isActive(), 'the look round that ends her stillness must not stop'
    clock = [time.monotonic()]
    monkeypatch.setattr(bunny_errands.time, 'monotonic', lambda: clock[0])
    errands._look_round()
    assert mascot.held_still, 'still while the editor settles in'
    clock[0] += 5.0
    errands._look_round()
    assert not mascot.held_still, 'herself again, though the window never came to the front'
    assert not started, 'no errands behind another window'


def test_hidden_or_minimised_both_timers_rest(app, page, monkeypatch):
    errands = _folded(page).errands
    _in(errands, monkeypatch, 'home')
    assert errands._check.isActive() and errands._watcher.isActive()
    errands.window.isMinimized = lambda: True
    errands._sync_activity()
    assert not errands._check.isActive() and not errands._watcher.isActive()


# ---------------------------------------------------------------- her size on another page
def _resting(app, chat):
    errands = chat.errands
    errands._check.stop()                  # these tests drive her; no errand of her own in between
    errands._watcher.stop()
    assert _until(app, lambda: not errands.busy() and chat.puck.mode == 'rest', seconds=6)
    chat.mascot.stop_move()


@pytest.mark.parametrize('first, then', [('editor', 'home'), ('history', 'editor')])
def test_her_size_eases_about_her_feet_without_a_spin_or_a_jump(app, page, monkeypatch, first, then):
    from twobyteasr.app import bunny_errands
    chat = _folded(page)
    errands, mascot, puck = chat.errands, chat.mascot, chat.puck
    _resting(app, chat)
    monkeypatch.setattr(bunny_errands, 'PACE', 1.0)        # the change at its real length
    for context in (first, then):
        wanted = errands._height_for(context)
        before = mascot.mascot_height
        assert wanted != before
        feet = puck.window_point(puck.FEET)
        seen, moves, feet_seen = [], set(), []

        def sample():
            seen.append(mascot.mascot_height * mascot.zoom)
            moves.add(mascot.current_move)
            feet_seen.append(puck.window_point(puck.FEET))

        assert errands.start('resize', wanted)
        assert _until(app, lambda: not errands.busy(), seconds=6, each=sample)
        assert mascot.mascot_height == wanted and mascot.zoom == 1.0
        assert 'spin' not in moves, 'no spin: that was the jerk'
        steps = [b - a for a, b in zip(seen, seen[1:])]
        direction = 1 if wanted > before else -1
        assert all(step * direction >= -0.01 for step in steps), 'one way only'
        assert max(abs(step) for step in steps) < abs(wanted - before) * 0.4, 'no size put on in one frame'
        assert len({round(value) for value in seen}) >= 6, seen
        assert min(seen) >= min(before, wanted) - 0.5 and max(seen) <= max(before, wanted) + 0.5
        for point in feet_seen:
            assert abs(point.x() - feet.x()) < 1.5 and abs(point.y() - feet.y()) < 1.5, 'her shoes stay put'


def test_a_size_change_cut_short_still_ends_at_the_new_size(app, page, monkeypatch):
    from twobyteasr.app import bunny_errands
    chat = _folded(page)
    errands, mascot = chat.errands, chat.mascot
    _resting(app, chat)
    monkeypatch.setattr(bunny_errands, 'PACE', 1.0)
    small = errands._height_for('editor')
    assert errands.start('resize', small)
    assert _until(app, lambda: mascot.zoom < 0.95, seconds=3)
    errands.interrupt()
    assert mascot.zoom == 1.0 and mascot.mascot_height == small


# ------------------------------------------------------------------ the stretch, and going for the pointer
def test_stretching_she_rises_on_tiptoe_and_her_head_stays_round():
    """User (2026-12-08): 「她拉伸時整個頭尖尖的有點怪」 — the stretch pulled her whole picture 24 % taller
    and 14 % thinner. Now she rises, her ears and paws do the stretching, and her head keeps its shape."""
    from twobyteasr.design.bunny_moves import MOVES, STRETCH_TALL
    move = MOVES['stretch']
    poses = [move.pose(step / 40, step / 40 * move.seconds) for step in range(41)]
    assert all(pose.valid() for pose in poses)
    assert STRETCH_TALL <= .06
    assert max(pose.sy for pose in poses) <= 1.06 and min(pose.sx for pose in poses) >= .96
    top = min(poses, key=lambda pose: pose.dy)
    assert top.dy < -20, 'she goes up on her toes'
    assert abs(top.paws['left'][0]) > 100 and abs(top.paws['right'][0]) > 100, 'paws spread wide'
    assert top.layer_turn['左耳'] > 2 and top.layer_turn['右耳'] < -2, 'ears pulled up'
    end = poses[-1]
    assert abs(end.dy) < 2 and abs(end.sy - 1) < .01 and abs(end.sx - 1) < .01


def test_the_moves_for_going_after_the_pointer():
    from twobyteasr.design import bunny_moves as m
    for name in ('wiggle', 'bat', 'bat_up'):
        move = m.MOVES[name]
        assert move.loop and move.title
        poses = [move.pose(step / 30, step / 30 * move.seconds) for step in range(31)]
        assert all(pose.valid() for pose in poses), name
        first, last = poses[0], poses[-1]
        assert abs(first.dx - last.dx) < 1 and abs(first.turn - last.turn) < .5, f'{name} loops without a jump'
    low = m.MOVES['wiggle'].pose(.25, .1)
    assert low.sy < .9 and low.dy > 8, 'settled low'
    sides = [m.MOVES['wiggle'].pose(k, 0).dx for k in (.25, .75)]
    assert sides[0] * sides[1] < 0 and abs(sides[0] - sides[1]) > 40, 'her body goes from side to side'
    for name, ready, paw in (('bat', m.BAT_READY, m.BAT_PAW), ('bat_up', m.BAT_UP_READY, m.BAT_UP_PAW)):
        assert m.MOVES[name].pose(0.0, 0.0).paws['right'] == ready
        assert m.MOVES[name].pose(m.BAT_HIT, 0.0).paws['right'] == paw, 'the paw lands at BAT_HIT'
    assert m.BAT_UP_PAW[1] < m.BAT_PAW[1] - 200, 'the swat overhead goes up'


def _pointer(page, monkeypatch, point):
    """The pointer where the test says (window coordinates); ``point[0]`` may be replaced later."""
    from PySide6.QtGui import QCursor
    points = [point]
    monkeypatch.setattr(QCursor, 'pos', staticmethod(lambda: page.mapToGlobal(points[0].toPoint())))
    return points


def _ready_to_pounce(app, page, monkeypatch):
    from PySide6.QtCore import QPointF
    chat = _folded(page)
    errands = chat.errands
    _resting(app, chat)
    zone = errands._head_zone()
    over = QPointF(zone.center().x(), zone.top() + 30)
    points = _pointer(page, monkeypatch, over)
    springs, lines = [], []
    sfx = errands._sfx
    monkeypatch.setattr(errands, '_sfx', lambda name, **options: (springs.append(name), sfx(name, **options))[1])
    monkeypatch.setattr(errands, '_line', lambda text: lines.append(text))
    return chat, over, points, springs, lines


def test_before_she_leaps_for_the_pointer_she_takes_aim(app, page, monkeypatch):
    """User (2026-12-08): 「抓光標也要有更豐富自然的運動」 — she used to spring the instant it passed."""
    from twobyteasr.app import bunny_errands
    chat, over, points, springs, _lines = _ready_to_pounce(app, page, monkeypatch)
    errands, mascot, puck = chat.errands, chat.mascot, chat.puck
    monkeypatch.setattr(bunny_errands, 'PACE', 1.0)
    monkeypatch.setattr(bunny_errands, 'DANGLE_S', (.2, .2))
    start_y = puck.pos.y()
    assert errands.start('pounce', over)
    assert mascot.current_move == 'wiggle' and 'pounce' not in springs
    assert mascot.life.focus is not None, 'her eyes are on it'
    began = time.monotonic()
    assert _until(app, lambda: mascot.current_move == 'catch', seconds=3)
    assert time.monotonic() - began >= bunny_errands.POUNCE_WIND_S * .8
    assert abs(puck.pos.y() - start_y) < 1 or 'pounce' in springs, 'on the floor until she springs'
    assert _until(app, lambda: 'pounce' in springs, seconds=2)
    errands.interrupt()


def test_the_pointer_gone_far_while_she_took_aim_she_lets_it_go(app, page, monkeypatch):
    from PySide6.QtCore import QPointF
    from twobyteasr.app import bunny_errands
    chat, over, points, springs, lines = _ready_to_pounce(app, page, monkeypatch)
    errands, mascot, puck = chat.errands, chat.mascot, chat.puck
    start = QPointF(puck.pos)
    assert errands.start('pounce', over)
    side = -1 if over.x() > page.width() / 2 else 1
    points[0] = QPointF(over.x() + side * (bunny_errands.POUNCE_REACH + bunny_errands.POUNCE_LOST + 200), over.y())
    assert page.rect().contains(points[0].toPoint())
    moves = set()
    assert _until(app, lambda: not errands.busy(), seconds=6, each=lambda: moves.add(mascot.current_move))
    assert 'pounce' not in springs and 'catch' not in moves and 'flop' not in moves, 'no leap at nothing'
    assert 'tilt' in moves
    assert abs(puck.pos.x() - start.x()) < 1 and abs(puck.pos.y() - start.y()) < 1
    pool = {line for style in bunny_errands.ERRAND_POOLS['pounce_lost'] for line in style}
    assert set(lines) <= pool
    assert mascot.life.focus is None


def test_a_miss_on_her_feet_she_looks_round_and_leaps_once_more(app, page, monkeypatch):
    from PySide6.QtCore import QPointF
    from twobyteasr.app import bunny_errands
    chat, over, points, springs, lines = _ready_to_pounce(app, page, monkeypatch)
    errands, mascot, puck = chat.errands, chat.mascot, chat.puck
    monkeypatch.setattr(bunny_errands, 'CATCH_RADIUS', -1.0)     # she never gets it
    monkeypatch.setattr(bunny_errands, 'SKID_SHARE', 1.0)
    monkeypatch.setattr(bunny_errands, 'RETRY_CHANCE', 1.0)
    start = QPointF(puck.pos)
    assert errands.start('pounce', over)
    moves = set()
    assert _until(app, lambda: not errands.busy(), seconds=10, each=lambda: moves.add(mascot.current_move))
    assert springs.count('pounce') == 2, 'one more go, and only one'
    assert 'bonk' not in springs and 'flop' not in moves, 'on her feet'
    assert 'search' in moves, 'she looks round for it'
    assert puck.mode == 'rest' and abs(puck.pos.y() - start.y()) < 1 and errands.home == puck.pos
    pool = {line for style in bunny_errands.ERRAND_POOLS['pounce_missed'] for line in style}
    assert lines and set(lines) <= pool
    assert mascot.current_move not in ('wiggle', 'catch', 'search')


def test_a_pointer_dawdling_by_her_head_she_bats_at_with_a_paw(app, page, monkeypatch):
    from PySide6.QtCore import QPointF
    from twobyteasr.app import bunny_errands
    from twobyteasr.design.bunny_moves import BAT_PAW
    chat, _over, points, _springs, lines = _ready_to_pounce(app, page, monkeypatch)
    errands, mascot, puck = chat.errands, chat.mascot, chat.puck
    monkeypatch.setattr(bunny_errands, 'BAT_CHANCE', 1.0)
    monkeypatch.setattr(bunny_errands, 'BAT_SWATS', (3, 3))
    errands.input_at = -1e9
    mascot.mirrored = False
    paw = errands._paw_point(BAT_PAW)          # where her paw comes down, facing right
    points[0] = QPointF(paw)
    assert errands._bat_zone(paw)
    taps = []
    overlay = errands._overlay()
    burst = overlay.burst
    monkeypatch.setattr(overlay, 'burst', lambda kind, *a, **k: (taps.append(kind), burst(kind, *a, **k))[1])
    now = 1000.0
    # At rest there she is not batted at, however long (that is a nuzzle's moment).
    for step in range(60):
        assert not errands._dawdling_pointer(paw, 0.0, now + step * .033)
    assert errands.name == ''
    errands._dawdle = None
    started = [errands._dawdling_pointer(paw, 120.0, now + 10 + step * .033) for step in range(40)]
    assert started.count(True) == 1 and errands.name == 'bat'
    assert started.index(True) * .033 >= bunny_errands.BAT_HOVER_S - .05, 'only after it stayed a while'
    assert mascot.current_move == 'bat' and not mascot.mirrored
    start = QPointF(puck.pos)
    moves = set()
    assert _until(app, lambda: not errands.busy(), seconds=6, each=lambda: moves.add(mascot.current_move))
    assert taps.count('tap') == 3, 'every swat landed on it'
    assert puck.pos == start, 'she stays where she stands'
    pool = {line for style in bunny_errands.ERRAND_POOLS['bat_hit'] for line in style}
    assert set(lines) <= pool
    assert mascot.current_move not in ('bat', 'bat_up') and mascot.life.focus is None
    # Not again straight away.
    errands._dawdle = None
    assert not any(errands._dawdling_pointer(paw, 120.0, now + 12 + step * .033) for step in range(40))


def test_over_her_head_she_reaches_up_and_a_pointer_that_left_ends_it(app, page, monkeypatch):
    from PySide6.QtCore import QPointF
    from twobyteasr.app import bunny_errands
    chat, _over, points, _springs, lines = _ready_to_pounce(app, page, monkeypatch)
    errands, mascot, puck = chat.errands, chat.mascot, chat.puck
    monkeypatch.setattr(bunny_errands, 'BAT_SWATS', (4, 4))
    monkeypatch.setattr(bunny_errands, 'PACE', 1.0)
    head = puck.window_point(bunny_errands.HEAD_MIDDLE)
    above = QPointF(head.x() - 20, head.y() - .6 * mascot.mascot_height)
    points[0] = above
    assert errands._bat_zone(above)
    assert errands.start('bat', above)
    assert mascot.current_move == 'bat_up' and mascot.mirrored, 'it is on her left: she turns to it'
    points[0] = QPointF(head.x() + 600, head.y())           # gone before her paw lands
    moves = set()
    assert _until(app, lambda: not errands.busy(), seconds=6, each=lambda: moves.add(mascot.current_move))
    assert 'tilt' in moves, 'she looks after it'
    pool = {line for style in bunny_errands.ERRAND_POOLS['bat_miss'] for line in style}
    assert set(lines) <= pool


# ------------------------------------------------------------------ more to hold, more to do
NEW_PROPS = (('headphones', 'bob'), ('magnifier', 'peer'), ('teacup', 'sip'), ('carrot', 'nibble'),
             ('flag', 'wave_flag'), ('notes', 'write'))


def test_six_more_things_to_hold_each_with_its_own_move(app):
    """User (2026-12-08): 「可以給她新增更多道具讓她不止讀書和扳手修理」."""
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QImage
    from twobyteasr.design import bunny_props
    from twobyteasr.design.bunny_mascot import BunnyMascot
    from twobyteasr.design.bunny_moves import MOVES
    assert {'wrench', 'book', 'cloth'} | {prop for prop, _move in NEW_PROPS} <= set(bunny_props.PROPS)
    assert bunny_props.PROPS['notes'].still is not None, 'the pad stays in her other paw'
    lengths = [bunny_props.carrot_length(bite * bunny_props.CARROT_BITE_S + .01) for bite in range(7)]
    assert lengths[0] == bunny_props.CARROT_LENGTH and lengths == sorted(lengths, reverse=True)
    assert lengths[-1] == lengths[-2] > bunny_props.CARROT_LENGTH * .25, 'bitten down to a piece, never to nothing'
    mascot = BunnyMascot(None, height=160, motion='swing')
    if not mascot.available:
        pytest.skip('no mascot pictures in this build')
    mascot.reduced_motion = False
    _until(app, lambda: mascot._layers() is not None, seconds=6)

    def picture():
        image = QImage(mascot.size(), QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(Qt.GlobalColor.transparent)
        mascot.render(image)
        return image

    for prop, move in NEW_PROPS:
        assert bunny_props.PROPS[prop].title and MOVES[move].loop, prop
        poses = [MOVES[move].pose(step / 24, step / 24 * MOVES[move].seconds) for step in range(25)]
        assert all(pose.valid() for pose in poses), move
        assert abs(poses[0].dy - poses[-1].dy) < 1.5, f'{move} loops'
        if move != 'bob':                                   # (her lean with the music runs over four beats)
            assert abs(poses[0].turn - poses[-1].turn) < 1, f'{move} loops'
        mascot.play(move)
        bare = picture()
        assert mascot.hold(prop) and mascot.held == prop
        mascot.prop = (prop, mascot.clock() - 1.0)          # fully out, not still popping in
        for mirrored in (False, True):
            mascot.mirrored = mirrored
            held = picture()
        mascot.mirrored = False
        assert picture() != bare, f'{prop} is drawn'
        mascot.drop_prop()
        mascot.stop_move()
        assert mascot.held == ''


@pytest.mark.parametrize('kind, prop, move, pool', [('carrot', 'carrot', 'nibble', 'snack_carrot'),
                                                    ('tea', 'teacup', 'sip', 'snack_tea')])
def test_a_break_where_she_stands(app, page, monkeypatch, kind, prop, move, pool):
    from PySide6.QtCore import QPointF
    from twobyteasr.app import bunny_errands
    chat = _folded(page)
    errands, mascot, puck = chat.errands, chat.mascot, chat.puck
    _resting(app, chat)
    assert 'snack' in dict(errands.candidates())
    lines = []
    monkeypatch.setattr(errands, '_line', lambda text: lines.append(text))
    start = QPointF(puck.pos)
    assert errands.start('snack', kind)
    assert mascot.held == prop and mascot.current_move == move
    assert _until(app, lambda: not errands.busy(), seconds=8)
    assert mascot.prop is None and mascot.current_move != move and puck.pos == start
    assert set(lines) <= {line for style in bunny_errands.ERRAND_POOLS[pool] for line in style}


def test_she_waves_a_flag_for_the_job_that_runs(app, page, monkeypatch):
    from twobyteasr.app import bunny_scenes
    chat = _folded(page)
    errands, mascot = chat.errands, chat.mascot
    _resting(app, chat)
    monkeypatch.setattr(errands, 'context', lambda: 'progress')
    assert ('cheer_on', 'progress') in errands.candidates()
    monkeypatch.setattr(errands, 'context', lambda: 'result')
    assert 'cheer_on' not in dict(errands.candidates()), 'nothing runs there'
    lines = []
    monkeypatch.setattr(errands, '_line', lambda text: lines.append(text))
    monkeypatch.setattr(errands, '_may_talk', lambda: True)
    assert errands.start('cheer_on', 'progress')
    assert mascot.held == 'flag' and mascot.current_move == 'wave_flag'
    assert _until(app, lambda: not errands.busy(), seconds=8)
    assert mascot.prop is None and mascot.current_move != 'wave_flag'
    assert lines and set(lines) <= {line for style in bunny_scenes.SCENE_POOLS['cheer_on'] for line in style}


def test_in_the_editor_she_has_tea_a_carrot_her_notes_and_headphones(app, page, monkeypatch):
    """Each of the four ends with her paws empty; with the video playing she nods along."""
    from twobyteasr.app import bunny_errands
    chat = _folded(page)
    errands, mascot, puck = chat.errands, chat.mascot, chat.puck
    _resting(app, chat)
    spot = puck.pos
    said = []
    monkeypatch.setattr(errands, '_editor_say', lambda key, chance=1.0, **values: said.append(key))
    monkeypatch.setattr(errands, '_video_rect', lambda: None)
    playing = [False]
    monkeypatch.setattr(errands, 'editor_playing', lambda: playing[0])
    for name, prop, move in (('ed_tea', 'teacup', 'sip'), ('ed_snack', 'carrot', 'nibble'), ('ed_notes', 'notes', 'write'),
                             ('ed_listen', 'headphones', 'tilt'), ('ed_listen', 'headphones', 'bob')):
        playing[0] = move == 'bob'
        assert errands.start(name, spot), name
        seen = set()
        assert _until(app, lambda: not errands.busy(), seconds=10,
                      each=lambda: seen.add((mascot.held, mascot.current_move))), name
        assert (prop, move) in seen, (name, seen)
        assert mascot.prop is None and mascot.current_move not in ('sip', 'nibble', 'write', 'bob'), name
    assert said == ['ed_tea', 'ed_snack', 'ed_notes', 'ed_listen_quiet', 'ed_listen']
    monkeypatch.setattr(errands, '_safe_spots', lambda: [spot])
    monkeypatch.setattr(errands, '_safe_here', lambda: True)
    errands.last = ''
    names = {errands.editor_pick()[0] for _ in range(400)}
    assert {'ed_tea', 'ed_snack', 'ed_notes', 'ed_listen'} <= names


# ------------------------------------------------------------------ what she says
def test_more_preset_lines_and_how_to_keep_a_conversation_going():
    """User (2026-12-08): 「讓她的對話更自然流暢些 也可以多增加一些預設臺詞」."""
    from twobyteasr.app import bunny_bond, bunny_chat, bunny_errands, bunny_persona, bunny_scenes, bunny_tips
    assert '接话要顺' in bunny_persona.PERSONA and '不先复述问题' in bunny_persona.PERSONA
    assert '{NAME}' not in bunny_persona.PERSONA and '{USER_CALL}' not in bunny_persona.PERSONA
    for tiers in (bunny_bond.GREETINGS, bunny_bond.SOFT_GREETINGS):
        assert len(tiers) == len(bunny_bond.LEVELS)
        for tier in tiers:
            assert len(tier) >= 3 and len(set(tier)) == len(tier)
            assert all(len(pair) == 2 and all(line.strip() for line in pair) for pair in tier)
    assert all(len(tier) >= 5 for tier in bunny_bond.GREETINGS)
    for pool in (bunny_chat.SOFT_POKE_LINES, bunny_chat.LIVELY_POKE_LINES):
        assert len(pool) >= 21 and len({line for line, _mood in pool}) == len(pool)
        assert all(mood in bunny_persona.MOODS for _line, mood in pool)
    assert len(bunny_tips.SOFT_OPENERS) >= 7 and len(bunny_tips.LIVELY_OPENERS) >= 8
    assert len(set(bunny_tips.OPENERS)) == len(bunny_tips.OPENERS)
    new = ('pounce_lost', 'bat_hit', 'bat_miss', 'snack_carrot', 'snack_tea', 'ed_listen', 'ed_listen_quiet', 'ed_tea',
           'ed_notes', 'ed_snack', 'record_note')
    assert set(new) <= set(bunny_errands.ERRAND_POOLS) and 'cheer_on' in bunny_scenes.SCENE_POOLS
    for key in new:
        for style in bunny_errands.ERRAND_POOLS[key]:
            assert all(len(line) <= 30 for line in style), key      # short enough for the bubble over her head
