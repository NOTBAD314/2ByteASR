"""Deleting, adding and clip edits keep the managed captions and give the ordinary result (2026-12-23)."""
import copy
import json
import os
import pickle
import random
import re

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import pytest
from PySide6.QtWidgets import QApplication, QWidget

from tests.test_managed_recognition_project_20261207 import STEP, recognised
from twobyteasr.projects import edit_journal
from twobyteasr.projects.document_read import root_of
from twobyteasr.projects.save_ownership import bind_studio_reader
from twobyteasr.projects.studio_project import StudioCue, load_project, save_project
from twobyteasr.projects.studio_revisions import EDIT_JOURNAL_KEY
from twobyteasr.studio import history_drawer_ui as history
from twobyteasr.timeline.studio_clip_edit import clip_edit_command
from twobyteasr.timeline.studio_commands import add_cue_command, delete_cues_command
from twobyteasr.timeline.studio_selection import ClipSelection, delete_selection_command, move_selection_command


@pytest.fixture(scope='module', autouse=True)
def app():
    yield QApplication.instance() or QApplication([])


@pytest.fixture
def path(tmp_path):
    return save_project(recognised(11), tmp_path/'p.2byteproj')


def opened(path, managed=True):
    project = load_project(path)
    bind_studio_reader(project)
    owner = vars(project)['_formal_owner']
    if not managed:
        owner.retire()
    return project, owner


def document(project):
    """The saved form without times of writing and without the history."""
    data = project.to_dict() if vars(project)['_formal_owner'].legacy else copy.deepcopy(project).to_dict()
    data['cues'].sort(key=lambda c: (c['start_ms'], c['end_ms'], c['id']))
    for key in (EDIT_JOURNAL_KEY, 'current_issue_legacy_inputs'):
        data['studio_state'].pop(key, None)
    data.pop('updated_at')
    records = data['generation_metadata'].get('translation_records')
    if records:
        records.pop('history', None)
    return json.loads(re.sub(r'"(at|updated_at)": "[^"]*"', r'"\1": ""', json.dumps(data, sort_keys=True)))


def differences(a, b, path=''):
    if isinstance(a, dict) and isinstance(b, dict):
        return [d for k in a.keys() | b.keys() for d in differences(a.get(k, '∅'), b.get(k, '∅'), f'{path}.{k}')]
    if isinstance(a, list) and isinstance(b, list) and len(a) == len(b):
        return [d for i, (x, y) in enumerate(zip(a, b)) for d in differences(x, y, f'{path}[{i}]')]
    return [] if a == b else [(path, str(a)[:120], str(b)[:120])]


def new_cue(number, start, speaker='S00'):
    return StudioCue(f'new-{number}', start, start + 2000, '', speaker)


def edits(seed):
    """The same edits for both documents; IDs and times do not depend on the path."""
    rng = random.Random(seed)
    result, alive = [], [f'c{i}' for i in range(90)]
    for number in range(10):
        if rng.random() < .5:
            # Beside each other: for captions far apart the ordinary command also replans every
            # overlap between them, which the managed one leaves alone.
            at, many = rng.randrange(len(alive) - 3), rng.choice((1, 1, 3))
            gone = alive[at:at + many]
            alive = [key for key in alive if key not in gone]
            result.append(lambda p, gone=gone: delete_cues_command(p, gone))
        else:
            at, who = rng.randint(0, 88) * STEP + rng.choice((100, 1950, 2250, 2390)), rng.choice(('S00', 'S01'))
            result.append(lambda p, number=number, at=at, who=who: add_cue_command(p, new_cue(number, at, who)))
    return result


@pytest.mark.parametrize('seed', range(6))
def test_delete_and_add_equal_the_ordinary_edit(path, seed):
    (fast, owner), (plain, _) = opened(path), opened(path, managed=False)
    states = [document(fast)]
    done = []
    for prepare in edits(seed):
        for project in (fast, plain):
            command = prepare(project)
            command.redo()
            if project is fast:
                done.append(command)
        assert not owner.legacy, 'a small edit borrowed every caption'
        states.append(document(fast))
        assert differences(states[-1], document(plain)) == []
    # A worker rebuilds the same captions from what travels to it.
    again = pickle.loads(pickle.dumps(root_of(fast)))
    assert [r.to_dict() for r in again.tree] == [r.to_dict() for r in root_of(fast).tree]
    assert again.field('generation_metadata') == root_of(fast).field('generation_metadata')
    for command, state in zip(reversed(done), reversed(states[:-1])):
        command.undo()
        assert differences(document(fast), state) == []
    assert not owner.legacy


