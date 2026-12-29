"""A cut writes the captions it takes out and the changed times of the others, not every later caption twice.

``replay`` is the rule of 1.2.2 to 1.3.1, copied as it is: a project saved now must go back and forth there."""
import copy
import json
import os
import random

import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from tests.test_managed_recognition_project_20261207 import opened, recognised
from tests.test_split_journal_20261208 import app, page_for  # noqa: F401
from twobyteasr.projects import edit_journal
from twobyteasr.projects.document_read import read_records_only
from twobyteasr.projects.studio_project import save_project, save_project_revision
from twobyteasr.studio import history_drawer_ui as history
from twobyteasr.timeline.studio_clip_edit import ripple_ranges_command

KEY = edit_journal.KEY


def replay(data, record, reverse):
    path, old, new, *splice = record
    if reverse:
        old, new = new, old
    parent = data
    for part in path[:-1]:
        parent = parent[part]
    key = path[-1]
    if splice:
        start, sequence = splice[0], parent[key]
        assert isinstance(sequence, list) and 0 <= start <= len(sequence)
        assert sequence[start:start+len(old)] == old, 'the list changed outside the history'
        sequence[start:start+len(old)] = copy.deepcopy(new)
    else:
        present = not isinstance(parent, dict) or key in parent
        assert present == bool(old) and (not present or parent[key] == old[0]), 'the field changed outside the history'
        if new:
            parent[key] = copy.deepcopy(new[0])
        else:
            del parent[key]


def through(data, records, reverse=False):
    data = copy.deepcopy(data)
    for record in reversed(records) if reverse else records:
        replay(data, record, reverse)
    return data


def fields(project):
    """The document as a history step sees it, in the values a file has."""
    return {name: json.loads(json.dumps(history._plain(project, name))) for name in history.FIELDS}


def saved(project, path):
    owner = vars(project)['_formal_owner']
    save_project(project, path) if owner.legacy else save_project_revision(owner.pin(project), path, compact=True)
    return json.loads(path.read_bytes())


@pytest.mark.parametrize('seed', range(6))
def test_older_versions_replay_every_step_both_ways(app, tmp_path, monkeypatch, seed):
    monkeypatch.setattr(edit_journal, 'SPLICE_ROWS', 1)
    page, stack, owner = page_for(tmp_path, 'records')
    project, rng = page.project, random.Random(seed)
    documents = {history.ROOT: fields(project)}
    for _ in range(9):
        if rng.random() < .3 and stack.canUndo():
            stack.undo()
        else:
            start = rng.randrange(0, max(row.end_ms for row in read_records_only(project)))
            ranges = [(start, start+rng.choice((40, 700, 2500, 9000, 21_000)))]
            if rng.random() < .3:
                ranges.append((ranges[0][1]+3000, ranges[0][1]+3600))
            stack.push(ripple_ranges_command(project, ranges))
        documents.setdefault(history.journal(project)['head'], fields(project))
    assert not owner.legacy
    nodes = saved(project, tmp_path/'cuts.2byteproj')['studio_state'][KEY]['nodes']
    assert len(nodes) >= 4
    for key, node in nodes.items():
        before, after = documents[node['parent']], documents[key]
        assert through(before, node['delta']) == after
        assert through(after, node['delta'], reverse=True) == before


def test_a_cut_through_a_long_list_holds_the_captions_it_took_out_and_no_other(app, tmp_path):
    page, stack, _owner = page_for(tmp_path, 'records')
    project = page.project
    rows = sorted(read_records_only(project), key=lambda row: row.start_ms)
    gone = rows[4]
    stack.push(ripple_ranges_command(project, [(gone.start_ms-1, rows[5].start_ms)]))
    graph = saved(project, tmp_path/'cut.2byteproj')['studio_state'][KEY]
    records = graph['nodes'][graph['head']]['delta']
    whole = [record for record in records if record[0] == ['cues']]
    held = {row['id'] for _path, old, new, _start in whole for row in (*old, *new)}
    assert gone.id in held and len(held) <= 3
    moved = {record[0][1] for record in records if record[0][0] == 'cues' and len(record[0]) == 3}
    assert len(moved) > 70 and {record[0][2] for record in records if record[0][0] == 'cues' and len(record[0]) == 3} >= {
        'start_ms', 'end_ms'}


