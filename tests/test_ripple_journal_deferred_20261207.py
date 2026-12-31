"""A ripple's history node keeps its two caption roots and is written out on demand (2026-12-07)."""
import copy
import json
import os
import pickle

import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtWidgets import QApplication, QWidget

from twobyteasr.projects import edit_journal
from twobyteasr.projects.document_read import field_map
from twobyteasr.projects.edit_journal import CaptionChange, JournalRecords, compact_graph, plain_graph
from twobyteasr.projects.save_ownership import bind_studio_reader
from twobyteasr.projects.studio_project import (StudioCue, StudioMedia, StudioSpeaker, SubtitleProject, load_project,
                                                save_autosave_revision, save_project, save_project_revision)
from twobyteasr.projects.studio_revisions import EDIT_JOURNAL_KEY, StudioRevisionStore, thaw_json
from twobyteasr.projects.studio_runtime_state import _json_snapshot, state_for
from twobyteasr.studio import history_drawer_ui as history
from twobyteasr.timeline.studio_clip_edit import ripple_ranges_command

COUNT = 120


@pytest.fixture(scope='module')
def app():
    return QApplication.instance() or QApplication([])


def opened(tmp_path, *, confirmations=False):
    cues = [StudioCue(f'c{i}', i*1000, i*1000+800, f'第{i}条', 'S01' if i % 3 == 2 else 'S00') for i in range(COUNT)]
    source = SubtitleProject(StudioMedia('a.mp4', duration_ms=COUNT*1000+2000), cues=cues,
                             speakers=[StudioSpeaker('S00', 'a'), StudioSpeaker('S01', 'b')])
    source.render_settings['_cue_domain'] = 'timeline'
    source.generation_metadata['translations'] = {cue.id: f'Line {i}' for i, cue in enumerate(cues)}
    if confirmations:
        source.studio_state['review_confirmations'] = {'c1': 'kept'}
    source.validate()
    project = load_project(save_project(source, tmp_path/'source.2byteproj'))
    bind_studio_reader(project)
    page = QWidget()
    page.project = project
    store = page._revision_store = StudioRevisionStore(project)
    state_for(project).subscribe(store.consume)
    return page, history.HistoryStack(page), vars(project)['_formal_owner']


def document(project):
    """The whole saved content through the pinned revision, without the journal."""
    payload = vars(project)['_formal_owner'].pin(project).to_payload()
    payload['studio_state'].pop(EDIT_JOURNAL_KEY, None)
    for name in ('updated_at', 'created_at'):
        payload.pop(name)
    return payload


def written(graph):
    """The records a saved history stands for (long steps are saved in their short form)."""
    return plain_graph(compact_graph(graph))


def replayed(payload, records, reverse=False):
    payload = copy.deepcopy(payload)
    for record in reversed(records) if reverse else records:
        history._replay(payload, record, reverse)
    return payload


# Nothing removed / whole captions removed / captions trimmed and split / several ranges in one step.
RANGES = [[(20810, 20990)], [(20000, 24000)], [(30200, 30500)], [(10100, 10300), (40000, 42500)]]


@pytest.mark.parametrize('ranges', RANGES, ids=['gap', 'whole captions', 'inside a caption', 'two ranges'])
def test_records_turn_the_saved_document_into_the_next_one_and_back(app, tmp_path, ranges):
    page, stack, owner = opened(tmp_path, confirmations=True)
    project = page.project
    for _round in range(2):
        before = document(project)
        stack.push(ripple_ranges_command(project, ranges))
        after = document(project)
        graph = history.journal(project)
        delta = graph['nodes'][graph['head']]['delta']
        assert isinstance(delta, JournalRecords) and delta.deferred and not owner.legacy
        records = list(delta)
        assert before != after and replayed(before, records) == after and replayed(after, records, True) == before
        json.dumps(records)
        # The worker's answer is the same list, and it needs no caption root any more.
        packed, text = edit_journal.encode_nodes(
            (False, pickle.loads(pickle.dumps([graph['nodes'][graph['head']]])), ()))[0]
        alone = dict(head='n', nodes={'n': json.loads(text)})
        assert written(alone)['nodes']['n']['delta'] == records and len(text) < len(json.dumps(records))
        delta.settle(packed)
        assert not delta.deferred and list(delta) == records


def test_the_push_expands_nothing(app, tmp_path, monkeypatch):
    page, stack, owner = opened(tmp_path)

    def forbidden(*_args):
        raise AssertionError('a ripple wrote out every caption')
    with monkeypatch.context() as patch:
        patch.setattr(edit_journal.CaptionChange, 'records', forbidden)
        patch.setattr(history, '_capture', forbidden)
        for start in (20000, 30000, 40000):
            stack.push(ripple_ranges_command(page.project, [(start, start+700)]))
        stack.undo(), stack.undo(), stack.redo()
        owner.pin(page.project)
        page._revision_store.qc_snapshot()
    assert not owner.legacy and len(history.journal(page.project)['nodes']) == 3


