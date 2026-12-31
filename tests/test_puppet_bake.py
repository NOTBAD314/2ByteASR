"""Baking a sway chain into keyframes and taking it back, on an offscreen Studio page, and the curve of its swing
(``studio/puppet_bake.py``). The painter swings every chain by a formula; with the real engine:
``test_puppet_bake_parity.py``."""
from __future__ import annotations

import copy
import json
import os
import subprocess
import sys
import threading
import time
import weakref
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import pytest
import shiboken6
from PySide6.QtCore import SIGNAL
from PySide6.QtWidgets import QApplication, QWidget

from tests.puppet_fakes import installed, quiet_hooks  # noqa: F401
from tests.studio_layers import planted, select
from tests.test_puppet_entry import _answer, _busy_dialogs, _notices
from tests.test_puppet_project import _png, data_root, page  # noqa: F401
from tests.test_puppet_session import bound_clip, effects_now, session, settle  # noqa: F401
from twobyteasr.puppet import physics, picture, pose, rig, store
from twobyteasr.puppet.clip_binding import KEY
from twobyteasr.puppet.document import new_document
from twobyteasr.puppet.pose import pose_at
from twobyteasr.studio import puppet_bake

APP = QApplication.instance() or QApplication([])
ROOT = Path(__file__).resolve().parents[1]
SENTENCES = [
    '恢复「{name}」的摆动', '摆动链', '烘焙「{name}」', '正在烘焙「{name}」的摆动', '要烘焙 {minutes} 分钟的摆动吗？',
    '每一帧都会写成关键帧，工程文件大约增加 {size} MB。', '烘焙', '没有烘焙', puppet_bake.CHANGED, puppet_bake.CLIP_CHANGED,
    puppet_bake.OFF,
    puppet_bake.TROUBLE, puppet_bake.DEFECT, *puppet_bake.WHY.values()]
HAIR = 'chain:c1'                           # ``bound_clip``'s: three nodes, the root first
NODES = 'c1_1', 'c1_2'                      # those that swing


def baked_by_hand(session, frames=10):  # noqa: F811
    """The session's record with the hair baked over frames 0..frames - 1, written as one undo step."""
    def change(document, record):
        positions = {pin: [value for n in range(frames) for value in (700 + n, 300. + n)] for pin in NODES}
        return document, physics.bake(document, record, positions, 0, frames - 1, chains=['c1'])
    assert session.edit('烘焙', change)
    page_stack = session.page.undo_stack
    return page_stack.count()


# ---------------------------------------------------------------- taking it back

def test_restoring_takes_the_baked_keys_and_the_mark(page, session):  # noqa: F811
    before = copy.deepcopy(effects_now(page))
    steps = baked_by_hand(session)
    baked = copy.deepcopy(effects_now(page))
    assert baked[KEY]['baked'] == ['c1'] and f'pin:{NODES[1]}.x' in baked[KEY]['keys']
    puppet_bake.restore(session, HAIR)
    assert effects_now(page) == before and page.undo_stack.count() == steps + 1
    assert page.undo_stack.undoText() == '恢复「头发」的摆动'
    page.undo_stack.undo()
    settle()
    assert effects_now(page) == baked
    page.undo_stack.redo()
    settle()
    assert effects_now(page) == before and session.said == []


def test_restoring_leaves_the_roots_keys_and_everything_else(page, session):  # noqa: F811
    root = {'pin:c1_0.x': [[0, 700, 'linear'], [300, 720, 'linear']], 'pin:c1_0.y': [[0, 200, 'linear']]}
    assert session.edit('摆', lambda document, record: (document, dict(record, keys={**record['keys'], **root,
                                                                                    'root.x': [[0, 5, 'linear']]})))
    before = copy.deepcopy(effects_now(page))
    baked_by_hand(session)
    puppet_bake.restore(session, HAIR)
    assert effects_now(page) == before


def test_restoring_a_chain_that_sways_or_is_gone_writes_nothing(page, session):  # noqa: F811
    before, steps = copy.deepcopy(effects_now(page)), page.undo_stack.count()
    puppet_bake.restore(session, HAIR)
    assert session.said == []
    puppet_bake.restore(session, 'chain:nobody')
    assert len(session.said) == 1                           # 这个部位已经不在了
    assert effects_now(page) == before and page.undo_stack.count() == steps


# ---------------------------------------------------------------- baking

def _wait(condition, seconds=20):
    deadline = time.monotonic() + seconds
    while not condition() and time.monotonic() < deadline:
        QApplication.processEvents()
        time.sleep(.005)
        assert len(working()) <= 1
    assert condition()


