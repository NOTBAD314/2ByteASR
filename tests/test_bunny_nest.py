"""兔白 while 问问兔白's column is open (2026-12-21, user: 「讓這兔白不用卡在這卡片上吧 可以自由移動 不過這卡片可以當成小窩給她睡覺」):
out on the page beside it, and asleep in its corner."""
from __future__ import annotations

import time

import pytest

from tests.test_bunny_errands import _mouse, _until, app, page  # noqa: F401  (fixtures)


@pytest.fixture(autouse=True)
def moving(monkeypatch):
    monkeypatch.setattr('twobyteasr.design.ui_motion.reduced_motion', lambda: False)


@pytest.fixture
def chat(app, page):  # noqa: F811
    from twobyteasr.app import bunny_chat
    page.resize(1600, 900)
    app.processEvents()
    chat = bunny_chat.open_bunny_chat(page)
    if chat.puck is None:
        pytest.skip('no mascot pictures in this build')
    chat.reveal_all()
    app.processEvents()
    return chat


def _clear(chat):
    return not chat.nest._body(chat.puck.pos).intersects(chat._side_frame().toRectF())


def _out(app, chat):  # noqa: F811
    """She got up by herself and stands on the page."""
    chat.mascot.stop_move()
    chat.nest.idle_since = 0.0
    assert chat.nest.get_up()
    assert _until(app, lambda: chat.puck.mode == 'rest' and not chat.errands.busy(), seconds=12)
    return chat.puck


def test_the_open_column_leaves_her_the_rest_of_the_page(app, chat, page):  # noqa: F811
    from twobyteasr.app.bunny_nest import HEAD_HEIGHT
    assert chat.puck.docked and chat.mascot.mascot_height == HEAD_HEIGHT
    chat.mascot.stop_move()
    now = time.monotonic()
    chat.nest.idle_since = now - 10
    chat.nest.watch(now)                                            # nothing to do: out she goes
    puck = chat.puck
    assert _until(app, lambda: not puck.docked and puck.mode == 'rest' and not chat.errands.busy(), seconds=12)
    assert _clear(chat) and chat.isVisible() and not chat.collapsed
    assert chat.mascot.mascot_height == chat.nest.page_height()
    limits, frame = puck.limits(), chat._side_frame()
    assert limits.width() > 500 and chat.nest._body(limits.bottomRight()).right() < frame.left()
    chat.reveal_all()
    assert _until(app, lambda: chat.errands._free() or chat.errands.busy()), 'her own errands go on beside the column'
    gear, book = page.home_task_settings_button, page.add_glossary_button
    gear.move(620, 140)
    assert ('fix_gear', gear) in chat.errands.candidates()
    gear.move(frame.left() + 40, 300)                               # a button the column covers is no goal of hers
    assert chat.nest.hides(gear) and chat.errands._under_column(gear) and not chat.errands._under_column(book)
    picked = [chat.errands.pick() for _ in range(40)]
    assert not any(item and chat.errands._under_column(item[1]) for item in picked)
    chat.collapse('user')
    assert not chat.nest.open and puck.limits().width() > limits.width()


def test_the_pillow_calls_her_to_bed_and_she_gets_up_again(app, chat):  # noqa: F811
    from PySide6.QtGui import QImage
    puck, nest = _out(app, chat), chat.nest
    spot = (puck.pos.x(), puck.pos.y())
    pillow = chat.thread.pillow
    frame = chat.thread.frame
    assert frame.contains(pillow.geometry().center()) and pillow.accessibleName()
    picture = pillow.grab().toImage().convertToFormat(QImage.Format.Format_ARGB32)
    assert len({picture.pixel(x, y) for x in range(0, picture.width(), 5) for y in range(0, picture.height(), 5)}) > 6
    pillow.click()
    assert _until(app, lambda: puck.docked and nest.asleep and nest.depth == 1.0, seconds=12)
    assert chat.mascot.current_move == 'curl_nap' and 'zzz' in chat.mascot.stickers
    assert chat.mascot.pos() == chat.mascot_slot and chat.mascot.parent() is chat.thread
    title = chat.thread.title.geometry()
    head = chat.mascot.geometry().adjusted(chat.mascot.pad_x, chat.mascot.pad_top, -chat.mascot.pad_x, 0)
    assert head.right() <= title.left() + 4, 'she sleeps beside the name, not on it'
    chat._heartbeat()
    assert nest.asleep                                              # the pointer or the clock alone does not end it
    nest.watch(nest.wakes_at + 0.1)
    assert not nest.asleep and 'zzz' not in chat.mascot.stickers
    assert _until(app, lambda: nest.depth == 0.0)
    chat.mascot.stop_move()
    nest.idle_since = 0.0
    nest.watch(time.monotonic())
    assert _until(app, lambda: not puck.docked and puck.mode == 'rest' and not chat.errands.busy(), seconds=12)
    assert abs(puck.pos.x() - spot[0]) < 30 and abs(puck.pos.y() - spot[1]) < 30, 'back where she was'