def test_history_walks_back_over_a_deleted_translation(path, tmp_path):
    project, owner = opened(path)
    page = QWidget()
    page.project = project
    stack = history.HistoryStack(page)
    before = document(project)
    stack.push(delete_cues_command(project, ['c3', 'c4', 'c40']))
    stack.push(add_cue_command(project, new_cue(1, 92*STEP)))
    after = document(project)
    assert not owner.legacy and 'c3' not in after['generation_metadata']['translations']
    page.project = saved = opened(save_project(project, tmp_path/'again.2byteproj'))[0]
    texts = lambda data: [(c['id'], c['text'], c['start_ms'], data['generation_metadata']['translations'].get(c['id']))
                          for c in data['cues']]
    assert texts(document(saved)) == texts(after)
    walker = history.HistoryStack(page)
    assert walker.checkout(history.ROOT)
    assert texts(document(saved)) == texts(before)
    walker.undo()                                   # the jump itself is one step
    assert texts(document(saved)) == texts(after)


def video(project):
    track = project.video_tracks[0]
    return track, track.clips


@pytest.mark.parametrize('kind', ('delete', 'move', 'trim', 'split'))
def test_a_clip_edit_leaves_the_captions_with_their_document(path, kind):
    (fast, owner), (plain, _) = opened(path), opened(path, managed=False)
    states = []
    for project in (fast, plain):
        track, clips = video(project)
        if not clips:
            pytest.skip('the sample has no clip')
        first = clips[0]
        cut = clip_edit_command(project, track.id, 'split', clip_id=first.id, time_ms=50_000)
        cut.redo()
        track, clips = video(project)
        second = clips[1]
        if kind == 'split':
            command = clip_edit_command(project, track.id, 'split', clip_id=second.id, time_ms=90_000)
        elif kind == 'delete':
            command = delete_selection_command(project, ClipSelection(video_ids={second.id}))
        elif kind == 'move':
            command = move_selection_command(project, ClipSelection(video_ids={second.id}), 5000)
        else:
            command = clip_edit_command(project, track.id, 'trim', clip_id=second.id, start=60_000, end=80_000)
        assert command.project is project
        before = [(c.timeline_in_ms, c.timeline_out_ms) for c in clips]
        command.redo()
        states.append(([(c.timeline_in_ms, c.timeline_out_ms, c.source_in_ms, c.source_out_ms) for c in video(project)[1]],
                       document(project)['cues'], document(project)['studio_state']))
        command.undo()
        assert [(c.timeline_in_ms, c.timeline_out_ms) for c in video(project)[1]] == before
        command.redo()
    assert states[0] == states[1]
    assert not owner.legacy, 'a clip edit borrowed the captions'


def test_leaving_the_fast_path_writes_no_step_of_the_history(path, monkeypatch):
    project, owner = opened(path)
    page = QWidget()
    page.project = project
    stack = history.HistoryStack(page)
    from twobyteasr.timeline.studio_clip_edit import ripple_ranges_command
    for start in (20_000, 40_000, 60_000):
        stack.push(ripple_ranges_command(project, [(start, start + 700)]))
    written = []
    records = edit_journal.CaptionChange.records
    monkeypatch.setattr(edit_journal.CaptionChange, 'records', lambda self: written.append(self) or records(self))
    project.cues                                    # a bulk command borrows them
    assert owner.legacy
    stack.push(delete_cues_command(project, ['c50']))
    stack.undo()
    assert not written
    assert len(json.loads(json.dumps(project.to_dict()))['studio_state'][EDIT_JOURNAL_KEY]['nodes']) == 4


def test_a_long_session_of_adds_and_deletes_stays_flat(path):
    """Each edit used to add a layer to the caption order: a RecursionError after some 300 (2026-12-23)."""
    project, owner = opened(path)
    for number in range(400):
        add_cue_command(project, new_cue(number, 7_000 + number*400)).redo()
        if number % 2:
            delete_cues_command(project, [f'new-{number - 1}']).redo()
    tree = root_of(project).tree
    assert not owner.legacy and tree.original_order is None
    assert [tree[i].id for i in range(len(tree))] == [row.id for row in tree]


def test_an_unsorted_document_keeps_its_order_within_reach(path):
    from twobyteasr.projects.studio_revisions import RenderCueDTO
    from twobyteasr.timeline.caption_interval_tree import CaptionTree, EditCost
    project, _ = opened(path)
    rows = [row for row in root_of(project).tree]
    rows[3], rows[40] = rows[40], rows[3]
    tree, expected = CaptionTree.capture(rows), [row.id for row in rows]
    for number in range(120):
        at = (number*7) % len(expected)
        if number % 3:
            tree = tree.replace_row(expected[at], (), EditCost())
            del expected[at]
        else:
            anchor = tree.get_by_id(expected[at])
            tree = tree.replace_row(anchor.id, (RenderCueDTO.capture(new_cue(number, anchor.start_ms)), anchor), EditCost())
            expected.insert(at, f'new-{number}')
    assert [row.id for row in tree] == expected == [tree[i].id for i in range(len(tree))]
    assert [tree.original_ranks[key] for key in expected] == list(range(len(expected)))