class Swinging:
    """Draws nothing, and swings every node of the active chains (k-th from the root) k * frame px to the right of
    where the keys put it and half of that up. ``gate`` holds it until it is set (``begun`` when it got there);
    ``error`` is raised."""

    def __init__(self):
        self.gate, self.begun, self.error = threading.Event(), threading.Event(), None
        self.gate.set()
        self.asked, self.threads, self.running = [], set(), True

    def render(self, request):
        return None

    def simulation(self, binding, last_frame):
        self.asked.append((binding, last_frame))
        self.threads.add(threading.current_thread().name)
        self.begun.set()
        for _turn in range(600):                                # a piece at a time, as the engine painter
            if self.gate.wait(.05):
                break
            yield
        if self.error is not None:
            raise self.error
        return drawn_at(binding, last_frame)

    def close(self):
        self.gate.set()


def drawn_at(record, last_frame):
    document = rig.drawn_document(store.get_document(record['doc']))
    nodes = {chain['id']: chain['nodes'] for chain in document['chains']}
    rest = {pin['id']: pin['position'] for pin in document['pins']}
    out = {pin: [] for name in physics.active_chains(document, record) for pin in nodes[name][1:]}
    for n in range(last_frame + 1):
        pins = pose_at(document, record, physics.frame_ms(n, record['fps']))['pins']
        for name in physics.active_chains(document, record):
            for k, pin in enumerate(nodes[name][1:], 1):
                x, y = (pins[pin]['x'], pins[pin]['y']) if pin in pins else rest[pin]
                out[pin] += [float(x + k * n), float(y - k * n / 2)]
    return out


@pytest.fixture
def swinging(session):  # noqa: F811
    """The painter; the hair hangs by itself (it follows the head unless told otherwise)."""
    assert session.edit('不跟', lambda document, record: (rig.following(document, HAIR, None), record))
    session.page.undo_stack.clear()
    fake = Swinging()
    with installed(lambda purpose: fake):
        yield fake
        fake.gate.set()
        _wait(lambda: not working())


@pytest.fixture
def notices(monkeypatch):
    return _notices(monkeypatch)


def working():
    return [thread.name for thread in threading.enumerate() if thread.name in ('puppet-baking', 'puppet-sway')]


def baked_now(page):  # noqa: F811
    """Every baking on the page is over; the record."""
    _wait(lambda: not getattr(page, '_puppet_baking', False))
    return effects_now(page)[KEY]


def test_baking_writes_every_shown_frame_in_one_step(page, session, swinging, notices):  # noqa: F811
    before, clip = copy.deepcopy(effects_now(page)), session.clip()
    frames = round((clip.source_out_ms - clip.source_in_ms) * 25 / 1000)
    puppet_bake.bake(session, HAIR)
    assert effects_now(page) == before, 'nothing is written before the thread is done'
    record = baked_now(page)
    last = swinging.asked[0][1]
    assert clip.source_in_ms == 0 and frames <= last <= frames + 1
    expected = drawn_at(before[KEY], last)
    assert record['baked'] == ['c1'] and record['keys'].keys() == {'pin:q0.rotation', *(
        f'pin:{pin}.{axis}' for pin in NODES for axis in 'xy')}
    for pin in NODES:
        for axis, values in (('x', expected[pin][::2]), ('y', expected[pin][1::2])):
            assert record['keys'][f'pin:{pin}.{axis}'] == [[n * 40., value, 'linear'] for n, value in enumerate(values)]
    assert {key: value for key, value in effects_now(page).items() if key != KEY} == {
        key: value for key, value in before.items() if key != KEY}
    assert record['kept'] == before[KEY]['kept'] and swinging.threads == {'puppet-preview'}
    stack, after = page.undo_stack, copy.deepcopy(effects_now(page))
    assert (stack.count(), stack.undoText()) == (1, '烘焙「头发」')
    stack.undo()
    settle()
    assert effects_now(page) == before
    stack.redo()
    settle()
    assert effects_now(page) == after
    puppet_bake.restore(session, HAIR)
    assert effects_now(page) == before and stack.count() == 2
    assert session.said == [] and notices == [] and working() == []


def test_a_chain_that_follows_is_baked_where_it_is_before_following(page, session, swinging):  # noqa: F811
    """The pose with the baked keys draws the simulated places, and the keys themselves do not hold the turn."""
    assert session.edit('跟着', lambda document, record: (rig.following(document, HAIR, 'pin:q0'), record))
    document = session.document()
    page.undo_stack.clear()
    expected = drawn_at(session.record(), 10)
    puppet_bake.bake(session, HAIR)
    record = baked_now(page)
    for n in (0, 4, 10):
        pins = pose_at(document, record, n * 40.)['pins']
        for pin in NODES:
            assert (pins[pin]['x'], pins[pin]['y']) == pytest.approx(expected[pin][2 * n:2 * n + 2], abs=1e-9)
    tip = record['keys'][f'pin:{NODES[-1]}.x'][10][1]
    assert abs(tip - expected[NODES[-1]][20]) > 20, 'the head is turned by 20 degrees there'


