"""The 「木偶」 card (``studio/puppet_card.py``), offscreen, with a fake engine and a stand-in for the canvas tools."""
from __future__ import annotations

import ast
import json
import math
import subprocess
import sys
from pathlib import Path
from types import ModuleType

import pytest
from PySide6.QtCore import QObject, QPoint, QPointF, Qt, Signal
from PySide6.QtGui import QFocusEvent, QKeyEvent, QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget

from twobyteasr.local_models import optional_components
from twobyteasr.puppet import rig, store
from twobyteasr.puppet.clip_binding import KEY
from twobyteasr.puppet.document import new_document

from . import puppet_fakes
from .puppet_fakes import quiet_hooks  # noqa: F401
from .studio_layers import select
from .test_puppet_project import _png, data_root, page  # noqa: F401
from .test_w2e_object_mask_and_tracking import await_gui

ROOT = Path(__file__).resolve().parents[1]
LEFT = Qt.MouseButton.LeftButton
NONE = Qt.KeyboardModifier.NoModifier
PRESS, MOVE, RELEASE = QMouseEvent.Type.MouseButtonPress, QMouseEvent.Type.MouseMove, QMouseEvent.Type.MouseButtonRelease


class Editor(QObject):
    """What the card may know of the canvas tools."""
    changed = Signal()
    rename_asked = Signal(str)

    def __init__(self, session):
        super().__init__(session)
        self.session, self.tool, self.active, self.stopped = session, 'layer', False, 0

    def set_tool(self, name):
        self.tool, self.active = name, name != 'layer'

    def stop(self):
        self.stopped += 1
        self.set_tool('layer')


@pytest.fixture(autouse=True)
def around(monkeypatch):
    """The pack is there, the engine is a fake one, the canvas tools are ``Editor``."""
    module = ModuleType('twobyteasr.studio.puppet_canvas')
    module.PuppetCanvasEditor = Editor
    monkeypatch.setitem(sys.modules, 'twobyteasr.studio.puppet_canvas', module)
    monkeypatch.setattr(optional_components, 'status', lambda _component: 'ready')
    with puppet_fakes.installed(lambda purpose: puppet_fakes.Mirror()):
        yield


def settle(times=6):
    for _turn in range(times):
        QApplication.processEvents()


def rigged(tag='card'):
    """A document with every kind of part, and a record with keys of the head."""
    document = new_document(puppet_id='pup-1', name='兔白', width=1000, height=1000, texture_sha=store.put_texture(_png(tag)))
    document, _hair = rig.add_chain(document, [(250, 300), (200, 500), (220, 700)], name='左发', preset='long_hair')
    document, _ear = rig.add_chain(document, [(700, 60), (800, 200)], name='右耳', preset='breeze')
    document, _head = rig.add_pin(document, 'bend', (500, 350), name='头')
    document, _hand = rig.add_pin(document, 'position', (760, 500), name='手')
    document, _body = rig.add_pin(document, 'fixed', (500, 900), name='身体')
    keys = {'pin:q2.rotation': [[0, 0, 'linear'], [400, 20, 'linear'], [800, 12, 'linear']]}
    return document, {'id': 'pup-1', 'doc': '', 'fps': 25., 'keys': keys}


def bind(page, document, record):  # noqa: F811
    from twobyteasr.studio.puppet_commands import set_puppet_command
    track = page.project.video_tracks[1]
    page.undo_stack.push(set_puppet_command(page.project, track.id, track.clips[0].id,
                                            dict(record, doc=store.put_document(document)), '做成木偶'))


def shown_card(page, document=None, record=None):  # noqa: F811
    """The card with that puppet's clip selected, built."""
    if document is None:
        document, record = rigged()
    bind(page, document, record)
    page.undo_stack.clear()
    track = page.project.video_tracks[1]
    select(page, track, track.clips[0])
    card = page.puppet_card
    await_gui(lambda: card.ready and len(card.rows) >= len(card.session.parts()), seconds=10)
    page.context_drawer.setCurrentIndex(page.video_transform_tab_index)
    page.resize(1520, 1800)                                     # the whole card is on the page
    settle()
    return card


@pytest.fixture
def card(page, monkeypatch):  # noqa: F811
    found = shown_card(page)
    found.said = []
    monkeypatch.setattr(page, '_show_studio_hint', found.said.append)
    return found


def rows(card):
    return [row for row in card.rows if not row.isHidden()]


def row_of(card, name):
    return next(row for row in rows(card) if row.part.name == name)


def names(card):
    return [row.part.name for row in rows(card)]


def part(card, name):
    return next(part for part in card.session.parts() if part.name == name)


def choose(card, name):
    QTest.mouseClick(row_of(card, name), LEFT, NONE, QPoint(4, 18))
    settle()


