"""Writing out the last cut costs the same after one cut and after a hundred, and says the same as before."""
import gc
import marshal
import os
import pickle
import random
import weakref
from collections import deque

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import pytest
from PySide6.QtGui import QUndoStack
from PySide6.QtWidgets import QApplication

from tests.test_caption_answers_between_revisions_20261229 import edits
from tests.test_managed_recognition_project_20261207 import opened, recognised
from twobyteasr.projects import edit_journal
from twobyteasr.projects.document_read import root_of
from twobyteasr.projects.frozen_json_text import dump, encode_caption_fields
from twobyteasr.projects.studio_project import save_project
from twobyteasr.projects.studio_revisions import CaptionField
from twobyteasr.timeline import caption_revision_wire as wire
from twobyteasr.timeline import studio_caption_timeline
from twobyteasr.timeline.caption_revision import editable
from twobyteasr.timeline.studio_clip_edit import ripple_ranges_command

SMALL = marshal.dumps(({'review_confirmations': {'a': 1}}, {'review_confirmations': {'a': 2}}), 2)


@pytest.fixture(scope='module', autouse=True)
def app():
    yield QApplication.instance() or QApplication([])


@pytest.fixture
def worker(monkeypatch):
    """This process keeps what it was sent, as the worker does."""
    monkeypatch.setattr(wire, '_kept', deque(maxlen=wire.KEPT))
    monkeypatch.setattr(wire, '_known', weakref.WeakValueDictionary())
    monkeypatch.setattr(wire, '_stated', deque())


def sent(value):
    return pickle.loads(pickle.dumps(value))


def whole_comparison(before, after):
    """The records of a step as two complete documents give them."""
    old, new = (edit_journal.CaptionChange.fields(root, small) for root, small in zip((before, after), marshal.loads(SMALL)))
    result = []
    for name, value in old.items():
        edit_journal.changes(value, new[name], [name], result)
    return result


def states(root):
    return [dump(root.field(name)) for name in ('studio_state', 'generation_metadata')]      # with the order of the keys


@pytest.mark.parametrize('seed', range(16))
def test_steps_and_states_are_written_as_before(tmp_path, worker, seed):
    rng = random.Random(seed)
    path = save_project(recognised(seed, count=70), tmp_path / 'cuts.2byteproj')
    project, stack = opened(path), QUndoStack()
    seen = [root_of(project)]
    for _ in range(26):
        try:
            edits(project, stack, rng)
        except (ValueError, KeyError):              # this caption cannot be cut, joined or split there
            pass
        root = root_of(project)
        if root is None or len(root.tree) < 12:     # an edit without a short path: start again from the file
            project, stack = opened(path), QUndoStack()
            seen = [root_of(project)]
            continue
        if root is seen[-1]:
            continue
        before = root.parent if root.parent is not None and rng.random() < .7 else rng.choice(seen)
        seen.append(root)
        expected = whole_comparison(before, root), states(root)
        there, here = sent((edit_journal.CaptionChange(before, root, SMALL), root))
        assert there.after is here
        assert dump(there.records()) == dump(expected[0])
        assert states(here) == expected[1]
        assert list(map(editable, here.tree)) == list(map(editable, root.tree))


def cut(project, stack, count, first=0):
    for number in range(first, first + count):
        stack.push(ripple_ranges_command(project, [(9_000 + number * 40, 9_000 + number * 40 + 200)]))


def test_the_last_cut_costs_the_same_after_many(tmp_path, worker, monkeypatch):
    project, stack = opened(save_project(recognised(4, count=80), tmp_path / 'many.2byteproj')), QUndoStack()
    moved, shift = [], studio_caption_timeline.shift_caption
    monkeypatch.setattr(studio_caption_timeline, 'shift_caption', lambda *a: moved.append(1) or shift(*a))

    def save():
        """What an automatic save asks the worker after one more cut."""
        moved.clear()
        root = root_of(project)
        encode_caption_fields(sent((False, [CaptionField(root, 'studio_state', 'caption_timeline')])))
        edit_journal.encode_nodes(sent((False, [{'delta': edit_journal.JournalRecords(
            edit_journal.CaptionChange(root.parent, root, SMALL))}])))
        return len(moved)
    cut(project, stack, 1)
    save()
    cut(project, stack, 1, 1)
    early = save()
    for number in range(2, 30):
        cut(project, stack, 1, number)
        late = save()
    assert 0 < late <= early <= 80