def test_the_frames_of_a_clip_that_is_trimmed_fast_or_has_a_transition(page, session, monkeypatch):  # noqa: F811
    track, clip = page.project.video_tracks[1], session.clip()
    clip.source_in_ms, clip.timeline_in_ms, clip.timeline_out_ms, clip.playback_rate = 200, 1000, 1400, 2.
    assert puppet_bake.shown_frames(page.project, track, clip, 25.) == (5, 25)
    monkeypatch.setattr('twobyteasr.timeline.studio_transitions.transition_windows', lambda project, media: {
        (track.id, clip.id): dict(timeline_in_ms=900, timeline_out_ms=1500, source_in_ms=0, source_out_ms=1200)})
    assert puppet_bake.shown_frames(page.project, track, clip, 25.) == (0, 30)
    planted(page)


def test_one_baking_at_a_time(page, session, swinging):  # noqa: F811
    swinging.gate.clear()
    puppet_bake.bake(session, HAIR)
    puppet_bake.bake(session, HAIR)
    assert swinging.begun.wait(5) and working() == ['puppet-baking']
    swinging.gate.set()
    baked_now(page)
    assert len(swinging.asked) == 1 and page.undo_stack.count() == 1
    puppet_bake.bake(session, HAIR)                         # baked already: nothing to do
    assert not getattr(page, '_puppet_baking', False) and len(swinging.asked) == 1 and session.said == []


def test_what_cannot_be_baked_says_why_and_starts_nothing(page, session, swinging, monkeypatch):  # noqa: F811
    steps = page.undo_stack.count()
    puppet_bake.bake(session, 'pin:q0')                     # a pin has no sway
    assert session.said == []
    puppet_bake.bake(session, 'chain:nobody')
    assert session.said.pop() == '这个部位已经不在了'
    page.project.video_tracks[1].locked = True
    puppet_bake.bake(session, HAIR)
    assert session.said.pop() == '轨道已锁定，请先解锁'
    page.project.video_tracks[1].locked = False
    with monkeypatch.context() as patch:
        patch.setattr(store, 'get_document', lambda sha: (_ for _ in ()).throw(OSError('gone')))
        session._documents.clear()
        puppet_bake.bake(session, HAIR)
    assert '找不到了' in session.said.pop()
    assert page.undo_stack.count() == steps
    assert session.edit('关掉', lambda document, record: (rig.switched(document, HAIR, True), record))
    puppet_bake.bake(session, HAIR)
    assert session.said.pop() == puppet_bake.OFF
    select(page, page.project.video_tracks[0], page.project.video_tracks[0].clips[0])
    puppet_bake.bake(session, HAIR)                         # no puppet chosen
    assert swinging.asked == [] and working() == [] and session.said == []


# ---------------------------------------------------------------- what happens meanwhile

def halfway(page, session, swinging):  # noqa: F811
    """A baking whose thread waits for the engine; (the effects, the undo steps) before it."""
    before = copy.deepcopy(effects_now(page)), page.undo_stack.count()
    swinging.gate.clear()
    swinging.begun.clear()
    puppet_bake.bake(session, HAIR)
    assert swinging.begun.wait(5)
    return before


def turn(degrees):
    return lambda document, record: (document, rig.dragged(document, record, 'pin:q0', 0, rotation=degrees))


def test_a_puppet_changed_meanwhile_is_left_as_it_is(page, session, swinging, notices):  # noqa: F811
    _before, steps = halfway(page, session, swinging)
    assert session.edit('摆姿势', turn(30))
    changed = copy.deepcopy(effects_now(page))
    swinging.gate.set()
    baked_now(page)
    assert effects_now(page) == changed and page.undo_stack.count() == steps + 1
    assert session.said == [puppet_bake.CHANGED] and notices == []


def test_a_change_taken_back_meanwhile_is_no_change(page, session, swinging):  # noqa: F811
    """Compared by value: the record after undo is another object."""
    halfway(page, session, swinging)
    assert session.edit('摆姿势', turn(30))
    page.undo_stack.undo()
    settle()
    swinging.gate.set()
    assert baked_now(page)['baked'] == ['c1'] and session.said == []


def test_another_clip_may_be_chosen_meanwhile(page, session, swinging):  # noqa: F811
    halfway(page, session, swinging)
    select(page, page.project.video_tracks[0], page.project.video_tracks[0].clips[0])
    assert session.clip() is None
    swinging.gate.set()
    assert baked_now(page)['baked'] == ['c1'] and session.said == []


@pytest.mark.parametrize('what', ['deleted', 'locked'])
def test_a_clip_that_is_gone_or_locked_meanwhile_is_not_written(page, session, swinging, what):  # noqa: F811
    _before, steps = halfway(page, session, swinging)
    track = page.project.video_tracks[1]
    if what == 'deleted':
        clips, track.clips = track.clips, []
    else:
        track.locked = True
    swinging.gate.set()
    _wait(lambda: not getattr(page, '_puppet_baking', False))
    assert page.undo_stack.count() == steps
    assert session.said == [puppet_bake.CLIP_CHANGED if what == 'deleted' else '轨道已锁定，请先解锁']
    if what == 'deleted':
        track.clips = clips
    planted(page)


