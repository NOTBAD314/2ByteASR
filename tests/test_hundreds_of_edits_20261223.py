"""User, 2026-12-23: 「越剪越慢」. What an edit and a save cost must not depend on how many came before.

Measured in the real window (scripts/benchmark_studio_editing_headed.py --mode wear); these hold the three causes:
the questions one split asks, what a save sends to its worker, and from where the worker replays."""
import marshal
import os
import pickle
import random
from collections import OrderedDict

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import pytest
from PySide6.QtWidgets import QApplication

from tests.test_compact_history_20261223 import edited, exact, steps
from tests.test_everyday_edits_stay_fast_20261223 import new_cue, opened
from tests.test_managed_recognition_project_20261207 import STEP, recognised
from twobyteasr.projects import edit_journal, history_compaction
from twobyteasr.projects.document_read import root_of
from twobyteasr.projects.edit_journal import KEY
from twobyteasr.projects.frozen_json_text import dump, encode_caption_fields
from twobyteasr.projects.studio_project import save_project
from twobyteasr.projects.studio_revisions import CaptionField
from twobyteasr.timeline import caption_revision, caption_revision_wire as wire
from twobyteasr.timeline.managed_caption_split import prepare_split
from twobyteasr.timeline.studio_clip_edit import clip_edit_command
from twobyteasr.timeline.studio_commands import add_cue_command, delete_cues_command


@pytest.fixture(scope='module', autouse=True)
def app():
    yield QApplication.instance() or QApplication([])


@pytest.fixture(params=['records', 'texts only', 'no translations'])
def path(tmp_path, request):
    project = recognised(5)
    for cue, later in zip(project.cues, project.cues[1:]):
        cue.end_ms = min(cue.end_ms, later.start_ms - 40)
    if request.param != 'records':
        project.generation_metadata.pop('translation_records')
    if request.param == 'no translations':
        project.generation_metadata.pop('translations')
    return save_project(project, tmp_path / 'p.2byteproj')