def test_many_steps_in_one_save_are_worked_out_one_after_the_other(tmp_path, worker, monkeypatch):
    project, stack = opened(save_project(recognised(4, count=80), tmp_path / 'batch.2byteproj')), QUndoStack()
    roots = [root_of(project)]
    for number in range(20):
        cut(project, stack, 1, number)
        roots.append(root_of(project))
    steps = [edit_journal.CaptionChange(*pair, SMALL) for pair in zip(roots, roots[1:])]
    expected = [dump({'delta': whole_comparison(step.before, step.after)}) for step in steps]
    order = list(range(20))
    random.Random(1).shuffle(order)             # a history lists its steps by their ids
    moved, shift = [], studio_caption_timeline.shift_caption
    monkeypatch.setattr(studio_caption_timeline, 'shift_caption', lambda *a: moved.append(1) or shift(*a))
    answer = edit_journal.encode_nodes(sent((False, [{'delta': edit_journal.JournalRecords(steps[n])} for n in order])))
    assert [text for _, text in answer] == [expected[n] for n in order]
    assert len(moved) <= 20 * 80


def test_only_the_last_document_and_two_states_are_kept(tmp_path, worker):
    project, stack = opened(save_project(recognised(5, count=80), tmp_path / 'first.2byteproj')), QUndoStack()
    for number in range(6):
        cut(project, stack, 1, number)
        sent(root_of(project)).field('studio_state')
    kept = [node for node in wire._known.values() if '_state_kept' in vars(node)]
    assert len(kept) == wire.KEPT and len({id(wire._known[name]) for name in wire._known}) == 7
    other = opened(save_project(recognised(6, count=80), tmp_path / 'second.2byteproj'))
    sent(root_of(other))
    del kept
    gc.collect()
    assert len(wire._known) == 1


def test_the_window_itself_keeps_nothing(tmp_path):
    project, stack = opened(save_project(recognised(7, count=80), tmp_path / 'window.2byteproj')), QUndoStack()
    cut(project, stack, 2)
    root = root_of(project)
    assert sent(root) is not sent(root)
    root.field('studio_state')
    assert wire._kept is None and '_state_kept' not in vars(root) and not wire._stated


def test_a_helper_process_left_alone_lets_the_project_go(tmp_path, worker, monkeypatch):
    """The loop of the helper process, on a thread of this one, with a short wait."""
    import multiprocessing
    import threading
    import time
    from twobyteasr.system import resident_worker
    monkeypatch.setenv('TWOBYTEASR_PROCESS_ROLE', 'test')
    monkeypatch.setattr(resident_worker, 'LET_GO_AFTER_S', .6)
    project, stack = opened(save_project(recognised(8, count=80), tmp_path / 'left.2byteproj')), QUndoStack()
    cut(project, stack, 1)
    here, there = multiprocessing.Pipe()
    loop = threading.Thread(target=resident_worker._worker_main, args=(there,), daemon=True)
    loop.start()

    def ask(token):
        here.send((token, 'twobyteasr.projects.frozen_json_text:encode_caption_fields',
                   (False, [CaptionField(root_of(project), 'studio_state', 'caption_timeline')])))
        assert here.poll(20)
        answer = here.recv()
        assert here.poll(20) and here.recv()['pid'] and not answer[3]
        return answer[1]
    first = ask(1)
    held = weakref.ref(wire._kept[-1])
    assert held() is not None
    until = time.monotonic() + 20
    while held() is not None and time.monotonic() < until:
        time.sleep(.05)
    assert held() is None and not wire._kept and not wire._known
    assert ask(2) == first                      # put together from the beginning once more
    here.send(None)
    loop.join(20)
    assert not loop.is_alive()