SLIPPED, FASTER, LONGER = {'source_in_ms': 500, 'source_out_ms': 1500}, {'playback_rate': 2.}, {'timeline_out_ms': 3000}
SHORTER, MOVED = {'timeline_in_ms': 400, 'source_in_ms': 400}, {'timeline_in_ms': 3000, 'timeline_out_ms': 4000}


@pytest.mark.parametrize('change, writes', [(SLIPPED, False), (FASTER, False), (LONGER, False), ('transition', False),
                                            (SHORTER, True), (MOVED, True)])
def test_a_clip_that_shows_other_frames_meanwhile_is_not_written(page, session, swinging, notices, monkeypatch,  # noqa: F811
                                                                 change, writes):
    """Frames nobody baked would stand still. Fewer frames, or the same ones at another time, are all there."""
    clip, track = session.clip(), page.project.video_tracks[1]
    assert (clip.source_in_ms, clip.timeline_in_ms, clip.timeline_out_ms, clip.playback_rate) == (0, 0, 1000, 1)
    before, steps = halfway(page, session, swinging)
    if change == 'transition':
        monkeypatch.setattr('twobyteasr.timeline.studio_transitions.transition_windows', lambda project, media: {
            (track.id, clip.id): dict(timeline_in_ms=0, timeline_out_ms=1300, source_in_ms=0, source_out_ms=1300)})
    else:
        for name, value in change.items():
            monkeypatch.setattr(clip, name, value)
    swinging.gate.set()
    record = baked_now(page)
    assert (record != before[KEY], page.undo_stack.count() - steps) == (writes, writes) and notices == []
    assert session.said == ([] if writes else [puppet_bake.CLIP_CHANGED])
    planted(page)


@pytest.mark.parametrize('how', ['closing', 'another project'])
def test_the_page_turns_away_meanwhile(page, session, swinging, notices, how):  # noqa: F811
    """The thread is told to stop and nothing is said or written, whatever it finds."""
    before, steps = halfway(page, session, swinging)
    project = page.project
    if how == 'closing':
        page._close_requested = True
    else:
        page.project = copy.copy(project)
    _wait(lambda: not working())                            # without the engine's answer
    assert not swinging.gate.is_set() and not getattr(page, '_puppet_baking')
    page.project = project
    page._close_requested = False
    swinging.gate.set()
    settle()
    assert effects_now(page) == before and page.undo_stack.count() == steps
    assert session.said == [] and notices == []


def test_closing_the_lanes_meanwhile_ends_it(page, session, swinging, notices):  # noqa: F811
    """The core pack is being updated or removed: both lanes are closed before its files are touched."""
    before, steps = halfway(page, session, swinging)
    picture.close_all()
    assert baked_now(page) == before[KEY] and page.undo_stack.count() == steps
    assert [(told['heading'], told['detail']) for told in notices] == [('没有烘焙', '这个组件正在安装或卸载，请等它结束')]


def test_a_progress_window_comes_after_half_a_second_and_cancels(page, session, swinging, notices):  # noqa: F811
    page.show()
    listening = page.receivers(SIGNAL('destroyed(QObject*)'))
    began = time.monotonic()
    before, steps = halfway(page, session, swinging)
    assert _busy_dialogs(page) == []
    _wait(lambda: _busy_dialogs(page))
    assert time.monotonic() - began > .45
    dialog, = _busy_dialogs(page)
    dialog.canceled.emit()
    assert not getattr(page, '_puppet_baking') and _busy_dialogs(page) == []
    assert page.receivers(SIGNAL('destroyed(QObject*)')) == listening, 'the page keeps nothing of it'
    _wait(lambda: not working())                            # the thread does not wait for the engine
    swinging.gate.set()
    settle()
    assert effects_now(page) == before and page.undo_stack.count() == steps and session.said == [] and notices == []
    puppet_bake.bake(session, HAIR)                         # and again
    assert baked_now(page)['baked'] == ['c1']
    assert page.receivers(SIGNAL('destroyed(QObject*)')) == listening


def test_cancelled_after_the_engine_answered_it_writes_no_keys(hair, painter, monkeypatch):
    stopped, outcome, written, real = threading.Event(), {}, [], pose.unfollowed
    monkeypatch.setattr(pose, 'unfollowed', lambda *given: (stopped.set(), real(*given))[1])
    monkeypatch.setattr(physics, 'bake', lambda *_given, **_named: written.append('not wanted any more'))
    document, record = store.get_document(hair[KEY]['doc']), hair[KEY]
    worker = threading.Thread(target=puppet_bake._bake, args=(
        document, record, rig.part_of(document, record, HAIR), 0, 10, stopped, outcome))
    worker.start()
    worker.join(20)
    assert stopped.is_set() and outcome == {} and written == []


# ---------------------------------------------------------------- what goes wrong

class Trouble(Exception):
    def __init__(self, code, remote_code=''):
        super().__init__(code)
        self.code, self.remote_code = code, remote_code