def rows(*ids):
    return [{'id': key, 'start_ms': 10*index} for index, key in enumerate(ids)]


@pytest.mark.parametrize('old, new', [
    (rows('a', 'b', 'c'), rows('a', 'c', 'b')),                 # changed their order
    (rows('a', 'b', 'c', 'd'), rows('c', 'a', 'b')),
    (rows('a', 'a', 'b'), rows('a', 'b')),                      # one id twice
    (rows('a', None, 'b'), rows('a', 'b')),                     # a row without an id
])
def test_lists_that_do_not_line_up_are_written_whole(monkeypatch, old, new):
    monkeypatch.setattr(edit_journal, 'SPLICE_ROWS', 1)
    assert edit_journal.aligned(old, new, edit_journal._row_id) is None
    records = []
    edit_journal.changes(old, new, ['cues'], records)
    if len(old) != len(new):
        assert len(records) == 1 and len(records[0]) == 4
    assert through({'cues': old}, records)['cues'] == new
    assert through({'cues': new}, records, reverse=True)['cues'] == old


@pytest.mark.parametrize('seed', range(40))
def test_any_two_lists_turn_into_each_other(monkeypatch, seed):
    monkeypatch.setattr(edit_journal, 'SPLICE_ROWS', 1)
    rng = random.Random(seed)
    names = [f'c{index}' for index in range(30)]
    old = [{'id': key, 'start_ms': rng.randrange(99), 'look': {'size': 1}} for key in names if rng.random() < .8]
    new = []
    for key in names:
        if rng.random() < .7:
            kept = next((copy.deepcopy(row) for row in old if row['id'] == key), {'id': key, 'start_ms': 5, 'look': {}})
            if rng.random() < .5:
                kept['start_ms'] += 7
            if rng.random() < .2:
                kept['look']['bold'] = True
            new.append(kept)
        elif rng.random() < .2:
            new.append({'id': f'{key}-new', 'start_ms': 0, 'look': {}})
    records = []
    edit_journal.changes(old, new, ['cues'], records)
    assert through({'cues': old}, records)['cues'] == new
    assert through({'cues': new}, records, reverse=True)['cues'] == old


def test_a_step_from_an_older_file_stays_as_it_was_written(app, tmp_path):
    """Its whole captions are part of somebody's history: a save repeats them, it does not rewrite them."""
    page, stack, _owner = page_for(tmp_path, 'records')
    project = page.project
    start = sorted(row.start_ms for row in read_records_only(project))[6]
    with pytest.MonkeyPatch.context() as older:
        older.setattr(edit_journal, 'SPLICE_ROWS', 1 << 30)
        older.setattr(edit_journal, 'aligned', None)
        stack.push(ripple_ranges_command(project, [(start-1, start+2600)]))
        edit_journal.plain_graph(history.journal(project), keep=True)       # written out here, not by the helper
        first = saved(project, tmp_path/'old.2byteproj')['studio_state'][KEY]
    whole = [record for record in first['nodes'][first['head']]['delta'] if record[0] == ['cues']]
    assert len(whole) == 1 and len(whole[0][1]) > 70
    again = opened(tmp_path/'old.2byteproj')
    page.project = again
    from twobyteasr.projects.studio_revisions import StudioRevisionStore
    from twobyteasr.projects.studio_runtime_state import state_for
    page._revision_store = StudioRevisionStore(again)
    state_for(again).subscribe(page._revision_store.consume)
    stack = history.HistoryStack(page)
    before = fields(again)
    stack.checkout(history.ROOT)
    stack.checkout(first['head'])
    assert fields(again) == before
    second = saved(again, tmp_path/'new.2byteproj')['studio_state'][KEY]
    assert second['nodes'][first['head']] == first['nodes'][first['head']]


def split_pairs(records):
    """The records as they were written before: one for each end of the interval."""
    result = []
    for path, old, new, *splice in records:
        if path[4:] == ['word_base_interval'] and old and new:
            result += [[[*path, end], [old[0][end]], [new[0][end]]] for end in (0, 1) if old[0][end] != new[0][end]]
        else:
            result.append([path, old, new, *splice])
    return result