def pointer(widget, kind, x):
    at = QPointF(x, widget.height() / 2)
    button = Qt.MouseButton.NoButton if kind == MOVE else LEFT
    held = Qt.MouseButton.NoButton if kind == RELEASE else LEFT
    QApplication.sendEvent(widget, QMouseEvent(kind, at, QPointF(widget.mapToGlobal(at)), button, held, NONE))


def drag(slider, share, *, release=True, steps=4):
    """The slider's knob to ``share`` of its way."""
    left, right = slider._ends()
    start, end = slider._x(slider.value()), left + (right - left) * share
    pointer(slider, PRESS, start)
    for step in range(1, steps + 1):
        pointer(slider, MOVE, start + (end - start) * step / steps)
    if release:
        pointer(slider, RELEASE, end)


def typed(line, value):
    """A number typed into a line of the details, then Enter."""
    line.spin.lineEdit().setText(str(value))
    QTest.keyClick(line.spin, Qt.Key.Key_Return)
    settle()


def seen(card):
    return [(row.part, row.words, row.lit, row.eye.isChecked(), row.mini.value()) for row in rows(card)]


def numbers(card):
    return {name: line.value() for name, line in card.lines.items() if not line.isHidden()}


def labels(page):  # noqa: F811
    return [page.undo_stack.text(index) for index in range(page.undo_stack.index())]


def at(page, card, ms):  # noqa: F811
    page.timeline.playhead_ms = ms
    card.session.refresh()
    settle()


# ---------------------------------------------------------------- nothing until it is needed
def test_a_clip_without_a_puppet_builds_nothing(page):  # noqa: F811
    card = page.puppet_card
    for track in page.project.video_tracks:
        select(page, track, track.clips[0])
        card.refresh()
        settle()
        assert card.session is None and not card.ready and card.holder.isHidden()
        assert card.holder.findChildren(QWidget) == [] and card.holder.layout() is None
    assert getattr(page, '_puppet_session', None) is None