@pytest.mark.parametrize('error, detail', [
    (picture.Unavailable('core_pack_changed'), '这个组件正在安装或卸载，请等它结束'),
    (Trouble('crashed'), puppet_bake.TROUBLE), (Trouble('remote', 'bad_texture'), puppet_bake.TROUBLE),
    (Trouble('remote', 'too_large'), puppet_bake.DEFECT), (Trouble('remote', 'newer_document'), puppet_bake.DEFECT),
    (Trouble('protocol_mismatch'), '木偶动画核心包和这一版程序配不上，要先更新'),
    (ValueError('no such document'), puppet_bake.LOST.format(folder=store.PROJECT_FOLDER)),
    (RuntimeError('a defect'), puppet_bake.DEFECT)])
def test_trouble_is_told_in_a_notice_and_changes_nothing(page, session, swinging, notices, error, detail):  # noqa: F811
    before, steps = copy.deepcopy(effects_now(page)), page.undo_stack.count()
    swinging.error = error
    puppet_bake.bake(session, HAIR)
    assert baked_now(page) == before[KEY] and page.undo_stack.count() == steps
    assert [(told['heading'], told['detail']) for told in notices] == [('没有烘焙', detail)]


@pytest.mark.parametrize('reason, detail', [('not_installed', '木偶动画核心包还没有下载完成'),
                                            ('outdated', '木偶动画核心包有新版本，要先更新'),
                                            ('protocol_mismatch', '木偶动画核心包和这一版程序配不上，要先更新')])
def test_a_core_pack_that_will_not_do_is_told_in_a_notice(page, session, notices, monkeypatch, reason, detail):  # noqa: F811
    """Only told: nothing is downloaded by itself."""
    from twobyteasr.local_models import optional_components
    monkeypatch.setattr(optional_components, 'install', lambda *_given, **_named: pytest.fail('nobody asked for it'))

    def factory(purpose):
        raise picture.Unavailable(reason)
    with installed(factory):
        puppet_bake.bake(session, HAIR)
        baked_now(page)
    assert [told['detail'] for told in notices] == [detail]


def test_a_result_that_is_no_use_is_a_defect_not_a_crash(page, session, swinging, notices, monkeypatch):  # noqa: F811
    monkeypatch.setattr(swinging, 'simulation', lambda binding, last: iter(()))     # returns no positions
    puppet_bake.bake(session, HAIR)
    baked_now(page)
    assert [told['detail'] for told in notices] == [puppet_bake.DEFECT]


# ---------------------------------------------------------------- long clips

@pytest.mark.parametrize('answer', ['bake', 'cancel'])
def test_more_than_five_minutes_of_keys_ask_first(page, session, swinging, monkeypatch, answer):  # noqa: F811
    asked = _answer(monkeypatch, answer)
    monkeypatch.setattr(puppet_bake, 'shown_frames', lambda *_: (0, 300 * 25))
    puppet_bake.bake(session, HAIR)
    assert asked == [] and len(baked_now(page)['keys'][f'pin:{NODES[0]}.x']) == 300 * 25 + 1
    page.undo_stack.undo()
    settle()
    swinging.asked.clear()
    monkeypatch.setattr(puppet_bake, 'shown_frames', lambda *_: (0, 900 * 25))
    puppet_bake.bake(session, HAIR)
    question, = asked
    size = round(900 * 25 * 2 * len(NODES) * puppet_bake.KEY_BYTES / 1e6)
    assert question['heading'] == '要烘焙 15 分钟的摆动吗？' and f'大约增加 {size} MB' in question['detail']
    record = baked_now(page)
    assert (len(swinging.asked), 'baked' in record) == ((1, True) if answer == 'bake' else (0, False))


# ---------------------------------------------------------------- the curve of the swing

class Told:
    """A ``done`` that keeps what it was told and on which thread."""

    def __init__(self):
        self.values, self.threads = [], []

    def __call__(self, values):
        self.values.append(None if values is None else list(values))
        self.threads.append(threading.current_thread())


@pytest.fixture
def hair(data_root):  # noqa: F811
    """The effects of a clip whose puppet has a head and hair of three nodes that hangs by itself; no page."""
    document = new_document(puppet_id='pup-1', name='兔白', width=1000, height=1000, texture_sha=store.put_texture(_png('hair')))
    document, _head = rig.add_pin(document, 'bend', (500, 300), name='头')
    document, _hair = rig.add_chain(document, [(700, 200), (700, 700)], name='头发')
    return {KEY: {'id': 'pup-1', 'doc': store.put_document(rig.following(document, HAIR, None)), 'fps': 25.}}


@pytest.fixture
def painter(monkeypatch):
    """A painter for requests that come from no page."""
    fake = Swinging()
    monkeypatch.setattr(puppet_bake, '_kept', None)
    monkeypatch.setattr('twobyteasr.diagnostics.editor_diagnostics._PAGES', weakref.WeakSet())
    with installed(lambda purpose: fake):
        yield fake
        fake.gate.set()
        _wait(lambda: not working())


def with_document(effects, change):
    document = change(store.get_document(effects[KEY]['doc']))
    return {KEY: dict(effects[KEY], doc=store.put_document(document))}