def split(project, key):
    row = root_of(project).tree.get_by_id(key)
    half = len(row.text) // 2
    command = prepare_split(project, key, (row.start_ms + row.end_ms) // 2, row.text[:half], row.text[half:], None)
    command.redo()
    return command


def header_by_walking(root):
    """The rule before 2026-12-23, asked of the nearest step first."""
    node = root
    while node.parent is not None:
        change = node.metadata_patch
        own = getattr(change, 'record_header', None)
        if own is not None and (header := own()) is not None:
            return header
        if change is not None and change.creates_records:
            return {'version': 1, 'target': 'zh-TW', 'history': []}
        node = node.parent
    return marshal.loads(node.translation_header) if node.translation_header is not None else None


def test_a_split_asks_as_little_after_many_as_after_one(path, monkeypatch):
    project, owner = opened(path)
    calls = []
    original = caption_revision.CaptionRevision.translation_record_header
    monkeypatch.setattr(caption_revision.CaptionRevision, 'translation_record_header',
                        lambda self: calls.append(1) or original(self))
    asked = []
    for number in range(16):
        calls.clear()
        split(project, f'c{number * 3}')
        header = root_of(project).translation_record_header()
        asked.append(len(calls))
    assert not owner.legacy and max(asked) <= asked[0] + 3, asked       # it doubled: 65,000 for the sixteenth
    expected = header_by_walking(root_of(project))
    assert (header is None) == (expected is None) and (header is None or header['version'] == expected['version'])


def everyday(project, seed, count):
    """Cuts, splits, deletions and additions in one line, now and then undone; yields after each."""
    rng, done = random.Random(seed), []
    for number in range(count):
        kind = rng.choice(('cut', 'cut', 'split', 'delete', 'add', 'undo'))
        rows = list(root_of(project).tree)
        if kind == 'undo' and done:
            done.pop().undo()
        elif kind == 'split':
            row = rng.choice([row for row in rows if len(row.text) >= 4 and row.end_ms - row.start_ms > 400])
            done.append(split(project, row.id))
        elif kind == 'delete':
            done.append(delete_cues_command(project, [rng.choice(rows).id]))
            done[-1].redo()
        elif kind == 'add':
            done.append(add_cue_command(project, new_cue(number, rng.randrange(80) * STEP + 2250)))
            done[-1].redo()
        else:
            track = project.video_tracks[0]
            clip = track.clips[-1]
            at = clip.timeline_in_ms + rng.randrange(300, 9000)
            done.append(clip_edit_command(project, track.id, 'ripple_start', clip_id=clip.id, time_ms=at))
            done[-1].redo()
        yield root_of(project)


def content(root):
    return (marshal.dumps([row.to_dict() for row in root.tree], 2), dump(root.field('studio_state', history=False)),
            dump(root.field('generation_metadata', inline_only=True)))


def test_a_worker_that_keeps_roots_has_the_very_same_captions(path):
    project, owner = opened(path)
    names, sizes = OrderedDict(), []
    wire._kept.clear()
    for number, root in enumerate(everyday(project, 3, 40)):
        assert root is not None and not owner.legacy
        with wire.keeping(names), wire.qc_transport():
            packet = pickle.dumps(root)
        sizes.append(len(packet))
        received = pickle.loads(packet)
        whole = pickle.loads(pickle.dumps(root))
        assert content(received) == content(whole), number
        text, = encode_caption_fields((False, [CaptionField(received, 'studio_state', 'caption_timeline')]))
        assert text == dump(whole.field('studio_state', history=False)['caption_timeline']), number
    assert max(sizes[1:]) * 5 < sizes[0]                        # not the opened document again
    assert sum('_replayed' in vars(root) for root in wire._kept[next(iter(wire._kept))].values()) <= 3
    wire._kept.clear()                                          # another process, or a third document since
    with wire.keeping(names), wire.qc_transport():
        packet = pickle.dumps(root)
    with pytest.raises(wire.MissingRoot):
        pickle.loads(packet)


def test_both_ends_forget_the_same_document(tmp_path):
    wire._kept.clear()
    names, roots = OrderedDict(), []
    for number in range(3):
        project, _owner = opened(save_project(recognised(number), tmp_path / f'{number}.2byteproj'))
        split(project, 'c4')
        roots.append(root_of(project))
        with wire.keeping(names):
            pickle.loads(pickle.dumps(roots[-1]))
    assert list(names) == list(wire._kept) and len(names) == wire.DOCUMENTS
    for root in roots:                                          # the first one is sent whole once more
        with wire.keeping(names):
            assert content(pickle.loads(pickle.dumps(root))) == content(pickle.loads(pickle.dumps(root)))
    wire._kept.clear()


def test_a_real_worker_answers_the_same_after_it_was_replaced(path):
    from twobyteasr.system.resident_worker import ResidentWorker
    project, _owner = opened(path)
    worker = ResidentWorker('test-kept-roots')
    try:
        for number, root in enumerate(everyday(project, 8, 6)):
            field = CaptionField(root, 'studio_state', 'caption_timeline')
            if number == 3:
                worker._process.terminate()
                worker._process.join(5)
            with wire.qc_transport():
                text, = worker.call('twobyteasr.projects.frozen_json_text:encode_caption_fields', (False, [field]))
            assert text == dump(field.thaw())
        assert not worker.failures and worker.kept_roots
    finally:
        worker.close()


def test_the_cuts_of_this_session_are_shortened_before_a_save_asks(path):
    if 'translations' not in opened(path)[0].generation_metadata:
        pytest.skip('one project is enough')
    project, _owner, _stack, _page = edited(path, 6)
    graph = project.studio_state[KEY]
    before = steps(graph)
    fresh = edit_journal.long_steps(graph)
    assert len(fresh) >= 5 and any(step.deferred for step in fresh)
    done, *_ = history_compaction.compact(fresh, [], lambda: True,
                                          lambda payload: edit_journal.shorten_steps(pickle.loads(pickle.dumps(payload))))
    assert done >= 5 and not any(step.deferred for step in fresh)
    assert exact(steps(graph), before)
    assert edit_journal.long_steps(graph) == []                 # nothing is tried twice