def test_tired_she_goes_to_bed_by_herself(app, chat):  # noqa: F811
    puck, nest = _out(app, chat), chat.nest
    picked = chat.errands.pick()
    assert picked is None or picked[0] != 'to_bed'
    nest.tired_at = time.monotonic() - 1
    assert chat.errands.pick() == ('to_bed', True)
    assert chat.errands.start('to_bed', True)
    assert _until(app, lambda: nest.asleep, seconds=12) and puck.docked


def test_put_down_on_the_card_she_sleeps_there(app, chat):  # noqa: F811
    from PySide6.QtCore import QEvent, QPointF
    puck, mascot = _out(app, chat), chat.mascot
    grab = QPointF(mascot.rect().center())
    origin = QPointF(mascot.mapToGlobal(mascot.rect().center()))
    goal = QPointF(chat.window_.mapToGlobal(chat._side_frame().center()))
    chat.eventFilter(mascot, _mouse(QEvent.Type.MouseButtonPress, grab, origin))
    for step in range(1, 15):
        chat.eventFilter(mascot, _mouse(QEvent.Type.MouseMove, grab, origin + (goal - origin) * (step / 14)))
        app.processEvents()
        time.sleep(0.02)
    for _ in range(25):                                             # held still, so she is put down and not thrown
        chat.eventFilter(mascot, _mouse(QEvent.Type.MouseMove, grab, goal))
        app.processEvents()
        time.sleep(0.02)
    assert chat.isVisible() and not chat.collapsed and chat.nest.holds(QPointF(puck.phys.pose.x, puck.phys.pose.y))
    chat.eventFilter(mascot, _mouse(QEvent.Type.MouseButtonRelease, grab, goal))
    assert _until(app, lambda: chat.nest.asleep, seconds=16) and puck.docked and chat.isVisible()
    assert _until(app, lambda: chat.nest.depth == 1.0)
    grab = QPointF(mascot.width() / 2, mascot.height() / 2)         # taken out of bed again: awake, and her own size
    origin = QPointF(mascot.mapToGlobal(grab.toPoint()))
    goal = QPointF(chat.window_.mapToGlobal(chat.window_.rect().topLeft())) + QPointF(400, 450)
    chat.eventFilter(mascot, _mouse(QEvent.Type.MouseButtonPress, grab, origin))
    for step in range(1, 40):
        chat.eventFilter(mascot, _mouse(QEvent.Type.MouseMove, grab, origin + (goal - origin) * min(1.0, step / 14)))
        app.processEvents()
        time.sleep(0.02)
    assert not chat.nest.asleep and not puck.docked
    chat.eventFilter(mascot, _mouse(QEvent.Type.MouseButtonRelease, grab, goal))
    assert _until(app, lambda: puck.mode == 'rest' and mascot.mascot_height == chat.nest.page_height(), seconds=12)
    assert _clear(chat) and not puck.docked


def test_a_question_wakes_her_and_what_she_mutters_outside_goes_over_her_head(app, chat, monkeypatch):  # noqa: F811
    monkeypatch.setattr('twobyteasr.app.bunny_chat.POKE_TIP_SHARE', 0.0)
    nest, puck = chat.nest, chat.puck
    chat.mascot.stop_move()
    assert nest.fall_asleep()
    chat._set_busy(True)
    chat._awake()
    assert not nest.asleep and not nest.fall_asleep(), 'no sleep while she is asked something'
    chat._set_busy(False)
    _out(app, chat)
    said = len(chat.transcript)
    chat.poke()
    bubble = puck.carrier.bubble
    assert len(chat.transcript) == said and bubble is not None and bubble.isVisible() and bubble.text
    assert bubble.toolTip() == ''                                   # the box is open already


def test_the_column_pushes_her_along_and_a_window_without_room_keeps_her_in_the_nest(app, chat, page):  # noqa: F811
    puck, nest = _out(app, chat), chat.nest
    beside = puck.limits().bottomRight()
    puck.glide_to(beside)
    assert _until(app, lambda: puck.mode == 'rest')
    chat.errands.interrupt()
    chat.thread.edge.dragged.emit(chat._side_frame().left() - 14)   # its edge is dragged over her
    chat.thread.edge.done.emit()
    nest.keep_clear()
    assert _until(app, lambda: puck.mode == 'rest' and _clear(chat))
    page.resize(620, 700)
    app.processEvents()
    chat._watch_side()
    if nest.room():
        pytest.skip('the column leaves her a strip even in this window')
    nest.keep_clear()
    assert _until(app, lambda: puck.docked, seconds=12) and not nest.asleep
    chat.mascot.stop_move()
    nest.idle_since = 0.0
    assert not nest.get_up() and puck.docked


def test_folded_or_in_the_small_box_there_is_no_nest(app, chat):  # noqa: F811
    nest, puck = chat.nest, chat.puck
    chat.mascot.stop_move()
    assert nest.fall_asleep()
    chat.collapse('user')
    assert not nest.asleep and not nest.go_to_bed()
    assert _until(app, lambda: puck.mode == 'rest')
    chat.expand()
    assert _until(app, lambda: puck.mode == 'rest' and _clear(chat)) and not puck.docked
    chat.set_mode('dialog')
    assert not nest.open and _until(app, lambda: puck.docked, seconds=8)
    assert chat.mascot.mascot_height == chat.MASCOT_HEIGHT