def with_key(effects, degrees):
    """The same puppet with other data: its head turned."""
    return {KEY: dict(effects[KEY], keys={'pin:q0.rotation': [[0, degrees, 'linear']]})}


def test_the_curve_is_how_far_the_tip_swings_to_the_right(hair, painter):
    first, again, part = Told(), Told(), Told()
    puppet_bake.sway(SimpleNamespace(record=lambda: hair[KEY]), HAIR, 0, 20, first)      # a session
    assert first.values == [], 'worked out on a thread'
    _wait(lambda: first.values)
    assert first.values == [pytest.approx([2. * n for n in range(21)])]
    assert first.threads == [threading.main_thread()] and painter.threads == {'puppet-preview'}
    puppet_bake.sway(hair, HAIR, 0, 20, again)
    puppet_bake.sway(hair, HAIR, 7, 9, part)
    assert again.values == first.values and part.values == [pytest.approx([14., 16., 18.])]     # at hand: told at once
    assert len(painter.asked) == 1 and working() == []
    longer = Told()
    puppet_bake.sway(hair, HAIR, 15, 30, longer)
    _wait(lambda: longer.values)
    assert longer.values == [pytest.approx([2. * n for n in range(15, 31)])]
    assert [last for _binding, last in painter.asked] == [20, 30]


def test_the_offset_is_across_the_chain_where_its_keys_and_the_head_put_it(hair, painter):
    """The head turns by 90 degrees clockwise: hair that hung down points left, and what was to its right is below."""
    told, led = Told(), with_document(hair, lambda document: rig.following(document, HAIR, 'pin:q0'))
    puppet_bake.sway(with_key(led, 90), HAIR, 0, 10, told)
    _wait(lambda: told.values)
    assert told.values == [pytest.approx([-1. * n for n in range(11)])]                 # half of 2 * n, upwards


def test_several_chains_of_a_clip_are_worked_out_once(hair, painter):
    both = with_document(hair, lambda document: rig.following(
        *rig.add_chain(document, [(200, 200), (200, 700)], name='左'), None))
    told = {'chain:c1': Told(), 'chain:c2': Told()}
    for part, done in told.items():
        puppet_bake.sway(both, part, 0, 10, done)
    _wait(lambda: all(done.values for done in told.values()))
    assert len(painter.asked) == 1
    assert all(done.values == [pytest.approx([2. * n for n in range(11)])] for done in told.values())


def turns_asked(painter):
    """The head's turn in every simulation begun, in their order."""
    return [binding['keys']['pin:q0.rotation'][0][1] for binding, _last in painter.asked]


def some_turns(times=20):
    for _turn in range(times):
        QApplication.processEvents()
        time.sleep(.005)


def test_the_newest_owner_comes_next_and_none_interrupts_another(hair, painter):
    order = []
    painter.gate.clear()
    for degrees in range(1, 9):                             # eight open clips
        puppet_bake.sway(with_key(hair, degrees), HAIR, 0, 10, lambda values, degrees=degrees: order.append(
            (degrees, values is not None)), owner=degrees)
        assert painter.begun.wait(5)
    painter.gate.set()
    _wait(lambda: len(order) == 8 and not working())
    assert order == [(degrees, True) for degrees in (1, 8, 7, 6, 5, 4, 3, 2)]
    assert turns_asked(painter) == [1, 8, 7, 6, 5, 4, 3, 2]


def test_a_newer_request_of_an_owner_takes_the_place_of_its_older_one(hair, painter):
    """A key is dragged: each place it was at interrupts the last; only the end is told."""
    dragged, other = Told(), Told()
    painter.gate.clear()
    puppet_bake.sway(with_key(hair, 1), HAIR, 0, 10, dragged, owner='row')
    assert painter.begun.wait(5)
    puppet_bake.sway(with_key(hair, 50), HAIR, 0, 10, other, owner='other row')
    for degrees in range(2, 10):
        puppet_bake.sway(with_key(hair, degrees), HAIR, 0, 10, dragged, owner='row')
    _wait(lambda: len(painter.asked) == 2)                  # although the engine has not answered the first
    painter.gate.set()
    _wait(lambda: other.values and not working())
    some_turns()
    assert turns_asked(painter) == [1, 9, 50]
    assert len(dragged.values) == len(other.values) == 1 and None not in dragged.values + other.values


def test_asking_for_the_same_again_changes_nothing(hair, painter):
    """Two copies of one puppet with other keys, in two rows that ask at every repaint until their curve is there."""
    told = {10: Told(), 20: Told()}
    painter.gate.clear()
    for turn_ in range(60):
        for degrees, done in told.items():
            if not done.values:
                puppet_bake.sway(with_key(hair, degrees), HAIR, 0, 10, done, owner=('row', degrees))
        some_turns(2)
        if turn_ == 30:
            assert turns_asked(painter) == [10]
            painter.gate.set()
    _wait(lambda: not working())
    some_turns()
    assert turns_asked(painter) == [10, 20]
    assert [len(done.values) for done in told.values()] == [1, 1] and told[10].values[0] is not None


