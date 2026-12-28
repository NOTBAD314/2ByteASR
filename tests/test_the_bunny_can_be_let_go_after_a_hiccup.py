"""拖著兔白時電腦卡了一下，馬上放手：她要好好放下，不能出錯，也不能停在半空中。"""
import time

import pytest

from tests.test_bunny_carry import _mouse, _until, app, chat  # noqa: F401 (fixtures)


@pytest.fixture
def carried(app, chat):
    """The bunny in the hand, well away from her corner. Returns what lets her go there."""
    from PySide6.QtCore import QEvent, QPointF
    mascot, window = chat.mascot, chat.window_
    grab = QPointF(mascot.width() / 2, mascot.height() / 2)
    start = QPointF(mascot.mapToGlobal(grab.toPoint()))
    target = QPointF(window.mapToGlobal(window.rect().topLeft())) + QPointF(260, 160)
    assert chat.eventFilter(mascot, _mouse(QEvent.Type.MouseButtonPress, grab, start))
    for step in range(1, 11):
        chat.eventFilter(mascot, _mouse(QEvent.Type.MouseMove, grab, start + (target - start) * (step / 10)))
        app.processEvents()
        time.sleep(.02)
    assert chat.puck.mode == 'held'
    return lambda: chat.eventFilter(mascot, _mouse(QEvent.Type.MouseButtonRelease, grab, target))


def hiccup(app, puck):
    """The program stands still for a moment; the first frame after it is late."""
    time.sleep(.4)
    puck._step()
    assert not puck.history, 'a late frame forgets how she moved'


def test_let_go_right_after_a_hiccup_she_is_put_down_where_she_is(app, chat, carried):
    puck = chat.puck
    hiccup(app, puck)
    before = puck.pos
    assert carried()
    assert puck.mode != 'held' and puck.target is None
    assert _until(app, lambda: puck.mode == 'rest', seconds=8)
    assert (puck.pos - before).manhattanLength() < 60, 'put down, not thrown'


def test_she_can_be_picked_up_again_afterwards(app, chat, carried):
    from PySide6.QtCore import QEvent, QPointF
    puck, mascot = chat.puck, chat.mascot
    hiccup(app, puck)
    carried()
    assert _until(app, lambda: puck.mode == 'rest', seconds=8)
    grab = QPointF(mascot.width() / 2, mascot.height() / 2)
    here = QPointF(mascot.mapToGlobal(grab.toPoint()))
    chat.eventFilter(mascot, _mouse(QEvent.Type.MouseButtonPress, grab, here))
    for step in range(1, 6):
        chat.eventFilter(mascot, _mouse(QEvent.Type.MouseMove, grab, here + QPointF(12 * step, 0)))
        app.processEvents()
        time.sleep(.02)
    assert puck.mode == 'held'
    chat.eventFilter(mascot, _mouse(QEvent.Type.MouseButtonRelease, grab, here + QPointF(60, 0)))


def test_without_a_hiccup_a_swing_still_throws_her(app, chat, carried):
    puck = chat.puck
    now = time.perf_counter()
    from PySide6.QtCore import QPointF
    here = QPointF(puck.phys.pose.x, puck.phys.pose.y)
    puck.history = [(now - .05, here - QPointF(120, 0)), (now, here)]
    carried()
    assert puck.mode == 'fly' and puck.phys.vx > 0