def test_both_ends_of_an_interval_are_one_record_when_both_move(app, tmp_path):
    page, stack, _owner = page_for(tmp_path, 'records')
    project = page.project
    start = sorted(row.start_ms for row in read_records_only(project))[6]
    stack.push(ripple_ranges_command(project, [(start-1, start+2600)]))      # writes the word receipts down whole
    before = fields(project)
    stack.push(ripple_ranges_command(project, [(start-1, start+900)]))
    after = fields(project)
    graph = saved(project, tmp_path/'cut.2byteproj')['studio_state'][KEY]
    records = graph['nodes'][graph['head']]['delta']
    pairs = [record for record in records if record[0][4:] == ['word_base_interval']]
    assert len(pairs) > 60 and all(len(old[0]) == len(new[0]) == 2 for _path, old, new in pairs)
    # What the released versions read in either form is the same, and they refuse the same.
    for form in (records, split_pairs(records)):
        assert through(before, form) == after and through(after, form, reverse=True) == before
        for end in (0, 1):
            other = copy.deepcopy(before)
            other['studio_state']['caption_timeline']['instances'][pairs[0][0][3]]['word_base_interval'][end] += 1
            with pytest.raises(AssertionError):
                through(other, form)


def test_one_end_alone_stays_a_record_of_its_own():
    path = ['studio_state', 'caption_timeline', 'instances', 'a', 'word_base_interval']
    for new in ([10, 25], [11, 20]):
        records = []
        edit_journal.changes([10, 20], new, path, records)
        assert len(records) == 1 and len(records[0][0]) == 6
    records = []
    edit_journal.changes([10, 20], [11, 21], path[:4]+['source_interval'], records)
    assert len(records) == 2                        # no other list is written differently than before


@pytest.mark.parametrize('seed', range(150))
def test_going_to_a_step_treats_both_forms_alike(seed):
    """Whatever an opening filled in or took away meanwhile, the step fits or is refused the same."""
    from twobyteasr.projects import edit_journal_replay as steps
    rng = random.Random(seed)
    words = [{'text': 'a', 'start_ms': 100, 'end_ms': 180}, {'text': 'b', 'start_ms': 180, 'end_ms': 300}]
    base = {'text': 'ab', 'words': copy.deepcopy(words) if rng.random() < .6 else [], 'word_alignment': 'exact',
            'word_base_words': [], 'word_base_alignment': 'exact', 'word_base_interval': [100, 300]}
    if rng.random() < .5:
        base['word_clock_offset_ms'] = rng.choice((0, 40))
    if rng.random() < .4:
        base['evidence_clock_offset_ms'] = rng.choice((0, 40))
    moved, by = copy.deepcopy(base), rng.choice((-50, 70))
    moved['word_base_interval'] = [at+by for at in base['word_base_interval']]
    if rng.random() < .5:
        moved['word_clock_offset_ms'] = base.get('word_clock_offset_ms', 0)+by
    if rng.random() < .7:
        for word in moved['words']:
            word['start_ms'] += by
            word['end_ms'] += by
    records = []
    edit_journal.changes(base, moved, ['studio_state', 'caption_timeline', 'instances', 'a'], records)
    assert any(record[0][4:] == ['word_base_interval'] for record in records)
    reverse = rng.random() < .5
    now = copy.deepcopy(moved if reverse else base)
    for _ in range(rng.randrange(3)):               # what happened to the caption outside the history
        change = rng.randrange(5)
        if change == 0:
            now['words'], now['word_recovery'] = copy.deepcopy(words), {'source': 'project_asr_evidence', 'previous_alignment': 'exact'}
        elif change == 1:
            now['words'], now['word_alignment'] = [], 'clip_edit_word_boundary'
        elif change == 2:
            now['word_base_interval'] = [at+rng.choice((0, 9)) for at in now['word_base_interval']]
        elif change == 3:
            now['evidence_clock_spliced'] = True
        else:
            now.pop('word_clock_offset_ms', None)
    results = []
    for form in (records, split_pairs(records)):
        data = {'cues': [], 'studio_state': {'caption_timeline': {'instances': {'a': copy.deepcopy(now)}}}, 'generation_metadata': {}}
        try:
            steps.replay_step(data, copy.deepcopy(form), reverse)
            results.append(data)
        except (ValueError, KeyError, IndexError) as error:
            results.append(type(error).__name__)
    assert results[0] == results[1]