def test_of_the_same_request_the_last_done_is_told(hair, painter):
    """The widget behind the first one may be gone."""
    first, second = Told(), Told()
    painter.gate.clear()
    puppet_bake.sway(hair, HAIR, 0, 10, first, owner='row')
    puppet_bake.sway(hair, HAIR, 0, 10, second, owner='row')
    painter.gate.set()
    _wait(lambda: second.values)
    assert first.values == [] and len(painter.asked) == 1


def test_data_that_comes_back_while_its_simulation_is_stopped_is_told_once(hair, painter):
    """A key is moved and the move undone. 'No curve' would be wrong: it is being worked out again."""
    told = Told()
    painter.gate.clear()
    puppet_bake.sway(with_key(hair, 1), HAIR, 0, 10, told, owner='row')
    assert painter.begun.wait(5)
    puppet_bake.sway(with_key(hair, 2), HAIR, 0, 10, told, owner='row')
    puppet_bake.sway(with_key(hair, 1), HAIR, 0, 10, told, owner='row')
    _wait(lambda: len(painter.asked) == 2)
    some_turns()
    assert told.values == []
    painter.gate.set()
    _wait(lambda: told.values and not working())
    some_turns()
    assert turns_asked(painter) == [1, 1] and len(told.values) == 1 and told.values[0] is not None


def test_the_halves_of_a_cut_clip_wait_for_the_same_numbers(hair, painter):
    """They have the same data and differ in the last frame: the longer one is asked for while the shorter is being
    worked out, and that one's end takes nothing from it."""
    left, right, others = Told(), Told(), [Told() for _ in range(5)]
    painter.gate.clear()
    puppet_bake.sway(with_key(hair, 1), HAIR, 0, 10, left, owner='left')
    assert painter.begun.wait(5)
    for degrees, done in enumerate(others, 2):
        puppet_bake.sway(with_key(hair, degrees), HAIR, 0, 10, done, owner=degrees)
    puppet_bake.sway(with_key(hair, 1), HAIR, 11, 20, right, owner='right')
    painter.gate.set()
    _wait(lambda: right.values and all(done.values for done in others) and not working())
    assert [last for _binding, last in painter.asked] == [10, 20, 10, 10, 10, 10, 10]
    assert [len(values) for values in left.values + right.values] == [11, 10]
    halves = [Told(), Told()]
    painter.gate.clear()
    for first, done in zip((0, 11), halves):                # and the end of the longer one answers both
        puppet_bake.sway(with_key(hair, 9), HAIR, first, 20, done, owner=first)
    painter.gate.set()
    _wait(lambda: all(done.values for done in halves))
    assert len(painter.asked) == 8


def test_without_an_owner_every_different_request_is_told(hair, painter):
    order = []
    painter.gate.clear()
    for degrees, first in ((10, 0), (20, 0), (20, 5), (20, 5), (30, 0)):
        puppet_bake.sway(with_key(hair, degrees), HAIR, first, 10, lambda values, *_, what=(degrees, first): order.append(what))
        assert painter.begun.wait(5)
    painter.gate.set()
    _wait(lambda: len(order) == 4 and not working())
    some_turns()
    assert order == [(10, 0), (30, 0), (20, 0), (20, 5)] and turns_asked(painter) == [10, 30, 20]


def test_what_is_told_at_once_takes_the_place_of_the_older_request_too(hair, painter):
    """The row's clip was undone to data at hand, or its chain was deleted: the curve asked for before is not wanted."""
    told = Told()
    puppet_bake.sway(with_key(hair, 1), HAIR, 0, 10, told, owner='row')
    _wait(lambda: told.values)
    for count, (given, part) in enumerate(((with_key(hair, 1), HAIR), ({}, HAIR), (with_key(hair, 1), 'pin:q0')), 2):
        painter.gate.clear()
        painter.begun.clear()
        puppet_bake.sway(with_key(hair, 2), HAIR, 0, 10, told, owner='row')
        assert painter.begun.wait(5)
        puppet_bake.sway(given, part, 0, 10, told, owner='row')
        assert len(told.values) == count
        _wait(lambda: not working())                        # nobody wants it any more: the engine is not waited for
        some_turns()
        assert len(told.values) == count


def test_another_engine_draws_another_curve(hair, painter, monkeypatch):
    told = Told()
    for count, identity in enumerate(('1.0:aa', '1.1:bb'), 1):
        monkeypatch.setattr(picture, 'renderer_identity', lambda: identity)
        puppet_bake.sway(hair, HAIR, 0, 10, told, owner='row')
        _wait(lambda: len(told.values) == 2 * count - 1)
        puppet_bake.sway(hair, HAIR, 0, 10, told, owner='row')
        assert len(told.values) == 2 * count and len(painter.asked) == count