def test_importing_it_imports_nothing_of_the_puppets():
    code = ('import sys, twobyteasr.studio.puppet_card; print([name for name in sys.modules if name.startswith('
            '("twobyteasr.puppet", "twobyteasr.studio.puppet_")) and name != "twobyteasr.studio.puppet_card"])')
    done = subprocess.run([sys.executable, '-X', 'utf8', '-c', code], cwd=ROOT, capture_output=True, text=True,
                          encoding='utf-8', timeout=120, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    assert done.stdout.strip() == '[]', done.stdout + done.stderr


def test_it_is_built_in_pieces_and_once(page):  # noqa: F811
    bind(page, *rigged())
    card, turns = page.puppet_card, 0
    track = page.project.video_tracks[1]
    page._video_clip_selected(track.id, track.clips[0].id)
    assert not card.ready                                       # the choice of a clip does not wait for it
    while not card.ready and turns < 500:
        turns += 1
        QApplication.processEvents()
    settle()
    assert card.ready and not card.holder.isHidden() and turns > 1
    built = card.rows[:], card.session, card.editor
    select(page, page.project.video_tracks[0], page.project.video_tracks[0].clips[0])
    settle()
    assert card.holder.isHidden()
    track = page.project.video_tracks[1]
    select(page, track, track.clips[0])
    settle()
    assert not card.holder.isHidden() and (card.rows, card.session, card.editor) == built


# ---------------------------------------------------------------- the list
def test_a_row_for_every_part(card):
    assert names(card) == ['左发', '右耳', '头', '手', '身体'] and card.card.summary.text() == '5 个部位'
    assert [row.part.kind for row in rows(card)] == ['chain', 'chain', 'bend', 'position', 'fixed']
    assert [row.words for row in rows(card)] == ['柔顺长发', '微风飘动', '3 个关键帧', '还没摆过', '钉住']
    assert [(row.box.isHidden(), row.mini.isHidden()) for row in rows(card)] == [(False, False)] * 2 + [(True, True)] * 3
    soft = rig.feel(card.session.document(), part(card, '左发').id)['soft']
    assert abs(row_of(card, '左发').mini.value() - soft * 1000) <= 5
    assert card.details.isHidden()                              # nothing chosen yet


def test_choosing_is_the_sessions(card):
    choose(card, '头')
    assert card.session.selected == part(card, '头').id and row_of(card, '头').lit and not card.details.isHidden()
    card.session.select(part(card, '左发').id)
    settle()
    assert row_of(card, '左发').lit and not row_of(card, '头').lit and card.head.title == '左发'
    card.session.select(None)
    settle()
    assert not any(row.lit for row in rows(card)) and card.details.isHidden()


def test_what_the_details_have(page, card):  # noqa: F811
    def has():
        return set(numbers(card)), [not widget.isHidden() for widget in
                                    (card.follow_row, card.still_note, card.bake, card.reset, card.remove)]
    choose(card, '左发')
    assert has() == ({'soft', 'bounce', 'wind'}, [True, True, True, False, True])
    assert card.blow_row.isHidden()                             # no wind: nowhere to blow
    choose(card, '右耳')
    assert has() == ({'soft', 'bounce', 'wind'}, [True, False, True, False, True]) and not card.blow_row.isHidden()
    choose(card, '头')
    assert has() == ({'x', 'y', 'rotation', 'scale'}, [True, False, False, True, True])
    choose(card, '手')
    assert has() == ({'x', 'y'}, [True, False, False, True, True]) and not card.reset.isEnabled()
    choose(card, '身体')
    assert has() == (set(), [False, False, False, False, True])
    card.take_preset(part(card, '左发').id, 'breath')
    choose(card, '左发')
    assert has() == ({'depth', 'period'}, [True, False, True, False, True])
    assert numbers(card) == {'depth': 3., 'period': 4.}
    assert row_of(card, '左发').mini.value() == card.lines['depth'].bar.value()     # the row's slider is the first of them


@pytest.mark.parametrize('field, value', [('wind', 75), ('depth', 25)])
def test_chain_diamonds_follow_clip_time_and_undo(page, card, field, value):
    if field == 'depth':
        card.take_preset(part(card, '左发').id, 'breath')
    choose(card, '左发')
    at(page, card, 400)
    line = card.lines[field]
    first = card.session.source_ms()
    channel = part(card, '左发').id + '.' + field
    baseline = card.session.record()
    assert line.key.isVisible() and line.key.state == 'none'
    line.key.click()
    settle()
    assert line.key.state == 'on'
    at(page, card, 800)
    assert line.key.state == 'anim'
    typed(line, value)
    rows = card.session.record()['keys'][channel]
    assert [r[0] for r in rows] == [first, card.session.source_ms()] and rows[1][1] == value / 100
    assert line.key.state == 'on' and card.session.record()['doc'] == baseline['doc']
    page.undo_stack.undo()
    settle()
    assert card.session.record()['keys'][channel] == rows[:1]
    page.undo_stack.undo()
    settle()
    assert card.session.record() == baseline


def test_every_control_is_one_step_with_a_name_and_undo_shows_the_old_state(page, card):  # noqa: F811
    stack = page.undo_stack

    def pick_tile(name, preset):
        QTest.mouseClick(row_of(card, name).box, LEFT)
        settle()
        QTest.mouseClick(card.tiles.tiles[preset], LEFT)
    cases = (
        ('左发', lambda: drag(card.lines['soft'].bar, .3), '调「左发」的柔软'),
        ('左发', lambda: drag(card.lines['bounce'].bar, .9), '调「左发」的回弹'),
        ('左发', lambda: typed(card.lines['wind'], 40), '调「左发」的风'),
        ('左发', lambda: drag(row_of(card, '左发').mini, .1), '调「左发」的柔软'),
        ('右耳', lambda: card.blow.buttons[True].click(), '调「右耳」的风向'),
        ('左发', lambda: pick_tile('左发', 'gale'), '换摆法：大风'),
        ('左发', lambda: card.follow_part(None), '「左发」谁也不跟'),
        ('手', lambda: card.follow_part(None), '「手」谁也不跟'),
        ('左发', lambda: QTest.mouseClick(row_of(card, '左发').eye, LEFT), '关掉「左发」'),
        ('头', lambda: drag(card.lines['rotation'].bar, .8), '转动「头」'),
        ('头', lambda: typed(card.lines['scale'], 150), '缩放「头」'),
        ('头', lambda: card.lines['scale'].key.click(), '给「头」打关键帧'),
        ('头', lambda: card.lines['rotation'].key.click(), '删掉「头」的关键帧'),
        ('头', lambda: card.reset.click(), '「头」回到原样'),
        ('身体', lambda: card.remove.click(), '删掉「身体」'),
        ('左发', lambda: card.remove.click(), '删掉「左发」'))
    at(page, card, 400)
    for name, act, label in cases:
        choose(card, name)
        before, values, stored = seen(card), numbers(card), card.session.record()
        act()
        settle()
        assert labels(page) == [label]
        assert card.session.record() != stored, label
        stack.undo()
        settle()
        card.session.select(part(card, name).id)
        settle()
        assert card.session.record() == stored, label
        assert (seen(card), numbers(card)) == (before, values), label
        card.close_tiles()
        stack.clear()
    assert card.said == []


def test_a_slider_shows_while_it_is_dragged_and_writes_once(page, card):  # noqa: F811
    choose(card, '左发')
    line, row, told = card.lines['soft'], row_of(card, '左发'), []
    card.session.changed.connect(lambda: told.append(1))
    drag(line.bar, .25, release=False)
    assert line.value() == 25 and row.mini.value() == 250 and told == [] and page.undo_stack.count() == 0
    pointer(line.bar, RELEASE, line.bar._x(250))
    assert page.undo_stack.count() == 1 and told
    felt = rig.feel(card.session.document(), part(card, '左发').id)
    assert felt['soft'] == pytest.approx(.25)
    for widget in (line.bar, row.mini):                         # pressed and let go: nothing changed
        pointer(widget, PRESS, widget._x(widget.value()))
        pointer(widget, RELEASE, widget._x(widget.value()))
    QTest.keyClick(line.spin, Qt.Key.Key_Return)
    settle()
    assert page.undo_stack.count() == 1


def test_the_rows_slider_is_the_parts_first_one(page, card):  # noqa: F811
    choose(card, '右耳')
    mini = row_of(card, '左发').mini
    drag(mini, .5, release=False)
    assert card.session.selected == part(card, '左发').id and card.lines['soft'].value() == 50
    pointer(mini, RELEASE, mini._x(500))
    settle()
    assert labels(page) == ['调「左发」的柔软']
    assert rig.feel(card.session.document(), part(card, '左发').id)['soft'] == pytest.approx(.5)


def test_another_part_in_the_middle_of_a_drag_gets_nothing(page, card):  # noqa: F811
    at(page, card, 400)
    choose(card, '头')
    bar = card.lines['rotation'].bar
    drag(bar, .9, release=False)
    QTest.qWait(40)
    assert page._video_effects_preview_overrides
    card.session.select(part(card, '手').id)
    settle()
    pointer(bar, RELEASE, bar.width() - 10)
    settle()
    assert page.undo_stack.count() == 0 and not page._video_effects_preview_overrides


# ---------------------------------------------------------------- names
def edit_name(card, name, text, key):
    row = row_of(card, name)
    QTest.mouseDClick(row, LEFT, NONE, QPoint(40, 18))
    settle()
    assert row.naming is not None and row.naming.text() == name
    row.naming.setText(text)
    event = QFocusEvent(QFocusEvent.Type.FocusOut) if key is None else QKeyEvent(QKeyEvent.Type.KeyPress, key, NONE)
    QApplication.sendEvent(row.naming, event)
    settle()
    assert row.naming is None


def test_a_double_click_renames(page, card):  # noqa: F811
    edit_name(card, '头', '脸', Qt.Key.Key_Return)
    assert names(card) == ['左发', '右耳', '脸', '手', '身体'] and labels(page) == ['给「头」改名']
    page.undo_stack.undo()
    settle()
    assert names(card)[2] == '头'
    edit_name(card, '头', '别的', Qt.Key.Key_Escape)
    edit_name(card, '头', '  ', Qt.Key.Key_Return)                # no name is no change
    edit_name(card, '头', '头', Qt.Key.Key_Return)
    assert names(card)[2] == '头' and page.undo_stack.index() == 0
    edit_name(card, '头', '大脸', None)                           # a click elsewhere keeps it
    assert names(card)[2] == '大脸' and page.undo_stack.index() == 1
    card.rename(part(card, '手').id)
    row_of(card, '手').naming.setText('右手')
    choose(card, '左发')                                        # and so does another row
    assert names(card)[3] == '右手' and card.session.selected == part(card, '左发').id
    card.rename(part(card, '右手').id)
    row_of(card, '右手').naming.setText('小手')
    card.open_tiles(part(card, '左发').id)                        # or the ways to sway of another row
    assert names(card)[3] == '小手' and all(row.naming is None for row in card.rows)


def test_the_picture_may_ask_for_a_name(page, card):  # noqa: F811
    card.card.set_expanded(False)
    card.editor.rename_asked.emit(part(card, '右耳').id)
    settle()
    assert card.card.is_expanded() and row_of(card, '右耳').naming is not None
    assert card.session.selected == part(card, '右耳').id
    card.editor.rename_asked.emit('pin:nobody')
    settle()
    assert card.said == []


def test_a_part_without_a_name_is_called_by_its_kind(page):  # noqa: F811
    document, record = rigged()
    card = shown_card(page, rig.renamed(document, 'pin:q4', ''), record)
    assert [row.title for row in rows(card)][-1] == '固定钉'


# ---------------------------------------------------------------- off, presets, following
def test_switching_off_and_on(page, card):  # noqa: F811
    eye = row_of(card, '左发').eye
    QTest.mouseClick(eye, LEFT)
    settle()
    assert part(card, '左发').off and not eye.isChecked() and card.session.selected is None
    assert len(rig.drawn_document(card.session.document())['chains']) == 1
    QTest.mouseClick(eye, LEFT)
    settle()
    assert not part(card, '左发').off and eye.isChecked() and labels(page) == ['关掉「左发」', '打开「左发」']


def test_the_tiles(page, card):  # noqa: F811
    row = row_of(card, '左发')
    assert card.tiles.isHidden()
    QTest.mouseClick(row.box, LEFT)
    settle()
    tiles = card.tiles
    assert not tiles.isHidden() and card.session.selected == row.part.id and row.box.opened
    assert card.list.indexOf(tiles) == card.list.indexOf(row) + 1
    assert list(tiles.tiles) == ['breeze', 'gale', 'long_hair', 'ahoge', 'skirt', 'breath', 'inertia', None]
    assert [preset for preset, tile in tiles.tiles.items() if tile.lit] == ['long_hair']
    QTest.mouseClick(tiles.tiles['gale'], LEFT)
    settle()
    assert part(card, '左发').preset == 'gale' and row.words == '大风' and labels(page) == ['换摆法：大风']
    assert not tiles.isHidden() and tiles.tiles['gale'].lit
    QTest.mouseClick(tiles.tiles['gale'], LEFT)                  # the same again: nothing to write
    settle()
    assert len(labels(page)) == 1
    drag(card.lines['soft'].bar, .9)
    settle()
    assert [preset for preset, tile in tiles.tiles.items() if tile.lit] == [None] and row.words == '大风'
    QTest.mouseClick(tiles.tiles[None], LEFT)
    settle()
    assert tiles.isHidden() and not row.box.opened and len(labels(page)) == 2
    QTest.mouseClick(row.box, LEFT)
    settle()
    QTest.mouseClick(row_of(card, '右耳').box, LEFT)              # they go under the other row
    settle()
    assert card.list.indexOf(tiles) == card.list.indexOf(row_of(card, '右耳')) + 1 and not row.box.opened
    QTest.mouseClick(row_of(card, '右耳').box, LEFT)
    settle()
    assert tiles.isHidden()
    QTest.mouseClick(row.box, LEFT)
    settle()
    choose(card, '头')
    assert tiles.isHidden()                                     # another part was chosen


def test_only_the_tile_under_the_pointer_and_the_chosen_one_move(card, monkeypatch):
    from twobyteasr.design import ui_motion
    monkeypatch.setattr(ui_motion, 'reduced_motion', lambda: False)
    card.open_tiles(part(card, '左发').id)
    settle()
    tiles = card.tiles
    assert tiles.timer.isActive()
    QTest.qWait(80)
    assert tiles.tiles['long_hair'].moment > 0 and tiles.tiles['gale'].moment is None
    tiles.tiles['gale'].set_hovered(True)
    QTest.qWait(80)
    assert tiles.tiles['gale'].moment > 0
    tiles.tiles['gale'].set_hovered(False)
    assert tiles.tiles['gale'].moment is None
    card.close_tiles()
    settle()
    assert not tiles.timer.isActive()
    monkeypatch.setattr(ui_motion, 'reduced_motion', lambda: True)
    card.open_tiles(part(card, '左发').id)
    settle()
    assert not tiles.timer.isActive() and tiles.tiles['long_hair'].moment is None


def test_whom_a_part_may_follow(page, card):  # noqa: F811
    choose(card, '左发')
    assert card.follow_box.words == '头（自动）'
    head, hand, hair = part(card, '头').id, part(card, '手').id, part(card, '左发').id
    assert card.followable(hair) == [(head, '头'), (hand, '手')]
    card.follow_part(hand)
    settle()
    assert card.follow_box.words == '手' and labels(page) == ['「左发」跟着「手」']
    card.follow_part(None)
    settle()
    assert card.follow_box.words == '谁也不跟'
    choose(card, '手')
    assert card.follow_box.words == '头（自动）' and card.followable(hand) == [(head, '头')]
    choose(card, '头')
    assert card.follow_box.words == '谁也不跟'
    assert card.followable(head) == []                          # the hand goes with the head already
    assert [(action.text(), action.isChecked()) for action in card.follow_menu().actions()] == [('谁也不跟', True)]
    choose(card, '左发')
    menu = card.follow_menu()
    assert [(action.text(), action.isChecked()) for action in menu.actions()] == [('谁也不跟', True), ('头', False), ('手', False)]
    menu.actions()[1].trigger()
    settle()
    assert card.follow_box.words == '头'


# ---------------------------------------------------------------- a bend pin's numbers
def test_the_numbers_at_the_playhead(page, card):  # noqa: F811
    choose(card, '头')
    turn, size = card.lines['rotation'], card.lines['scale']
    for ms, degrees, state in ((0, 0, 'on'), (200, 10, 'anim'), (400, 20, 'on'), (680, 14.4, 'anim')):
        at(page, card, ms)
        assert (turn.value(), turn.key.state) == (degrees, state) and (size.value(), size.key.state) == (100, 'none')
        assert card.head.note == f'在 00:00.{ms:03d} 的样子'
    page.timeline.playhead_ms = 400                             # nobody tells: the session's timer looks
    await_gui(lambda: card.head.note == '在 00:00.400 的样子' and turn.value() == 20, seconds=3)


def test_a_turn_is_shown_live_and_written_once(page, card):  # noqa: F811
    at(page, card, 600)
    choose(card, '头')
    line, clip_id = card.lines['rotation'], card.session.clip().id
    drag(line.bar, .75, release=False)
    QTest.qWait(60)
    shown = page._video_effects_preview_overrides[clip_id][KEY]
    assert rig.own_values(card.session.document(), shown, 'q2', 600)['rotation'] == line.value() == 90
    assert page.undo_stack.count() == 0
    pointer(line.bar, RELEASE, line.bar._x(750))
    settle()
    assert labels(page) == ['转动「头」'] and not page._video_effects_preview_overrides and line.key.state == 'on'
    assert [row[:2] for row in card.session.record()['keys']['pin:q2.rotation']] == [[0, 0], [400, 20], [600, 90], [800, 12]]
    typed(line, 400)                                            # more than the slider goes
    assert rig.own_values(card.session.document(), card.session.record(), 'q2', 600)['rotation'] == 400
    assert line.value() == 400 and line.bar.value() == line.bar.maximum()


def test_a_number_left_without_enter_is_written_and_the_box_goes_on(page, card):  # noqa: F811
    assert card.session.edit('加弯曲钉', lambda document, record: (
        rig.add_pin(document, 'bend', (500, 700), name='脚')[0], record))
    page.activateWindow()
    choose(card, '头')
    line = card.lines['rotation']

    def left_with(number):
        line.spin.setFocus()
        assert line.spin.hasFocus()
        line.spin.lineEdit().selectAll()
        QTest.keyClicks(line.spin.lineEdit(), str(number))
        page.video_compositor.setFocus()                        # a click elsewhere, no Enter
        settle()
        assert not line.spin.hasFocus()

    def shown_is_stored():
        own = rig.own_values(card.session.document(), card.session.record(), card.chosen().pins[0], card.session.source_ms())
        assert line.value() == pytest.approx(own['rotation'])
        assert line.bar.value() == line.scale.position(line.value())
        return line.value()
    at(page, card, 600)
    left_with(7)
    assert labels(page) == ['加弯曲钉', '转动「头」'] and shown_is_stored() == 7
    at(page, card, 400)                                         # another moment
    assert shown_is_stored() == 20
    left_with(7)                                                # the same number again
    assert labels(page) == ['加弯曲钉', '转动「头」', '转动「头」'] and shown_is_stored() == 7
    page.undo_stack.undo()
    settle()
    assert shown_is_stored() == 20
    left_with(20)                                               # the number that stands there: nothing to write
    assert page.undo_stack.index() == 2
    at(page, card, 800)
    assert shown_is_stored() == 12
    left_with(33)
    choose(card, '脚')                                          # another part
    assert shown_is_stored() == 0
    line.spin.setFocus()
    line.spin.lineEdit().selectAll()
    QTest.keyClicks(line.spin.lineEdit(), '5')
    at(page, card, 600)                                         # while it is being typed it is let be
    assert line.spin.lineEdit().text().startswith('5')
    card.session.select(part(card, '头').id)                    # chosen on the timeline: the half-typed number was not for it
    settle()
    assert shown_is_stored() == 7


def test_the_diamond_adds_and_removes_the_key_here(page, card):  # noqa: F811
    at(page, card, 200)
    choose(card, '头')
    QTest.mouseClick(card.lines['rotation'].key, LEFT)
    settle()
    assert [row[:2] for row in card.session.record()['keys']['pin:q2.rotation']] == [[0, 0], [200, 10], [400, 20], [800, 12]]
    assert 'pin:q2.scale' not in card.session.record()['keys'] and card.lines['rotation'].key.state == 'on'
    QTest.mouseClick(card.lines['rotation'].key, LEFT)
    settle()
    assert [row[0] for row in card.session.record()['keys']['pin:q2.rotation']] == [0, 400, 800]
    for state in ('on', 'none'):
        QTest.mouseClick(card.lines['scale'].key, LEFT)
        settle()
        assert card.lines['scale'].key.state == state
    assert 'pin:q2.scale' not in card.session.record()['keys'] and page.undo_stack.count() == 4


def test_the_size_slider_has_100_in_its_middle(card):
    choose(card, '头')
    line = card.lines['scale']
    assert line.bar.value() == 500 and line.value() == 100
    for share, value in ((0, 10), (1, 400), (.5, 100)):
        drag(line.bar, share)
        assert line.value() == value


# ---------------------------------------------------------------- states
def test_without_the_core_pack(page, monkeypatch):  # noqa: F811
    from twobyteasr.studio import puppet_entry
    state, asked = ['missing'], []
    monkeypatch.setattr(optional_components, 'status', lambda _component: state[0])
    monkeypatch.setattr(puppet_entry, 'open_entry', lambda page, clip_id: asked.append(clip_id))
    card = shown_card(page)
    assert not card.pack_row.isHidden() and card.pack_words.text() == '木偶动画还没装好，画面先显示原图'
    QTest.mouseClick(card.pack_button, LEFT)
    assert asked == [card.session.clip().id]
    choose(card, '左发')
    drag(card.lines['soft'].bar, .4)
    assert len(labels(page)) == 1                               # the rest is usable
    state[0] = 'ready'
    card.ask_for_pack()                                         # it came in the meantime: there is nothing to offer
    assert len(asked) == 1 and card.pack_row.isHidden() and not card.pack_timer.isActive()


def test_the_line_about_the_pack_goes_when_it_comes(page, monkeypatch):  # noqa: F811
    state = ['missing']
    monkeypatch.setattr(optional_components, 'status', lambda _component: state[0])
    card = shown_card(page)
    assert not card.pack_row.isHidden() and card.pack_timer.isActive()
    state[0] = 'ready'
    await_gui(lambda: card.pack_row.isHidden(), seconds=4)
    assert not card.pack_timer.isActive()


def test_without_parts(page):  # noqa: F811
    document = new_document(puppet_id='pup-1', name='兔白', width=1000, height=1000, texture_sha=store.put_texture(_png('bare')))
    card = shown_card(page, document, {'id': 'pup-1', 'doc': ''})
    assert card.empty.text() == '先用「固定钉」点住身体，再用「摆动链」沿头发画一笔，它就会摆。' and not card.empty.isHidden()
    assert card.card.summary.text() == '还没有部位' and names(card) == [] and card.details.isHidden()
    card.session.edit('加摆动链', lambda document, record: (
        rig.add_chain(document, [(200, 200), (200, 600)], name='摆动 1')[0], record))
    settle()
    assert card.empty.isHidden() and names(card) == ['摆动 1'] and card.card.summary.text() == '1 个部位'


def test_a_puppet_whose_file_is_gone(page, monkeypatch):  # noqa: F811
    card = shown_card(page)

    def gone(_sha):
        raise store.PuppetStoreError('missing', 'x')
    monkeypatch.setattr(store, 'get_document', gone)
    card.session._documents.clear()
    card.redraw()
    assert not card.empty.isHidden() and store.PROJECT_FOLDER in card.empty.text() and names(card) == []
    assert card.card.summary.text() == ''


def test_on_a_locked_track_everything_is_shown_and_nothing_can_be_changed(page, card):  # noqa: F811
    choose(card, '左发')
    page.project.video_tracks[1].locked = True
    card.session.refresh()
    settle()
    assert names(card) == ['左发', '右耳', '头', '手', '身体'] and not card.details.isHidden()
    assert not any(widget.isEnabled() for row in rows(card) for widget in (row.box, row.mini, row.eye))
    assert not any(widget.isEnabled() for widget in (card.lines['soft'].bar, card.lines['soft'].spin, card.follow_box,
                                                     card.bake, card.remove, card.blow))
    QTest.mouseDClick(row_of(card, '头'), LEFT, NONE, QPoint(40, 18))
    settle()
    assert row_of(card, '头').naming is None
    choose(card, '头')                                          # looking is allowed
    assert card.head.title == '头' and not card.lines['rotation'].key.isEnabled() and page.undo_stack.count() == 0
    page.project.video_tracks[1].locked = False
    card.session.refresh()
    settle()
    assert card.lines['rotation'].bar.isEnabled() and row_of(card, '左发').box.isEnabled()


def test_a_baked_chain(page, monkeypatch):  # noqa: F811
    asked = []
    module = ModuleType('twobyteasr.studio.puppet_bake')
    module.bake = lambda session, part_id: asked.append(('bake', session, part_id))
    module.restore = lambda session, part_id: asked.append(('restore', session, part_id))
    monkeypatch.setitem(sys.modules, 'twobyteasr.studio.puppet_bake', module)
    monkeypatch.setattr(sys.modules['twobyteasr.studio'], 'puppet_bake', module, raising=False)     # once the real one was read
    document, record = rigged()
    card = shown_card(page, document, dict(record, baked=['c0']))
    choose(card, '左发')
    assert row_of(card, '左发').words == '已变成关键帧' and row_of(card, '左发').box.isHidden()
    assert card.bake.words == '恢复摆动' and not card.lines['soft'].isEnabled() and not card.baked_note.isHidden()
    card.bake.click()
    choose(card, '右耳')
    assert card.bake.words == '烘焙为关键帧' and card.lines['soft'].isEnabled() and card.baked_note.isHidden()
    card.bake.click()
    assert asked == [('restore', card.session, 'chain:c0'), ('bake', card.session, 'chain:c1')]


# ---------------------------------------------------------------- the clip, playing, looks
def test_leaving_the_clip_stops_the_tool(page, card):  # noqa: F811
    card.editor.set_tool('chain')
    choose(card, '头')
    card.open_tiles(part(card, '左发').id)
    assert card.editor.active and card.editor.stopped == 0
    select(page, page.project.video_tracks[0], page.project.video_tracks[0].clips[0])
    settle()
    assert card.editor.stopped == 1 and card.holder.isHidden() and not card.tiles.timer.isActive()


def test_a_card_that_cannot_be_built_stays_away(page, monkeypatch):  # noqa: F811
    from twobyteasr.studio.puppet_card import PuppetCard

    def broken(_card, _pw, _body):
        raise RuntimeError('no details')
    monkeypatch.setattr(PuppetCard, '_construct_details', broken)
    told = []                                                   # an error in a timer goes to the window's hook
    monkeypatch.setattr(sys, 'excepthook', lambda _kind, error, _trace: told.append(str(error)))
    bind(page, *rigged())
    track, card = page.project.video_tracks[1], page.puppet_card
    select(page, track, track.clips[0])
    await_gui(lambda: told, seconds=10)
    card.refresh()                                              # the same clip again
    settle()
    assert told == ['no details'] and not card.ready and not card._step.isActive()


def test_it_works_with_the_tools_on_the_picture(page, monkeypatch):  # noqa: F811
    monkeypatch.delitem(sys.modules, 'twobyteasr.studio.puppet_canvas')
    card = shown_card(page)
    from twobyteasr.studio.puppet_canvas import PuppetCanvasEditor
    assert isinstance(card.editor, PuppetCanvasEditor) and card.editor.session is card.session
    assert card.editor.set_tool('chain') and card.editor.active
    select(page, page.project.video_tracks[0], page.project.video_tracks[0].clips[0])
    settle()
    assert not card.editor.active and card.editor.tool == 'layer'


def test_playing_rebuilds_nothing(page, card, monkeypatch):  # noqa: F811
    choose(card, '头')
    parts, moments = [], []
    show_parts, show_moment = card._show_parts, card._show_moment
    monkeypatch.setattr(card, '_show_parts', lambda *args: parts.append(1) or show_parts(*args))
    monkeypatch.setattr(card, '_show_moment', lambda *args: moments.append(1) or show_moment(*args))
    for ms in range(0, 800, 10):
        page.timeline.playhead_ms = ms
        QTest.qWait(5)
    assert parts == [] and 1 <= len(moments) <= 20              # the session's clock: about ten a second


def test_the_theme_changes(page, card):  # noqa: F811
    from twobyteasr.design.theme_manager import apply_theme, theme_key
    from twobyteasr.design.ui_theme import theme_definition
    before = theme_key()
    choose(card, '左发')
    try:
        for key in ('plum', 'warm'):
            apply_theme(key)
            settle()
            row = row_of(card, '左发')
            assert row.grab().toImage().pixelColor(4, 18).name() == theme_definition(key).selected.lower()
            assert theme_definition(key).text.lower() in card.lines['soft'].spin.styleSheet().lower()
    finally:
        apply_theme(before)


def test_every_sentence_is_translated():
    """Every Chinese string of the card's code is in both catalogues."""
    tables = [json.loads((ROOT / 'twobyteasr' / 'locales' / f'{language}.json').read_text(encoding='utf-8'))
              for language in ('en', 'ja')]
    missing = []
    for name in ('puppet_card', 'puppet_card_widgets'):
        tree = ast.parse((ROOT / 'twobyteasr' / 'studio' / f'{name}.py').read_text(encoding='utf-8'))
        prose = {id(node.body[0].value) for node in ast.walk(tree)
                 if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef)) and isinstance(node.body[0], ast.Expr)}
        missing += [node.value for node in ast.walk(tree) if isinstance(node, ast.Constant) and isinstance(node.value, str)
                    and id(node) not in prose and any('一' <= letter <= '鿿' for letter in node.value)
                    and not all(table.get(node.value) for table in tables)]
    assert missing == []


@pytest.mark.parametrize('language', ['en', 'ja'])
def test_the_words_of_another_language_fit(page, card, monkeypatch, language):  # noqa: F811
    from twobyteasr import i18n
    monkeypatch.setattr(i18n, 'current_language', lambda: language)
    card.holder.setFixedWidth(383)
    card.open_tiles(part(card, '左发').id)
    card.retranslate()
    settle(20)
    assert card.card.summary.text() != '5 个部位'
    for tile in card.tiles.tiles.values():
        assert tile.words_width() <= tile.width() - 4, tile.words
    for name in ('左发', '头', '手'):
        choose(card, name)
        for line in card.lines.values():
            assert line.isHidden() or line.caption.width() >= line.caption.sizeHint().width()
        for button in (card.bake, card.reset):
            assert button.isHidden() or button.width() >= button.minimumSizeHint().width(), button.words
    assert math.isclose(card.card.width(), 383, abs_tol=1)