@pytest.mark.parametrize('worker', [False, True], ids=['in process', 'resident worker'])
def test_saves_hold_the_plain_journal_and_a_reopened_project_can_walk_it(app, tmp_path, monkeypatch, worker):
    monkeypatch.setenv('TWOBYTEASR_RESIDENT_WORKER', '1' if worker else '0')
    page, stack, owner = opened(tmp_path)
    project = page.project
    states = [document(project)]
    for start in (20000, 30100):
        stack.push(ripple_ranges_command(project, [(start, start+1500)]))
        states.append(document(project))
    expected = plain_graph(copy.copy(history.journal(project)))
    revision = owner.pin(project)
    formal, _ = save_project_revision(revision, tmp_path/'formal.2byteproj', compact=True)
    pretty, _ = save_project_revision(revision, tmp_path/'pretty.2byteproj')
    auto, _ = save_autosave_revision(revision, tmp_path/'formal.2byteproj', tmp_path/'auto', session_id='s1')
    for path in (formal, pretty, auto):
        saved = json.loads(path.read_text(encoding='utf-8'))
        assert written(saved['studio_state'][EDIT_JOURNAL_KEY]) == expected, path.name
        assert saved['studio_state']['caption_timeline'] == states[-1]['studio_state']['caption_timeline']
        assert saved['generation_metadata']['translations'] == states[-1]['generation_metadata']['translations']
    if worker:
        assert not any(node['delta'].deferred for node in history.journal(project)['nodes'].values())
        from twobyteasr.system.resident_worker import close_shared_worker
        close_shared_worker()
    # Another session opens the file and goes to the start, then to the last step.
    again = load_project(formal)
    bind_studio_reader(again)
    page.project = again
    walker = history.HistoryStack(page)
    head = history.journal(again)['head']
    assert walker.checkout(history.ROOT)
    times = [(row['id'], row['start_ms'], row['end_ms']) for row in states[0]['cues']]
    assert [(cue.id, cue.start_ms, cue.end_ms) for cue in again.cues] == times
    assert walker.checkout(head)
    assert [(cue.id, cue.start_ms, cue.end_ms) for cue in again.cues] == [
        (row['id'], row['start_ms'], row['end_ms']) for row in states[-1]['cues']]


def test_a_reader_and_a_retired_owner_keep_the_history_packed(app, tmp_path, monkeypatch):
    """2026-12-23: leaving the managed path wrote out every step on the GUI thread. The history
    reads like the saved one everywhere and becomes plain lists where JSON is written."""
    page, stack, owner = opened(tmp_path)
    project = page.project
    stack.push(ripple_ranges_command(project, [(20000, 20700)]))
    plain = plain_graph(history.journal(project))
    lent = project.studio_state[EDIT_JOURNAL_KEY]
    assert lent == plain and all(isinstance(node['delta'], JournalRecords) for node in lent['nodes'].values())
    assert not owner.legacy
    stack.push(ripple_ranges_command(project, [(30000, 30700)]))
    assert thaw_json(owner.pin(project).studio_state)[EDIT_JOURNAL_KEY] == plain_graph(history.journal(project))
    asked = []
    records = CaptionChange.records
    monkeypatch.setattr(CaptionChange, 'records', lambda self: asked.append(self) or records(self))
    owner.retire()
    stack.push(ripple_ranges_command(project, [(40000, 40700)]))
    copied = _json_snapshot(project.studio_state)
    assert not asked, 'a step was written out for an edit of the ordinary document'
    assert copied == project.studio_state and copied['caption_timeline'] is not project.studio_state['caption_timeline']
    saved = json.loads(json.dumps(project.to_dict()))['studio_state'][EDIT_JOURNAL_KEY]
    assert written(saved) == plain_graph(history.journal(project)) and len(saved['nodes']) == 3
    for _ in range(3):
        stack.undo()
    assert [cue.start_ms for cue in project.cues] == [i*1000 for i in range(COUNT)]


def test_the_journal_is_not_in_render_or_qc_input(app, tmp_path):
    page, stack, owner = opened(tmp_path)
    store = page._revision_store
    for start in (20000, 30000):
        stack.push(ripple_ranges_command(page.project, [(start, start+700)]))
        assert EDIT_JOURNAL_KEY not in dict(store.render.studio_state.items)
    assert EDIT_JOURNAL_KEY not in store.qc_snapshot().to_payload()['studio_state']
    assert EDIT_JOURNAL_KEY in owner.pin(page.project).to_payload()['studio_state']


def test_a_field_written_key_by_key_is_the_whole_field(app, tmp_path):
    page, stack, owner = opened(tmp_path, confirmations=True)
    for ranges in RANGES:
        stack.push(ripple_ranges_command(page.project, ranges))
        pinned = owner.pin(page.project)
        for value in (pinned.studio_state, pinned.generation_metadata):
            assert thaw_json(field_map(value)) == thaw_json(value)


def test_the_drawer_lists_a_ripple_without_reading_its_captions(app, tmp_path, monkeypatch):
    page, stack, owner = opened(tmp_path)
    page.undo_stack = stack
    stack.push(ripple_ranges_command(page.project, [(20000, 20700)], label='波纹删除'))
    with monkeypatch.context() as patch:
        patch.setattr(edit_journal.CaptionChange, 'records', lambda *_: pytest.fail('captions were written out'))
        drawer = history.HistoryDrawer(page)
        assert drawer.rows.count() == 2 and '波纹删除' in drawer.rows.item(0).text() and drawer.info.toPlainText()
    drawer.query.setText('c50')
    drawer.query.setText('start_ms')
    assert drawer.rows.count() == 1