def test_no_curve_is_told_as_none(hair, painter):
    for part, given in ((HAIR, {}), (HAIR, {KEY: {'id': 'p'}}), ('pin:q0', hair)):
        told = Told()
        puppet_bake.sway(given, part, 0, 10, told)
        assert told.values == [None]
    for given, part in (({KEY: dict(hair[KEY], baked=['c1'])}, HAIR), (hair, 'chain:nobody'),
                        (with_document(hair, lambda document: rig.switched(document, HAIR, True)), HAIR),
                        ({KEY: dict(hair[KEY], doc='0' * 64)}, HAIR)):
        told = Told()
        puppet_bake.sway(given, part, 0, 10, told)
        _wait(lambda: told.values)
        assert told.values == [None]
    with pytest.raises(ValueError):
        puppet_bake.sway(hair, HAIR, 3, 2, Told())


def test_after_trouble_asking_again_tries_again(hair, painter):
    painter.error, told = Trouble('remote', 'bad_texture'), Told()
    puppet_bake.sway(hair, HAIR, 0, 10, told)
    _wait(lambda: told.values)
    painter.error = None
    puppet_bake.sway(hair, HAIR, 0, 10, told)
    _wait(lambda: len(told.values) == 2)
    assert told.values == [None, pytest.approx([2. * n for n in range(11)])]


def test_an_owner_that_is_gone_is_not_told(hair, painter):
    from PySide6.QtCore import QObject
    told, here = [], Told()

    class Row(QObject):
        def show_curve(self, values):
            told.append(values)
    row = Row()
    painter.gate.clear()
    puppet_bake.sway(hair, HAIR, 0, 10, row.show_curve, owner=1)
    puppet_bake.sway(hair, HAIR, 0, 10, here, owner=2)
    shiboken6.delete(row)
    painter.gate.set()
    _wait(lambda: here.values)
    assert told == []


def test_a_done_that_raises_does_not_keep_the_next_from_its_curve(hair, painter, caplog):
    here = Told()
    painter.gate.clear()
    puppet_bake.sway(hair, HAIR, 0, 10, lambda values: 1 / 0, owner=1)
    puppet_bake.sway(hair, HAIR, 0, 10, here, owner=2)
    painter.gate.set()
    _wait(lambda: here.values)
    assert here.values[0] is not None and 'ZeroDivisionError' in caplog.text


@pytest.mark.parametrize('given', ['session', 'effects'])
def test_the_curves_end_with_the_page(page, session, swinging, given):  # noqa: F811
    """The thread ends although the engine has not answered, nobody is told, and the closing page asks in vain."""
    told, effects = Told(), copy.deepcopy(effects_now(page))
    asks = session if given == 'session' else effects
    swinging.gate.clear()
    puppet_bake.sway(asks, HAIR, 0, 10, told, owner='row')
    puppet_bake.sway(with_key(effects, 50), HAIR, 0, 10, told, owner='another row')
    assert swinging.begun.wait(5)
    page._close_requested = True
    _wait(lambda: not working())
    puppet_bake.sway(asks, HAIR, 0, 5, told, owner='row')
    some_turns()
    assert not swinging.gate.is_set() and told.values == [] and working() == [] and len(swinging.asked) == 1
    page._close_requested = False


def test_the_curves_of_a_deleted_page_are_not_told(hair, painter):
    from twobyteasr.diagnostics import editor_diagnostics
    told, closing = Told(), QWidget()
    editor_diagnostics.register_page(closing)
    painter.gate.clear()
    puppet_bake.sway(hair, HAIR, 0, 10, told, owner='row')
    assert painter.begun.wait(5)
    shiboken6.delete(closing)
    _wait(lambda: not working())
    some_turns()
    assert not painter.gate.is_set() and told.values == []


def test_a_page_deleted_in_the_middle_of_a_baking_takes_it_along(hair, painter):
    """The thread is told to stop by the page's end, not by the timer, which is gone with the page."""
    page = QWidget()  # noqa: F811
    page.project = object()
    document, record = store.get_document(hair[KEY]['doc']), hair[KEY]
    painter.gate.clear()
    puppet_bake._Baking(SimpleNamespace(page=page), 'clip', rig.part_of(document, record, HAIR), document, record, 0, 10)
    assert painter.begun.wait(5) and working() == ['puppet-baking']
    shiboken6.delete(page)
    _wait(lambda: not working())
    assert not painter.gate.is_set()


# ---------------------------------------------------------------- burden and words

def test_importing_it_imports_nothing_of_the_puppets():
    code = ('import sys, twobyteasr.studio.puppet_bake; '
            'print([name for name in sys.modules if name.startswith("twobyteasr.puppet")])')
    done = subprocess.run([sys.executable, '-X', 'utf8', '-c', code], cwd=ROOT, capture_output=True, text=True,
                          encoding='utf-8', timeout=120, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    assert done.stdout.strip() == '[]', done.stdout + done.stderr


def test_every_sentence_is_translated():
    for language in ('en', 'ja'):
        table = json.loads((ROOT / 'twobyteasr' / 'locales' / f'{language}.json').read_text(encoding='utf-8'))
        assert [words for words in SENTENCES if not table.get(words)] == []
